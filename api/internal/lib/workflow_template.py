"""Versioned, non-executable workflow exchange format owned by this project."""
import copy
import json
import math
from urllib.parse import urlsplit, urlunsplit

from internal.exception import ValidateErrorException

FORMAT = "llmops-workflow"
VERSION = "1.0"
MAX_BYTES = 1_000_000


def parse_template(content):
    if not isinstance(content, str) or len(content.encode("utf-8")) > MAX_BYTES:
        raise ValidateErrorException("模板必须是小于 1MB 的 JSON 文本")
    try:
        data = json.loads(content, parse_constant=lambda value: (_ for _ in ()).throw(ValueError(value)))
    except (ValueError, RecursionError) as error:
        raise ValidateErrorException("模板不是有效 JSON") from error
    def check_values(value, depth=0):
        if depth > 40 or (isinstance(value, float) and not math.isfinite(value)):
            raise ValidateErrorException("模板嵌套过深或包含非有限数值")
        if isinstance(value, dict):
            for item in value.values():
                check_values(item, depth + 1)
        elif isinstance(value, list):
            for item in value:
                check_values(item, depth + 1)
    check_values(data)
    if not isinstance(data, dict) or data.get("format") != FORMAT or data.get("version") != VERSION:
        raise ValidateErrorException("仅支持 llmops-workflow 1.0 模板，不能直接导入 Dify DSL")
    info, graph = data.get("workflow"), data.get("graph")
    if not isinstance(info, dict) or not isinstance(graph, dict):
        raise ValidateErrorException("模板缺少 workflow 或 graph")
    nodes, edges = graph.get("nodes"), graph.get("edges")
    if not isinstance(nodes, list) or not isinstance(edges, list) or len(nodes) > 200 or len(edges) > 500:
        raise ValidateErrorException("模板最多包含 200 个节点与 500 条连线")
    if any(not isinstance(item, dict) for item in nodes + edges):
        raise ValidateErrorException("节点与连线必须是对象")
    return info, graph


def portable_graph(graph):
    """Disconnect workspace-owned resources and omit common embedded credentials."""
    result = copy.deepcopy(graph)
    warnings = []
    def warn(text):
        if text not in warnings:
            warnings.append(text)
    def strip_credentials(value):
        if isinstance(value, dict):
            for key in list(value):
                normalized = key.lower().replace("-", "_")
                if any(word in normalized for word in ("api_key", "password", "secret", "access_token", "authorization", "cookie")):
                    value.pop(key)
                    warn("配置中的常见凭据字段已移除。")
                else:
                    strip_credentials(value[key])
        elif isinstance(value, list):
            for item in value:
                strip_credentials(item)
    strip_credentials(result)
    for node in result.get("nodes", []):
        kind = node.get("node_type")
        if kind == "dataset_retrieval":
            node["dataset_ids"] = []
            warn("知识库引用已清除，请在导入后重新选择当前工作区知识库。")
        if kind == "tool":
            if node.get("tool_type", node.get("type")) in {"api_tool", ""}:
                node.update(tool_type="", provider_id="", tool_id="")
                node.pop("type", None)
                warn("自定义 API/MCP 工具连接已清除，请在导入后重新选择工具。")
            if node.get("params"):
                node["params"] = {}
                warn("工具设置参数已清除，请重新配置；供应商密钥不会随模板迁移。")
        if kind == "http_request" and node.get("url"):
            parts = urlsplit(node["url"])
            if parts.username or parts.password:
                node["url"] = None
            else:
                node["url"] = urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
            if parts.query or parts.fragment or parts.username or parts.password:
                warn("HTTP URL 中的查询参数、片段或用户凭据已清除。")
        for var in node.get("inputs", []) + node.get("outputs", []):
            value = var.get("value", {})
            sensitive = any(word in var.get("name", "").lower() for word in ("key", "token", "password", "secret", "authorization", "cookie"))
            if value.get("type") == "literal" and (kind == "http_request" or sensitive):
                value["content"] = {"int": 0, "float": 0.0, "boolean": False}.get(var.get("type"), "")
                warn("HTTP 常量输入与常见敏感变量已清空，请导入后重新填写。")
    return result, warnings
