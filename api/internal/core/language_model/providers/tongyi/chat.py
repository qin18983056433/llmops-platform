#!/usr/bin/env python
# -*- coding: utf-8 -*-
import os
from internal.core.language_model.providers.openai.chat import Chat as OpenAIChat


class Chat(OpenAIChat):
    """通义千问聊天模型"""
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("api_key", os.getenv("DASHSCOPE_API_KEY"))
        kwargs.setdefault("base_url", os.getenv("DASHSCOPE_API_BASE", "https://dashscope.aliyuncs.com/compatible-mode/v1"))
        super().__init__(*args, **kwargs)
