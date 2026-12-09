from dataclasses import dataclass
from uuid import UUID

from flask import g, request
from flask_login import current_user
from injector import inject
from sqlalchemy import func

from internal.exception import ForbiddenException, NotFoundException, FailException
from internal.model import Account, WorkspaceMember
from pkg.sqlalchemy import SQLAlchemy
from internal.lib.workspace_context import bind_request_owner

ROLES = {"owner", "admin", "editor", "viewer"}


@inject
@dataclass
class WorkspaceService:
    db: SQLAlchemy

    def resolve(self, actor_id, selected=None):
        try:
            selected = UUID(str(selected or actor_id))
        except ValueError as error:
            raise ForbiddenException("工作区标识无效") from error
        if str(selected) == str(actor_id):
            return selected, "owner"
        membership = self.db.session.query(WorkspaceMember).filter_by(owner_id=selected, account_id=actor_id).one_or_none()
        if not membership or not self.db.session.get(Account, selected):
            raise ForbiddenException("你已不属于该工作区，请切换到自己的工作区")
        return selected, membership.role

    def workspaces(self, actor):
        result = [{"id": str(actor.id), "name": f"{actor.name or actor.email}的工作区", "role": "owner"}]
        memberships = self.db.session.query(WorkspaceMember).filter_by(account_id=actor.id).all()
        for membership in memberships:
            owner = self.db.session.get(Account, membership.owner_id)
            if owner:
                result.append({"id": str(owner.id), "name": f"{owner.name or owner.email}的工作区", "role": membership.role})
        return result

    def members(self, actor_id, selected):
        selected, role = self.resolve(actor_id, selected)
        owner = self.db.session.get(Account, selected)
        rows = self.db.session.query(WorkspaceMember).filter_by(owner_id=selected).all()
        users = {a.id: a for a in self.db.session.query(Account).filter(Account.id.in_([m.account_id for m in rows])).all()}
        result = [{"id": str(owner.id), "name": owner.name, "email": owner.email, "avatar": owner.avatar, "role": "owner"}]
        for row in rows:
            user = users.get(row.account_id)
            if user:
                result.append({"id": str(user.id), "name": user.name, "email": user.email, "avatar": user.avatar, "role": row.role})
        return {"workspace_id": str(selected), "role": role, "members": result}

    def change_member(self, actor_id, selected, data, remove=False):
        selected, role = self.resolve(actor_id, selected)
        if role not in {"owner", "admin"}:
            raise ForbiddenException("只有所有者或管理员可以管理成员")
        email = str(data.get("email", "")).strip().lower()
        if not email or len(email) > 255:
            raise FailException("请填写已注册用户的完整邮箱")
        user = self.db.session.query(Account).filter(func.lower(Account.email) == email).one_or_none()
        if not user:
            raise FailException("没有找到该邮箱对应的已注册用户")
        if user.id == selected:
            raise ForbiddenException("不能修改或移除工作区所有者")
        if user.id == actor_id:
            raise ForbiddenException("不能修改自己的工作区角色")
        member = self.db.session.query(WorkspaceMember).filter_by(owner_id=selected, account_id=user.id).one_or_none()
        desired = data.get("role", "viewer")
        if desired not in {"admin", "editor", "viewer"}:
            raise FailException("无效成员角色")
        if role == "admin" and (desired == "admin" or (member and member.role == "admin")):
            raise ForbiddenException("只有所有者可以授予或修改管理员权限")
        with self.db.auto_commit():
            if remove:
                if not member:
                    raise NotFoundException("该用户不在当前工作区")
                self.db.session.delete(member)
            elif member:
                member.role = desired
            else:
                self.db.session.add(WorkspaceMember(owner_id=selected, account_id=user.id, role=desired))
        return self.members(actor_id, selected)

    def authorize_request(self):
        if request.blueprint != "llmops" or request.method == "OPTIONS":
            return
        path = request.path
        # Public endpoints and personal identity operations must not inherit workspace identity.
        if (path.startswith(("/auth/", "/oauth/", "/account", "/wechat/", "/settings/workspaces"))
                or path.endswith("/icon") or path == "/ping" or (path.startswith("/web-apps/") and request.method == "GET")):
            return
        if not current_user.is_authenticated:
            return
        selected, role = self.resolve(current_user.id, request.headers.get("X-Workspace-Id"))
        g.workspace_owner_id, g.workspace_role, g.actor_account_id = selected, role, current_user.id
        bind_request_owner(selected)
        manager = role in {"owner", "admin"}
        if path.startswith(("/openapi/api-keys", "/platform/")) and not manager:
            raise ForbiddenException("API 密钥仅限所有者和管理员管理")
        raw_plugin_config = path.startswith("/api-tools/") and len(path.strip("/").split("/")) == 2
        if ((path.startswith("/mcp-servers")) or (path.startswith("/api-tools") and request.method != "GET") or raw_plugin_config) and not manager:
            raise ForbiddenException("插件连接与凭据仅限所有者和管理员管理")
        # Viewer can read resources and run published apps, but cannot mutate definitions or invoke create-app agent tools.
        runtime = path.startswith(("/web-apps/", "/audio/")) or path == "/ai/suggested-questions"
        if role == "viewer" and request.method not in {"GET", "HEAD"} and not runtime:
            raise ForbiddenException("当前工作区为只读权限，不能执行此操作")
