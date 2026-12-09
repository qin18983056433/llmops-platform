#!/usr/bin/env python
# -*- coding: utf-8 -*-
import logging
import os

from flask import Flask
from flask_cors import CORS
from flask_login import LoginManager
from werkzeug.exceptions import HTTPException
from flask_migrate import Migrate
from flask_weaviate import FlaskWeaviate

from config import Config
from internal.exception import CustomException
from internal.extension import logging_extension, redis_extension, celery_extension
from internal.middleware import Middleware
from internal.router import Router
from pkg.response import json, Response, HttpCode
from pkg.sqlalchemy import SQLAlchemy


class Http(Flask):
    """Http服务引擎"""

    def __init__(
            self,
            *args,
            conf: Config,
            db: SQLAlchemy,
            weaviate: FlaskWeaviate,
            migrate: Migrate,
            login_manager: LoginManager,
            # 中间件
            middleware: Middleware,
            router: Router,
            **kwargs,
    ):
        # 1.调用父类构造函数初始化
        super().__init__(*args, **kwargs)

        # 2.初始化应用配置
        self.config.from_object(conf)
        self.config["MAX_CONTENT_LENGTH"] = 32 * 1024 * 1024

        # 3.注册绑定异常错误处理
        self.register_error_handler(Exception, self._register_error_handler)

        # 4.初始化flask扩展
        db.init_app(self)
        weaviate.init_app(self)
        migrate.init_app(self, db, directory="internal/migration")
        redis_extension.init_app(self)
        celery_extension.init_app(self)
        logging_extension.init_app(self)
        login_manager.init_app(self)

        # 5.解决前后端跨域问题
        CORS(self, resources={
            r"/*": {
                "origins": [origin.strip() for origin in os.getenv("CORS_ALLOWED_ORIGINS", "http://localhost:5172,http://127.0.0.1:5172").split(",") if origin.strip()],
                "supports_credentials": True,
                # "methods": ["GET", "POST"],
                # "allow_headers": ["Content-Type"],
            }
        })

        # 6.注册应用中间件
        login_manager.request_loader(middleware.request_loader)

        # 7.注册应用路由
        router.register_router(self)
        from internal.lib.request_security import guard, finish, teardown
        self.before_request(guard)
        self.after_request(finish)
        self.teardown_request(teardown)
        self.add_url_rule("/health", endpoint="health", view_func=lambda: json(Response(data={"status": "ok"})))

    def _register_error_handler(self, error: Exception):
        # 2.异常信息是不是我们的自定义异常，如果是可以提取message和code等信息
        if isinstance(error, CustomException):
            logging.info("请求未完成: %s", error.message)
            return json(Response(
                code=error.code,
                message=error.message,
                data=error.data if error.data is not None else {},
            ))

        if isinstance(error, HTTPException):
            code = {404: HttpCode.NOT_FOUND, 401: HttpCode.UNAUTHORIZED, 403: HttpCode.FORBIDDEN}.get(error.code, HttpCode.FAIL)
            return json(Response(code=code, message=error.description), status=error.code)
        logging.error("请求执行失败", exc_info=True)
        return json(Response(code=HttpCode.FAIL, message="服务暂时不可用，请查看后台日志"), status=500)
