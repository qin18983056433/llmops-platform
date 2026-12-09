#!/usr/bin/env python
# -*- coding: utf-8 -*-
import base64
import json
import logging
import os
from dataclasses import dataclass
from internal.lib.workspace_context import resource_scope, workspace_scope, owner_id
from io import BytesIO
from typing import Generator, Union
from uuid import UUID

from injector import inject
from openai import OpenAI
from internal.lib.model_clients import openai_client
from internal.lib.realtime_speech import speech_chunks
from werkzeug.datastructures import FileStorage

from internal.exception import NotFoundException, FailException
from internal.model import Account, Message, App, AppConfig, AppConfigVersion
from pkg.sqlalchemy import SQLAlchemy
from .app_service import AppService
from .base_service import BaseService
from ..entity.app_entity import AppStatus
from ..entity.conversation_entity import InvokeFrom


@inject
@dataclass
class AudioService(BaseService):
    """语音服务，涵盖语音转文本、消息流式输出语音"""
    db: SQLAlchemy
    app_service: AppService

    def audio_to_text(self, audio: FileStorage) -> str:
        """将传递的语音转换成文本"""
        # 1.提取音频文件，并将音频文件转换成FileContent类型
        file_content = audio.stream.read()
        audio_file = BytesIO(file_content)
        audio_file.name = audio.filename or "recording.wav"

        # 2.创建OpenAI客户端，并调用whisper服务将音频转换成文字
        with self._get_openai_client() as client:
            transcription = client.audio.transcriptions.create(
                model=os.getenv("TRANSCRIPTION_MODEL", "gpt-transcribe"), file=audio_file,
            )

        # 3.返回识别的文字内容
        return transcription.text

    def message_to_audio(self, message_id: UUID, account: Account) -> Generator:
        """将消息转换成流式时间输出语音"""
        # 1.根据传递的消息id获取消息并校验权限
        message = self.get(Message, message_id)
        if not message or message.is_deleted or message.answer.strip() == "" or message.created_by != (resource_scope(account) if message.invoke_from == InvokeFrom.DEBUGGER else account.id):
            raise NotFoundException("该消息不存在，请核实后重试")

        # 2.校验消息归属的会话状态是否正常
        conversation = message.conversation
        if conversation is None or conversation.is_deleted or conversation.created_by != (resource_scope(account) if message.invoke_from == InvokeFrom.DEBUGGER else account.id):
            raise NotFoundException("该消息会话不存在，请核实后重试")

        # 3.定义文本转语音启动配置、音色，默认为开启+echo音色
        enable = True
        voice = "echo"

        # 4.根据会话信息获取会话归属的应用
        if message.invoke_from in [InvokeFrom.WEB_APP, InvokeFrom.DEBUGGER]:
            app = self.get(App, conversation.app_id)
            if not app:
                raise NotFoundException("该消息会话归属应用不存在或校验失败，请核实后重试")
            if message.invoke_from == InvokeFrom.DEBUGGER and app.account_id != resource_scope(account):
                raise NotFoundException("该消息会话归属的应用不存在或校验失败，请核实后重试")
            if message.invoke_from == InvokeFrom.WEB_APP and app.status != AppStatus.PUBLISHED:
                raise NotFoundException("该消息会话归属的应用未发布，请核实后重试")

            app_config: Union[AppConfig, AppConfigVersion] = (
                app.draft_app_config
                if message.invoke_from == InvokeFrom.DEBUGGER
                else app.app_config
            )
            text_to_speech = app_config.text_to_speech
            enable = text_to_speech.get("enable", False)
            voice = text_to_speech.get("voice", "echo")
        elif message.invoke_from == InvokeFrom.SERVICE_API:
            raise NotFoundException("开放API消息不支持文本转语音服务")

        # 5.根据状态获取不同的配置并判断是否开启文字转语音
        if enable is False:
            raise FailException("该应用未开启文字转语音功能，请核实后重试")

        provider_owner = app.account_id if message.invoke_from in [InvokeFrom.WEB_APP, InvokeFrom.DEBUGGER] else owner_id(account)

        def _tts() -> Generator:
            common = {"conversation_id": str(conversation.id), "message_id": str(message.id), "audio": ""}
            try:
                if os.getenv("SPEECH_API_MODE", "realtime") == "speech":
                    with self._get_openai_client() as client:
                        with client.audio.speech.with_streaming_response.create(
                            model=os.getenv("LEGACY_SPEECH_MODEL", "tts-1"), voice=voice,
                            response_format="mp3", input=message.answer.strip(),
                        ) as response:
                            for chunk in response.iter_bytes(1024):
                                data = {**common, "audio": base64.b64encode(chunk).decode("ascii"), "format": "mp3"}
                                yield f"event: tts_message\ndata: {json.dumps(data)}\n\n"
                else:
                    for audio in speech_chunks(message.answer.strip(), voice):
                        data = {**common, "audio": audio, "format": "pcm16", "sample_rate": 24000}
                        yield f"event: tts_message\ndata: {json.dumps(data)}\n\n"
                yield f"event: tts_end\ndata: {json.dumps(common)}\n\n"
            except Exception:
                logging.exception("文字转语音失败")
                data = {**common, "message": "语音生成失败，请检查模型权限和 Realtime WebSocket 接口配置"}
                yield f"event: error\ndata: {json.dumps(data)}\n\n"

        def tts():
            with workspace_scope(provider_owner):
                yield from _tts()

        return tts()

    @classmethod
    def _get_openai_client(cls) -> OpenAI:
        return openai_client()
