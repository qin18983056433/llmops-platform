"""Bounded MCP tools client for Streamable HTTP and legacy HTTP+SSE."""
import ipaddress
import json
import os
import re
import socket
import time
from urllib.parse import urljoin, urlsplit, urlunsplit

import requests
from requests.adapters import HTTPAdapter


class McpError(ValueError):
    pass


class PinnedTLSAdapter(HTTPAdapter):
    def __init__(self, hostname):
        self.hostname = hostname
        super().__init__(max_retries=0)

    def init_poolmanager(self, *args, **kwargs):
        kwargs.update(assert_hostname=self.hostname, server_hostname=self.hostname)
        return super().init_poolmanager(*args, **kwargs)


def target(url, allowed_env="MCP_ALLOWED_HOSTS"):
    """Resolve and pin an address; private hosts require an explicit admin allowlist."""
    if not isinstance(url, str) or len(url) > 2000 or any(c.isspace() for c in url):
        raise McpError("服务地址格式错误")
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username or parts.password or parts.fragment:
        raise McpError("服务地址必须是 HTTP(S)，不能包含用户密码或 fragment")
    host = parts.hostname.lower().rstrip(".")
    allowed = {x.strip().lower().rstrip(".") for x in os.getenv(allowed_env, "").split(",") if x.strip()}
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
        addresses = sorted({i[4][0] for i in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)},
                           key=lambda ip: (ipaddress.ip_address(ip).version, ip))
    except (ValueError, OSError) as error:
        raise McpError("无法解析 MCP 服务主机") from error
    if not addresses:
        raise McpError("MCP 服务主机没有可用地址")
    if host not in allowed and any(not ipaddress.ip_address(ip).is_global for ip in addresses):
        raise McpError(f"内网或本机服务需管理员通过 {allowed_env} 显式放行")
    address = addresses[0]
    netloc = f"[{address}]:{port}" if ":" in address else f"{address}:{port}"
    pinned = urlunsplit((parts.scheme, netloc, parts.path or "/", parts.query, ""))
    host_header = f"[{host}]" if ":" in host else host
    if port != (443 if parts.scheme == "https" else 80):
        host_header += f":{port}"
    return pinned, host, host_header


def validate_headers(headers):
    forbidden = {"host", "content-length", "transfer-encoding", "connection", "accept", "content-type",
                 "mcp-session-id", "mcp-protocol-version", "proxy-authorization", "cookie"}
    if not isinstance(headers, dict) or len(headers) > 20:
        raise McpError("最多配置 20 个请求头")
    for key, value in headers.items():
        if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9-]{1,80}", key) or key.lower() in forbidden:
            raise McpError("请求头名称不合法或属于保留字段")
        if not isinstance(value, str) or len(value) > 4000 or any(ord(c) < 32 or ord(c) > 126 for c in value):
            raise McpError("请求头值必须是不含换行的 ASCII 文本，最多 4000 字符")
    return headers


class McpClient:
    def __init__(self, url, headers=None, transport="streamable_http", timeout=30):
        if transport not in {"streamable_http", "sse"}:
            raise McpError("不支持该 MCP 传输方式")
        self.url = url
        self.headers = validate_headers(headers or {})
        self.transport = transport
        self.timeout = min(max(int(timeout), 5), 60)
        self.session = requests.Session()
        # Environment proxies could bypass address pinning; explicit server connectivity is required.
        self.session.trust_env = False
        self.session_id = None
        self.version = "2025-11-25"
        self.sequence = 0
        self.events = None
        self.stream = None
        self.endpoint = url
        self.deadline = 0
        self.overall_deadline = time.monotonic() + self.timeout * 2
        self.adapters = {}

    def _request(self, method, url, payload=None):
        pinned, hostname, host_header = target(url)
        key = (urlsplit(pinned).scheme, hostname)
        if key not in self.adapters:
            self.adapters[key] = PinnedTLSAdapter(hostname) if pinned.startswith("https:") else HTTPAdapter(max_retries=0)
        adapter = self.adapters[key]
        self.session.mount(urlsplit(pinned).scheme + "://", adapter)
        headers = {**self.headers, "Host": host_header, "Accept": "application/json, text/event-stream"}
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        if self.sequence:
            headers["MCP-Protocol-Version"] = self.version
        if payload is not None:
            headers["Content-Type"] = "application/json"
        try:
            response = self.session.request(method, pinned, json=payload, headers=headers, stream=True,
                                            timeout=(5, 3 if method == "DELETE" else self.timeout), allow_redirects=False)
        except requests.RequestException as error:
            raise McpError("无法连接 MCP 服务，请检查网络、地址和证书") from error
        if response.status_code >= 300:
            status = response.status_code
            response.close()
            raise McpError(f"MCP 服务返回 HTTP {status}；请检查地址、鉴权和服务状态（不跟随重定向）")
        return response

    def _events(self, response):
        data, event, size = [], "message", 0
        # Small chunks avoid buffering low-volume SSE messages indefinitely.
        response.encoding = "utf-8"
        def lines():
            nonlocal size
            buffer = bytearray()
            for chunk in response.iter_content(chunk_size=1):
                if time.monotonic() > self.deadline:
                    raise McpError("MCP 服务响应超时")
                size += len(chunk)
                if size > 2_000_000:
                    raise McpError("MCP 响应超过 2MB")
                if chunk == b"\n":
                    yield buffer.decode("utf-8").removesuffix("\r")
                    buffer.clear()
                else:
                    buffer.extend(chunk)
            if buffer:
                yield buffer.decode("utf-8").removesuffix("\r")

        for line in lines():
            if not line:
                if data:
                    yield event, "\n".join(data)
                data, event = [], "message"
            elif line.startswith("data:"):
                data.append(line[5:].removeprefix(" "))
            elif line.startswith("event:"):
                event = line[6:].strip()
        if data:
            yield event, "\n".join(data)

    def _json(self, response):
        data = bytearray()
        for chunk in response.iter_content(65536):
            if time.monotonic() > self.deadline:
                raise McpError("MCP 服务响应超时")
            data.extend(chunk)
            if len(data) > 2_000_000:
                raise McpError("MCP 响应超过 2MB")
        return json.loads(data)

    def _result(self, message, request_id):
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            raise McpError("服务未返回有效的 MCP JSON-RPC 消息")
        if message.get("method"):
            if "id" in message:
                # We do not advertise sampling, roots or elicitation capabilities.
                with self._request("POST", self.endpoint, {"jsonrpc": "2.0", "id": message["id"],
                                   "error": {"code": -32601, "message": "Client capability not supported"}}):
                    pass
            return None
        if message.get("id") != request_id:
            return None
        if "error" in message:
            raise McpError(f"MCP 请求失败（JSON-RPC {message['error'].get('code', 'unknown')}）")
        if "result" not in message or not isinstance(message["result"], dict):
            raise McpError("MCP result 格式错误")
        return message["result"]

    def rpc(self, method, params=None, notification=False):
        self.deadline = min(self.overall_deadline, time.monotonic() + self.timeout)
        message = {"jsonrpc": "2.0", "method": method, "params": params or {}}
        if not notification:
            self.sequence += 1
            message["id"] = self.sequence
        with self._request("POST", self.endpoint, message) as response:
            if method == "initialize":
                value = response.headers.get("Mcp-Session-Id")
                if value and (len(value) > 512 or not re.fullmatch(r"[\x21-\x7e]+", value)):
                    raise McpError("无效 MCP session ID")
                self.session_id = value
            if notification:
                return {}
            if self.transport == "sse":
                source = self.events
            elif "text/event-stream" in response.headers.get("Content-Type", ""):
                source = self._events(response)
            else:
                result = self._result(self._json(response), message["id"])
                if result is None:
                    raise McpError("MCP 响应 ID 不匹配")
                return result
            for event, data in source:
                if event != "message":
                    continue
                result = self._result(json.loads(data), message["id"])
                if result is not None:
                    return result
        raise McpError("MCP 连接已结束，但未收到对应结果")

    def __enter__(self):
        try:
            if self.transport == "sse":
                self.deadline = time.monotonic() + self.timeout
                self.stream = self._request("GET", self.url)
                if "text/event-stream" not in self.stream.headers.get("Content-Type", ""):
                    raise McpError("该地址没有返回 SSE 事件流")
                self.events = self._events(self.stream)
                for event, data in self.events:
                    if event == "endpoint":
                        self.endpoint = urljoin(self.url, data)
                        a, b = urlsplit(self.url), urlsplit(self.endpoint)
                        if (a.scheme, a.hostname, a.port or (443 if a.scheme == "https" else 80)) != (b.scheme, b.hostname, b.port or (443 if b.scheme == "https" else 80)):
                            raise McpError("SSE 消息端点必须与服务地址同源")
                        break
                else:
                    raise McpError("未收到 SSE endpoint 事件")
            result = self.rpc("initialize", {"protocolVersion": self.version, "capabilities": {},
                              "clientInfo": {"name": "llmops-platform", "version": "1.0"}})
            self.version = result.get("protocolVersion", "")
            if self.version not in {"2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"}:
                raise McpError("服务协商了不支持的 MCP 版本")
            self.rpc("notifications/initialized", notification=True)
            return self
        except Exception:
            self.close()
            raise

    def list_tools(self):
        tools, cursor, seen = [], None, set()
        for _ in range(10):
            result = self.rpc("tools/list", {"cursor": cursor} if cursor else {})
            page = result.get("tools")
            if not isinstance(page, list) or len(tools) + len(page) > 200:
                raise McpError("工具列表格式错误或超过 200 个")
            tools.extend(page)
            cursor = result.get("nextCursor")
            if not cursor:
                return tools
            if not isinstance(cursor, str) or cursor in seen:
                raise McpError("工具分页游标无效")
            seen.add(cursor)
        raise McpError("工具分页超过 10 页")

    def call_tool(self, name, arguments):
        result = self.rpc("tools/call", {"name": name, "arguments": arguments})
        if result.get("isError"):
            raise McpError("MCP 工具报告执行失败，请检查参数和服务端日志")
        # Preserve structured and non-text content without evaluating or fetching resources.
        return json.dumps(result, ensure_ascii=False)

    def close(self):
        if self.stream:
            self.stream.close()
        if self.session_id and self.transport == "streamable_http":
            try:
                with self._request("DELETE", self.url):
                    pass
            except Exception:
                pass
        self.session.close()
        for adapter in self.adapters.values():
            adapter.close()

    def __exit__(self, *args):
        self.close()
