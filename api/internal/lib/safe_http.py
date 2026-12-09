"""One bounded, DNS-pinned outbound request. No redirects or environment proxies."""
import time
import requests
import httpx
from internal.lib.mcp_client import target
from internal.exception import FailException


def request(method, url, *, max_bytes=2_000_000, allowed_env="OUTBOUND_ALLOWED_HOSTS", **kwargs):
    try:
        pinned, hostname, host_header = target(str(url), allowed_env)
        headers = requests.structures.CaseInsensitiveDict(kwargs.pop("headers", {}) or {})
        if any(key.lower() in {"host", "content-length", "transfer-encoding", "connection", "proxy-authorization"} for key in headers):
            raise ValueError("reserved header")
        headers["Host"] = host_header
        with httpx.Client(trust_env=False, follow_redirects=False, timeout=5) as session:
            with session.stream(str(method), pinned, headers=dict(headers), extensions={"sni_hostname": hostname}, **kwargs) as response:
                if 300 <= response.status_code < 400:
                    raise ValueError("redirect forbidden")
                chunks = bytearray()
                deadline = time.monotonic() + 20
                # HTTPX yields network frames without waiting to fill a fixed-size
                # buffer, so a byte-at-a-time peer cannot bypass the wall deadline.
                for chunk in response.iter_bytes():
                    chunks.extend(chunk)
                    if len(chunks) > max_bytes or time.monotonic() > deadline:
                        raise ValueError("response limit")
                result = requests.Response()
                result.status_code = response.status_code
                result.headers.update(response.headers)
                result.encoding = response.encoding
                result.url = str(url).split("?",1)[0]
                result._content = bytes(chunks)
                result._content_consumed = True
                return result
    except (ValueError, httpx.HTTPError, requests.RequestException) as error:
        raise FailException("外部 HTTP 请求被拒绝或失败，请检查地址白名单、响应大小、重定向和网络") from error
