import copy
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
sys.path.append(str(Path(__file__).resolve().parents[1]/'scripts'))
from offline_example import generate
from evidence_gate import evaluate
from final_check import check
from output_layout import publish,public_files
from run_request import initialize,load,digest
from render_decisions import render
from delivery_index import render_index


class EvidenceGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.out=generate(Path(self.tmp.name)/'run')
        self.plan=json.loads((self.out/'actions.json').read_text())
    def tearDown(self):self.tmp.cleanup()
    def codes(self,plan=None):return {v['code'] for v in evaluate(self.out,plan or self.plan)['violations']}

    def test_full_request_cannot_downgrade_by_editing_mode(self):
        bad=copy.deepcopy(self.plan);bad['deliveryMode']='report'
        self.assertIn('DELIVERY_DOWNGRADED',self.codes(bad))
        bad['requestDigest']='changed';self.assertIn('DELIVERY_REQUEST_MISMATCH',self.codes(bad))
        with self.assertRaisesRegex(ValueError,'ALREADY_FIXED'):initialize(self.out,'report-only','only report now')
        (self.out/'AI-补点任务.md').unlink()
        self.assertIn('HANDOFF_REQUIRED',self.codes())
        with self.assertRaises(OSError):public_files(self.out)

    def test_explicit_report_only_is_supported(self):
        out=generate(Path(self.tmp.name)/'only','report')
        self.assertEqual(load(out)['intent'],'report-only')
        self.assertTrue(check(out)['complete'])

    def test_confirmed_missing_field_needs_matching_raw_target_sample(self):
        self.assertFalse(self.codes())
        bad=copy.deepcopy(self.plan);assessment=bad['items'][1]['assessment']
        assessment['eventCodes']=['save'];assessment['eventKeys']=['sample-view']
        self.assertIn('TARGET_EVENT_EVIDENCE_INVALID',self.codes(bad))
        assessment['eventKeys']=[]
        self.assertIn('RAW_OR_BUSINESS_PROOF_REQUIRED',self.codes(bad))
        assessment.update(basis='observation')
        self.assertIn('PROJECTION_IS_NOT_CLIENT_PROOF',self.codes(bad))

    def test_projected_json_cannot_be_used_as_raw_capture(self):
        proof=self.out/'audit-evidence/raw.json';value=json.loads(proof.read_text());value['acquisition']='sql-projection';proof.write_text(json.dumps(value))
        for item in self.plan['items']:item['assessment']['proof']['sha256']=hashlib.sha256(proof.read_bytes()).hexdigest()
        self.assertIn('RAW_OR_BUSINESS_PROOF_REQUIRED',self.codes())

    def test_actual_field_value_cannot_be_declared_missing(self):
        proof=self.out/'audit-evidence/raw.json';value=json.loads(proof.read_text());value['records'][1]['biz']['order_fid']='EXISTS'
        proof.write_text(json.dumps(value))
        for item in self.plan['items']:item['assessment']['proof']['sha256']=hashlib.sha256(proof.read_bytes()).hexdigest()
        self.assertIn('RAW_OR_BUSINESS_PROOF_REQUIRED',self.codes())

    def test_page_events_and_observation_alone_cannot_justify_business_change(self):
        bad=copy.deepcopy(self.plan);assessment=bad['items'][0]['assessment']
        assessment.update(basis='observation',eventKeys=[],eventCodes=[])
        self.assertIn('BUSINESS_ACTION_WITHOUT_OPERATION_OR_RULE',self.codes(bad))
        assessment.update(basis='raw-events',eventCodes=['detail_view'],eventKeys=['sample-view'])
        self.assertIn('BUSINESS_ACTION_WITHOUT_OPERATION_OR_RULE',self.codes(bad))

    def test_unknown_gap_cannot_be_ready_or_claim_backlog_capability(self):
        bad=copy.deepcopy(self.plan);bad['items'][1]['assessment'].update(state='unverified',question='先查一次保存是否发生')
        self.assertIn('UNVERIFIED_TASK_CANNOT_BE_READY',self.codes(bad))
        bad['items'][1]['analysisGain'].update(scope='business-state',dependencies=['库存全集与业务期限'])
        self.assertIn('BUSINESS_STATE_SOURCE_REQUIRED',self.codes(bad))

    def test_targets_need_basis_and_proposals_are_not_effect_proof(self):
        bad=copy.deepcopy(self.plan);bad['items'][0]['acceptance']['basis']={'status':'agreed','explanation':'half stores enter'}
        self.assertIn('ACCEPTANCE_PROOF_REQUIRED',self.codes(bad))
        path=self.out/'audit-evidence/acceptance.json';path.write_text(json.dumps({'format':'acceptance-basis-v1','source':'synthetic user-approved target','records':[{'metric':'state rejection','criterion':'synthetic acceptance rule'}]}))
        bad['items'][0]['acceptance']['basis']['proof']={'path':'audit-evidence/acceptance.json','sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
        self.assertNotIn('ACCEPTANCE_PROOF_REQUIRED',self.codes(bad))
        self.assertIn('目标待确认',(self.out/'report.md').read_text())

    def test_blocked_full_delivery_passes_without_fake_code_review(self):
        out=generate(Path(self.tmp.name)/'blocked','implementation','insufficient-evidence')
        result=check(out);self.assertTrue(result['complete'],result)
        self.assertEqual(result['decisionStatus'],'verification-first')
        self.assertFalse(result['businessValueVerified'])
        self.assertFalse(json.loads((out/'actions.json').read_text())['codeReview'])
        tasks=json.loads((out/'tracking-tasks.json').read_text())['tasks']
        self.assertTrue(all(t['status']=='blocked' for t in tasks))
        self.assertTrue((out.parent/'AI补点实施包/AI-补点任务.md').is_file())
        self.assertIn('先核实',(out.parent/'业务报告.md').read_text())

    def test_priority_and_generated_prose_cannot_disagree(self):
        report=self.out/'report.md';report.write_text(report.read_text().replace('本期先做：','本期先做另外一项：'))
        self.assertFalse(check(self.out)['complete'])

    def test_ready_source_must_be_in_confirmed_repositories(self):
        selection=json.loads((self.out/'repository-selection.json').read_text());selection['platforms'][0].update(status='unavailable',repositories=[])
        (self.out/'repository-selection.json').write_text(json.dumps(selection))
        self.assertIn('READY_TARGET_NOT_VERIFIED',self.codes())

    def test_handoff_keeps_node_context_and_rejects_changed_context(self):
        pack_path=self.out/'tracking-tasks.json';pack=json.loads(pack_path.read_text())
        self.assertEqual(pack['context']['nodeKeys'],['sample_order'])
        pack['context']['nodeKeys']=['other_node'];pack_path.write_text(json.dumps(pack))
        self.assertFalse(check(self.out)['complete'])

    def test_malformed_inputs_fail_without_throwing(self):
        self.assertFalse(evaluate(self.out,[])['complete'])
        (self.out/'tracking-tasks.json').write_text('[]')
        self.assertIn('INVALID_HANDOFF',self.codes())
