"""Maintenance-only key rotation. Stop API/worker before applying; never prints credentials."""
import argparse
import base64
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sys
from cryptography.fernet import Fernet
from dotenv import dotenv_values, load_dotenv


def cipher(key, prefix):
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256((prefix+key).encode()).digest()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--rotate-api-keys", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    envfile, peerfile = root/"api/.env", root/"docker/.env"
    current = dotenv_values(envfile)
    peer = dotenv_values(peerfile) if peerfile.exists() else {}
    names = ["JWT_SECRET_KEY", "SETTINGS_ENCRYPTION_KEY", "MCP_ENCRYPTION_KEY"]
    for key in names:
        if peer.get(key) and peer[key] != current.get(key):
            raise RuntimeError(f"{key}: API/Compose 密钥不一致，已停止；请先确定各部署使用的数据库与密钥")
    if not args.apply:
        print("检查完成；应用时使用 --apply，可选 --rotate-api-keys。需停止 API/worker，备份位于被 Git 忽略的 api/tmp。")
        return
    load_dotenv(envfile, override=True)
    os.environ["SQLALCHEMY_ECHO"] = "false"
    os.chdir(root/"api")
    sys.path.insert(0,str(root/"api"))
    from app.http.app import app
    from internal.extension.database_extension import db
    from internal.model import ModelProviderConfig, ApiToolProvider, AccountOAuth, ApiKey
    from internal.service.api_key_service import ApiKeyService
    new = {key:secrets.token_urlsafe(48) for key in names}
    originals = {envfile:envfile.read_text(encoding="utf-8-sig")}
    if peerfile.exists():
        originals[peerfile] = peerfile.read_text(encoding="utf-8-sig")
    backup = root/"api/tmp/secret-rotation"/datetime.now().strftime("%Y%m%d-%H%M%S")
    backup.mkdir(parents=True, exist_ok=False)
    rows_backup = []
    with app.app_context():
        try:
            for record in db.session.query(ModelProviderConfig).with_for_update().all():
                rows_backup.append({"table":"model_provider_config","id":str(record.id),"sealed":record.sealed})
                plain = cipher(current["SETTINGS_ENCRYPTION_KEY"],"model-settings:").decrypt(record.sealed.encode())
                record.sealed = cipher(new["SETTINGS_ENCRYPTION_KEY"],"model-settings:").encrypt(plain).decode()
            for record in db.session.query(ApiToolProvider).with_for_update().all():
                value = json.loads(record.openapi_schema)
                if value.get("llmops_mcp") == 1:
                    rows_backup.append({"table":"api_tool_provider","id":str(record.id),"openapi_schema":record.openapi_schema})
                    plain = cipher(current["MCP_ENCRYPTION_KEY"],"mcp-config:").decrypt(value["sealed"].encode())
                    value["sealed"] = cipher(new["MCP_ENCRYPTION_KEY"],"mcp-config:").encrypt(plain).decode()
                    record.openapi_schema = json.dumps(value,ensure_ascii=False)
            for record in db.session.query(AccountOAuth).filter(AccountOAuth.encrypted_token != "").all():
                record.encrypted_token = ""
            if args.rotate_api_keys:
                for record in db.session.query(ApiKey).with_for_update().all():
                    record.api_key = ApiKeyService.generate_api_key()
            (backup/"ciphertexts.json").write_text(json.dumps(rows_backup),encoding="utf-8")
            os.chmod(backup/"ciphertexts.json",0o600)
            for path, text in originals.items():
                saved = backup/(path.parent.name+".env")
                saved.write_text(text,encoding="utf-8"); os.chmod(saved,0o600)
                for key,value in {**new,"ALLOW_ENV_MODEL_FALLBACK":"false","WORKFLOW_CODE_MODE":"disabled","SQLALCHEMY_ECHO":"false","LANGCHAIN_TRACING_V2":"false"}.items():
                    pattern = rf"(?m)^\s*{key}=.*$"
                    text = re.sub(pattern, key+"="+value,text) if re.search(pattern,text) else text.rstrip()+"\n"+key+"="+value+"\n"
                temp = path.with_name(path.name+".rotation-tmp")
                temp.write_text(text,encoding="utf-8"); os.chmod(temp,0o600); temp.replace(path)
            db.session.commit()
        except BaseException:
            db.session.rollback()
            for path,text in originals.items():
                path.write_text(text,encoding="utf-8")
            raise
    print("已轮换 JWT/供应商/MCP 加密密钥，重加密现有配置，清除已存 OAuth token；API Key 轮换="+str(args.rotate_api_keys)+"。需重启 API/worker；第三方密钥需到供应商撤销。")


if __name__ == "__main__":
    main()
