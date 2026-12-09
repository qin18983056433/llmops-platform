#!/usr/bin/env python
# -*- coding: utf-8 -*-
import os
from typing import Tuple

import tiktoken
from langchain_openai.chat_models.base import BaseChatOpenAI

from internal.core.language_model.entities.model_entity import BaseLanguageModel


class Chat(BaseChatOpenAI, BaseLanguageModel):
    """深度求索大语言模型基类"""

    def __init__(self, *args, **kwargs):
        if "api_key" not in kwargs and "openai_api_key" not in kwargs:
            kwargs["api_key"] = os.getenv("DEEPSEEK_API_KEY")
        if "base_url" not in kwargs and "openai_api_base" not in kwargs:
            kwargs["base_url"] = os.getenv("DEEPSEEK_API_BASE", "https://api.deepseek.com/v1")
        super().__init__(*args, **kwargs)


    def _get_encoding_model(self) -> Tuple[str, tiktoken.Encoding]:
        """重写月之暗面获取编码模型名字+模型函数，该类继承OpenAI，词表模型可以使用gpt-3.5-turbo防止出错"""
        # 1.将DeepSeek的词表模型设置为gpt-3.5-turbo
        model = "gpt-3.5-turbo"

        # 2.返回模型名字+编码器
        return model, tiktoken.encoding_for_model(model)
