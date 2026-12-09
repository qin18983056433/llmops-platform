"""Account-owned MCP providers stored through the existing custom-tool catalog."""
import base64
from dataclasses import dataclass
import hashlib
import json
import os
import re
from contextlib import nullcontext
from typing import Any
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID

from cryptography.fernet import Fernet, InvalidToken
from flask import current_app, has_app_context
from injector import inject
from jsonschema import Draft202012Validator
from langchain_core.pydantic_v1 import BaseModel, Field, create_model
from langchain_core.tools import StructuredTool

from internal.exception import FailException, NotFoundException
from internal.lib.mcp_client import McpClient, McpError, validate_headers
from internal.model import ApiToolProvider, ApiTool
from pkg.sqlalchemy import SQLAlchemy

MARKER = '"llmops_mcp":'


class McpStructuredTool(StructuredTool):
    mcp_schema: dict = Field(default_factory=dict, exclude=True)

    @property
    def tool_call_schema(self):
        return self.args_schema

    def _parse_input(self, tool_input):
        if not isinstance(tool_input, dict):
            raise ValueError("MCP 工具输入必须是对象")
        values = dict(tool_input)
        for key, value in values.items():
            expected = self.mcp_schema.get("properties", {}).get(key, {}).get("type")
            if expected in ("object", "array") and isinstance(value, str):
                values[key] = json.loads(value)
        self.args_schema.parse_obj(values)
        # Retain absent nested optional fields as absent, rather than injecting null defaults.
        return values


def metadata(provider):
    try:
        value = json.loads(provider.openapi_schema)
        return value if value.get("llmops_mcp") == 1 else None
    except (ValueError, TypeError, AttributeError):
        return None


def cipher():
    secret = os.getenv("MCP_ENCRYPTION_KEY")
    if not secret:
        raise FailException("未配置 MCP_ENCRYPTION_KEY，请在 API 和 worker 设置相同的独立密钥")
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(("mcp-config:" + secret).encode()).digest()))


def credentials(provider):
    value = metadata(provider)
    if not value:
        raise FailException("不是 MCP 服务配置")
    try:
        return json.loads(cipher().decrypt(value["sealed"].encode()))
    except (InvalidToken, ValueError, KeyError) as error:
        raise FailException("MCP 凭据解密失败，请重新保存服务配置") from error


def input_model(schema, name="McpInput", depth=0):
    """Keep primitive types strict and recursively support object/array parameters."""
    if depth > 12:
        raise McpError("工具参数嵌套超过 12 层")
    from langchain_core.pydantic_v1 import StrictBool, StrictInt, StrictFloat, StrictStr
    from typing import List, Union

    def kind(value, label):
        if "$ref" in value or "oneOf" in value or "anyOf" in value or isinstance(value.get("type"), list):
            return Any  # Full constraints, including local references, are checked by jsonschema before dispatch.
        t = value.get("type")
        if t == "object" and value.get("properties"):
            return input_model(value, name + label, depth + 1)
        if t == "array":
            return List[kind(value.get("items", {}), label + "Item")]
        return {"string": StrictStr, "integer": StrictInt, "number": Union[StrictInt, StrictFloat],
                "boolean": StrictBool, "object": dict, "null": type(None)}.get(t, Any)

    # Open schemas must preserve extra keys for MCP tools accepting arbitrary objects.
    class Config:
        extra = "allow" if schema.get("additionalProperties", True) else "forbid"

    fields = {}
    required = schema.get("required", [])
    for index, (key, value) in enumerate(schema.get("properties", {}).items()):
        field_name = key if key.isidentifier() and not key.startswith("_") and not hasattr(BaseModel, key) else f"mcp_argument_{index}"
        fields[field_name] = (kind(value, key), Field(... if key in required else value.get("default", None), alias=key,
                                                    description=value.get("description", "")[:2000]))
    return create_model(name, __config__=Config, **fields)


def validate_tools(tools):
    names = set()
    if len(tools) > 200:
        raise McpError("每个服务最多 200 个工具")
    for tool in tools:
        if not isinstance(tool, dict):
            raise McpError("无效工具定义")
        name = tool.get("name")
        schema = tool.get("inputSchema", {"type": "object", "properties": {}})
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,128}", name) or name in names:
            raise McpError("工具名称无效或重复（限 128 字符的字母数字、点、横线和下划线）")
        names.add(name)
        if not isinstance(schema, dict) or schema.get("type") != "object":
            raise McpError("MCP 工具的输入必须为 object JSON Schema")
        if len(json.dumps(schema)) > 50000:
            raise McpError("工具输入 Schema 超过大小限制")
        stack = [(schema, 0)]
        while stack:
            node, depth = stack.pop()
            if depth > 30:
                raise McpError("工具 Schema 过深")
            if isinstance(node, dict):
                if any(key in node for key in ("$id", "$dynamicRef", "$recursiveRef", "patternProperties")):
                    raise McpError("工具 Schema 包含暂不支持的动态引用或模式属性")
                if "$ref" in node and not str(node["$ref"]).startswith("#/"):
                    raise McpError("不允许工具 Schema 引用外部资源")
                if "pattern" in node and (not isinstance(node["pattern"], str) or len(node["pattern"]) > 512):
                    raise McpError("Schema 正则表达式过长")
                stack.extend((v, depth + 1) for v in node.values())
            elif isinstance(node, list):
                stack.extend((v, depth + 1) for v in node)
        Draft202012Validator.check_schema(schema)
        input_model(schema)
        tool["inputSchema"] = schema
        tool["description"] = str(tool.get("description", name))[:4000]
    return tools


def validate_arguments(schema, arguments):
    from jsonschema import ValidationError, validators
    import regex

    pending = [(arguments, 0)]
    while pending:
        node, depth = pending.pop()
        if depth > 25:
            raise McpError("工具输入嵌套超过 25 层")
        if isinstance(node, dict):
            pending.extend((v, depth + 1) for v in node.values())
        elif isinstance(node, list):
            pending.extend((v, depth + 1) for v in node)

    def bounded_pattern(validator, pattern, instance, subschema):
        if isinstance(instance, str) and not regex.search(pattern, instance, timeout=0.05):
            yield ValidationError("字符串不符合工具要求的格式")

    validator = validators.extend(Draft202012Validator, {"pattern": bounded_pattern})
    validator(schema).validate(arguments)


@inject
@dataclass
class McpService:
    db: SQLAlchemy

    def owned(self, provider_id, account_id):
        provider = self.db.session.query(ApiToolProvider).filter_by(id=provider_id, account_id=account_id).one_or_none()
        if not provider or not metadata(provider):
            raise NotFoundException("MCP 服务不存在或无权限")
        return provider

    def public(self, provider):
        value = metadata(provider)
        needs_reconfigure = False
        try:
            config = credentials(provider)
        except FailException:
            needs_reconfigure = True
            config = {"url": "", "headers": {}, "transport": value.get("transport", "streamable_http"),
                      "timeout": value.get("timeout", 30)}
        parts = urlsplit(config["url"])
        return {"id": str(provider.id), "name": provider.name, "description": provider.description,
                "url": urlunsplit((parts.scheme, parts.netloc, parts.path, "", "")),
                "has_url_query": bool(parts.query), "transport": config["transport"],
                "timeout": config["timeout"], "enabled": value["enabled"], "needs_reconfigure": needs_reconfigure,
                "header_names": list(config["headers"]), "tool_count": len(value["tools"]),
                "tools": [{"name": t["name"], "description": t["description"], "inputSchema": t["inputSchema"]}
                          for t in value["tools"]],
                "updated_at": int(provider.updated_at.timestamp()) if provider.updated_at else 0}

    def list_servers(self, account_id):
        rows = self.db.session.query(ApiToolProvider).filter(
            ApiToolProvider.account_id == account_id, ApiToolProvider.openapi_schema.contains(MARKER)
        ).order_by(ApiToolProvider.created_at.desc()).all()
        return [self.public(p) for p in rows if metadata(p)]

    def config(self, data, existing=None):
        if not isinstance(data, dict):
            raise McpError("请求必须为 JSON 对象")
        try:
            old = credentials(existing) if existing else {}
        except FailException:
            if not data.get("url") or data.get("headers") is None:
                raise
            old = {}
        url = data.get("url") or old.get("url")
        if not isinstance(url, str) or len(url) > 2000:
            raise McpError("请提供服务地址（最多 2000 字符）")
        transport = data.get("transport", old.get("transport", "streamable_http"))
        if transport not in {"streamable_http", "sse"}:
            raise McpError("不支持该传输方式")
        timeout = data.get("timeout", old.get("timeout", 30))
        if type(timeout) is not int or not 5 <= timeout <= 60:
            raise McpError("超时必须是 5 到 60 秒的整数")
        headers = old.get("headers", {}) if data.get("headers") is None else data["headers"]
        return {"url": url, "headers": validate_headers(headers), "transport": transport, "timeout": timeout}

    def discover(self, config):
        with McpClient(**config) as client:
            return validate_tools(client.list_tools())

    def test(self, data, account_id):
        existing = self.owned(UUID(data["id"]), account_id) if data.get("id") else None
        tools = self.discover(self.config(data, existing))
        return {"tool_count": len(tools), "tools": tools}

    def save(self, data, account_id, provider_id=None):
        provider = self.owned(provider_id, account_id) if provider_id else None
        name = data.get("name", "").strip()
        description = data.get("description", "").strip()
        if not name or len(name) > 30 or len(description) > 1000 or type(data.get("enabled", True)) is not bool:
            raise McpError("名称需为 1-30 字符，描述最多 1000 字符，启用状态须为布尔值")
        config = self.config(data, provider)
        # Discover before mutating: a failed edit leaves the previous configuration and tools intact.
        tools = self.discover(config)
        value = {"llmops_mcp": 1, "enabled": data.get("enabled", True), "tools": tools,
                 "transport": config["transport"], "timeout": config["timeout"],
                 "sealed": cipher().encrypt(json.dumps(config).encode()).decode()}
        with self.db.auto_commit():
            duplicate = self.db.session.query(ApiToolProvider).filter_by(account_id=account_id, name=name).first()
            if duplicate and (not provider or duplicate.id != provider.id):
                raise McpError("该服务名称已存在")
            if not provider:
                provider = ApiToolProvider(account_id=account_id, name=name)
                self.db.session.add(provider)
                self.db.session.flush()
            provider.name, provider.description = name, description
            provider.icon, provider.headers = "/icons/mcp.svg", []
            provider.openapi_schema = json.dumps(value, ensure_ascii=False)
            records = self.db.session.query(ApiTool).filter_by(provider_id=provider.id).all()
            by_name = {record.name: record for record in records}
            remote_names = {t["name"] for t in tools}
            for record in records:
                if record.name not in remote_names:
                    self.db.session.delete(record)
            for tool in tools:
                record = by_name.get(tool["name"])
                if not record:
                    record = ApiTool(account_id=account_id, provider_id=provider.id, name=tool["name"])
                    self.db.session.add(record)
                record.description, record.method, record.url = tool["description"], "MCP", "mcp://remote"
                schema = tool["inputSchema"]
                record.parameters = [{"name": k, "type": {"string": "str", "integer": "int", "number": "float", "boolean": "bool"}.get(str(v.get("type")), "str"),
                                      "required": k in schema.get("required", []),
                                      "description": v.get("description", "") + ("（对象或数组请填写 JSON 文本）" if v.get("type") in ("object", "array") else ""), "in": "query"}
                                     for k, v in schema.get("properties", {}).items()]
        return self.public(provider)

    def sync(self, provider_id, account_id):
        provider = self.owned(provider_id, account_id)
        return self.save({"name": provider.name, "description": provider.description,
                          "enabled": metadata(provider)["enabled"]}, account_id, provider_id)

    def toggle(self, provider_id, account_id, enabled):
        if type(enabled) is not bool:
            raise McpError("enabled 必须为布尔值")
        provider = self.owned(provider_id, account_id)
        value = metadata(provider)
        value["enabled"] = enabled
        with self.db.auto_commit():
            provider.openapi_schema = json.dumps(value, ensure_ascii=False)
        return self.public(provider)

    def delete(self, provider_id, account_id):
        provider = self.owned(provider_id, account_id)
        with self.db.auto_commit():
            self.db.session.query(ApiTool).filter_by(provider_id=provider.id).delete()
            self.db.session.delete(provider)

    def build_tool(self, tool_id, account_id=None):
        from internal.lib.workspace_context import owner_id
        identity = account_id or owner_id()
        if not identity:
            raise NotFoundException("缺少工具所属工作区")
        record = self.db.session.query(ApiTool).filter_by(id=tool_id, method="MCP", account_id=identity).one_or_none()
        if not record:
            raise NotFoundException("MCP 工具已删除，请刷新应用配置")
        provider = record.provider
        value = metadata(provider)
        if not value or not value["enabled"] or record.account_id != provider.account_id:
            raise FailException("MCP 服务已停用或配置不正确")
        remote = next((t for t in value["tools"] if t["name"] == record.name), None)
        if not remote:
            raise FailException("MCP 工具定义不存在，请同步服务")
        schema = remote["inputSchema"]
        model = input_model(schema)
        # Preserve the remote JSON Schema (constraints and local refs) for model tool discovery.
        model.schema = classmethod(lambda cls, *args, **kwargs: {**schema, "title": "McpInput"})
        service, owner_id, provider_id, remote_name = self, provider.account_id, provider.id, record.name

        flask_app = current_app._get_current_object() if has_app_context() else None

        def invoke_in_context(**kwargs):
            # Recheck on every call: deleting/disabling a service revokes previously built tools.
            current = service.owned(provider_id, owner_id)
            state = metadata(current)
            definition = next((t for t in state["tools"] if t["name"] == remote_name), None)
            if not state["enabled"] or not definition:
                raise FailException("MCP 服务已停用或工具已移除")
            args = json.loads(json.dumps(kwargs, default=lambda x: x.dict(exclude_unset=True) if isinstance(x, BaseModel) else str(x)))
            if len(json.dumps(args)) > 100000:
                raise FailException("MCP 工具输入超过 100KB")
            validate_arguments(definition["inputSchema"], args)
            try:
                with McpClient(**credentials(current)) as client:
                    return client.call_tool(remote_name, args)
            except Exception as error:
                raise FailException("MCP 工具调用失败，请检查服务连接、参数及权限；操作未自动重试") from error

        def invoke(**kwargs):
            # Agent and workflow tools execute in worker threads without Flask request context.
            with flask_app.app_context() if flask_app else nullcontext():
                return invoke_in_context(**kwargs)

        safe_name = re.sub(r"[^A-Za-z0-9_-]", "_", record.name)[:40]
        return McpStructuredTool.from_function(invoke, name=f"mcp_{str(record.id).replace('-', '')[:12]}_{safe_name}",
                                               description=record.description or record.name, args_schema=model, mcp_schema=schema)
