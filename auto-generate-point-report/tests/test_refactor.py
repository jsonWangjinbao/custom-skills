import json
import copy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
sys.path.append(str(Path(__file__).resolve().parents[1]/'scripts'))
from offline_example import generate
from delivery_check import check_delivery
from final_check import check
from prepare_outputs import prepare
from contracts import version,CONTRACT,report_template,reference
from shared_checks import verify_narrative


class RefactorTests(unittest.TestCase):
    def test_explicit_report_only_has_no_repo_or_task_dependency(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=generate(Path(tmp)/'report','report')
            self.assertFalse((out/'tracking-tasks.json').exists())
            self.assertFalse((out/'repository-selection.json').exists())
            self.assertTrue(check_delivery(out)['complete'])
            result=check(out)
            self.assertTrue(result['complete']);self.assertFalse(result['productionStatisticsVerified'])
            self.assertTrue(all(s['status']=='not-run' for s in result['stages'] if s['name'] in ('data','narrative')))

    def test_implementation_cannot_skip_code_review_or_leave_report_task_package(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=generate(Path(tmp)/'run');plan=json.loads((out/'actions.json').read_text())
            plan['codeReview']=False;(out/'actions.json').write_text(json.dumps(plan));self.assertFalse(check_delivery(out)['complete'])
            plan['deliveryMode']='report';(out/'actions.json').write_text(json.dumps(plan));self.assertFalse(check_delivery(out)['complete'])

    def test_report_code_review_still_requires_repository_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=generate(Path(tmp)/'run','report');plan=json.loads((out/'actions.json').read_text());plan['codeReview']=True
            (out/'actions.json').write_text(json.dumps(plan));self.assertFalse(check_delivery(out)['complete'])

    def test_scaffold_never_overwrites_and_is_not_deliverable(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/'.work';out.mkdir();(out/'scope.snapshot.json').write_text(json.dumps({'fingerprint':'new-scope'}))
            result=prepare(out)
            self.assertEqual(result['deliveryMode'],'implementation');self.assertFalse(check_delivery(out)['complete'])
            before=(out/'actions.json').read_bytes()
            with self.assertRaises(ValueError):prepare(out)
            self.assertEqual((out/'actions.json').read_bytes(),before)

    def test_production_validation_does_not_depend_on_board_checkout(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=generate(Path(tmp)/'run','implementation','insufficient-evidence');v=json.loads((out/'validation.json').read_text());v['dataMode']='production';(out/'validation.json').write_text(json.dumps(v))
            result=check(out,Path(tmp)/'missing')
            self.assertFalse(result['complete']);self.assertFalse(any(s['category']=='environment' and s['status']=='failed' for s in result['stages']))

    def test_shared_text_adapter_keeps_shared_state_and_propagates_checks(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=generate(Path(tmp)/'run','report');calls=[]
            def collect(value,numbers,timed,counters):calls.append('numbers')
            def privacy(text):return [{'code':'PRIVATE_DATA'}]
            original=lambda out: (_ for _ in ()).throw(AssertionError('不应运行共享旧结构检查'))
            verifier=SimpleNamespace(collect_numbers=collect,mask_quoted=lambda text:text,DATE_TIME=__import__('re').compile('never-match'),
               depth_violations=lambda *args:[],privacy_violations=privacy,precision_violations=lambda text:[],trace_violations=lambda *args:[],verify_report=original)
            result=verify_narrative(out,verifier)
            self.assertFalse(result['complete']);self.assertEqual(result['violations'][0]['code'],'PRIVATE_DATA')
            self.assertIs(verifier.verify_report,original);self.assertEqual(len(calls),4)

    def test_generated_template_and_reference_follow_contract(self):
        root=Path(__file__).resolve().parents[1]
        self.assertEqual((root/'templates/report.md').read_text(),report_template())
        self.assertEqual((root/'references/generated-contract.md').read_text(),reference())
