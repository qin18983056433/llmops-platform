"""Small non-programmable template subset; no calls, loops, attributes or operators."""
import json
from jinja2 import nodes, StrictUndefined
from jinja2.sandbox import ImmutableSandboxedEnvironment
from internal.exception import FailException


def render(template, values):
    try:
        encoded = json.dumps(values, ensure_ascii=False, allow_nan=False)
        if len(template.encode()) > 65536 or len(encoded.encode()) > 65536:
            raise ValueError("input limit")
        values = json.loads(encoded)
        env = ImmutableSandboxedEnvironment(undefined=StrictUndefined)
        env.globals.clear()
        env.filters = {k:v for k,v in env.filters.items() if k in {"lower", "upper", "trim", "default", "escape", "string", "int", "float"}}
        tree = env.parse(template)
        permitted = (nodes.Template, nodes.Output, nodes.TemplateData, nodes.Name, nodes.Const, nodes.Getitem, nodes.Filter)
        all_nodes = [tree, *tree.find_all(nodes.Node)]
        if len(all_nodes) > 1000 or any(not isinstance(n, permitted) for n in all_nodes):
            raise ValueError("unsupported template expression")
        text = []
        size = 0
        for chunk in env.from_string(tree).generate(**values):
            size += len(chunk.encode())
            if size > 1_000_000:
                raise ValueError("output limit")
            text.append(chunk)
        return "".join(text)
    except Exception as error:
        raise FailException("模板仅允许变量、下标和基础过滤器；禁止函数、属性、循环、运算，且输入输出须符合大小限制") from error
