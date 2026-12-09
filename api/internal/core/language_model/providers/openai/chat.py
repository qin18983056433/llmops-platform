#!/usr/bin/env python
# -*- coding: utf-8 -*-
import asyncio
import json
import logging

import httpx
from typing import Any, Iterator, Optional

from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatGenerationChunk, ChatResult
from langchain_openai import ChatOpenAI
from langchain_openai.chat_models.base import _convert_chunk_to_generation_chunk
from openai import Stream

from internal.core.language_model.entities.model_entity import BaseLanguageModel


class Chat(ChatOpenAI, BaseLanguageModel):
    """保留旧模型的 Chat Completions，并为新模型适配 Responses。"""

    api_mode: str = "auto"
    use_responses_api: bool = False
    reasoning_effort: Optional[str] = None
    tiktoken_model_name: str = "gpt-4o"

    @property
    def _uses_responses(self) -> bool:
        if self.api_mode != "auto":
            return self.api_mode == "responses"
        return self.use_responses_api or (
            self.model_name.startswith(("gpt-6", "gpt-5"))
            and "chat-latest" not in self.model_name
        )

    def _responses_payload(self, messages: list[BaseMessage], **kwargs: Any) -> dict:
        inputs = []
        for message in messages:
            if isinstance(message, ToolMessage):
                inputs.append({
                    "type": "function_call_output", "call_id": message.tool_call_id,
                    "output": message.content if isinstance(message.content, str) else json.dumps(message.content),
                })
                continue
            # Replay encrypted reasoning and function calls together during a tool loop.
            previous_output = message.additional_kwargs.get("responses_output")
            if previous_output:
                inputs.extend(previous_output)
                continue
            role = {"human": "user", "ai": "assistant", "system": "system"}.get(message.type, message.type)
            content = message.content
            if isinstance(content, list):
                content = [
                    {"type": "input_text", "text": block["text"]}
                    if block.get("type") == "text" else
                    {"type": "input_image", "image_url": block["image_url"]["url"]}
                    if block.get("type") == "image_url" else block
                    for block in content
                ]
            if content:
                inputs.append({"role": role, "content": content})
            for call in getattr(message, "tool_calls", []):
                inputs.append({"type": "function_call", "call_id": call["id"],
                               "name": call["name"], "arguments": json.dumps(call["args"])})

        payload = {"model": self.model_name, "input": inputs, "store": False,
                   "include": ["reasoning.encrypted_content"]}
        effort = kwargs.get("reasoning_effort", self.reasoning_effort)
        if effort:
            payload["reasoning"] = {"effort": effort}
        max_tokens = kwargs.get("max_tokens", self.max_tokens)
        if max_tokens is not None:
            payload["max_output_tokens"] = max_tokens
        # Sampling parameters from saved GPT-4 configurations are intentionally not
        # forwarded: reasoning models reject them.
        tools = kwargs.get("tools", [])
        if tools:
            payload["tools"] = []
            for tool in tools:
                function = tool.get("function", tool)
                payload["tools"].append({"type": "function", **function, "strict": False})
        if "tool_choice" in kwargs:
            choice = kwargs["tool_choice"]
            if isinstance(choice, dict) and "function" in choice:
                choice = {"type": "function", "name": choice["function"]["name"]}
            payload["tool_choice"] = choice
        return payload

    @staticmethod
    def _check_response(response: dict) -> None:
        if not isinstance(response, dict):
            raise ValueError("模型服务未返回 JSON，请检查 API 基础地址（通常以 /v1 结尾）")
        if response.get("error") or response.get("status") in {"failed", "incomplete", "cancelled"}:
            raise ValueError(f"Responses API 返回失败: {response.get('error') or response.get('incomplete_details')}")

    @staticmethod
    def _response_message(response: dict) -> AIMessage:
        Chat._check_response(response)
        output = response.get("output", [])
        text, calls = [], []
        for item in output:
            if item.get("type") == "message":
                for block in item.get("content", []):
                    if block.get("type") == "output_text":
                        text.append(block.get("text", ""))
                    elif block.get("type") == "refusal":
                        text.append(block.get("refusal", ""))
            elif item.get("type") == "function_call":
                calls.append({"id": item["call_id"], "name": item["name"],
                              "args": json.loads(item.get("arguments") or "{}")})
        return AIMessage(content="".join(text), tool_calls=calls,
                         additional_kwargs={"responses_output": output},
                         response_metadata={"model_name": response.get("model"), "usage": response.get("usage", {})})

    def _generate(self, messages, stop=None, run_manager=None, **kwargs) -> ChatResult:
        if not self._uses_responses:
            return super()._generate(messages, stop=stop, run_manager=run_manager, **kwargs)
        if stop:
            raise ValueError("Responses 模型不支持 stop 参数")
        response = self.root_client.post("/responses", body=self._responses_payload(messages, **kwargs), cast_to=dict[str, Any])
        return ChatResult(generations=[ChatGeneration(message=self._response_message(response))],
                          llm_output={"token_usage": response.get("usage", {}), "model_name": self.model_name})

    def _create_chat_result(self, response, generation_info=None) -> ChatResult:
        if isinstance(response, str):
            raise ValueError("模型服务返回了网页或文本，请检查 API 基础地址（通常以 /v1 结尾）")
        result = super()._create_chat_result(response, generation_info)
        data = response if isinstance(response, dict) else response.model_dump()
        for generation, choice in zip(result.generations, data.get("choices", [])):
            reasoning = choice.get("message", {}).get("reasoning_content")
            if reasoning is not None:
                generation.message.additional_kwargs["reasoning_content"] = reasoning
        return result

    def _get_request_payload(self, input_, *, stop=None, **kwargs) -> dict:
        payload = super()._get_request_payload(input_, stop=stop, **kwargs)
        # Kimi/DeepSeek require replaying reasoning with assistant tool calls;
        # the pinned LangChain version otherwise drops this extension field.
        messages = self._convert_input(input_).to_messages()
        for original, converted in zip(messages, payload["messages"]):
            reasoning = original.additional_kwargs.get("reasoning_content")
            if reasoning is not None and converted.get("tool_calls"):
                converted["reasoning_content"] = reasoning
        return payload

    @staticmethod
    def _responses_events(response):
        """Parse complete SSE events and flush a final unterminated event at EOF.

        Some compatible gateways omit the final blank line. The pinned SDK drops
        that event; httpx's public line iterator still preserves its UTF-8 data.
        A [DONE] marker alone is never treated as response completion.
        """
        data, name = [], None

        def decode():
            raw = "\n".join(data)
            if raw.strip() == "[DONE]":
                return "stream.done", {}
            event = json.loads(raw)
            if not isinstance(event, dict):
                raise ValueError("Responses 流返回了无效事件对象")
            return event.get("type") or name, event

        for line in response.iter_lines():
            if not line:
                if data:
                    yield decode()
                data, name = [], None
            elif line.startswith("data:"):
                data.append(line[5:].removeprefix(" "))
            elif line.startswith("event:"):
                name = line[6:].strip()
        if data:
            yield decode()

    @staticmethod
    def _completed_response_chunk(response, recovered=False):
        Chat._check_response(response)
        if response.get("status") != "completed":
            raise ValueError("Responses 返回的响应尚未完成")
        message = Chat._response_message(response)
        if not message.content and not message.tool_calls:
            raise ValueError("Responses 响应已结束，但没有返回文本或工具调用")
        return ChatGenerationChunk(message=AIMessageChunk(
            content=message.content, additional_kwargs=message.additional_kwargs,
            tool_call_chunks=[{"id": call["id"], "name": call["name"],
                               "args": json.dumps(call["args"]), "index": i}
                              for i, call in enumerate(message.tool_calls)],
            response_metadata={"usage": response.get("usage", {}), "stream_recovered": recovered},
        ))

    def _stream(self, messages, stop=None, run_manager=None, **kwargs) -> Iterator[ChatGenerationChunk]:
        if self.metadata and self.metadata.get("streaming") is False:
            result = self._generate(messages, stop=stop, run_manager=run_manager, **kwargs)
            message = result.generations[0].message
            yield ChatGenerationChunk(message=AIMessageChunk(
                content=message.content, additional_kwargs=message.additional_kwargs,
                tool_call_chunks=[{"id": call["id"], "name": call["name"],
                                   "args": json.dumps(call["args"]), "index": i}
                                  for i, call in enumerate(message.tool_calls)],
            ))
            return
        if not self._uses_responses:
            payload = self._get_request_payload(messages, stop=stop, stream=True, **kwargs)
            with self.client.create(**payload) as stream:
                for event in stream:
                    data = event if isinstance(event, dict) else event.model_dump()
                    chunk = _convert_chunk_to_generation_chunk(data, AIMessageChunk, {})
                    if chunk is None:
                        continue
                    choices = data.get("choices", [])
                    if choices:
                        reasoning = choices[0].get("delta", {}).get("reasoning_content")
                        if reasoning is not None:
                            chunk.message.additional_kwargs["reasoning_content"] = reasoning
                    if run_manager:
                        run_manager.on_llm_new_token(chunk.text, chunk=chunk)
                    yield chunk
            return
        if stop:
            raise ValueError("Responses 模型不支持 stop 参数")
        payload = {**self._responses_payload(messages, **kwargs), "stream": True}
        completed = False
        emitted = False
        event_count, last_event, request_id = 0, None, None
        tool_indices, tool_args = {}, {}
        try:
            with self.root_client.post("/responses", body=payload, cast_to=dict[str, Any],
                                       stream=True, stream_cls=Stream[dict[str, Any]]) as stream:
                response = stream.response
                request_id = response.headers.get("x-request-id") or response.headers.get("x-rixapi-request-id")
                if "application/json" in response.headers.get("content-type", "").lower():
                    # A compatible service may ignore stream=True and return a complete response.
                    response.read()
                    chunk = self._completed_response_chunk(response.json())
                    if run_manager:
                        run_manager.on_llm_new_token(chunk.text, chunk=chunk)
                    yield chunk
                    return
                if "text/event-stream" not in response.headers.get("content-type", "").lower():
                    raise ValueError("模型服务未返回 Responses 事件流，请检查 API 基础地址和接口支持情况")
                for kind, event in self._responses_events(response):
                    event_count += 1
                    last_event = kind
                    message = None
                    if kind == "stream.done":
                        break
                    if kind in {"response.output_text.delta", "response.refusal.delta"}:
                        message = AIMessageChunk(content=event.get("delta", ""))
                    elif kind == "response.output_item.added" and event["item"]["type"] == "function_call":
                        item, index = event["item"], event["output_index"]
                        tool_indices[index] = len(tool_indices)
                        tool_args[index] = False
                        message = AIMessageChunk(content="", tool_call_chunks=[{
                            "name": item["name"], "id": item["call_id"], "args": "", "index": tool_indices[index],
                        }])
                    elif kind == "response.function_call_arguments.delta":
                        index = event["output_index"]
                        tool_args[index] = True
                        message = AIMessageChunk(content="", tool_call_chunks=[{
                            "name": None, "id": None, "args": event["delta"], "index": tool_indices[index],
                        }])
                    elif kind == "response.function_call_arguments.done" and not tool_args.get(event["output_index"]):
                        index = event["output_index"]
                        message = AIMessageChunk(content="", tool_call_chunks=[{
                            "name": None, "id": None, "args": event["arguments"], "index": tool_indices[index],
                        }])
                    elif kind == "response.completed":
                        response = event["response"]
                        self._check_response(response)
                        completed = True
                        if response.get("status") != "completed":
                            raise ValueError("Responses 完成事件的状态不正确")
                        message = (self._completed_response_chunk(response).message if not emitted else
                                   AIMessageChunk(content="", additional_kwargs={"responses_output": response.get("output", [])},
                                                  response_metadata={"usage": response.get("usage", {})}))
                    elif kind in {"error", "response.failed", "response.incomplete"} or event.get("error"):
                        raise ValueError(f"Responses 流式调用失败: {event.get('message') or event.get('error') or event.get('response', {}).get('error') or kind}")
                    if message is not None:
                        chunk = ChatGenerationChunk(message=message)
                        if run_manager:
                            run_manager.on_llm_new_token(chunk.text, chunk=chunk)
                        emitted = emitted or bool(message.content or message.tool_call_chunks)
                        yield chunk
                    if completed:
                        break
        except httpx.TransportError:
            logging.warning("Responses 传输连接中断: model=%s emitted=%s", self.model_name, emitted)
        if not completed:
            logging.warning("Responses 流缺少完成事件: model=%s events=%s last_event=%s emitted=%s request_id=%s",
                            self.model_name, event_count, last_event, emitted, request_id)
            if not emitted:
                # Nothing reached the consumer, so a single replacement generation cannot
                # duplicate visible content or execute a partially generated tool call.
                logging.info("Responses 流未产生输出，尝试一次相同模型的非流式恢复")
                try:
                    response = self.root_client.with_options(max_retries=0).post(
                        "/responses", body={**payload, "stream": False}, cast_to=dict[str, Any],
                    )
                    chunk = self._completed_response_chunk(response, recovered=True)
                except Exception as error:
                    raise ValueError("模型服务的流式响应意外中断，且单次恢复失败；请稍后重试或检查模型服务状态") from error
                if run_manager:
                    run_manager.on_llm_new_token(chunk.text, chunk=chunk)
                yield chunk
                return
            raise ValueError("Responses 流意外中断，未收到 response.completed；已产生部分内容或工具参数，未自动重试，请重新发送")

    async def _agenerate(self, messages, stop=None, run_manager=None, **kwargs):
        return await asyncio.to_thread(self._generate, messages, stop=stop, **kwargs)

    async def _astream(self, messages, stop=None, run_manager=None, **kwargs):
        iterator = self._stream(messages, stop=stop, **kwargs)
        end = object()
        try:
            while True:
                chunk = await asyncio.to_thread(next, iterator, end)
                if chunk is end:
                    break
                yield chunk
        finally:
            await asyncio.to_thread(iterator.close)
