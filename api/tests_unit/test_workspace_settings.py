from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch, Mock
from uuid import UUID, uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from flask import Flask, Blueprint, g
from flask_login import LoginManager
from internal.extension.database_extension import db
from internal.model import Account, WorkspaceMember, ModelProviderConfig, WorkspaceConversation
from internal.service.workspace_service import WorkspaceService
from internal.service.provider_config_service import ProviderConfigService
from internal.lib.workspace_context import workspace_scope, resource_scope, release_request_owner
from internal.lib.provider_settings import read_config, sdk_kwargs, settings_cipher
from internal.exception import ForbiddenException, FailException
from internal.core.language_model.providers.openai.chat import Chat
from internal.service.embeddings_service import EmbeddingsService


class ModelEndpoint(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, data):
        value = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(value)))
        self.end_headers()
        self.wfile.write(value)

    def do_GET(self):
        self.server.keys.append(self.headers.get("Authorization"))
        self.reply({"data": [{"id": "test-model"}]})

    def do_POST(self):
        self.server.keys.append(self.headers.get("Authorization"))
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.reply({"id": "chat-test", "model": payload["model"], "choices": [{"index": 0,
                    "message": {"role": "assistant", "content": "OK"}, "finish_reason": "stop"}]})


class WorkspaceSettingsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), ModelEndpoint)
        cls.server.keys = []
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}/v1"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(2)

    def setUp(self):
        self.env = patch.dict(os.environ, {"SETTINGS_ENCRYPTION_KEY": "unit-test-settings-key",
            "MODEL_PROVIDER_ALLOWED_HOSTS": "127.0.0.1", "ALLOW_ENV_MODEL_FALLBACK": "false"})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.app = Flask("workspace-tests")
        self.app.config.update(SQLALCHEMY_DATABASE_URI="sqlite://", SECRET_KEY="test-only", TESTING=True)
        db.init_app(self.app)
        self.context = self.app.app_context()
        self.context.push()
        self.addCleanup(self.context.pop)
        # Keep real ORM/database behavior while dropping PostgreSQL-only defaults for this isolated SQLite fixture.
        defaults = [(c, c.server_default) for c in Account.__table__.columns]
        for column, _ in defaults:
            column.server_default = None
        try:
            Account.__table__.create(db.engine)
        finally:
            for column, value in defaults:
                column.server_default = value
        for model in (WorkspaceMember, ModelProviderConfig, WorkspaceConversation):
            model.__table__.create(db.engine)
        self.owner = self.account("owner")
        self.admin = self.account("admin")
        self.editor = self.account("editor")
        self.viewer = self.account("viewer")
        self.other = self.account("other")
        self.workspace = WorkspaceService(db)
        self.providers = ProviderConfigService(db, self.workspace)
        for user, role in [(self.admin, "admin"), (self.editor, "editor"), (self.viewer, "viewer")]:
            db.session.add(WorkspaceMember(owner_id=self.owner.id, account_id=user.id, role=role))
        db.session.commit()
        login = LoginManager(self.app)
        login.request_loader(lambda request: db.session.get(Account, UUID(request.headers["X-Test-Actor"])))
        # The test holds an app context for SQLite fixtures; Flask-Login normally
        # gets a fresh g for every request in production.
        self.app.before_request(lambda: g.pop("_login_user", None) and None)
        self.app.before_request(self.workspace.authorize_request)
        self.app.teardown_request(release_request_owner)
        bp = Blueprint("llmops", __name__)
        for path in ["/apps", "/api-tools", "/mcp-servers", "/openapi/api-keys", "/platform/id/config", "/web-apps/token/chat"]:
            bp.add_url_rule(path, endpoint=path.replace("/", "_"), methods=["GET", "POST"],
                            view_func=lambda: {"owner": str(resource_scope(self.owner)), "role": g.workspace_role})
        self.app.register_blueprint(bp)
        self.app.register_error_handler(ForbiddenException, lambda e: ({"message": e.message}, 403))
        self.client = self.app.test_client()
        self.addCleanup(db.session.remove)

    def account(self, name):
        now = datetime.now()
        user = Account(id=uuid4(), name=name, email=f"{name}@example.test", avatar="", password="", password_salt="",
                       last_login_at=now, last_login_ip="", created_at=now, updated_at=now)
        db.session.add(user)
        db.session.commit()
        return user

    def headers(self, user, selected=None):
        return {"X-Test-Actor": str(user.id), "X-Workspace-Id": str(selected or self.owner.id)}

    def save(self, owner, key):
        return self.providers.save(owner.id, owner.id, "openai", {"api_key": key, "base_url": self.url,
                                   "api_mode": "chat_completions", "utility_model": "test-model"})

    def test_member_sees_shared_resource_scope_without_changing_identity(self):
        response = self.client.get("/apps", headers=self.headers(self.editor))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["owner"], str(self.owner.id))
        self.assertEqual(self.editor.id, db.session.get(Account, self.editor.id).id)
        self.assertEqual(self.workspace.resolve(self.editor.id, self.editor.id)[1], "owner")

    def test_viewer_can_read_and_run_but_not_edit(self):
        self.assertEqual(self.client.get("/apps", headers=self.headers(self.viewer)).status_code, 200)
        self.assertEqual(self.client.post("/apps", headers=self.headers(self.viewer)).status_code, 403)
        self.assertEqual(self.client.post("/web-apps/token/chat", headers=self.headers(self.viewer)).status_code, 200)
        self.assertEqual(self.client.post("/apps", headers=self.headers(self.editor)).status_code, 200)

    def test_nonmember_or_removed_member_cannot_select_workspace(self):
        self.assertEqual(self.client.get("/apps", headers=self.headers(self.other)).status_code, 403)
        self.workspace.change_member(self.owner.id, self.owner.id, {"email": self.viewer.email}, remove=True)
        self.assertEqual(self.client.get("/apps", headers=self.headers(self.viewer)).status_code, 403)

    def test_editor_cannot_manage_secrets_or_member_roles(self):
        for path in ["/api-tools", "/mcp-servers", "/openapi/api-keys", "/platform/id/config"]:
            self.assertEqual(self.client.post(path, headers=self.headers(self.editor)).status_code, 403)
        for path in ["/mcp-servers", "/openapi/api-keys", "/platform/id/config"]:
            self.assertEqual(self.client.get(path, headers=self.headers(self.viewer)).status_code, 403)
        with self.assertRaises(ForbiddenException):
            self.workspace.change_member(self.editor.id, self.owner.id, {"email": self.other.email, "role": "editor"})

    def test_owner_can_invite_registered_user_and_protect_admin_owner(self):
        self.workspace.change_member(self.owner.id, self.owner.id, {"email": self.other.email.upper(), "role": "admin"})
        self.assertEqual(self.workspace.resolve(self.other.id, self.owner.id)[1], "admin")
        for user, target in [(self.admin, self.owner), (self.admin, self.admin), (self.admin, self.other)]:
            with self.assertRaises(ForbiddenException):
                self.workspace.change_member(user.id, self.owner.id, {"email": target.email, "role": "viewer"})
        with self.assertRaises(FailException):
            self.workspace.change_member(self.owner.id, self.owner.id, {"email": "unregistered@example.test", "role": "editor"})

    def test_admin_can_invite_editor_but_not_grant_admin(self):
        with self.assertRaises(ForbiddenException):
            self.workspace.change_member(self.admin.id, self.owner.id, {"email": self.other.email, "role": "admin"})
        self.workspace.change_member(self.admin.id, self.owner.id, {"email": self.other.email, "role": "editor"})
        self.assertEqual(self.workspace.resolve(self.other.id, self.owner.id)[1], "editor")

    def test_provider_credentials_are_encrypted_and_never_returned(self):
        result = self.save(self.owner, "owner-secret-only")
        self.assertNotIn("owner-secret-only", json.dumps(result))
        row = db.session.query(ModelProviderConfig).one()
        self.assertNotIn("owner-secret-only", row.sealed)
        with workspace_scope(self.owner.id):
            self.assertEqual(read_config("openai")["api_key"], "owner-secret-only")
        with self.assertRaises(ForbiddenException):
            self.providers.save(self.editor.id, self.owner.id, "openai", {"api_key": "forbidden", "base_url": self.url})

    def test_runtime_uses_selected_workspace_key_without_environment_changes(self):
        self.save(self.owner, "key-owner")
        self.save(self.other, "key-other")
        original = os.getenv("OPENAI_API_KEY")
        for account, expected in [(self.owner, "key-owner"), (self.other, "key-other"), (self.owner, "key-owner")]:
            with workspace_scope(account.id):
                kwargs = sdk_kwargs("openai")
                model = Chat(model="test-model", **kwargs)
                try:
                    self.assertEqual(model.invoke("test").content, "OK")
                    self.assertEqual(self.server.keys[-1], "Bearer " + expected)
                finally:
                    model.root_client.close()
        self.assertEqual(os.getenv("OPENAI_API_KEY"), original)

    def test_blank_key_preserves_existing_and_disable_never_falls_back(self):
        self.save(self.owner, "existing")
        self.providers.save(self.owner.id, self.owner.id, "openai", {"base_url": self.url, "api_key": "", "enabled": False})
        with workspace_scope(self.owner.id), patch.dict(os.environ, {"ALLOW_ENV_MODEL_FALLBACK": "true"}):
            with self.assertRaises(FailException):
                read_config("openai")
        self.providers.save(self.owner.id, self.owner.id, "openai", {"base_url": self.url, "api_key": "", "enabled": True})
        with workspace_scope(self.owner.id):
            self.assertEqual(read_config("openai")["api_key"], "existing")

    def test_provider_test_uses_models_endpoint_and_rejects_private_hosts(self):
        result = self.providers.test(self.owner.id, self.owner.id, "openai", {"base_url": self.url, "api_key": "test-key"})
        self.assertEqual(result["models"], ["test-model"])
        with patch.dict(os.environ, {"MODEL_PROVIDER_ALLOWED_HOSTS": ""}):
            with self.assertRaises(ValueError):
                self.save(self.owner, "test-key")

    def test_unconfigured_workspace_does_not_get_deployment_key_by_default(self):
        with workspace_scope(self.other.id), patch.dict(os.environ, {"OPENAI_API_KEY": "deployment-secret"}):
            with self.assertRaises(FailException):
                read_config("openai")

    def test_embedding_clients_are_isolated_and_rebuilt_after_key_change(self):
        self.save(self.owner, "embed-owner")
        self.save(self.other, "embed-other")
        service = EmbeddingsService(Mock(spec=__import__('redis').Redis))
        with workspace_scope(self.owner.id):
            first = service.embeddings
            self.assertEqual(first.openai_api_key.get_secret_value(), "embed-owner")
        with workspace_scope(self.other.id):
            second = service.embeddings
            self.assertEqual(second.openai_api_key.get_secret_value(), "embed-other")
            self.assertIsNot(first, second)
        self.save(self.owner, "embed-rotated")
        with workspace_scope(self.owner.id):
            self.assertIsNot(service.embeddings, first)
            self.assertEqual(service.embeddings.openai_api_key.get_secret_value(), "embed-rotated")

    def test_ollama_transport_supports_both_installed_sdk_clients(self):
        import asyncio
        from internal.core.language_model.providers.ollama.chat import Chat
        self.providers.save(self.owner.id, self.owner.id, "ollama", {"base_url": self.url, "api_key": "ollama-key"})
        with workspace_scope(self.owner.id):
            model = Chat(model="test-model", **sdk_kwargs("ollama"))
            self.assertEqual(model._client._client.get(self.url + "/models").status_code, 200)
            async def check():
                response = await model._async_client._client.get(self.url + "/models")
                self.assertEqual(response.status_code, 200)
                await model._async_client._client.aclose()
            asyncio.run(check())
            model._client._client.close()

    def test_openai_compatible_constructors_preserve_workspace_credentials(self):
        import importlib
        for provider in ("deepseek", "moonshot", "tongyi"):
            with self.subTest(provider=provider):
                self.providers.save(self.owner.id, self.owner.id, provider, {"base_url": self.url, "api_key": provider + "-key"})
                with workspace_scope(self.owner.id):
                    model = importlib.import_module(f"internal.core.language_model.providers.{provider}.chat").Chat(
                        model="test-model", **sdk_kwargs(provider))
                    self.assertEqual(model.openai_api_key.get_secret_value(), provider + "-key")
                    self.assertEqual(str(model.openai_api_base).rstrip("/"), self.url)
                    model.root_client.close()


if __name__ == "__main__":
    unittest.main()
