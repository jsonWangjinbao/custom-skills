import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.append(str(Path(__file__).resolve().parents[1]/'scripts'))
from offline_example import generate
from delivery_check import check_delivery


class OfflineExampleTests(unittest.TestCase):
    def test_complete_example_works_in_another_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/'路径 with spaces';generate(out)
            result=check_delivery(out)
            self.assertTrue(result['complete']);self.assertFalse(result['productionStatisticsVerified'])
            scripts=Path(__file__).resolve().parents[1]/'scripts'
            env=dict(os.environ);env.pop('CHAIN_BOARD_PROJECT',None);env['PYTHONDONTWRITEBYTECODE']='1'
            run=subprocess.run([sys.executable,str(scripts/'delivery_check.py'),'--out',str(out)],cwd=tmp,env=env,capture_output=True,text=True)
            self.assertEqual(run.returncode,0,run.stdout+run.stderr)

    def test_missing_artifact_and_stale_prompt_block_delivery(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=generate(Path(tmp)/'run');prompt=out/'AI-补点任务.md';original=prompt.read_text();prompt.write_text('过期的指令')
            self.assertFalse(check_delivery(out)['complete']);prompt.write_text(original)
            (out/'tracking-audit.md').unlink();self.assertFalse(check_delivery(out)['complete'])

    def test_review_record_and_missing_runtime_are_explicit(self):
        from preflight import inspect
        with tempfile.TemporaryDirectory() as tmp:
            out=generate(Path(tmp)/'run');record=out/'validation.json';v=json.loads(record.read_text());v['editorialReview'].pop('case');record.write_text(json.dumps(v))
            self.assertFalse(check_delivery(out)['complete'])
            runtime=inspect(Path(tmp)/'missing-board',out)
            self.assertTrue(runtime['complete']);self.assertEqual(runtime['runtimeMode'],'standalone-v1')

    def test_refuses_to_overwrite_existing_work(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=generate(Path(tmp)/'run')
            with self.assertRaises(ValueError):generate(out)

    def test_no_business_finding_does_not_require_invented_case(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=generate(Path(tmp)/'run');plan=json.loads((out/'actions.json').read_text())
            plan.update(items=[],noActionReason='现有证据不足，先取得业务结果')
            plan['focus'].update(status='no-action',primaryActionId=None,trackingPriorityId=None,noTrackingReason='无可确认采集缺口');plan['decision']['actionId']=None
            plan['story']={'status':'unavailable','reason':'无可靠关联案例','outcome':{'status':'unknown','explanation':'无证据'}}
            (out/'actions.json').write_text(json.dumps(plan));(out/'tracking-tasks.json').unlink();(out/'AI-补点任务.md').unlink()
            report=out/'report.md';report.write_text(report.read_text().replace('[AI 交接任务](AI-补点任务.md)','无实施任务'))
            from render_decisions import render
            report.write_text(render(report.read_text(),plan))
            from delivery_index import render_index
            (out/'交付入口.md').write_text(render_index(out))
            self.assertTrue(check_delivery(out)['complete'])
