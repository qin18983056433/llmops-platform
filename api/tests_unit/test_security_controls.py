import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import logging
import os
from pathlib import Path
import socket
import sys
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from flask import Flask, g, Response
from werkzeug.exceptions import Forbidden, BadRequest, TooManyRequests
from internal.exception import FailException, UnauthorizedException
from internal.service.jwt_service import JwtService
from internal.service.wechat_service import WechatService
from internal.lib.safe_http import request as safe_request
from internal.lib.safe_template import render
from internal.lib import security_store, request_security
from internal.lib.code_runner import run_code
from internal.extension.logging_extension import RedactingFormatter


class MemoryRedis:
    def __init__(self): self.values={}
    def get(self,key): return self.values.get(key)
    def set(self,key,value,ex=None,nx=False):
        if nx and key in self.values: return False
        self.values[key]=str(value).encode(); return True
    def delete(self,key): self.values.pop(key,None)
    def incr(self,key):
        value=int(self.get(key) or 0)+1; self.set(key,value); return value


class SessionSecurityTests(unittest.TestCase):
    def setUp(self):
        self.store=MemoryRedis()
        self.env=patch.dict(os.environ,{"JWT_SECRET_KEY":"test-only-jwt-key-"+"x"*48})
        self.env.start(); self.addCleanup(self.env.stop)
        patched=patch("internal.service.jwt_service.redis_client",self.store)
        patched.start(); self.addCleanup(patched.stop)
    def issue(self,user=None):
        payload={"sub":str(user or uuid4()),"exp":int(time.time())+86400*30}
        return JwtService.generate_token(payload),payload
    def test_logout_revokes_only_that_session(self):
        user=uuid4(); first,_=self.issue(user); second,_=self.issue(user)
        JwtService.revoke(first)
        with self.assertRaises(UnauthorizedException): JwtService.parse_token(first)
        self.assertEqual(JwtService.parse_token(second)["sub"],str(user))
    def test_password_change_revokes_all_existing_sessions(self):
        user=uuid4(); first,_=self.issue(user); second,_=self.issue(user)
        JwtService.revoke_account(user)
        for token in [first,second]:
            with self.assertRaises(UnauthorizedException): JwtService.parse_token(token)
        fresh,_=self.issue(user); self.assertEqual(JwtService.parse_token(fresh)["sub"],str(user))
    def test_old_stateless_tokens_and_lost_redis_sessions_are_rejected(self):
        import jwt
        legacy=jwt.encode({"sub":str(uuid4()),"exp":int(time.time())+1000},os.environ["JWT_SECRET_KEY"],algorithm="HS256")
        with self.assertRaises(UnauthorizedException): JwtService.parse_token(legacy)
        current,_=self.issue(); self.store.values.clear()
        with self.assertRaises(UnauthorizedException): JwtService.parse_token(current)
    def test_ttl_and_key_rotation(self):
        token,payload=self.issue()
        self.assertLessEqual(payload["exp"]-int(time.time()),28800)
        with patch.dict(os.environ,{"JWT_SECRET_KEY":"rotated-"+"z"*48}):
            with self.assertRaises(UnauthorizedException): JwtService.parse_token(token)
    def test_redis_failures_never_accept_token(self):
        token,_=self.issue()
        with patch.object(self.store,"get",side_effect=ConnectionError):
            with self.assertRaises(FailException): JwtService.parse_token(token)

    def test_logout_http_endpoint_rejects_replayed_jwt(self):
        from flask_login import LoginManager
        from flask import request
        from internal.handler.auth_handler import AuthHandler
        app=Flask('logout-http'); app.config.update(SECRET_KEY='test-only',TESTING=True)
        manager=LoginManager(app)
        @manager.request_loader
        def load(req):
            payload=JwtService.parse_token(req.headers.get('Authorization','').removeprefix('Bearer '))
            return SimpleNamespace(is_authenticated=True,id=payload['sub'])
        app.add_url_rule('/auth/logout',view_func=AuthHandler(Mock()).logout,methods=['POST'])
        token,_=self.issue(); client=app.test_client(); headers={'Authorization':'Bearer '+token}
        self.assertEqual(client.post('/auth/logout',headers=headers).json['code'],'success')
        with self.assertRaises(UnauthorizedException): client.post('/auth/logout',headers=headers)


class FixtureHTTP(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def do_GET(self):
        self.server.calls.append((self.path,self.headers.get('Host')))
        self.send_response(302 if self.path=='/redirect' else 200)
        if self.path=='/redirect': self.send_header('Location','http://169.254.169.254/latest/meta-data')
        self.end_headers()
        self.wfile.write(b'x'*2048 if self.path=='/large' else b'ok')


class OutboundSecurityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server=ThreadingHTTPServer(('127.0.0.1',0),FixtureHTTP); cls.server.calls=[]
        cls.worker=threading.Thread(target=cls.server.serve_forever,daemon=True); cls.worker.start()
        cls.url=f'http://127.0.0.1:{cls.server.server_port}'
    @classmethod
    def tearDownClass(cls): cls.server.shutdown(); cls.server.server_close(); cls.worker.join(2)
    def test_private_hosts_and_mixed_dns_are_rejected(self):
        with patch.dict(os.environ,{"OUTBOUND_ALLOWED_HOSTS":""}):
            for host in ['127.0.0.1','169.254.169.254','[::1]']:
                with self.assertRaises(FailException): safe_request('GET',f'http://{host}/')
            addresses=[(socket.AF_INET,socket.SOCK_STREAM,6,'',(ip,80)) for ip in ['8.8.8.8','127.0.0.1']]
            with patch('internal.lib.mcp_client.socket.getaddrinfo',return_value=addresses):
                with self.assertRaises(FailException): safe_request('GET','http://rebind.example/')
    def test_explicit_host_can_be_called_but_redirect_and_large_output_cannot(self):
        with patch.dict(os.environ,{"OUTBOUND_ALLOWED_HOSTS":"127.0.0.1","HTTP_PROXY":"http://127.0.0.1:1"}):
            self.assertEqual(safe_request('GET',self.url).text,'ok')
            before=len(self.server.calls)
            with self.assertRaises(FailException): safe_request('GET',self.url+'/redirect')
            self.assertEqual(len(self.server.calls),before+1)
            with self.assertRaises(FailException): safe_request('GET',self.url+'/large',max_bytes=1024)
    def test_reserved_headers_and_non_http_protocols_rejected(self):
        with patch.dict(os.environ,{"OUTBOUND_ALLOWED_HOSTS":"127.0.0.1"}):
            with self.assertRaises(FailException): safe_request('GET',self.url,headers={'Host':'attacker'})
        with self.assertRaises(FailException): safe_request('GET','file:///etc/passwd')


class ExecutionSecurityTests(unittest.TestCase):
    def test_templates_reject_ssti_calls_loops_and_resource_bombs(self):
        for text in ["{{ cycler.__init__.__globals__ }}","{{ x.__class__ }}","{{ x.upper() }}","{% for x in items %}x{% endfor %}","{{ 'x' * 1000000000 }}"]:
            with self.subTest(text=text), self.assertRaises(FailException): render(text,{'x':'hello','items':[1]})
        self.assertEqual(render('你好 {{ name|upper }}',{'name':'dev'}),'你好 DEV')
    def test_docker_flags_and_no_host_mounts_or_environment(self):
        def launch(command,**kw):
            self.assertIn('--network=none',command); self.assertIn('--read-only',command)
            self.assertIn('--cap-drop=ALL',command); self.assertIn('--memory=128m',command)
            self.assertIn('--user=65534:65534',command); self.assertIn('--pull=never',command)
            self.assertNotIn('-v',command); self.assertNotIn('--env',command)
            kw['stdout'].write(b'{"result":{"ok":true}}'); kw['stdout'].flush()
            return SimpleNamespace(poll=lambda:0,returncode=0)
        with patch.dict(os.environ,{'WORKFLOW_CODE_MODE':'docker'}), patch('internal.lib.code_runner.subprocess.Popen',side_effect=launch), patch('internal.lib.code_runner.subprocess.run'):
            self.assertEqual(run_code('def main(params): return params',(),{'params':{}}),{'ok':True})
    def test_logs_redact_bearer_env_and_query_secrets(self):
        with patch.dict(os.environ,{'TEST_API_KEY':'only-for-test-secret'}):
            record=logging.LogRecord('test',40,'',1,'only-for-test-secret Bearer token123 https://example.com/?key=hidden',(),None)
            text=RedactingFormatter().format(record)
        for secret in ['only-for-test-secret','token123','hidden']: self.assertNotIn(secret,text)


class WechatSecurityTests(unittest.TestCase):
    def setUp(self):
        self.app=Flask('wechat-security')
        self.config=SimpleNamespace(status='configured',wechat_token='test-wechat-token')
        self.record=SimpleNamespace(id=uuid4(),account_id=uuid4(),status='published',wechat_config=self.config)
        self.service=WechatService(Mock(),Mock(),Mock(),Mock(),Mock())
        self.service.get=Mock(return_value=self.record)
        self.stamp=str(int(time.time())); self.nonce='test-nonce'
        self.signature=hashlib.sha1(''.join(sorted([self.config.wechat_token,self.stamp,self.nonce])).encode()).hexdigest()
        self.path=f'/wechat/{self.record.id}?timestamp={self.stamp}&nonce={self.nonce}&signature={self.signature}&echostr=ok'
    def test_unsigned_post_never_parses_xml_or_calls_models(self):
        with self.app.test_request_context('/wechat/id',method='POST',data=b'<xml/>'),patch('internal.service.wechat_service.parse_message') as parse:
            with self.assertRaises(Forbidden): self.service.wechat(self.record.id)
            parse.assert_not_called(); self.service.app_config_service.get_app_config.assert_not_called()
    def test_get_verifies_signature_without_parsing_empty_body(self):
        with self.app.test_request_context(self.path),patch('internal.service.wechat_service.parse_message') as parse:
            self.assertEqual(self.service.wechat(self.record.id),'ok'); parse.assert_not_called()
    def test_dtd_expired_signatures_and_replays_are_rejected(self):
        with self.app.test_request_context(self.path,method='POST',data=b'<!DOCTYPE xml><xml/>'):
            with self.assertRaises(BadRequest): self.service.wechat(self.record.id)
        with self.app.test_request_context(self.path,method='POST',data=b'<xml/>'),patch('internal.service.wechat_service.time.time',return_value=int(self.stamp)+301):
            with self.assertRaises(Forbidden): self.service.wechat(self.record.id)
        message=SimpleNamespace(source='sender',target='recipient',id='1',type='text',content='hello')
        with self.app.test_request_context(self.path,method='POST',data=b'<xml/>'),patch('internal.service.wechat_service.parse_message',return_value=message),patch('internal.service.wechat_service.once',return_value=False):
            self.assertEqual(self.service.wechat(self.record.id),'success')
            self.service.app_config_service.get_app_config.assert_not_called()
    def test_sender_identity_not_recipient_is_used(self):
        message=SimpleNamespace(source='sender-openid',target='recipient-openid',id='1',type='text',content='hello')
        enduser=SimpleNamespace(id=uuid4(),conversation=SimpleNamespace(id=uuid4()),end_user_id=uuid4())
        query=self.service.db.session.query.return_value
        query.filter.return_value.one_or_none.return_value=enduser
        self.service.create=Mock(return_value=SimpleNamespace(id=uuid4()))
        with self.app.test_request_context(self.path,method='POST',data=b'<xml/>'),patch('internal.service.wechat_service.parse_message',return_value=message),patch('internal.service.wechat_service.once',return_value=True),patch('internal.service.wechat_service.limit'),patch('internal.service.wechat_service.acquire'),patch('internal.service.wechat_service.Thread'):
            self.service.wechat(self.record.id)
        filters=query.filter.call_args.args
        self.assertEqual(filters[0].right.value,'sender-openid')


class RateSecurityTests(unittest.TestCase):
    def test_limit_rejects_and_redis_failure_is_closed(self):
        with patch.object(security_store.redis_client,'eval',return_value=21):
            with self.assertRaises(TooManyRequests): security_store.limit('test','user',20,60)
        with patch.object(security_store.redis_client,'eval',side_effect=ConnectionError):
            with self.assertRaises(FailException): security_store.limit('test','user',20,60)
    def test_inflight_lease_released_after_stream_disconnect(self):
        app=Flask('rate-tests')
        with app.test_request_context('/assistant-agent/chat',method='POST'):
            g.execution_lease=('key','token')
            response=Response(iter(['chunk','more']),mimetype='text/event-stream')
            with patch('internal.lib.request_security.release') as release:
                request_security.finish(response)
                next(iter(response.response)); response.close()
                release.assert_called_with(('key','token'))

    def test_disconnect_cannot_release_a_running_background_job(self):
        from threading import Lock
        state={'lease':('key','token'),'jobs':0,'closed':False,'lock':Lock()}
        token=request_security._execution.set(state)
        try:
            done=request_security.background_job()
            with patch('internal.lib.request_security.release') as release:
                request_security.close_budget(state); release.assert_not_called()
                done(); release.assert_called_once_with(('key','token'))
        finally: request_security._execution.reset(token)


class OAuthSecurityTests(unittest.TestCase):
    def test_state_requires_same_browser_cookie_and_is_cleared_after_use(self):
        from internal.handler.oauth_handler import OAuthHandler
        service=Mock(); service.authorization_url.return_value='https://github.com/login/oauth/authorize?state=test-state'
        service.oauth_login.return_value={'access_token':'test-token','expire_at':100}
        app=Flask('oauth-cookie-test'); app.config.update(TESTING=True,WTF_CSRF_ENABLED=False)
        handler=OAuthHandler(service)
        app.add_url_rule('/oauth/github',endpoint='provider',view_func=lambda:handler.provider('github'))
        app.add_url_rule('/oauth/authorize/github',endpoint='authorize',methods=['POST'],view_func=lambda:handler.authorize('github'))
        client=app.test_client()
        data={'code':'test-code','state':'test-state'}
        with self.assertRaises(FailException): client.post('/oauth/authorize/github',json=data)
        service.oauth_login.assert_not_called()
        response=client.get('/oauth/github')
        self.assertIn('HttpOnly',response.headers['Set-Cookie'])
        with patch('internal.handler.oauth_handler.once',return_value=True):
            self.assertEqual(client.post('/oauth/authorize/github',json=data).json['code'],'success')
        with self.assertRaises(FailException): client.post('/oauth/authorize/github',json=data)
        service.oauth_login.assert_called_once()


if __name__=='__main__': unittest.main()
