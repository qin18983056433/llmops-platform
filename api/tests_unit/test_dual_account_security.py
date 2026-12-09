from datetime import datetime
import copy
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock
from uuid import UUID, uuid4

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from flask import Flask
from sqlalchemy import JSON
from sqlalchemy.dialects.postgresql import JSONB
from internal.extension.database_extension import db
from internal.model import App, Dataset, Workflow, ApiToolProvider, ApiTool, ApiKey, AppDatasetJoin
from internal.service.app_service import AppService
from internal.service.dataset_service import DatasetService
from internal.service.workflow_service import WorkflowService
from internal.service.api_key_service import ApiKeyService
from internal.service.app_config_service import AppConfigService
from internal.lib.workspace_context import workspace_scope
from internal.exception import CustomException


class DualAccountSecurityTests(unittest.TestCase):
    def setUp(self):
        self.app=Flask('dual-account-security'); self.app.config['SQLALCHEMY_DATABASE_URI']='sqlite://'
        db.init_app(self.app); self.context=self.app.app_context(); self.context.push()
        self.addCleanup(self.context.pop); self.addCleanup(db.session.remove)
        self.a=SimpleNamespace(id=uuid4()); self.b=SimpleNamespace(id=uuid4())
        saved=[]
        for model in [App,Dataset,Workflow,ApiToolProvider,ApiTool,ApiKey,AppDatasetJoin]:
            for column in model.__table__.columns:
                saved.append((column,column.server_default,column.type))
                column.server_default=None
                if isinstance(column.type,JSONB): column.type=JSON()
            model.__table__.create(db.engine)
        def restore():
            for col,default,kind in saved: col.server_default,col.type=default,kind
        self.addCleanup(restore)
        self.dataset_a=self.row(Dataset,self.a.id)
        self.dataset_b=self.row(Dataset,self.b.id)
        self.workflow_a=self.row(Workflow,self.a.id,status='published')
        self.workflow_b=self.row(Workflow,self.b.id,status='published')
        self.app_a=self.row(App,self.a.id)
        self.key_a=self.row(ApiKey,self.a.id)
        provider=self.row(ApiToolProvider,self.a.id,openapi_schema='{}',headers=[])
        self.tool_a=self.row(ApiTool,self.a.id,provider_id=provider.id,name='owned_tool',parameters=[])
        db.session.commit()

    def row(self, model, owner, **extra):
        values={}
        for column in model.__table__.columns:
            if column.name=='id': value=uuid4()
            elif column.name=='account_id': value=owner
            elif column.nullable: value=None
            else:
                kind=column.type.python_type
                value={str:'',int:0,float:0.0,bool:False,datetime:datetime.now(),UUID:uuid4(),dict:{},list:[]}[kind]
            values[column.name]=value
        values.update(extra); row=model(**values); db.session.add(row); return row

    def service(self,kind):
        instance=object.__new__(kind); instance.db=db
        return instance

    def test_account_b_cannot_read_a_app_dataset_workflow_or_api_key(self):
        operations=[(self.service(AppService).get_app,self.app_a.id),
                    (self.service(DatasetService).get_dataset,self.dataset_a.id),
                    (self.service(WorkflowService).get_workflow,self.workflow_a.id),
                    (self.service(ApiKeyService).get_api_key,self.key_a.id)]
        for method,identity in operations:
            with self.subTest(method=method.__name__):
                self.assertEqual(method(identity,self.a).account_id,self.a.id)
                with self.assertRaises(CustomException): method(identity,self.b)

    def test_runtime_references_filter_foreign_datasets_and_workflows(self):
        service=self.service(AppConfigService)
        datasets,ids=service._process_and_validate_datasets([str(self.dataset_a.id),str(self.dataset_b.id)],account_id=self.b.id)
        self.assertEqual(ids,[str(self.dataset_b.id)])
        self.assertEqual(datasets[0]['id'],str(self.dataset_b.id))
        workflows,ids=service._process_and_validate_workflows([str(self.workflow_a.id),str(self.workflow_b.id)],account_id=self.b.id)
        self.assertEqual(ids,[str(self.workflow_b.id)])
        self.assertEqual(workflows[0]['id'],str(self.workflow_b.id))

    def test_tool_config_from_other_workspace_is_not_loaded(self):
        service=self.service(AppConfigService); service.api_provider_manager=Mock()
        definition=[{'type':'api_tool','tool':{'id':self.tool_a.id}}]
        self.assertEqual(service.get_langchain_tools_by_tools_config(definition,account_id=self.b.id),[])
        service.api_provider_manager.get_tool.assert_not_called()
        self.assertEqual(len(service.get_langchain_tools_by_tools_config(definition,account_id=self.a.id)),1)
        self.assertEqual(service.api_provider_manager.get_tool.call_args.args[0].account_id,str(self.a.id))

    def test_selected_workspace_scope_does_not_change_actor_identity(self):
        with workspace_scope(self.a.id):
            result=self.service(AppService).get_app(self.app_a.id,self.b)
            self.assertEqual(result.id,self.app_a.id)
            self.assertNotEqual(self.b.id,self.a.id)
        with self.assertRaises(CustomException): self.service(AppService).get_app(self.app_a.id,self.b)

    def test_removing_foreign_dataset_reference_cannot_delete_other_app_links(self):
        from internal.entity.app_entity import DEFAULT_APP_CONFIG
        other_app=self.row(App,self.b.id)
        foreign=self.row(AppDatasetJoin,self.a.id,app_id=self.app_a.id,dataset_id=self.dataset_b.id)
        legitimate=self.row(AppDatasetJoin,self.b.id,app_id=other_app.id,dataset_id=self.dataset_b.id)
        db.session.commit()
        legitimate_id=legitimate.id
        cfg=SimpleNamespace(**copy.deepcopy(DEFAULT_APP_CONFIG))
        cfg.id=uuid4(); cfg.created_at=cfg.updated_at=datetime.now(); cfg.app_dataset_joins=[foreign]
        app=SimpleNamespace(id=self.app_a.id,account_id=self.a.id,app_config=cfg)
        service=self.service(AppConfigService); service._process_and_validate_model_config=lambda value:value
        result=service.get_app_config(app)
        self.assertEqual(result['datasets'],[])
        self.assertIsNotNone(db.session.get(AppDatasetJoin,legitimate_id))


if __name__=='__main__': unittest.main()
