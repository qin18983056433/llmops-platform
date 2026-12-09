"""Workflow Python runs only in disposable, offline, resource-limited containers."""
import json
import os
import re
import subprocess
import tempfile
import time
import uuid
from internal.exception import FailException

BOOTSTRAP = r'''
import contextlib, json, sys, resource
resource.setrlimit(resource.RLIMIT_FSIZE, (1048576,1048576))
resource.setrlimit(resource.RLIMIT_CPU, (5,5))
resource.setrlimit(resource.RLIMIT_NOFILE, (64,64))
class Sink:
    def write(self, value): return len(value)
    def flush(self): pass
payload = json.load(sys.stdin)
try:
    namespace = {}
    with contextlib.redirect_stdout(Sink()), contextlib.redirect_stderr(Sink()):
        exec(payload['code'], namespace)
        result = namespace['main'](*payload['args'], **payload['kwargs'])
    output = json.dumps({'result':result}, allow_nan=False)
    if len(output.encode()) > 1000000: raise ValueError('output limit')
except BaseException:
    output = json.dumps({'error':'execution failed'})
sys.stdout.write(output)
'''


def run_code(code, args, kwargs):
    if os.getenv("WORKFLOW_CODE_MODE", "disabled") != "docker":
        raise FailException("代码节点已安全停用；管理员配置隔离 Docker 执行器后才可运行")
    payload = json.dumps({"code": code, "args": args, "kwargs": kwargs}, allow_nan=False).encode()
    if len(payload) > 1_000_000:
        raise FailException("代码与输入总大小不能超过 1MB")
    image = os.getenv("WORKFLOW_SANDBOX_IMAGE", "python:3.11-slim")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_./:@-]{0,200}", image):
        raise FailException("隔离镜像配置无效")
    name = "llmops-code-" + uuid.uuid4().hex
    command = ["docker", "run", "--pull=never", "--rm", "--name", name, "-i", "--network=none", "--read-only",
               "--cap-drop=ALL", "--security-opt=no-new-privileges", "--pids-limit=32", "--memory=128m", "--memory-swap=128m",
               "--cpus=0.5", "--user=65534:65534", "--tmpfs=/tmp:rw,noexec,nosuid,size=16m", "--log-driver=none",
               image, "python", "-I", "-c", BOOTSTRAP]
    process = None
    try:
        with tempfile.TemporaryFile() as source, tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
            source.write(payload); source.seek(0)
            process = subprocess.Popen(command, stdin=source, stdout=out, stderr=err)
            deadline = time.monotonic() + min(max(float(os.getenv("WORKFLOW_CODE_TIMEOUT", "10")), 1), 30)
            while process.poll() is None:
                if time.monotonic() > deadline or os.fstat(out.fileno()).st_size > 1_000_000 or os.fstat(err.fileno()).st_size > 1_000_000:
                    raise FailException("隔离代码执行超时或输出超过限制")
                time.sleep(0.02)
            if process.returncode:
                raise FailException("隔离执行器不可用或代码进程异常退出")
            out.seek(0)
            raw = out.read(1_000_001)
            if len(raw) > 1_000_000:
                raise FailException("隔离代码输出超过限制")
            result = json.loads(raw)
            if "error" in result:
                raise FailException("隔离代码执行失败")
            return result["result"]
    except (OSError, ValueError, KeyError) as error:
        raise FailException("隔离执行器不可用，请检查 Docker 和预先准备的镜像") from error
    finally:
        if process is not None:
            if process.poll() is None:
                process.kill(); process.wait(timeout=5)
            try:
                subprocess.run(["docker", "rm", "-f", name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
            except (OSError, subprocess.TimeoutExpired):
                pass
