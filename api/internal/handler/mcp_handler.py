from dataclasses import dataclass
from uuid import UUID

from flask import request
from flask_login import current_user, login_required
from injector import inject

from internal.lib.workspace_context import resource_scope
from internal.exception import FailException, CustomException
from internal.lib.mcp_client import McpError
from internal.service.mcp_service import McpService
from pkg.response import success_json


def body():
    if request.content_length and request.content_length > 100000:
        raise FailException("MCP 配置请求超过 100KB")
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise FailException("请提交 JSON 对象")
    return data


def guarded(operation):
    try:
        return success_json(operation())
    except McpError as error:
        raise FailException(str(error)) from error
    except CustomException:
        raise
    except Exception as error:
        raise FailException("MCP 配置、参数或服务响应不合法，请检查工具定义与连接配置") from error


@inject
@dataclass
class McpHandler:
    mcp_service: McpService

    @login_required
    def list(self):
        return guarded(lambda: self.mcp_service.list_servers(resource_scope(current_user)))

    @login_required
    def create(self):
        data = body()
        return guarded(lambda: self.mcp_service.save(data, resource_scope(current_user)))

    @login_required
    def test(self):
        data = body()
        return guarded(lambda: self.mcp_service.test(data, resource_scope(current_user)))

    @login_required
    def update(self, provider_id: UUID):
        data = body()
        return guarded(lambda: self.mcp_service.save(data, resource_scope(current_user), provider_id))

    @login_required
    def sync(self, provider_id: UUID):
        return guarded(lambda: self.mcp_service.sync(provider_id, resource_scope(current_user)))

    @login_required
    def toggle(self, provider_id: UUID):
        data = body()
        return guarded(lambda: self.mcp_service.toggle(provider_id, resource_scope(current_user), data.get("enabled")))

    @login_required
    def delete(self, provider_id: UUID):
        return guarded(lambda: self.mcp_service.delete(provider_id, resource_scope(current_user)))
