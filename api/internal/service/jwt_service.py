import os
import time
import secrets
import jwt
from internal.exception import UnauthorizedException, FailException
from internal.extension.redis_extension import redis_client


class JwtService:
    @classmethod
    def secret(cls):
        key = os.getenv("JWT_SECRET_KEY", "")
        if len(key) < 32:
            raise FailException("JWT_SECRET_KEY 至少需要 32 个随机字符")
        return key

    @classmethod
    def generate_token(cls, payload):
        now = int(time.time())
        ttl = min(max(int(os.getenv("JWT_TTL_SECONDS", "28800")), 300), 86400)
        payload.update(iss="llmops", aud="llmops-console", iat=now, exp=min(int(payload.get("exp", now+ttl)), now+ttl), jti=secrets.token_hex(32))
        try:
            version = redis_client.get("security:account-version:" + payload["sub"])
            payload["ver"] = int(version or 0)
            token = jwt.encode(payload, cls.secret(), algorithm="HS256")
            redis_client.set("security:session:" + payload["jti"], payload["sub"], ex=max(payload["exp"]-now, 1))
            return token
        except FailException:
            raise
        except Exception as error:
            raise FailException("登录安全服务不可用") from error

    @classmethod
    def parse_token(cls, token):
        if not isinstance(token,str) or len(token) > 8192:
            raise UnauthorizedException("登录凭证格式无效")
        try:
            payload = jwt.decode(token, cls.secret(), algorithms=["HS256"], issuer="llmops", audience="llmops-console",
                                 options={"require":["exp","iat","iss","aud","sub","jti","ver"]})
            session = redis_client.get("security:session:" + payload["jti"])
            version = int(redis_client.get("security:account-version:" + payload["sub"]) or 0)
            if (session.decode() if isinstance(session,bytes) else session) != payload["sub"] or version != payload["ver"]:
                raise UnauthorizedException("登录已退出或已失效，请重新登录")
            return payload
        except UnauthorizedException:
            raise
        except jwt.InvalidTokenError as error:
            raise UnauthorizedException("登录凭证无效或已过期，请重新登录") from error
        except Exception as error:
            raise FailException("登录安全服务不可用，请稍后重试") from error

    @classmethod
    def revoke(cls, token):
        payload = cls.parse_token(token)
        try:
            redis_client.delete("security:session:" + payload["jti"])
        except Exception as error:
            raise FailException("退出登录失败，请稍后重试") from error

    @classmethod
    def revoke_account(cls, account_id):
        try:
            redis_client.incr("security:account-version:" + str(account_id))
        except Exception as error:
            raise FailException("无法撤销旧登录，请稍后重试") from error
