from contextlib import nullcontext
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import MagicMock, Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from internal.core.builtin_apps import BuiltinAppManager
from internal.core.tools.builtin_tools import catalog_adapters as adapters
from internal.core.tools.builtin_tools.providers import BuiltinProviderManager
from internal.service.builtin_app_service import BuiltinAppService
from internal.service.builtin_tool_service import BuiltinToolService


class DifyCatalogTests(unittest.TestCase):
    def test_imported_templates_have_no_unresolved_runtime_dependencies(self):
        root = Path(__file__).resolve().parents[2]
        apps = [a for a in BuiltinAppManager().get_builtin_apps() if a.source_url]
        self.assertEqual(len(apps), 7)
        self.assertEqual(len({a.id for a in apps}), 7)
        for app in apps:
            self.assertNotIn("{{", app.preset_prompt)
            self.assertEqual(app.tools, [])
            self.assertEqual(app.language_model_config["model"], "gpt-6-luna")
            self.assertTrue((root / "ui/public" / app.icon.lstrip("/")).is_file())

    def test_every_template_can_be_copied_to_a_workspace(self):
        manager = BuiltinAppManager()
        for template in manager.get_builtin_apps():
            if not template.source_url:
                continue
            db = Mock()
            db.auto_commit.side_effect = nullcontext
            service = BuiltinAppService(db, manager)
            copied = service.add_builtin_app_to_space(template.id, Mock(id="test-account"))
            self.assertEqual(copied.account_id, "test-account")
            self.assertEqual(copied.name, template.name)
            self.assertEqual(db.session.add.call_count, 2)
            config = db.session.add.call_args_list[1].args[0]
            self.assertEqual(config.preset_prompt, template.preset_prompt)
            self.assertEqual(config.model_config, template.language_model_config)

    def test_new_tools_have_usable_parameter_metadata(self):
        manager = BuiltinProviderManager()
        service = BuiltinToolService(manager, Mock())
        imported = [p for p in service.get_builtin_tools() if p["source_url"]]
        self.assertEqual(len(imported), 6)
        self.assertEqual(sum(len(p["tools"]) for p in imported), 8)
        for provider in imported:
            for tool in provider["tools"]:
                instance = manager.get_tool(provider["name"], tool["name"])()
                self.assertEqual(instance.name, tool["name"])
                self.assertTrue(tool["inputs"])
                self.assertTrue(all(i["type"] in {"str", "int"} for i in tool["inputs"]))

    def test_arithmetic_rejects_code_and_expensive_expressions(self):
        tool = adapters.eval_expression()
        self.assertEqual(tool.invoke({"expression": "(2+3)*4-1"}), "19")
        for expression in ["__import__('os').getcwd()", "2**1000000", "(1).__class__", "1e309", "(-1)**0.5"]:
            with self.assertRaises((ValueError, OverflowError)):
                tool.invoke({"expression": expression})

    def test_json_and_regex_are_bounded(self):
        result = adapters.parse().invoke({"content": '{"items":[{"name":"A"},{"name":"B"}]}',
                                          "json_filter": "$.items[*].name"})
        self.assertEqual(json.loads(result), ["A", "B"])
        with self.assertRaises(ValueError):
            adapters.parse().invoke({"content": "{}", "json_filter": "$[?(@.x)]"})
        self.assertEqual(json.loads(adapters.regex_extract().invoke({"content": "a1 b2", "expression": "[0-9]+"})), ["1", "2"])
        with self.assertRaises(TimeoutError):
            adapters.regex_extract().invoke({"content": "a" * 90000 + "!", "expression": "(a+)+$"})

    def test_crossref_and_hackernews_do_not_fetch_result_urls(self):
        with patch.object(adapters, "_get", return_value=json.dumps({"message": {"items": [
            {"title": ["Paper"], "DOI": "10.1/test", "URL": "http://127.0.0.1/private"}
        ]}}).encode()) as get:
            result = json.loads(adapters.query_title().invoke({"query": "Paper"}))
            self.assertEqual(result[0]["title"], ["Paper"])
            self.assertEqual(get.call_count, 1)
            self.assertEqual(get.call_args.args[0], "https://api.crossref.org/works")
        with patch.object(adapters, "_get", side_effect=[b"[123]", b'{"id":123,"title":"Story","url":"http://localhost/"}']) as get:
            self.assertEqual(json.loads(adapters.get_top_stories().invoke({"limit": 1}))[0]["title"], "Story")
            self.assertEqual(get.call_count, 2)
            self.assertTrue(all(c.args[0].startswith("https://hacker-news.firebaseio.com/") for c in get.call_args_list))

    def test_arxiv_preserves_sources_and_rejects_entities(self):
        xml = b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>Paper</title><id>https://arxiv.org/abs/123</id><summary>Abstract</summary></entry></feed>'
        with patch.object(adapters, "_get", return_value=xml):
            result = json.loads(adapters.arxiv_search().invoke({"query": "test"}))
            self.assertEqual(result[0]["url"], "https://arxiv.org/abs/123")
        with patch.object(adapters, "_get", return_value=b'<!DOCTYPE x [<!ENTITY e "bad">]><feed/>'):
            with self.assertRaises(ValueError):
                adapters.arxiv_search().invoke({"query": "test"})

    def test_http_rejects_redirects_and_oversized_responses(self):
        response = MagicMock()
        response.__enter__.return_value = response
        response.status_code = 302
        with patch("internal.lib.safe_http.request", return_value=response):
            with self.assertRaises(ValueError):
                adapters._get("https://api.crossref.org/works")
            response.status_code = 200
            response.iter_content.return_value = [b"a" * 2000001]
            with self.assertRaises(ValueError):
                adapters._get("https://api.crossref.org/works")


if __name__ == "__main__":
    unittest.main()
