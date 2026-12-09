"""Workspace model credentials: no process environment mutation, no cross-workspace client reuse."""
import base64
import hashlib
import json
import os
from urllib.parse import urlsplit

from cryptography.fernet import Fernet
from flask import has_app_context
import httpx

from internal.exception import FailException
from internal.lib.mcp_client import target
from internal.lib.workspace_context import owner_id

PROVIDERS = {
    "openai": ("OpenAI", "https://api.openai.com/v1", "OPENAI_API_KEY", "OPENAI_API_BASE"),
    "deepseek": ("DeepSeek", "https://api.deepseek.com/v1", "DEEPSEEK_API_KEY", "DEEPSEEK_API_BASE"),
    "moonshot": ("月之暗面", "https://api.moonshot.cn/v1", "MOONSHOT_API_KEY", "MOONSHOT_API_BASE"),
    "tongyi": ("通义千问", "https://dashscope.aliyuncs.com/compatible-mode/v1", "DASHSCOPE_API_KEY", "DASHSCOPE_API_BASE"),
    "ollama": ("Ollama", "http://127.0.0.1:11434", "OLLAMA_API_KEY", "OLLAMA_BASE_URL"),
}


def settings_cipher():
    key = os.getenv("SETTINGS_ENCRYPTION_KEY")
    if not key:
        raise FailException("请配置独立 SETTINGS_ENCRYPTION_KEY，API 与 worker 必须一致")
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(("model-settings:" + key).encode()).digest()))


def read_config(provider, account_id=None):
    identity = account_id if account_id is not None else owner_id()
    if identity is None:
        return None
    if not has_app_context():
        raise FailException("模型调用缺少工作区应用上下文")
    from internal.extension.database_extension import db
    from internal.model.workspace import ModelProviderConfig
    record = db.session.query(ModelProviderConfig).filter_by(owner_id=identity, provider=provider).one_or_none()
    if record:
        try:
            data = json.loads(settings_cipher().decrypt(record.sealed.encode()))
        except Exception as error:
            raise FailException("模型供应商凭据无法解密，请管理员重新保存配置") from error
        if not data.get("enabled", True):
            raise FailException("该工作区的模型供应商已停用")
        return data
    if os.getenv("ALLOW_ENV_MODEL_FALLBACK", "false").lower() != "true":
        raise FailException(f"请先在当前工作区的设置中配置 {PROVIDERS[provider][0]} 模型供应商")
    return None


class ProviderTransport(httpx.BaseTransport):
    def __init__(self, base_url):
        self.origin = httpx.URL(base_url)
        self.transport = httpx.HTTPTransport(retries=0, trust_env=False)

    def handle_request(self, request):
        if (request.url.scheme, request.url.host, request.url.port) != (self.origin.scheme, self.origin.host, self.origin.port):
            raise ValueError("模型服务不允许跨源重定向")
        pinned, host, host_header = target(str(request.url), "MODEL_PROVIDER_ALLOWED_HOSTS")
        headers = httpx.Headers(request.headers)
        headers["Host"] = host_header
        request = httpx.Request(request.method, pinned, headers=headers,
                                stream=request.stream, extensions={**request.extensions, "sni_hostname": host})
        return self.transport.handle_request(request)

    def close(self):
        self.transport.close()


class AsyncProviderTransport(httpx.AsyncBaseTransport):
    def __init__(self, base_url):
        self.origin = httpx.URL(base_url)
        self.transport = httpx.AsyncHTTPTransport(retries=0, trust_env=False)

    async def handle_async_request(self, request):
        if (request.url.scheme, request.url.host, request.url.port) != (self.origin.scheme, self.origin.host, self.origin.port):
            raise ValueError("模型服务不允许跨源重定向")
        import asyncio
        pinned, host, host_header = await asyncio.to_thread(target, str(request.url), "MODEL_PROVIDER_ALLOWED_HOSTS")
        headers = httpx.Headers(request.headers)
        headers["Host"] = host_header
        request = httpx.Request(request.method, pinned, headers=headers,
                                stream=request.stream, extensions={**request.extensions, "sni_hostname": host})
        return await self.transport.handle_async_request(request)

    async def aclose(self):
        await self.transport.aclose()


class OllamaProviderTransport(ProviderTransport, AsyncProviderTransport):
    """Older LangChain Ollama passes the same kwargs to both HTTP clients."""
    def __init__(self, base_url):
        ProviderTransport.__init__(self, base_url)
        self.async_transport = httpx.AsyncHTTPTransport(retries=0, trust_env=False)

    async def handle_async_request(self, request):
        if (request.url.scheme, request.url.host, request.url.port) != (self.origin.scheme, self.origin.host, self.origin.port):
            raise ValueError("模型服务不允许跨源重定向")
        import asyncio
        pinned, host, host_header = await asyncio.to_thread(target, str(request.url), "MODEL_PROVIDER_ALLOWED_HOSTS")
        headers = httpx.Headers(request.headers)
        headers["Host"] = host_header
        pinned_request = httpx.Request(request.method, pinned, headers=headers, stream=request.stream,
                                      extensions={**request.extensions, "sni_hostname": host})
        return await self.async_transport.handle_async_request(pinned_request)

    async def aclose(self):
        await self.async_transport.aclose()


def sdk_kwargs(provider, account_id=None):
    config = read_config(provider, account_id)
    if config is None:
        return {}
    base = config["base_url"]
    if provider == "ollama":
        headers = {"Authorization": "Bearer " + config["api_key"]} if config.get("api_key") else {}
        return {"base_url": base, "client_kwargs": {"headers": headers, "transport": OllamaProviderTransport(base)}}
    result = {"api_key": config["api_key"], "base_url": base,
              "http_client": httpx.Client(transport=ProviderTransport(base)),
              "http_async_client": httpx.AsyncClient(transport=AsyncProviderTransport(base))}
    if provider == "openai":
        result["api_mode"] = config.get("api_mode", "auto")
    return result


def openai_http_kwargs(account_id=None):
    config = read_config("openai", account_id)
    if config is None:
        return {"api_key": os.getenv("OPENAI_API_KEY"), "base_url": os.getenv("OPENAI_API_BASE")}
    return {"api_key": config["api_key"], "base_url": config["base_url"],
            "http_client": httpx.Client(transport=ProviderTransport(config["base_url"]))}


def model_default(key, env_key, default, account_id=None):
    config = read_config("openai", account_id)
    return (config.get(key) if config else None) or os.getenv(env_key, default)
