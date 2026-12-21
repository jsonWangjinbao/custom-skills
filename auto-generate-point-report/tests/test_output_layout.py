import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.append(str(Path(__file__).resolve().parents[1]/'scripts'))
from offline_example import generate
from final_check import check,finish
from output_layout import publish,layout_violations,work_dir
from organize_outputs import organize

class OutputLayoutTests(unittest.TestCase):
    def test_both_modes_have_only_core_deliverables_at_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            for mode in ('report','implementation'):
                out=generate(Path(tmp)/mode,mode);root=out.parent
                expected={'.work','业务报告.md'}|({'AI补点实施包'} if mode=='implementation' else set())
                self.assertEqual({p.name for p in root.iterdir()},expected)
                self.assertTrue(check(root)['complete'])
                self.assertNotIn('.work/',(root/'业务报告.md').read_text())
                if mode=='implementation':
                    self.assertIn('AI补点实施包/AI-补点任务.md',(root/'业务报告.md').read_text())
                    self.assertTrue((root/'AI补点实施包/acceptance/verify_save.py').is_file())
                    self.assertEqual((root/'AI补点实施包/acceptance/verify_save.py').read_bytes(),(out/'acceptance/verify_save.py').read_bytes())

    def test_finish_removes_only_current_work_and_keeps_deliverables(self):
        with tempfile.TemporaryDirectory() as tmp:
            old_work=generate(Path(tmp)/'old','report')
            for mode in ('report','implementation'):
                out=generate(Path(tmp)/mode,mode);root=out.parent
                report=root/'业务报告.md';before=report.read_bytes()
                result=finish(root)
                self.assertTrue(result['complete']);self.assertEqual(result['workDirectory'],'removed')
                self.assertEqual(report.read_bytes(),before)
                expected={'业务报告.md'}|({'AI补点实施包'} if mode=='implementation' else set())
                self.assertEqual({p.name for p in root.iterdir()},expected)
                if mode=='implementation':
                    self.assertTrue((root/'AI补点实施包/acceptance/verify_save.py').is_file())
                with self.assertRaisesRegex(ValueError,'底稿目录不存在'):check(root)
                self.assertFalse(out.exists())
            self.assertTrue((old_work/'evidence.sqlite').is_file())

    def test_finish_keeps_work_on_request_or_if_report_has_undelivered_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=generate(Path(tmp)/'run','report')
            self.assertEqual(finish(out,keep_work=True)['workDirectory'],'kept')
            draft=out/'report.md'
            with draft.open('a',encoding='utf-8') as file:
                file.write('\n[网页](https://example.com/ref_(guide)) [内部](<./actions.json> "记录")\n'
                           '[待补资料](missing.md)\n[底稿]: .work/actions.json\n'
                           '<a href="file:///tmp/evidence.sqlite">来源</a>\n')
            report=publish(out)
            text=report.read_text(encoding='utf-8')
            self.assertIn('[网页](https://example.com/ref_(guide)) 内部',text)
            result=finish(out)
            self.assertFalse(result['complete'])
            violations=next(stage['details']['violations'] for stage in result['stages'] if stage['name']=='layout')
            self.assertEqual({item['detail'] for item in violations if item['code']=='REPORT_LINK_TARGET_NOT_DELIVERED'},
                             {'missing.md','.work/actions.json','file:///tmp/evidence.sqlite'})
            self.assertTrue((out/'evidence.sqlite').is_file())
            self.assertTrue((out/'final-check.json').is_file())

    def test_finish_respects_the_collection_lock(self):
        from runtime_support import run_lock
        with tempfile.TemporaryDirectory() as tmp:
            out=generate(Path(tmp)/'run','report')
            with run_lock(out/'.run.lock'):
                with self.assertRaisesRegex(ValueError,'RUN_ALREADY_ACTIVE'):
                    finish(out)
            self.assertTrue((out/'evidence.sqlite').is_file())

    def test_final_gate_rejects_flat_process_files_stale_report_and_extra_pack_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=generate(Path(tmp)/'run');root=out.parent
            (root/'compute.log').write_text('process noise')
            self.assertFalse(check(root)['complete']);(root/'compute.log').unlink()
            report=root/'业务报告.md';report.write_text('edited outside canonical source')
            self.assertFalse(check(root)['complete']);publish(out)
            extra=root/'AI补点实施包/evidence.sqlite';extra.write_bytes(b'private')
            self.assertFalse(check(root)['complete'])

    def test_cli_routes_preflight_process_file_to_work(self):
        with tempfile.TemporaryDirectory() as tmp:
            scripts=Path(__file__).resolve().parents[1]/'scripts'
            result=subprocess.run([sys.executable,str(scripts/'preflight.py'),'--board',str(Path(tmp)/'missing'),
              '--out',str(Path(tmp)/'runtime.json')],capture_output=True,text=True)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            self.assertTrue((Path(tmp)/'.work/runtime.json').is_file())
            self.assertFalse((Path(tmp)/'runtime.json').exists())

    def test_old_flat_archive_migrates_without_losing_source_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            work=generate(Path(tmp)/'run','report');root=work.parent
            (root/'业务报告.md').unlink()
            originals={p.name:p.read_bytes() for p in work.iterdir() if p.is_file()}
            for p in list(work.iterdir()):p.rename(root/p.name)
            work.rmdir()
            result=organize(root)
            self.assertTrue(result['requiresFinalCheck'])
            for name,data in originals.items():self.assertEqual((work/name).read_bytes(),data)
            self.assertFalse(layout_violations(work))
            self.assertTrue(check(root)['complete'])

    def test_unknown_files_and_live_locks_are_never_moved(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'actions.json').write_text('{}');(root/'scope.snapshot.json').write_text('{}')
            (root/'business.ts').write_text('keep')
            with self.assertRaises(ValueError):organize(root)
            self.assertFalse((root/'.work').exists());self.assertEqual((root/'business.ts').read_text(),'keep')
            (root/'business.ts').unlink();(root/'.run.lock').write_text(json.dumps({'pid':os.getpid()}))
            with self.assertRaisesRegex(ValueError,'仍在运行'):organize(root)
            self.assertFalse((root/'.work').exists())

    def test_main_pipeline_routes_its_dictionary_output(self):
        import runpy
        from unittest.mock import patch
        from contextlib import redirect_stdout
        import io
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);scripts=Path(__file__).resolve().parents[1]/'scripts';run=root/'run'
            ns=runpy.run_path(str(scripts/'point_report.py'))
            payload={'common':{},'nodes':[]};connection={'kind':'online-http','selected':'https://fixture.example','fallback':False,'reason':'online'}
            with patch('report_config.resolve_config',return_value=(payload,connection)),redirect_stdout(io.StringIO()):
                self.assertEqual(ns['main'](['discover','--out',str(run/'dictionary.json')]),0)
            self.assertTrue((run/'.work/dictionary.json').is_file());self.assertFalse((run/'dictionary.json').exists())
