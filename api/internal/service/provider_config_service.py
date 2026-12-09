from dataclasses import dataclass
import json
import re
from urllib.parse import urlsplit

import httpx
from injector import inject

from internal.exception import FailException, ForbiddenException
from internal.lib.provider_settings import PROVIDERS, ProviderTransport, settings_cipher
from internal.lib.mcp_client import target
from internal.model.workspace import ModelProviderConfig
from .workspace_service import WorkspaceService
from pkg.sqlalchemy import SQLAlchemy


@inject
@dataclass
class ProviderConfigService:
    db: SQLAlchemy
    workspace_service: WorkspaceService

    def authorize(self, actor_id, selected, manager=False):
        selected, role = self.workspace_service.resolve(actor_id, selected)
        if manager and role not in {"owner", "admin"}:
            raise ForbiddenException("只有所有者和管理员可以配置模型供应商")
        return selected, role

    def row(self, selected, provider):
        if provider not in PROVIDERS:
            raise FailException("不支持该模型供应商")
        return self.db.session.query(ModelProviderConfig).filter_by(owner_id=selected, provider=provider).one_or_none()

    def config(self, selected, provider, data):
        row = self.row(selected, provider)
        old = {}
        if row:
            try:
                old = json.loads(settings_cipher().decrypt(row.sealed.encode()))
            except Exception:
                if not data.get("api_key") and provider != "ollama":
                    raise FailException("原密钥无法解密，请重新填写 API Key")
        base = str(data.get("base_url", old.get("base_url", PROVIDERS[provider][1]))).strip().rstrip("/")
        parts = urlsplit(base)
        if parts.scheme not in {"https", "http"} or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment or len(base) > 1000:
            raise FailException("API 基础地址必须是有效 HTTP(S) 地址，不能带用户密码、查询参数或 fragment")
        key = data.get("api_key") or old.get("api_key", "")
        if not isinstance(key, str) or len(key) > 4000 or (not key and provider != "ollama") or any(ord(c) < 33 or ord(c) > 126 for c in key):
            raise FailException("请提供有效 API Key，不能包含空白字符")
        if type(data.get("enabled", True)) is not bool:
            raise FailException("启用状态无效")
        config = {"base_url": base, "api_key": key, "enabled": data.get("enabled", True)}
        config["api_mode"] = data.get("api_mode", old.get("api_mode", "auto"))
        if config["api_mode"] not in {"auto", "responses", "chat_completions"}:
            raise FailException("无效 API 协议")
        for field in ("assistant_model", "utility_model", "embedding_model"):
            value = data.get(field, old.get(field, ""))
            if not isinstance(value, str) or len(value) > 120 or (value and not re.fullmatch(r"[A-Za-z0-9_./:@-]+", value)):
                raise FailException("默认模型名称格式错误")
            config[field] = value
        if config["embedding_model"] not in {"", "text-embedding-3-small"}:
            raise FailException("当前知识库向量兼容要求使用 text-embedding-3-small")
        return config

    def list(self, actor_id, selected):
        selected, role = self.authorize(actor_id, selected)
        rows = {r.provider: r for r in self.db.session.query(ModelProviderConfig).filter_by(owner_id=selected).all()}
        result = []
        for name, (label, base, _, _) in PROVIDERS.items():
            row = rows.get(name)
            value, repair = {}, False
            if row:
                try:
                    value = json.loads(settings_cipher().decrypt(row.sealed.encode()))
                except Exception:
                    repair = True
            result.append({"provider": name, "label": label, "configured": bool(row), "needs_reconfigure": repair,
                           "base_url": value.get("base_url", base), "enabled": value.get("enabled", True),
                           "api_key_configured": bool(value.get("api_key")), "api_mode": value.get("api_mode", "auto"),
                           "assistant_model": value.get("assistant_model", ""), "utility_model": value.get("utility_model", ""),
                           "embedding_model": value.get("embedding_model", "")})
        return {"role": role, "providers": result}

    def test(self, actor_id, selected, provider, data):
        selected, _ = self.authorize(actor_id, selected, True)
        config = self.config(selected, provider, data)
        base = config["base_url"]
        target(base, "MODEL_PROVIDER_ALLOWED_HOSTS")
        endpoint = base + ("/api/tags" if provider == "ollama" else "/models")
        try:
            headers = {"Authorization": "Bearer " + config["api_key"]} if config["api_key"] else {}
            with httpx.Client(transport=ProviderTransport(base), timeout=httpx.Timeout(15, connect=5), trust_env=False) as client:
                with client.stream("GET", endpoint, headers=headers, follow_redirects=False) as response:
                    if response.status_code != 200:
                        raise FailException(f"供应商连接失败（HTTP {response.status_code}），请检查地址和密钥")
                    payload = bytearray()
                    for chunk in response.iter_bytes():
                        payload.extend(chunk)
                        if len(payload) > 2_000_000:
                            raise FailException("供应商模型列表超过 2MB")
                    data = json.loads(payload)
            models = data.get("models", []) if provider == "ollama" else data.get("data", [])
            if not isinstance(models, list):
                raise FailException("供应商未返回有效模型列表")
            return {"models": [(m.get("name") if provider == "ollama" else m.get("id")) for m in models if isinstance(m, dict)][:200]}
        except FailException:
            raise
        except Exception as error:
            raise FailException("无法连接模型供应商，请检查网络、地址、证书或内网白名单") from error

    def save(self, actor_id, selected, provider, data):
        selected, _ = self.authorize(actor_id, selected, True)
        value = self.config(selected, provider, data)
        # Validate address policy without spending tokens. The explicit test button validates credentials via /models.
        target(value["base_url"], "MODEL_PROVIDER_ALLOWED_HOSTS")
        sealed = settings_cipher().encrypt(json.dumps(value).encode()).decode()
        with self.db.auto_commit():
            row = self.row(selected, provider)
            if row:
                row.sealed = sealed
            else:
                self.db.session.add(ModelProviderConfig(owner_id=selected, provider=provider, sealed=sealed))
        return self.list(actor_id, selected)

    def delete(self, actor_id, selected, provider):
        selected, _ = self.authorize(actor_id, selected, True)
        with self.db.auto_commit():
            row = self.row(selected, provider)
            if row:
                self.db.session.delete(row)
        return self.list(actor_id, selected)
