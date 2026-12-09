import os
import re
import time
from contextvars import ContextVar
from threading import Lock
from flask import request, g
from flask_login import current_user
from werkzeug.exceptions import BadRequest, LengthRequired
from internal.lib.security_store import limit, acquire, release, renew

_execution = ContextVar("execution-budget", default=None)


def background_job():
    state = _execution.get()
    if state is None:
        return lambda: None
    with state["lock"]:
        state["jobs"] += 1
    def done():
        with state["lock"]:
            state["jobs"] -= 1
            if state["closed"] and not state["jobs"]:
                release(state["lease"])
    return done


def close_budget(state):
    with state["lock"]:
        state["closed"] = True
        if not state["jobs"]:
            release(state["lease"])


def teardown(error=None):
    token = g.pop("execution_token",None)
    if token is not None:
        _execution.reset(token)


def guard():
    if request.method == "OPTIONS":
        return
    path = request.path
    if path.startswith(("/auth/password-login", "/oauth/authorize/", "/oauth/github", "/wechat/")):
        limit("entry-ip", request.remote_addr or "unknown", 30, 60)
    if path == "/auth/password-login" and request.method == "POST":
        data = request.get_json(silent=True) or {}
        if isinstance(data, dict) and isinstance(data.get("email"), str):
            limit("login-account", data["email"].strip().lower(), 20, 900)
    costly = request.method == "POST" and (
        path in {"/assistant-agent/chat", "/openapi/chat", "/ai/optimize-prompt", "/ai/suggested-questions", "/audio/audio-to-text", "/audio/message-to-audio", "/mcp-servers", "/mcp-servers/test", "/upload-files/file", "/upload-files/image"}
        or bool(re.fullmatch(r"/apps/[^/]+/conversations|/web-apps/[^/]+/chat|/workflows/[^/]+/debug|/datasets/[^/]+/(hit|documents)|/settings/providers/[^/]+/test|/mcp-servers/[^/]+(/sync)?", path)))
    if not costly or not current_user.is_authenticated:
        return
    data = request.get_json(silent=True) if request.is_json else None
    if isinstance(data, dict):
        for field, maximum in (("query",16000), ("prompt",2000)):
            if field in data and (not isinstance(data[field],str) or len(data[field]) > maximum):
                raise BadRequest("输入文本格式错误或超过长度限制")
    actor = str(current_user.id)
    scope = str(getattr(g, "workspace_owner_id", actor))
    if path.startswith("/web-apps/"):
        from internal.extension.database_extension import db
        from internal.model import App
        app = db.session.query(App).filter_by(token=path.split("/")[2]).one_or_none()
        if app:
            scope = str(app.account_id)
    if path.startswith("/upload-files/"):
        if request.content_length is None:
            raise LengthRequired("上传必须携带 Content-Length")
        limit("upload-bytes-day", scope, int(os.getenv("UPLOAD_BYTES_PER_DAY", str(256*1024*1024))),86400,amount=request.content_length)
    limit("cost-user-minute", actor, int(os.getenv("AI_REQUESTS_PER_MINUTE", "20")), 60)
    limit("cost-workspace-day", scope, int(os.getenv("AI_REQUESTS_PER_DAY", "1000")), 86400)
    g.execution_lease = acquire(actor, maximum=int(os.getenv("AI_MAX_CONCURRENT", "3")))
    g.execution_state = {"lease":g.execution_lease,"jobs":0,"closed":False,"lock":Lock()}
    g.execution_token = _execution.set(g.execution_state)


def finish(response):
    lease = g.pop("execution_lease", None)
    if lease:
        state = g.pop("execution_state",None) or {"lease":lease,"jobs":0,"closed":False,"lock":Lock()}
        if response.is_streamed:
            original = response.response
            def stream():
                token = _execution.set(state)
                last_renew = time.monotonic()
                try:
                    for chunk in original:
                        if time.monotonic()-last_renew >= 10:
                            renew(lease)
                            last_renew = time.monotonic()
                        yield chunk
                finally:
                    close = getattr(original,"close",None)
                    if close:
                        close()
                    close_budget(state)
                    _execution.reset(token)
            response.response = stream()
            response.call_on_close(lambda: close_budget(state))
        else:
            close_budget(state)
    return response
