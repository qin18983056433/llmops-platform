import copy
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from internal.exception import ValidateErrorException, ForbiddenException
from internal.lib.workflow_template import parse_template, portable_graph
from internal.lib.workspace_context import workspace_scope
from internal.service.workflow_service import WorkflowService


class WorkflowTemplateTests(unittest.TestCase):
    def setUp(self):
        self.actor = SimpleNamespace(id=uuid4())
        self.db = Mock()
        self.db.session.query.return_value.filter_by.return_value.first.return_value = None
        self.db.session.query.return_value.filter.return_value.all.return_value = []
        self.service = WorkflowService(self.db, Mock())
        self.service.create = Mock(return_value=SimpleNamespace(id=uuid4()))
        self.start, self.end = str(uuid4()), str(uuid4())
        self.graph = {"nodes": [
            {"id": self.start, "node_type": "start", "title": "开始", "inputs": []},
            {"id": self.end, "node_type": "end", "title": "结束", "inputs": []}],
            "edges": [{"id": str(uuid4()), "source": self.start, "target": self.end,
                       "source_type": "start", "target_type": "end"}]}

    def payload(self, graph=None, **overrides):
        return {"content": json.dumps({"format": "llmops-workflow", "version": "1.0",
                "workflow": {"name": "演示工作流", "tool_call_name": "demo", "description": "portable"},
                "graph": graph or self.graph}), **overrides}

    def test_preview_has_no_writes_and_create_is_unpublished_in_selected_workspace(self):
        result = self.service.import_template(self.payload(), self.actor, preview=True)
        self.assertEqual((result["node_count"], result["edge_count"]), (2, 1))
        self.service.create.assert_not_called()
        team = uuid4()
        with workspace_scope(team):
            result = self.service.import_template(self.payload(), self.actor)
        args = self.service.create.call_args.kwargs
        self.assertEqual(args["account_id"], team)
        self.assertEqual(args["status"], "draft")
        self.assertEqual(args["graph"], {})
        self.assertFalse(args["is_debug_passed"])
        self.assertIn("id", result)

    def test_export_import_roundtrip_preserves_topology_without_mutating_source(self):
        original = copy.deepcopy(self.graph)
        self.service.get_workflow = Mock(return_value=SimpleNamespace(name="Demo", tool_call_name="demo",
                                      description="desc", draft_graph=self.graph))
        exported = self.service.export_template(uuid4(), self.actor)
        self.service.import_template({"content": exported["content"]}, self.actor)
        graph = self.service.create.call_args.kwargs["draft_graph"]
        self.assertEqual(graph["edges"], original["edges"])
        self.assertEqual(self.graph, original)
        self.assertEqual(exported["filename"], "demo.llmops.json")

    def test_export_checks_resource_authorization(self):
        self.service.get_workflow = Mock(side_effect=ForbiddenException("denied"))
        with self.assertRaises(ForbiddenException):
            self.service.export_template(uuid4(), self.actor)

    def test_duplicate_call_name_never_creates_record(self):
        self.db.session.query.return_value.filter_by.return_value.first.return_value = object()
        with self.assertRaises(ValidateErrorException):
            self.service.import_template(self.payload(), self.actor)
        self.service.create.assert_not_called()

    def test_invalid_or_duplicate_nodes_and_edges_are_rejected_not_silently_dropped(self):
        graphs = []
        for node in [{"id": str(uuid4()), "node_type": "unknown"}, self.graph["nodes"][0], "bad"]:
            graph = copy.deepcopy(self.graph)
            graph["nodes"].append(node)
            graphs.append(graph)
        graph = copy.deepcopy(self.graph)
        graph["edges"][0]["target"] = str(uuid4())
        graphs.append(graph)
        for graph in graphs:
            with self.subTest(graph=graph), self.assertRaises(ValidateErrorException):
                self.service.import_template(self.payload(graph), self.actor)
        self.service.create.assert_not_called()

    def test_foreign_dsl_versions_sizes_and_malformed_data_are_rejected(self):
        for content in ["[]", "not json", '{"format":"dify"}', self.payload()["content"].replace('"1.0"', '"2.0"'),
                        " " * 1_000_001, '{"format":"llmops-workflow","version":"1.0","workflow":{},"graph":NaN}']:
            with self.subTest(content=content[:50]), self.assertRaises(ValidateErrorException):
                parse_template(content)
        graph = copy.deepcopy(self.graph)
        graph["nodes"] *= 101
        with self.assertRaises(ValidateErrorException):
            self.service.import_template(self.payload(graph), self.actor)

    def test_dependency_and_credential_cleanup_is_idempotent(self):
        graph = {"nodes": [
            {"node_type": "dataset_retrieval", "dataset_ids": [str(uuid4())]},
            {"node_type": "tool", "tool_type": "api_tool", "provider_id": "foreign", "tool_id": "foreign", "params": {"api_key": "secret"}},
            {"node_type": "http_request", "url": "https://example.com/api?token=secret#secret", "inputs": [
                {"name": "header", "type": "string", "value": {"type": "literal", "content": "secret"}}]},
            {"node_type": "llm", "language_model_config": {"api_key": "secret", "provider": "openai"}}], "edges": []}
        clean, warnings = portable_graph(graph)
        self.assertNotIn("secret", json.dumps(clean))
        self.assertNotIn("foreign", json.dumps(clean))
        self.assertTrue(warnings)
        self.assertEqual(portable_graph(clean)[0], clean)
        self.assertIn("secret", json.dumps(graph))

    def test_broken_variable_references_and_malformed_inputs_are_rejected(self):
        for inputs in [123, [{"name": "answer", "value": {"type": "ref", "content": {"ref_node_id": str(uuid4()), "ref_var_name": "missing"}}}]]:
            graph = copy.deepcopy(self.graph)
            graph["nodes"][0]["inputs"] = inputs
            with self.assertRaises(ValidateErrorException):
                self.service.import_template(self.payload(graph), self.actor)
        self.service.create.assert_not_called()

    def test_code_is_stored_not_executed_during_import(self):
        graph = copy.deepcopy(self.graph)
        graph["nodes"].append({"id": str(uuid4()), "node_type": "code", "title": "代码", "code": "raise RuntimeError('must not execute')"})
        self.service.import_template(self.payload(graph), self.actor)
        self.assertIn("must not execute", self.service.create.call_args.kwargs["draft_graph"]["nodes"][2]["code"])

    def test_repository_demo_can_import_and_execute_without_model_calls(self):
        from flask import Flask
        from internal.core.workflow import Workflow
        from internal.core.workflow.entities.workflow_entity import WorkflowConfig
        path = Path(__file__).resolve().parents[2] / "examples/workflows/greeting.llmops.json"
        self.service.import_template({"content": path.read_text(encoding="utf-8")}, self.actor)
        graph = self.service.create.call_args.kwargs["draft_graph"]
        with Flask("workflow-template-test").app_context():
            tool = Workflow(workflow_config=WorkflowConfig(account_id=self.actor.id, name="greeting_demo",
                            description="demo", nodes=graph["nodes"], edges=graph["edges"]))
            result = tool.invoke({"name": "开发者"})
        self.assertIn("你好，开发者", str(result))

    def test_output_references_and_string_references_are_validated(self):
        for content in ["invalid", {"ref_node_id": str(uuid4()), "ref_var_name": "missing"}]:
            graph = copy.deepcopy(self.graph)
            graph["nodes"][1]["outputs"] = [{"name": "answer", "value": {"type": "ref", "content": content}}]
            with self.assertRaises(ValidateErrorException):
                self.service.import_template(self.payload(graph), self.actor)
        self.service.create.assert_not_called()

    def test_nonfinite_numbers_and_excessive_nesting_are_rejected(self):
        content = self.payload()["content"].replace('"graph":', '"extra":1e999,"graph":')
        with self.assertRaises(ValidateErrorException):
            parse_template(content)
        data = nested = {}
        for _ in range(45):
            nested["child"] = {}
            nested = nested["child"]
        with self.assertRaises(ValidateErrorException):
            parse_template(json.dumps(data))


if __name__ == "__main__":
    unittest.main()
