#!/usr/bin/env python
# -*- coding: utf-8 -*-
import os
from internal.core.language_model.providers.openai.chat import Chat as OpenAIChat


class Chat(OpenAIChat):
    """月之暗面聊天模型"""

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("api_key", os.getenv("MOONSHOT_API_KEY"))
        kwargs.setdefault("base_url", os.getenv("MOONSHOT_API_BASE", "https://api.moonshot.cn/v1"))
        super().__init__(*args, **kwargs)

    @property
    def _default_params(self):
        params = super()._default_params
        if self.model_name.startswith("kimi-k3"):
            for name in ("temperature", "top_p", "presence_penalty", "frequency_penalty"):
                params.pop(name, None)
            params["reasoning_effort"] = self.reasoning_effort or "low"
        return params
