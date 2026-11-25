"""完整集成测试依赖看板；可移植 self_check 不加载本模块。"""
import json
import tempfile
import unittest
from pathlib import Path
from test_report import BOARD_PROJECT
from shared_checks import load_verifier,verify_narrative


class SharedAdapterIntegrationTests(unittest.TestCase):
    def test_real_shared_privacy_precision_and_number_checks_are_preserved(self):
        verifier=load_verifier(BOARD_PROJECT)
        original=verifier.verify_report
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)
            for name,value in [('evidence.json',{'actions':[]} ),('kpi.json',{}),('quality.json',{}),('scope.snapshot.json',{'scope':{}})]:
                (out/name).write_text(json.dumps(value))
            (out/'report.md').write_text('样本统计 987654321 次；联系号码 13912345678；占比 33.333333%。')
            result=verify_narrative(out,verifier);codes={x['code'] for x in result['violations']}
            self.assertFalse(result['complete'])
            self.assertTrue(any('PRIVACY' in c or 'PHONE' in c for c in codes),codes)
            self.assertTrue(any('PRECISION' in c for c in codes),codes)
            self.assertIn('REPORT_NUMBER_UNTRACEABLE',codes)
            self.assertIs(verifier.verify_report,original)

    def test_synthetic_artifacts_cannot_pass_production_data_validation(self):
        from offline_example import generate
        from final_check import check
        with tempfile.TemporaryDirectory() as tmp:
            out=generate(Path(tmp)/'run','report')
            validation=json.loads((out/'validation.json').read_text());validation['dataMode']='production';(out/'validation.json').write_text(json.dumps(validation))
            result=check(out,BOARD_PROJECT)
            self.assertFalse(result['complete']);self.assertFalse(result['productionStatisticsVerified'])
            self.assertTrue(any(s['name'] in ('data','decision-evidence') and s['status']=='failed' for s in result['stages']))
