#!/usr/bin/env python
# -*- coding: utf-8 -*-
from dataclasses import dataclass
from threading import Lock

import tiktoken
import json
import hashlib
from internal.lib.provider_settings import read_config, ProviderTransport, AsyncProviderTransport
from internal.lib.workspace_context import owner_id
import httpx
from injector import inject, singleton
from langchain.embeddings import CacheBackedEmbeddings
from langchain_community.storage import RedisStore
from langchain_core.embeddings import Embeddings
from langchain_openai import OpenAIEmbeddings
from redis import Redis


@inject
@singleton
@dataclass
class EmbeddingsService:
    """文本嵌入模型服务"""
    _store: RedisStore
    _embeddings: Embeddings
    _cache_backed_embeddings: CacheBackedEmbeddings

    def __init__(self, redis: Redis):
        """构造函数，初始化文本嵌入模型客户端、存储器、缓存客户端"""
        self._store = RedisStore(client=redis)
        self._embeddings = None
        self._cache_backed_embeddings = None
        self._initialization_lock = Lock()
        self._workspace_cache = {}

    def _initialize_embeddings(self):
        config = read_config("openai")
        identity = owner_id()
        fingerprint = hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()[:16] if config else "environment"
        key = (str(identity), fingerprint)
        with self._initialization_lock:
            if key in self._workspace_cache:
                return self._workspace_cache[key]
            kwargs = {}
            if config:
                kwargs = {"api_key": config["api_key"], "base_url": config["base_url"],
                          "http_client": httpx.Client(transport=ProviderTransport(config["base_url"])),
                          "http_async_client": httpx.AsyncClient(transport=AsyncProviderTransport(config["base_url"]))}
            embeddings = OpenAIEmbeddings(model="text-embedding-3-small", **kwargs)
            namespace = "embeddings" if not config else f"embeddings:{identity}:{fingerprint}"
            cached = CacheBackedEmbeddings.from_bytes_store(embeddings, self._store, namespace=namespace)
            pair = (embeddings, cached)
            self._workspace_cache[key] = pair
            if len(self._workspace_cache) > 32:
                self._workspace_cache.pop(next(iter(self._workspace_cache)))
            return pair

    @classmethod
    def calculate_token_count(cls, query: str) -> int:
        """计算传入文本的token数"""
        encoding = tiktoken.encoding_for_model("gpt-3.5")
        return len(encoding.encode(query))

    @property
    def store(self) -> RedisStore:
        return self._store

    @property
    def embeddings(self) -> Embeddings:
        return self._initialize_embeddings()[0]

    @property
    def cache_backed_embeddings(self) -> CacheBackedEmbeddings:
        return self._initialize_embeddings()[1]
