"""A fresh invocation must not become maintenance of an old report."""
import argparse,io,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from contextlib import redirect_stdout
from start_session import main
from test_config import dictionary

class StartSessionTests(unittest.TestCase):
    def invoke(self,args):
        with redirect_stdout(io.StringIO()) as stream:code=main(args)
        return code,json.loads(stream.getvalue())

    def test_new_session_asks_subapp_and_does_not_touch_existing_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);old=root/'.ai-point-report/old-delivery/.work';old.mkdir(parents=True);sentinel=old/'report.md';sentinel.write_text('old report unchanged')
            source=root/'fixture.json';source.write_text(json.dumps(dictionary()))
            code,result=self.invoke(['--workspace',tmp,'--dictionary',str(source),'--now','1794542400'])
            self.assertEqual(code,0);self.assertEqual(result['data']['next'],'select-subapp');self.assertFalse(result['data']['reuseOldRun'])
            self.assertEqual(sentinel.read_text(),'old report unchanged')
            session=result['data']['session']
            code,result=self.invoke(['--session',session,'--app','SCM'])
            self.assertEqual(code,0);self.assertEqual(result['data']['next'],'select-node')
            self.assertEqual(result['data']['choices'][0]['nodeKey'],'delivery_note')

    def test_create_run_copies_frozen_scope_and_refuses_existing_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/'fixture.json';source.write_text(json.dumps(dictionary()))
            _,result=self.invoke(['--workspace',tmp,'--dictionary',str(source),'--now','1794542400'])
            session=result['data']['session'];out=root/'new-run'
            args=['--session',session,'--app','SCM','--node','delivery_note','--range','近三天','--env','prod','--create-run',str(out)]
            code,result=self.invoke(args[:-1]+[str(root)]);self.assertEqual(code,1)
            self.assertTrue(Path(session).is_dir())
            code,result=self.invoke(args);self.assertEqual(code,0);self.assertEqual(result['data']['next'],'compute')
            self.assertEqual(json.loads((out/'.work/scope.json').read_text())['nodeKeys'],['delivery_note'])
            self.assertEqual(json.loads((out/'.work/request.json').read_text())['intent'],'full')
            self.assertFalse(Path(session).exists())
            self.assertEqual(Path(result['data']['dictionary']),out.resolve()/'.work/dictionary.json')
            before=(out/'.work/scope.json').read_bytes()
            code,result=self.invoke(args);self.assertEqual(code,1);self.assertEqual(result['error'],'NEW_RUN_DIRECTORY_ALREADY_EXISTS');self.assertEqual((out/'.work/scope.json').read_bytes(),before)

    def test_explicit_report_only_delivery_is_preserved(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);source=root/'fixture.json';source.write_text(json.dumps(dictionary()))
            out=root/'report'
            code,_=self.invoke(['--workspace',tmp,'--dictionary',str(source),'--now','1794542400','--intent','report-only',
                                '--app','SCM','--node','delivery_note','--range','近三天','--env','prod','--create-run',str(out)])
            self.assertEqual(code,0)
            self.assertEqual(json.loads((out/'.work/request.json').read_text())['intent'],'report-only')

    def test_resume_does_not_select_latest_run_implicitly(self):
        code,result=self.invoke(['--mode','resume']);self.assertEqual(code,1);self.assertEqual(result['error'],'EXPLICIT_RUN_REQUIRED')

    def test_parameterless_entry_routes_to_new_selection(self):
        import runpy
        scripts=Path(__file__).resolve().parents[1]/'scripts'
        namespace=runpy.run_path(str(scripts/'point_report.py'))
        with patch('start_session.main',return_value=0) as entry:
            self.assertEqual(namespace['main']([]),0);entry.assert_called_once_with([])
