"""Actual local Node/SQLite pipeline; no board checkout, network or live credentials."""
import json,os,sqlite3,subprocess,tempfile,unittest,hashlib
from pathlib import Path
from test_report import FakeClient
from test_config import dictionary
from report_core import build_scope,normalize_scope,atomic_json,ReportError,digest
from report_collect import Collector,iter_pieces,rows_request
from report_compute import run_compute
from report_analyze import analyze,check
from runtime_support import ROOT


def fixture(out):
    d=dictionary()
    for node in d['nodes']:
        for platform in node.get('platforms',{}).values():
            for page in platform['pages']:page['pagePath']='fixture/index.tsx'
    s=normalize_scope(build_scope(d,'SCM','delivery_note','2026-11-12 至 2026-11-12','prod',now=1794542400,source_policy='node-key-v2'),now=1794542400)
    atomic_json(out/'dictionary.json',d)
    return s


def delivery(s,eid='fixture-1',seconds=1,edition=False,result='success'):
    app={'id':'fixture','name':'Synthetic','env':'prod','platform':'web'}
    if edition:app['edition']='admin-web'
    props={'event_code':'confirm','event_name':'预约确认','event_id':eid,'event_ver':'1.0.0','order_type':'delivery_note',
           'order_fid':'A','trace_id':'t-fixture','page_event_seq':1,'chain_id':'delivery_note','chain_step':'appoint',
           'action_result':result,'user_id':'fixture-user'}
    row={'timestamp':str((s['start']+seconds)*1000),'event_type':'CLICK','env':'prod','app_name':'Synthetic','page_id':'sample-page',
         'topic':'host' if edition else 'child','canonical_app':json.dumps(app),'canonical_user':'{}'}
    row.update({'b_'+k:json.dumps(v,ensure_ascii=False) for k,v in props.items()})
    return row


class StandaloneTests(unittest.TestCase):
    def test_user_fallback_uses_minimal_projection(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp);s=fixture(out);row=delivery(s)
            row.pop('b_user_id');row.pop('canonical_user');row['canonical_user_user_id']=json.dumps('fixture-fallback-user')
            request=rows_request(s,s['start'],s['end'])
            self.assertNotIn('phone',request['fields'])
            run_compute(s,out,client=FakeClient([row]))
            self.assertEqual(next(iter_pieces(out))[0]['b_user_id'],'fixture-fallback-user')

    def test_full_page_splits_without_losing_events(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp);s=fixture(out)
            rows=[delivery(s,eid='fixture-'+str(i),seconds=1+i%3500) for i in range(10001)]
            result=run_compute(s,out,client=FakeClient(rows))
            self.assertEqual(result['events'],10001)
            manifest=json.loads((out/'fetch.checkpoints/manifest.json').read_text())
            self.assertGreater(manifest['splits'],0)
            self.assertEqual(manifest['usage']['rows'],10001)

    def test_selected_step_evidence_does_not_narrow_core_collection(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp);fixture(out);d=json.loads((out/'dictionary.json').read_text())
            s=normalize_scope(build_scope(d,'SCM','delivery_note','2026-11-12 至 2026-11-12','prod',step='预约发货',now=1794542400,source_policy='node-key-v2'),now=1794542400)
            view=delivery(s,eid='other-event');view['b_event_code']=json.dumps('view');view['b_chain_step']=json.dumps('enter')
            run_compute(s,out,client=FakeClient([delivery(s),view]));analyze(out)
            self.assertEqual(json.loads((out/'kpi.json').read_text())['stats']['eventsUnique'],2)
            self.assertEqual(json.loads((out/'evidence.json').read_text())['uniqueEvents'],1)
            self.assertEqual(check(out)['status'],'READY_WITH_DECLARED_LIMITATIONS')

    def test_real_pipeline_reuses_one_scan_and_keeps_shared_dedupe(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp);s=fixture(out);client=FakeClient([delivery(s,edition=True),delivery(s)])
            result=run_compute(s,out,client=client);self.assertEqual(result['events'],1);self.assertEqual(result['duplicatesAbsorbed'],1)
            calls=len(client.calls)
            class NoNetwork:
                def query(self,*args):raise AssertionError('second scan forbidden')
            Collector(s,out,'fetch',NoNetwork()).run()
            self.assertEqual(len(client.calls),calls)
            analyze(out);self.assertEqual(check(out)['status'],'READY_WITH_DECLARED_LIMITATIONS')
            db=sqlite3.connect(out/'evidence.sqlite');self.assertEqual(db.execute('select count(*) from events').fetchone()[0],1);db.close()
            self.assertEqual(json.loads((out/'kpi.json').read_text())['runtimeMode'],'standalone-v1')

    def test_chain_summary_is_excluded_like_board_and_counted_across_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp);s=fixture(out)
            summary=delivery(s,eid='summary-1');summary['b_event_code']=json.dumps('chain_summary')
            late=delivery(s,eid='summary-2',seconds=3601);late['b_event_code']=json.dumps('chain_summary')
            client=FakeClient([delivery(s),summary,late,delivery(s,eid='fixture-2',seconds=3602)])
            result=run_compute(s,out,client=client)
            kpi=json.loads((out/'kpi.json').read_text())
            self.assertEqual((result['events'],kpi['stats']['summaryEventsExcluded'],kpi['stats']['duplicatesAbsorbed']),(2,2,0))
            self.assertTrue(any('chain_summary' in w for w in kpi['warnings']))
            db=sqlite3.connect(out/'canonical.sqlite')
            self.assertFalse(any(json.loads(r).get('b_event_code')=='chain_summary' for (r,) in db.execute('select row from evidence_rows')));db.close()
            # 本机计算重跑时已入库分片全部跳过，排除数须从 canonical 记录取回，不能变成重复数。
            (out/'kpi.json').unlink();(out/'kpi.sha256').unlink()
            run_compute(s,out,client=client)
            self.assertEqual(json.loads((out/'kpi.json').read_text())['stats'],{**kpi['stats'],'seconds':json.loads((out/'kpi.json').read_text())['stats']['seconds'],'peakRssMb':json.loads((out/'kpi.json').read_text())['stats']['peakRssMb']})
            analyze(out);self.assertEqual(check(out)['status'],'READY_WITH_DECLARED_LIMITATIONS')

    def test_chain_summary_of_other_node_is_still_scope_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp);s=fixture(out)
            foreign=delivery(s,eid='summary-x');foreign['b_event_code']=json.dumps('chain_summary');foreign['b_order_type']=json.dumps('quality_report')
            with self.assertRaisesRegex(ReportError,'REPORT_SOURCE_SCOPE_MISMATCH'):run_compute(s,out,client=FakeClient([delivery(s),foreign]))

    def test_business_conflicts_still_stop_actual_compute(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp);s=fixture(out)
            with self.assertRaisesRegex(ReportError,'EVENT_ID_CONFLICT'):
                run_compute(s,out,client=FakeClient([delivery(s),delivery(s,result='fail')]))
            self.assertFalse((out/'kpi.json').exists())

    def test_budget_can_grow_without_changing_scope_or_refetching_saved_piece(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp);s=fixture(out);client=FakeClient([delivery(s),delivery(s,eid='fixture-2',seconds=3601)])
            with self.assertRaisesRegex(ReportError,'BYTES_BUDGET'):run_compute(s,out,client=client,overrides={'bytes':1})
            snapshot=(out/'scope.snapshot.json').read_bytes();saved={p.name:p.read_bytes() for p in (out/'fetch.checkpoints').glob('*.json') if p.name!='manifest.json'}
            self.assertEqual(len(client.calls),1)
            run_compute(s,out,client=client,overrides={'bytes':8*1024**3})
            self.assertEqual((out/'scope.snapshot.json').read_bytes(),snapshot)
            for name,data in saved.items():self.assertEqual((out/'fetch.checkpoints'/name).read_bytes(),data)
            self.assertEqual(len(client.calls),24) # exactly one request per hour, including saved first hour

    def test_canonical_cache_tampering_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp);s=fixture(out);run_compute(s,out,client=FakeClient([delivery(s)]))
            db=sqlite3.connect(out/'canonical.sqlite');db.execute("update evidence_rows set row='{}'");db.commit();db.close()
            with self.assertRaisesRegex(ReportError,'CANONICAL_EVIDENCE_CHANGED'):list(iter_pieces(out))

    def test_portable_capabilities_ignore_poisoned_board_environment(self):
        with tempfile.TemporaryDirectory() as tmp:
            env=dict(os.environ,CHAIN_BOARD_PROJECT='/no-board-allowed',NODE_PATH='/no-node-modules',PYTHONPATH='')
            run=subprocess.run(['python3',str(ROOT.parent/'scripts/point_report.py'),'capabilities'],cwd=tmp,env=env,capture_output=True,text=True)
            self.assertEqual(run.returncode,0,run.stdout+run.stderr);self.assertTrue(json.loads(run.stdout)['data']['standalone'])
