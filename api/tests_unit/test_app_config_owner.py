import copy
from datetime import datetime
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from internal.entity.app_entity import DEFAULT_APP_CONFIG
from internal.lib.workspace_context import workspace_scope
from internal.service.app_config_service import AppConfigService


class AppConfigOwnerTests(unittest.TestCase):
    def setUp(self):
        self.service = AppConfigService(Mock(), Mock(), Mock(), Mock())
        self.config = SimpleNamespace(**copy.deepcopy(DEFAULT_APP_CONFIG))
        self.config.id = uuid4()
        self.config.created_at = self.config.updated_at = datetime.now()
        self.config.app_dataset_joins = []
        self.app = SimpleNamespace(account_id=uuid4(), draft_app_config=self.config, app_config=self.config)
        self.service._process_and_validate_model_config = lambda value: value
        self.service._process_and_validate_tools = lambda value, **kw: ([], value)
        self.service._process_and_validate_datasets = lambda value, **kw: ([], value)
        self.service._process_and_validate_workflows = lambda value, **kw: ([], value)

    def test_draft_config_uses_explicit_app_owner(self):
        result = self.service.get_draft_app_config(self.app)
        self.assertEqual(result["provider_owner_id"], self.app.account_id)
        self.assertEqual(result["id"], str(self.config.id))
        self.assertEqual(result["preset_prompt"], self.config.preset_prompt)

    def test_published_config_uses_publisher_not_current_workspace(self):
        with workspace_scope(uuid4()):
            result = self.service.get_app_config(self.app)
        self.assertEqual(result["provider_owner_id"], self.app.account_id)


if __name__ == "__main__":
    unittest.main()
