import base64
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import sys
import tempfile
from threading import RLock
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from flask import Flask
from docx import Document
from openpyxl import Workbook
from internal.core.agent.agents.agent_queue_manager import AgentQueueManager
from internal.core.agent.agents.base_agent import BaseAgent
from internal.core.agent.agents.function_call_agent import FunctionCallAgent
from internal.core.agent.agents.react_agent import ReACTAgent
from langchain_core.messages import AIMessageChunk, AIMessage, HumanMessage
from internal.core.agent.entities.queue_entity import AgentThought, QueueEvent
from internal.core.file_extractor.file_extractor import FileExtractor
from internal.core.workflow.nodes.code.code_node import CodeNode
from internal.exception import FailException
from internal.lib.model_clients import generate_image_bytes
from internal.lib.realtime_speech import speech_chunks
from internal.server.http import Http
from internal.service.oauth_service import OAuthService
from pkg.oauth.github_oauth import GithubOAuth


class RuntimeCompatibilityTests(unittest.TestCase):
    def test_embeddings_are_shared_by_injector(self):
        from injector import Injector
        from redis import Redis
        from internal.service.embeddings_service import EmbeddingsService
        injector = Injector()
        injector.binder.bind(Redis, to=Mock(spec=Redis))
        with patch("internal.service.embeddings_service.OpenAIEmbeddings") as factory:
            self.assertIs(injector.get(EmbeddingsService), injector.get(EmbeddingsService))
            factory.assert_not_called()

    def test_embeddings_initialize_once_for_concurrent_requests(self):
        from internal.service.embeddings_service import EmbeddingsService
        with patch("internal.service.embeddings_service.OpenAIEmbeddings") as factory, patch(
            "internal.service.embeddings_service.CacheBackedEmbeddings.from_bytes_store"
        ) as cache:
            from redis import Redis
            service = EmbeddingsService(Mock(spec=Redis))
            factory.assert_not_called()
            with ThreadPoolExecutor(max_workers=8) as executor:
                results = list(executor.map(lambda _: service.cache_backed_embeddings, range(16)))
            self.assertTrue(all(result is cache.return_value for result in results))
            self.assertIs(service.embeddings, factory.return_value)
            factory.assert_called_once_with(model="text-embedding-3-small")
            cache.assert_called_once()

    def test_svg_icons_ignore_incorrect_windows_mime_registry(self):
        from internal.service.language_model_service import LanguageModelService
        from internal.service.builtin_tool_service import BuiltinToolService
        root = Path(__file__).resolve().parents[1] / "app" / "http"
        app = Flask("icon-test", root_path=str(root))
        provider = SimpleNamespace(provider_entity=SimpleNamespace(icon="icon.svg"))
        manager = Mock()
        manager.get_provider.return_value = provider
        with app.app_context(), patch("mimetypes.guess_type", return_value=("image/svg", None)):
            for service, method, name in [
                (LanguageModelService(Mock(), manager), "get_language_model_icon", "openai"),
                (BuiltinToolService(manager, Mock()), "get_provider_icon", "google"),
            ]:
                data, mime = getattr(service, method)(name)
                self.assertEqual(mime, "image/svg+xml")
                self.assertIn(b"<svg", data)

    def manager(self):
        manager = AgentQueueManager.__new__(AgentQueueManager)
        manager._queues = {}
        manager._closed_tasks = set()
        manager._queue_lock = RLock()
        manager.user_id = uuid4()
        manager.invoke_from = "assistant_agent"
        manager.redis_client = Mock()
        manager.redis_client.get.return_value = None
        return manager

    def test_queue_releases_resources_and_ignores_late_publish(self):
        manager, task = self.manager(), uuid4()
        for event in (QueueEvent.AGENT_MESSAGE, QueueEvent.AGENT_END):
            manager.publish(task, AgentThought(id=uuid4(), task_id=task, event=event))
        self.assertEqual([item.event for item in manager.listen(task)], [QueueEvent.AGENT_MESSAGE, QueueEvent.AGENT_END])
        self.assertFalse(manager._queues)
        manager.publish_error(task, "late error")
        self.assertFalse(manager._queues)

    def test_client_disconnect_releases_queue(self):
        manager, task = self.manager(), uuid4()
        manager.publish(task, AgentThought(id=uuid4(), task_id=task, event=QueueEvent.PING))
        listener = manager.listen(task)
        next(listener)
        listener.close()
        self.assertFalse(manager._queues)

    def test_queue_creation_is_atomic_between_worker_and_listener(self):
        manager, task = self.manager(), uuid4()
        with ThreadPoolExecutor(max_workers=8) as executor:
            queues = list(executor.map(lambda _: manager.queue(task), range(20)))
        self.assertEqual(len({id(queue) for queue in queues}), 1)
        manager.redis_client.setex.assert_called_once()

    def test_react_short_answers_and_normal_json_are_delivered(self):
        for text in ["好", '```json\n{"answer":"普通数据"}\n```']:
            llm = Mock()
            llm.features = []
            llm.stream.return_value = iter([AIMessageChunk(content=text)])
            llm.get_num_tokens_from_messages.return_value = 1
            llm.get_pricing.return_value = (0, 0, 0)
            queue = Mock()
            queue._is_stopped.return_value = False
            agent = SimpleNamespace(llm=llm, agent_queue_manager=queue,
                                    agent_config=SimpleNamespace(max_iteration_count=5, tools=[], review_config={"enable": False}))
            ReACTAgent._llm_node(agent, {"iteration_count": 0, "task_id": uuid4(), "messages": [HumanMessage("hello")]})
            answers = [call.args[1].answer for call in queue.publish.call_args_list if call.args[1].event == QueueEvent.AGENT_MESSAGE]
            self.assertEqual("".join(answers), text)

    def test_stopped_task_does_not_execute_another_tool(self):
        tool = Mock()
        tool.name = "weather"
        queue = Mock()
        queue._is_stopped.return_value = True
        agent = SimpleNamespace(agent_config=SimpleNamespace(tools=[tool]), agent_queue_manager=queue)
        state = {"task_id": uuid4(), "messages": [AIMessage(content="", tool_calls=[{"id": "c1", "name": "weather", "args": {}}])]}
        self.assertEqual(FunctionCallAgent._tools_node(agent, state), {"messages": []})
        tool.invoke.assert_not_called()

    def test_timeout_ends_stream_once(self):
        manager, task = self.manager(), uuid4()
        with patch.dict(os.environ, {"AGENT_LISTEN_TIMEOUT": "0"}):
            events = list(manager.listen(task))
        self.assertEqual([event.event for event in events], [QueueEvent.TIMEOUT])

    def test_unhandled_graph_error_ends_stream_instead_of_waiting_ten_minutes(self):
        manager = self.manager()
        graph = Mock()
        graph.invoke.side_effect = RuntimeError("graph failed")
        agent = SimpleNamespace(_agent=graph, _agent_queue_manager=manager)
        events = list(BaseAgent.stream(agent, {}))
        self.assertEqual(events[0].event, QueueEvent.ERROR)
        self.assertIn("graph failed", events[0].observation)

    def test_code_has_no_host_execution_fallback(self):
        with patch.dict(os.environ, {"WORKFLOW_CODE_MODE": "disabled"}), patch("internal.lib.code_runner.subprocess.Popen") as launch:
            with self.assertRaises(FailException):
                CodeNode._execute_function('def main(params):\n    import os\n    return dict(os.environ)', params={})
            launch.assert_not_called()

    def test_docker_unavailable_does_not_fall_back_to_host(self):
        with patch.dict(os.environ, {"WORKFLOW_CODE_MODE": "docker"}), patch("internal.lib.code_runner.subprocess.Popen", side_effect=FileNotFoundError):
            with self.assertRaises(FailException):
                CodeNode._execute_function('def main(params):\n    return params', params={})

    def test_native_docx_and_xlsx_without_external_ocr(self):
        with tempfile.TemporaryDirectory() as folder:
            docx = Path(folder) / "中文.docx"
            document = Document()
            document.add_paragraph("文档内容")
            document.save(docx)
            self.assertIn("文档内容", FileExtractor.load_from_file(str(docx), return_text=True))
            xlsx = Path(folder) / "data.xlsx"
            workbook = Workbook()
            workbook.active.append(["产品", 42])
            workbook.save(xlsx)
            workbook.close()
            self.assertIn("产品\t42", FileExtractor.load_from_file(str(xlsx), return_text=True))

    def test_old_doc_reports_conversion_requirement(self):
        with patch("shutil.which", return_value=None):
            with self.assertRaises(FailException) as failure:
                FileExtractor.load_from_file("old.doc")
        self.assertIn("LibreOffice", failure.exception.message)

    def test_html_ignores_script_content(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "page.html"
            path.write_text('<script>do-not-index</script><p>正文</p>', encoding="utf-8")
            self.assertEqual(FileExtractor.load_from_file(str(path), return_text=True), "正文")

    def test_github_private_email_and_missing_name(self):
        profile, emails = Mock(), Mock()
        profile.json.return_value = {"id": 123, "login": "test-user", "name": None}
        emails.json.return_value = [{"email": "unverified@example.test", "primary": True, "verified": False}]
        with patch("pkg.oauth.github_oauth.requests.get", side_effect=[profile, emails]) as get:
            result = GithubOAuth("id", "secret", "http://localhost/callback").get_user_info("test-token")
        self.assertEqual(result.email, "123+test-user@users.noreply.github.com")
        self.assertEqual(result.name, "test-user")
        self.assertEqual(get.call_args.kwargs["timeout"], (10, 30))

    def test_oauth_state_is_signed_and_bound_to_provider(self):
        with patch.dict(os.environ, {"JWT_SECRET_KEY": "test-secret"}):
            github = OAuthService.state_serializer("github")
            value = github.dumps("nonce")
            self.assertEqual(github.loads(value, max_age=600), "nonce")
            with self.assertRaises(Exception):
                OAuthService.state_serializer("other").loads(value, max_age=600)
            service = OAuthService(Mock(), Mock(), Mock())
            with self.assertRaises(FailException):
                service.oauth_login("github", "code", "tampered-state")

    def test_image_endpoint_and_base64_contract(self):
        client = Mock()
        client.images.generate.return_value.data = [SimpleNamespace(b64_json=base64.b64encode(b"image-bytes").decode(), url=None)]
        context = Mock()
        context.__enter__ = Mock(return_value=client)
        context.__exit__ = Mock(return_value=False)
        with patch("internal.lib.model_clients.openai_client", return_value=context):
            self.assertEqual(generate_image_bytes("a test", "1792x1024"), b"image-bytes")
        self.assertEqual(client.images.generate.call_args.kwargs["size"], "1536x1024")
        self.assertNotEqual(client.images.generate.call_args.kwargs["model"], "dall-e-3")

    def test_realtime_audio_events_and_connection_cleanup(self):
        connection = Mock()
        connection.recv.side_effect = [
            '{"type":"session.created"}', '{"type":"response.output_audio.delta","delta":"AAAA"}',
            '{"type":"response.done","response":{"status":"completed"}}',
        ]
        with patch("internal.lib.realtime_speech.create_connection", return_value=connection):
            self.assertEqual(list(speech_chunks("朗读内容", "nova")), ["AAAA"])
        connection.close.assert_called_once()
        self.assertIn('"voice": "coral"', connection.send.call_args.args[0])

    def test_api_errors_are_json_even_in_debug_mode(self):
        app = Flask(__name__)
        app.debug = True
        app.register_error_handler(Exception, lambda error: Http._register_error_handler(None, error))
        @app.get("/fail")
        def fail():
            raise RuntimeError("private-detail")
        with self.assertLogs(level="ERROR"):
            response = app.test_client().get("/fail")
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json["code"], "fail")
        self.assertNotIn("private-detail", response.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
