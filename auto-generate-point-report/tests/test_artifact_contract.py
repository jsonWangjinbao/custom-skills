import copy
import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.append(str(Path(__file__).resolve().parents[1]/'scripts'))
from offline_example import generate
from report_context import action_violations
from tracking_tasks import load_tasks
from report_context import resolve_ref
from delivery_check import check_delivery


class ArtifactContractTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.out=generate(Path(self.tmp.name)/'run')
        self.plan=json.loads((self.out/'actions.json').read_text())

    def tearDown(self):self.tmp.cleanup()

    def check(self,plan):
        (self.out/'actions.json').write_text(json.dumps(plan));return action_violations(self.out)

    def test_decision_and_analysis_gain_required(self):
        self.assertFalse(self.check(self.plan))
        bad=copy.deepcopy(self.plan);bad['decision']['actionId']='D-link';self.assertTrue(self.check(bad))
        bad=copy.deepcopy(self.plan);bad['items'][1]['analysisGain'].pop('after');self.assertTrue(self.check(bad))

    def test_recovery_requires_actual_success_after_last_failure(self):
        bad=copy.deepcopy(self.plan);bad['story']['outcome']={'status':'success-after-failure','successEventKey':'invented','explanation':'假恢复'}
        self.assertTrue(self.check(bad))
        db=sqlite3.connect(self.out/'evidence.sqlite');db.execute('insert into events values (?,?,?,?)',('real-success',4,'delete','success'));db.execute('insert into links values (?,?)',('real-success','sample-doc-a'));db.commit();db.close()
        self.assertTrue(self.check(self.plan)) # 已存在成功，旧的未见恢复结论不能通过。
        bad['story']['eventKeys'].append('real-success');bad['story']['outcome']['successEventKey']='real-success'
        self.assertFalse(self.check(bad))

    def test_cannot_claim_action_effect_without_release_and_result_evidence(self):
        bad=copy.deepcopy(self.plan);bad['previousActions']={'status':'reviewed','evidence':'复查','items':[{'id':'old','summary':'已生效','state':'supported'}]}
        self.assertTrue(self.check(bad))
        record=bad['previousActions']['items'][0];record.update(implementationVersion='v-synthetic',implementationEvidence=[{'source':'合成发布记录','finding':'仅演示证据结构'}])
        self.assertTrue(self.check(bad))
        record['state']='implemented-awaiting-data';self.assertFalse(self.check(bad))

    def test_harness_fails_before_fix_passes_for_candidate_and_rejects_wrong_payload(self):
        target=self.out/'sample-business/page.py';harness=self.out/'acceptance/verify_save.py'
        def run():return subprocess.run([sys.executable,str(harness),str(target)],capture_output=True,text=True)
        self.assertNotEqual(run().returncode,0)
        target.write_text("def emit_save(response):\n    return {'event_code':'save','action_result':'success','order_fid':response['data']['fid']}\n")
        self.assertEqual(run().returncode,0)
        target.write_text("def emit_save(response):\n    return {'event_code':'save','action_result':'success','order_fid':'WRONG'}\n")
        self.assertNotEqual(run().returncode,0)

    def test_stale_harness_and_payload_count_rejected(self):
        pack=json.loads((self.out/'tracking-tasks.json').read_text());pack['tasks'][0]['verification']['payloadExamples'][0]['expectedEventCount']=True
        (self.out/'tracking-tasks.json').write_text(json.dumps(pack))
        with self.assertRaises(ValueError):load_tasks(self.out,self.plan,resolve_ref)
        pack['tasks'][0]['verification']['payloadExamples'][0]['expectedEventCount']=1;(self.out/'tracking-tasks.json').write_text(json.dumps(pack))
        (self.out/'acceptance/verify_save.py').write_text('pass')
        with self.assertRaises(ValueError):load_tasks(self.out,self.plan,resolve_ref)

    def test_delivery_entry_is_generated_and_checked(self):
        self.assertTrue(check_delivery(self.out)['complete'])
        (self.out/'交付入口.md').write_text('过时的入口')
        self.assertFalse(check_delivery(self.out)['complete'])
