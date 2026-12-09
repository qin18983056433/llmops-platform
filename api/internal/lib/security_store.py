"""Shared, fail-closed security counters in Redis (no per-process bypass)."""
import hashlib
import secrets
import time
from internal.extension.redis_extension import redis_client
from internal.exception import FailException
from werkzeug.exceptions import TooManyRequests


def digest(value):
    return hashlib.sha256(str(value).encode()).hexdigest()


def limit(scope, value, maximum, seconds, amount=1):
    key = "security:rate:" + scope + ":" + digest(value)
    try:
        count = redis_client.eval("local n=redis.call('INCRBY',KEYS[1],ARGV[2]); if n==tonumber(ARGV[2]) then redis.call('EXPIRE',KEYS[1],ARGV[1]) end; return n", 1, key, seconds, amount)
    except Exception as error:
        raise FailException("安全校验服务不可用，请稍后重试") from error
    if count > maximum:
        raise TooManyRequests("请求过于频繁或已达限额，请稍后重试")


def once(scope, value, seconds):
    try:
        return bool(redis_client.set("security:once:" + scope + ":" + digest(value), "1", ex=seconds, nx=True))
    except Exception as error:
        raise FailException("安全校验服务不可用，请稍后重试") from error


def acquire(identity, maximum=3):
    key, token = "security:inflight:" + digest(identity), secrets.token_hex(16)
    now = time.time()
    script = "redis.call('ZREMRANGEBYSCORE',KEYS[1],'-inf',ARGV[1]); if redis.call('ZCARD',KEYS[1])>=tonumber(ARGV[3]) then return 0 end; redis.call('ZADD',KEYS[1],ARGV[2],ARGV[4]); redis.call('EXPIRE',KEYS[1],600); return 1"
    try:
        ok = redis_client.eval(script.replace("600", "930"), 1, key, now, now + 900, maximum, token)
    except Exception as error:
        raise FailException("安全校验服务不可用，请稍后重试") from error
    if not ok:
        raise TooManyRequests("同时执行的任务过多，请等待现有任务完成")
    return key, token


def release(lease):
    if lease:
        try:
            redis_client.zrem(*lease)
        except Exception:
            pass  # The bounded lease expires even after process/network failure.


def renew(lease):
    try:
        redis_client.zadd(lease[0], {lease[1]: time.time()+900}, xx=True)
        redis_client.expire(lease[0],930)
    except Exception as error:
        raise FailException("并发安全校验服务不可用") from error
