"""离线验证旧版/缺少去重能力的依赖会被拒绝，不访问看板或网络。"""
import unittest
import json
from types import SimpleNamespace
from unittest.mock import patch
from source_guard import check_capabilities, inspect_capabilities


class SourceGuardTests(unittest.TestCase):
    def capabilities(self):
        return {'sourcePolicies': ['node-key-v2'], 'applicationBindingRequired': False,
                'strictOrderType': True, 'topicIsBusinessBoundary': False,
                'eventDedupePolicy': 'semantic-app-v1','standalone':True,'singleScan':True,'collectionTimePolicy':'partition-log-global-event-v1'}

    def test_verified_source_and_dedupe_capabilities_are_accepted(self):
        caps = self.capabilities()
        self.assertEqual(check_capabilities(caps), caps)

    def test_old_dependency_cannot_pass_without_edition_compatibility(self):
        for policy in (None, 'event-id-only', 'unknown'):
            caps = self.capabilities()
            if policy is None:
                caps.pop('eventDedupePolicy')
            else:
                caps['eventDedupePolicy'] = policy
            with self.subTest(policy=policy), self.assertRaisesRegex(ValueError, 'BOARD_EVENT_DEDUPE_INCOMPATIBLE'):
                check_capabilities(caps)

    def test_dedupe_capability_cannot_bypass_node_source_requirements(self):
        for key, value in [('applicationBindingRequired', True), ('strictOrderType', False),
                           ('topicIsBusinessBoundary', True)]:
            caps = self.capabilities(); caps[key] = value
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, 'BOARD_SOURCE_CONTRACT_INCOMPATIBLE'):
                check_capabilities(caps)

    def test_inspection_keeps_specific_dependency_upgrade_reason(self):
        caps = self.capabilities(); caps.pop('eventDedupePolicy')
        result = SimpleNamespace(returncode=0, stdout=json.dumps({'ok': True, 'data': caps}))
        with patch('source_guard.subprocess.run', return_value=result):
            with self.assertRaisesRegex(ValueError, 'BOARD_EVENT_DEDUPE_INCOMPATIBLE'):
                inspect_capabilities('/synthetic-board')

    def test_local_board_or_double_scan_runtime_is_not_accepted(self):
        for field in ('standalone','singleScan'):
            caps=self.capabilities();caps[field]=False
            with self.assertRaisesRegex(ValueError,'STANDALONE_RUNTIME_REQUIRED'):check_capabilities(caps)

    def test_runtime_with_old_time_policy_is_rejected(self):
        caps=self.capabilities();caps.pop('collectionTimePolicy')
        with self.assertRaisesRegex(ValueError,'COLLECTION_TIME_POLICY_INCOMPATIBLE'):check_capabilities(caps)
