#!/usr/bin/env python
# -*- coding: utf-8 -*-
import logging
import os.path
import re

from concurrent_log_handler import ConcurrentTimedRotatingFileHandler
from flask import Flask


class RedactingFormatter(logging.Formatter):
    def format(self, record):
        text = super().format(record)
        for key,value in os.environ.items():
            if value and len(value) >= 8 and any(word in key.upper() for word in ("SECRET", "PASSWORD", "API_KEY", "ACCESS_TOKEN", "DATABASE_URI")):
                text = text.replace(value,"[REDACTED]")
        text = re.sub(r"(?i)(Bearer\s+)[A-Za-z0-9_./+\-=]+",r"\1[REDACTED]",text)
        text = re.sub(r"(?i)([?&](?:key|api_key|token|secret|password)=)[^&\s]+",r"\1[REDACTED]",text)
        return text


def init_app(app: Flask):
    """日志记录器初始化"""
    # 1.根据不同的环境设置logging根处理器的日志级别
    logging.getLogger().setLevel(
        logging.DEBUG if app.debug or os.getenv("FLASK_ENV") == "development" else logging.WARNING
    )
    # Transport DEBUG logs contain full prompts and drown out application errors.
    for name in ("openai", "httpx", "httpcore", "urllib3"):
        logging.getLogger(name).setLevel(logging.WARNING)

    # 2.设置日志存储的文件夹，如果不存在则创建
    log_folder = os.path.join(os.getcwd(), "storage", "log")
    if not os.path.exists(log_folder):
        os.makedirs(log_folder)

    # 3.定义日志的文件名
    log_file = os.path.join(log_folder, "app.log")

    # 4.设置日志的格式，并且让日志每天更新一次
    handler = ConcurrentTimedRotatingFileHandler(
        log_file,
        when="midnight",
        interval=1,
        backupCount=30,
        encoding="utf-8",
    )
    formatter = RedactingFormatter(
        "[%(asctime)s.%(msecs)03d] %(filename)s -> %(funcName)s line:%(lineno)d [%(levelname)s]: %(message)s"
    )
    handler.setLevel(logging.DEBUG if app.debug or os.getenv("FLASK_ENV") == "development" else logging.WARNING)
    handler.setFormatter(formatter)
    logging.getLogger().addHandler(handler)

    # 5.在开发环境下同时将日志输出到控制台
    if app.debug or os.getenv("FLASK_ENV") == "development":
        console_handler = logging.StreamHandler()
        console_handler.setFormatter(formatter)
        logging.getLogger().addHandler(console_handler)
