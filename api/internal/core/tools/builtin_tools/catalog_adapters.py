"""LangChain adaptations of selected Dify official plugin capabilities.

Modified for this project's runtime, bounded inputs and fixed network endpoints.
Upstream attribution and licenses: third_party/dify/NOTICE.txt.
"""
import ast
import json
import math
import operator
from urllib.parse import quote

import requests
from langchain_core.pydantic_v1 import BaseModel, Field
from langchain_core.tools import StructuredTool


class ExpressionInput(BaseModel):
    expression: str = Field(..., max_length=512, description="算术表达式，仅支持数字、括号、加减乘除、取模和有限次幂")


def calculate(expression: str) -> str:
    tree = ast.parse(expression, mode="eval")
    if len(list(ast.walk(tree))) > 100:
        raise ValueError("表达式过于复杂")
    operations = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
                  ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv,
                  ast.Mod: operator.mod, ast.Pow: operator.pow}

    def visit(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            value = node.value
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            value = visit(node.operand) * (-1 if isinstance(node.op, ast.USub) else 1)
        elif isinstance(node, ast.BinOp) and type(node.op) in operations:
            left, right = visit(node.left), visit(node.right)
            if isinstance(node.op, ast.Pow) and (abs(right) > 100 or abs(left) > 1e12):
                raise ValueError("幂运算超出限制")
            value = operations[type(node.op)](left, right)
        else:
            raise ValueError("不允许函数、属性访问、变量或代码执行")
        if type(value) not in (int, float) or abs(value) > 1e100 or not math.isfinite(value):
            raise ValueError("结果超出数值范围")
        return value

    return str(visit(tree.body))


class JsonInput(BaseModel):
    content: str = Field(..., max_length=100000, description="JSON 文本")
    json_filter: str = Field("$", max_length=256, description="JSONPath，例如 $.items[*].name；不支持过滤器或脚本")


def extract_json(content: str, json_filter: str = "$") -> str:
    import re
    from jsonpath import JSONPath
    if not re.fullmatch(r"\$(?:\.[A-Za-z_][A-Za-z_0-9]*|\[(?:\d{1,6}|\*)\])*", json_filter):
        raise ValueError("仅支持字段、数组下标和通配符 JSONPath")
    data = json.loads(content)
    result = data if json_filter == "$" else JSONPath(json_filter).parse(data)
    return json.dumps(result, ensure_ascii=False)[:100000]


class RegexInput(BaseModel):
    content: str = Field(..., max_length=100000, description="待提取文本")
    expression: str = Field(..., max_length=512, description="正则表达式")


def extract_regex(content: str, expression: str) -> str:
    import regex
    # Unlike re.findall, regex supports a hard execution deadline.
    matches = []
    for match in regex.finditer(expression, content, timeout=0.05):
        matches.append(match.group(0))
        if len(matches) >= 100:
            break
    return json.dumps(matches, ensure_ascii=False)[:100000]


def _get(url, params=None):
    # All callers use fixed public API origins; never fetch returned article URLs.
    from internal.lib.safe_http import request as safe_request
    with safe_request("GET", url, params=params, headers={"User-Agent": "LLMOps-Catalog/1.0"}) as response:
        response.raise_for_status()
        if response.status_code != 200:
            raise ValueError("上游 API 返回非成功响应或重定向")
        chunks, size = [], 0
        for chunk in response.iter_content(65536):
            size += len(chunk)
            if size > 2000000:
                raise ValueError("上游响应超过 2MB")
            chunks.append(chunk)
        return b"".join(chunks)


class SearchInput(BaseModel):
    query: str = Field(..., min_length=1, max_length=300, description="搜索关键词")
    limit: int = Field(3, ge=1, le=5, description="最多返回 5 条")


def search_arxiv(query: str, limit: int = 3) -> str:
    from xml.etree import ElementTree
    body = _get("https://export.arxiv.org/api/query", {"search_query": query, "max_results": limit})
    if b"<!DOCTYPE" in body.upper() or b"<!ENTITY" in body.upper():
        raise ValueError("不接受 XML 实体声明")
    root = ElementTree.fromstring(body)
    ns = {"a": "http://www.w3.org/2005/Atom"}
    records = []
    for entry in root.findall("a:entry", ns)[:limit]:
        records.append({"title": entry.findtext("a:title", default="", namespaces=ns).strip(),
                        "url": entry.findtext("a:id", default="", namespaces=ns),
                        "summary": entry.findtext("a:summary", default="", namespaces=ns)[:4000]})
    return json.dumps(records, ensure_ascii=False)


def _work(record):
    return {"title": record.get("title", []), "doi": record.get("DOI"),
            "url": record.get("URL"), "published": record.get("published", {}),
            "authors": [{"given": a.get("given", ""), "family": a.get("family", "")}
                        for a in record.get("author", [])[:10]]}


def search_crossref(query: str, limit: int = 3) -> str:
    data = json.loads(_get("https://api.crossref.org/works", {"query.title": query, "rows": limit}))
    return json.dumps([_work(x) for x in data["message"]["items"][:limit]], ensure_ascii=False)


class DoiInput(BaseModel):
    doi: str = Field(..., min_length=5, max_length=200, description="DOI 标识，例如 10.1038/nphys1170，不是网页地址")


def query_doi(doi: str) -> str:
    if not doi.startswith("10.") or "/" not in doi:
        raise ValueError("请输入有效 DOI 标识")
    data = json.loads(_get("https://api.crossref.org/works/" + quote(doi, safe="")))
    return json.dumps(_work(data["message"]), ensure_ascii=False)


class NewsInput(BaseModel):
    limit: int = Field(5, ge=1, le=10, description="返回新闻数，最多 10 条")


class StoryInput(BaseModel):
    story_id: int = Field(..., ge=1, le=999999999, description="Hacker News 故事 ID")


def story_info(story_id: int) -> str:
    data = json.loads(_get(f"https://hacker-news.firebaseio.com/v0/item/{story_id}.json"))
    if not data or data.get("deleted") or data.get("dead"):
        raise ValueError("该故事不存在或已删除")
    return json.dumps({k: data.get(k) for k in ("id", "title", "url", "by", "score", "time", "descendants")}, ensure_ascii=False)


def top_stories(limit: int = 5) -> str:
    ids = json.loads(_get("https://hacker-news.firebaseio.com/v0/topstories.json"))[:limit]
    return json.dumps([json.loads(story_info(i)) for i in ids], ensure_ascii=False)


def factory(name, description, schema, function):
    def build(**kwargs):
        return StructuredTool.from_function(function, name=name, description=description, args_schema=schema)
    build.args_schema = schema
    return build


eval_expression = factory("eval_expression", "安全计算算术表达式", ExpressionInput, calculate)
parse = factory("parse", "使用受限 JSONPath 提取 JSON 内容", JsonInput, extract_json)
regex_extract = factory("regex_extract", "有超时保护的正则文本提取", RegexInput, extract_regex)
arxiv_search = factory("arxiv_search", "搜索 arXiv 论文摘要与来源链接", SearchInput, search_arxiv)
query_title = factory("query_title", "通过标题搜索 Crossref 论文元数据", SearchInput, search_crossref)
query_doi_tool = factory("query_doi", "查询 DOI 对应的论文元数据", DoiInput, query_doi)
get_top_stories = factory("get_top_stories", "获取 Hacker News 热门科技新闻", NewsInput, top_stories)
get_story_info = factory("get_story_info", "获取 Hacker News 故事详情", StoryInput, story_info)
