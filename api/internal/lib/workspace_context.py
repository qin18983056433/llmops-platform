"""Explicit workspace identity, separate from the authenticated account identity."""
from contextlib import contextmanager
from contextvars import ContextVar
from uuid import UUID

from flask import g, has_request_context

_owner = ContextVar("workspace_owner", default=None)


def bind_request_owner(value):
    g.workspace_context_token = _owner.set(value)


def release_request_owner(error=None):
    token = g.pop("workspace_context_token", None)
    if token is not None:
        _owner.reset(token)


def owner_id(account=None):
    current = _owner.get()
    if current is not None:
        return current
    if has_request_context() and getattr(g, "workspace_owner_id", None):
        return g.workspace_owner_id
    if account is not None:
        return account.id
    if has_request_context():
        from flask_login import current_user
        if current_user.is_authenticated:
            return current_user.id
    return None


@contextmanager
def workspace_scope(value):
    token = _owner.set(UUID(str(value)) if value is not None else None)
    try:
        yield
    finally:
        _owner.reset(token)


def can_manage():
    return has_request_context() and getattr(g, "workspace_role", None) in {"owner", "admin"}


def resource_scope(account):
    """Use selected workspace ownership for resources while keeping account.id personal."""
    return owner_id(account)
