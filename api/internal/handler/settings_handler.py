from dataclasses import dataclass

from flask import request
from flask_login import login_required, current_user
from injector import inject

from internal.handler.mcp_handler import body, guarded
from internal.service.provider_config_service import ProviderConfigService
from internal.service.workspace_service import WorkspaceService


@inject
@dataclass
class SettingsHandler:
    workspace_service: WorkspaceService
    provider_config_service: ProviderConfigService

    def selected(self):
        return request.headers.get("X-Workspace-Id") or current_user.id

    @login_required
    def workspaces(self):
        return guarded(lambda: self.workspace_service.workspaces(current_user))

    @login_required
    def members(self):
        return guarded(lambda: self.workspace_service.members(current_user.id, self.selected()))

    @login_required
    def change_member(self):
        data = body()
        return guarded(lambda: self.workspace_service.change_member(current_user.id, self.selected(), data))

    @login_required
    def remove_member(self):
        data = body()
        return guarded(lambda: self.workspace_service.change_member(current_user.id, self.selected(), data, remove=True))

    @login_required
    def providers(self):
        return guarded(lambda: self.provider_config_service.list(current_user.id, self.selected()))

    @login_required
    def save_provider(self, provider):
        data = body()
        return guarded(lambda: self.provider_config_service.save(current_user.id, self.selected(), provider, data))

    @login_required
    def test_provider(self, provider):
        data = body()
        return guarded(lambda: self.provider_config_service.test(current_user.id, self.selected(), provider, data))

    @login_required
    def delete_provider(self, provider):
        return guarded(lambda: self.provider_config_service.delete(current_user.id, self.selected(), provider))
