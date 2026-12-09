#!/usr/bin/env python
# -*- coding: utf-8 -*-
from dataclasses import dataclass

from injector import inject
import hashlib
import secrets
from urllib.parse import urlsplit, parse_qs
from flask import request
from internal.exception import FailException
from internal.lib.security_store import once

from internal.schema.oauth_schema import AuthorizeReq, AuthorizeResp
from internal.service import OAuthService
from pkg.response import success_json, validate_error_json


@inject
@dataclass
class OAuthHandler:
    """第三方授权认证处理器"""
    oauth_service: OAuthService

    def provider(self, provider_name: str):
        """根据传递的提供商名字获取授权认证重定向地址"""
        # 1.根据provider_name获取授权服务提供商
        redirect_url = self.oauth_service.authorization_url(provider_name)

        state = parse_qs(urlsplit(redirect_url).query)["state"][0]
        response, status = success_json({"redirect_url": redirect_url})
        response.set_cookie("llmops_oauth_state", hashlib.sha256(state.encode()).hexdigest(), max_age=600,
                            httponly=True, secure=request.is_secure, samesite="Lax", path="/")
        return response, status

    def authorize(self, provider_name: str):
        """根据传递的提供商名字+code获取第三方授权信息"""
        # 1.提取请求数据并校验
        req = AuthorizeReq()
        if not req.validate():
            return validate_error_json(req.errors)

        # 2.调用服务登录账号
        expected = hashlib.sha256(req.state.data.encode()).hexdigest()
        if not secrets.compare_digest(request.cookies.get("llmops_oauth_state", ""), expected):
            raise FailException("第三方登录会话不匹配，请重新发起登录")
        if not once("oauth-state", expected, 600):
            raise FailException("第三方登录状态已使用，请重新发起登录")
        credential = self.oauth_service.oauth_login(provider_name, req.code.data, req.state.data)

        response, status = success_json(AuthorizeResp().dump(credential))
        response.delete_cookie("llmops_oauth_state", path="/")
        return response, status
