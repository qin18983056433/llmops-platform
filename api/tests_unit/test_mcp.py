from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
from queue import Queue, Empty
import sys
import threading
import time
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from internal.exception import FailException, NotFoundException
from internal.lib.mcp_client import McpClient, McpError, target, validate_headers
from internal.model import ApiTool, ApiToolProvider
from internal.service.mcp_service import McpService, credentials, metadata, validate_tools
from flask import Flask, has_app_context
from langchain_core.utils.function_calling import convert_to_openai_tool

SCHEMA = {"type": "object", "properties": {
    "query": {"type": "string", "minLength": 1},
    "options": {"type": "object", "properties": {"limit": {"type": "integer", "minimum": 1},
                                                    "optional": {"type": "string"}}},
}, "required": ["query"], "additionalProperties": False}
REMOTE = {"name": "echo", "description": "Echo test", "inputSchema": SCHEMA}


class FakeHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def send(self, status, payload=b"", kind="application/json", extra=None):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(payload)))
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.wfile.write(payload)
        self.wfile.flush()

    def do_GET(self):
        if self.path != "/sse":
            return self.send(404)
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        self.wfile.write(b"event: endpoint\ndata: /messages?session=fake\n\n")
        self.wfile.flush()
        while not self.server.done.is_set():
            try:
                response = self.server.events.get(timeout=0.1)
            except Empty:
                continue
            try:
                self.wfile.write(b"event: message\ndata: " + json.dumps(response).encode() + b"\n\n")
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError):
                break

    def do_DELETE(self):
        self.server.deleted += 1
        self.send(200)

    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.calls.append((request, dict(self.headers)))
        method = request.get("method")
        if "id" not in request:
            return self.send(202)
        result = {}
        if method == "initialize":
            result = {"protocolVersion": "2025-11-25", "capabilities": {"tools": {}},
                      "serverInfo": {"name": "test", "version": "1"}}
        elif method == "tools/list":
            result = {"tools": []} if request["params"].get("cursor") else {"tools": [REMOTE], "nextCursor": "second"}
        elif method == "tools/call":
            result = {"content": [{"type": "text", "text": "你好"}], "structuredContent": request["params"]["arguments"]}
        response = {"jsonrpc": "2.0", "id": request["id"], "result": result}
        if self.path.startswith("/messages"):
            self.server.events.put(response)
            return self.send(202)
        extra = {"Mcp-Session-Id": "test-session"} if method == "initialize" else {}
        if self.path == "/stream" and method != "initialize":
            notice = {"jsonrpc": "2.0", "method": "notifications/progress", "params": {}}
            content = "data: " + json.dumps(notice) + "\n\ndata: " + json.dumps(response, ensure_ascii=False) + "\n\n"
            return self.send(200, content.encode(), "text/event-stream", extra)
        self.send(200, json.dumps(response).encode(), extra=extra)


class Query:
    def __init__(self, db, model, filters=None):
        self.db, self.model, self.filters = db, model, filters or {}

    def filter_by(self, **kwargs):
        return Query(self.db, self.model, {**self.filters, **kwargs})

    def all(self):
        return [r for r in self.db.rows if isinstance(r, self.model)
                and all(str(getattr(r, k)) == str(v) for k, v in self.filters.items())]

    def one_or_none(self):
        result = self.all()
        assert len(result) <= 1
        return result[0] if result else None

    first = one_or_none

    def delete(self):
        for row in self.all():
            self.db.rows.remove(row)


class FakeDb:
    def __init__(self):
        self.session = self
        self.rows = []

    def query(self, model):
        return Query(self, model)

    def add(self, row):
        row.id = row.id or uuid4()
        row.created_at = row.updated_at = datetime.now()
        self.rows.append(row)

    def delete(self, row):
        self.rows.remove(row)

    def flush(self):
        pass

    @contextmanager
    def auto_commit(self):
        yield


class McpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), FakeHandler)
        cls.server.daemon_threads = True
        cls.server.events, cls.server.calls = Queue(), []
        cls.server.deleted, cls.server.done = 0, threading.Event()
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.done.set()
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(2)

    def setUp(self):
        self.env = patch.dict(os.environ, {"MCP_ALLOWED_HOSTS": "127.0.0.1", "MCP_ENCRYPTION_KEY": "test-only-key"})
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_http_initialize_pagination_call_and_session_cleanup(self):
        self.server.calls.clear()
        with McpClient(self.url + "/mcp", {"Authorization": "Bearer fake"}) as client:
            self.assertEqual(len(client.list_tools()), 1)
            result = json.loads(client.call_tool("echo", {"query": "你好"}))
            self.assertEqual(result["structuredContent"]["query"], "你好")
        methods = [r[0].get("method") for r in self.server.calls]
        self.assertEqual(methods[:2], ["initialize", "notifications/initialized"])
        for message, headers in self.server.calls[1:]:
            self.assertEqual(headers["Mcp-Session-Id"], "test-session")
            self.assertEqual(headers["MCP-Protocol-Version"], "2025-11-25")
        self.assertGreater(self.server.deleted, 0)

    def test_streamable_http_sse_responses_and_unicode(self):
        with McpClient(self.url + "/stream") as client:
            self.assertEqual(client.list_tools()[0]["name"], "echo")
            self.assertEqual(json.loads(client.call_tool("echo", {}))["content"][0]["text"], "你好")

    def test_legacy_sse_endpoint_and_call(self):
        with McpClient(self.url + "/sse", transport="sse") as client:
            self.assertEqual(client.list_tools()[0]["name"], "echo")
            self.assertIn("content", json.loads(client.call_tool("echo", {})))

    def test_private_addresses_headers_and_url_credentials_are_blocked(self):
        with patch.dict(os.environ, {"MCP_ALLOWED_HOSTS": ""}):
            for url in [self.url, "http://169.254.169.254/mcp", "http://[::1]/mcp", "file:///tmp/a", "https://user:pass@example.com/mcp"]:
                with self.assertRaises(McpError):
                    target(url)
        for headers in [{"Host": "bad"}, {"Authorization": "a\r\nb"}, {"Cookie": "secret"}]:
            with self.assertRaises(McpError):
                validate_headers(headers)

    def test_remote_schema_external_refs_and_duplicate_names_are_rejected(self):
        for schema in [{"type": "object", "$ref": "https://example.com/schema"},
                       {"type": "object", "$dynamicRef": "https://example.com/schema"}]:
            with self.assertRaises(McpError):
                validate_tools([{**REMOTE, "inputSchema": schema}])
        with self.assertRaises(McpError):
            validate_tools([dict(REMOTE), dict(REMOTE)])

    def test_credentials_are_encrypted_and_responses_are_redacted(self):
        db, owner = FakeDb(), uuid4()
        service = McpService(db)
        result = service.save({"name": "demo", "url": self.url + "/mcp?token=fake-url-secret",
                               "headers": {"Authorization": "Bearer fake-header-secret"}}, owner)
        row = db.rows[0]
        self.assertNotIn("fake-header-secret", row.openapi_schema)
        self.assertNotIn("fake-url-secret", row.openapi_schema)
        self.assertNotIn("fake-header-secret", json.dumps(result))
        self.assertNotIn("fake-url-secret", json.dumps(result))
        self.assertTrue(result["has_url_query"])
        self.assertEqual(credentials(row)["headers"]["Authorization"], "Bearer fake-header-secret")

    def test_ownership_and_disable_revocation(self):
        db, owner = FakeDb(), uuid4()
        service = McpService(db)
        result = service.save({"name": "demo", "url": self.url + "/mcp"}, owner)
        provider = db.rows[0]
        with self.assertRaises(NotFoundException):
            service.owned(provider.id, uuid4())
        with patch.object(ApiTool, "provider", property(lambda _: provider)):
            tool = service.build_tool(db.rows[1].id, account_id=owner)
            service.toggle(provider.id, owner, False)
            with self.assertRaises(FailException):
                tool.invoke({"query": "test"})
        service.delete(provider.id, owner)
        self.assertFalse(db.rows)

    def test_nested_schema_agent_conversion_and_workflow_json_input(self):
        db, owner = FakeDb(), uuid4()
        service = McpService(db)
        service.save({"name": "demo", "url": self.url + "/mcp"}, owner)
        provider = db.rows[0]
        with patch.object(ApiTool, "provider", property(lambda _: provider)):
            tool = service.build_tool(db.rows[1].id, account_id=owner)
            converted = convert_to_openai_tool(tool)
            self.assertEqual(converted["function"]["parameters"]["properties"]["options"]["type"], "object")
            for value in [{"limit": 2}, '{"limit":2}']:
                result = json.loads(tool.invoke({"query": "test", "options": value}))
                self.assertEqual(result["structuredContent"]["options"], {"limit": 2})
            with self.assertRaises(Exception):
                tool.invoke({"query": "test", "options": {"limit": 0}})

    def test_failed_sync_preserves_ids_and_previous_credentials(self):
        db, owner = FakeDb(), uuid4()
        service = McpService(db)
        service.save({"name": "demo", "url": self.url + "/mcp", "headers": {"X-Key": "old"}}, owner)
        provider, tool = db.rows
        old = provider.openapi_schema
        with patch.object(service, "discover", side_effect=McpError("network failure")):
            with self.assertRaises(McpError):
                service.save({"name": "changed", "url": self.url + "/bad"}, owner, provider.id)
        self.assertEqual(provider.openapi_schema, old)
        service.sync(provider.id, owner)
        self.assertEqual(db.rows[1].id, tool.id)
        self.assertEqual(credentials(provider)["headers"], {"X-Key": "old"})

    def test_agent_worker_thread_receives_flask_application_context(self):
        db, owner = FakeDb(), uuid4()
        service = McpService(db)
        service.save({"name": "demo", "url": self.url + "/mcp"}, owner)
        provider = db.rows[0]
        app = Flask("mcp-thread-test")
        with app.app_context(), patch.object(ApiTool, "provider", property(lambda _: provider)):
            tool = service.build_tool(db.rows[1].id, account_id=owner)
        original = service.owned

        def owned(*args):
            self.assertTrue(has_app_context())
            return original(*args)

        with patch.object(service, "owned", side_effect=owned), ThreadPoolExecutor(max_workers=1) as pool:
            result = pool.submit(tool.invoke, {"query": "thread"}).result(timeout=5)
            self.assertEqual(json.loads(result)["structuredContent"]["query"], "thread")

    def test_key_rotation_can_be_repaired_without_exposing_old_credentials(self):
        db, owner = FakeDb(), uuid4()
        service = McpService(db)
        service.save({"name": "demo", "url": self.url + "/mcp", "headers": {"X-Key": "old"}}, owner)
        provider = db.rows[0]
        with patch.dict(os.environ, {"MCP_ENCRYPTION_KEY": "rotated-test-key"}):
            self.assertTrue(service.public(provider)["needs_reconfigure"])
            service.save({"name": "demo", "url": self.url + "/mcp", "headers": {"X-Key": "new"}}, owner, provider.id)
            self.assertFalse(service.public(provider)["needs_reconfigure"])
            self.assertEqual(credentials(provider)["headers"], {"X-Key": "new"})

    def test_reserved_parameter_names_and_local_refs_preserve_schema(self):
        from internal.service.mcp_service import input_model, validate_arguments
        schema = {"type": "object", "properties": {"schema": {"type": "string"},
                  "payload": {"$ref": "#/$defs/Item"}}, "required": ["schema", "payload"],
                  "$defs": {"Item": {"type": "integer", "minimum": 1}}}
        validate_tools([{**REMOTE, "inputSchema": schema}])
        input_model(schema).parse_obj({"schema": "test", "payload": 2})
        validate_arguments(schema, {"schema": "test", "payload": 2})
        with self.assertRaises(Exception):
            validate_arguments(schema, {"schema": "test", "payload": 0})

    def test_sse_limits_apply_even_without_newlines(self):
        client = McpClient(self.url + "/mcp")
        client.deadline = time.monotonic() + 10
        response = Mock()
        response.iter_content.return_value = iter([b"a" * 1_000_001, b"a" * 1_000_001])
        try:
            with self.assertRaises(McpError):
                list(client._events(response))
        finally:
            client.close()


if __name__ == "__main__":
    unittest.main()
