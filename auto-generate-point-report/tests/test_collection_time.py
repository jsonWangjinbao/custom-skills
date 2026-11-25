"""Model SLS log time separately from the event's business timestamp."""
import json,re,tempfile,unittest
from pathlib import Path
from test_standalone import fixture,delivery
from report_collect import Collector,iter_pieces
from report_compute import run_compute
from report_core import load_json,ReportError,atomic_json,digest


class TwoClockClient:
    """按看板 rows 接口语义模拟：logFrom/logTo 筛日志时间，eventFrom/eventTo 筛事件时间，单次最多 limit 行。"""
    def __init__(self,records,limit=10000):self.records,self.calls,self.limit=records,[],limit
    def query(self,start,end,params,timeout):
        self.calls.append((start,end))
        assert (params['logFrom'],params['logTo'])==(start,end)
        low,high=params['eventFrom']*1000,params['eventTo']*1000
        rows=[row for log_time,row in self.records if start<=log_time<end and low<=int(row['timestamp'])<high]
        return {'progress':'Complete','rows':rows[:self.limit]}


class CollectionTimeTests(unittest.TestCase):
    def test_budget_resume_keeps_saved_parts_and_matches_fresh_compute(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)/'resume';out.mkdir();s=fixture(out);start=s['start']
            delayed=delivery(s,eid='delayed');delayed['timestamp']=str((start+3600)*1000-500)
            records=[(start+1,delivery(s)),(start+3600.5,delayed)]
            with self.assertRaisesRegex(ReportError,'REQUESTS_BUDGET'):
                Collector(s,out,'fetch',TwoClockClient(records),resource_policy=dict(s['budget'],requests=1)).run()
            m=load_json(out/'fetch.checkpoints/manifest.json');part=out/'fetch.checkpoints'/m['pieces'][0]['file'];saved=part.read_bytes()
            client=TwoClockClient(records);run_compute(s,out,client=client)
            self.assertEqual(part.read_bytes(),saved);self.assertNotIn((start,start+3600),client.calls)
            fresh=Path(tmp)/'fresh';fresh.mkdir();fresh_scope=fixture(fresh);run_compute(fresh_scope,fresh,client=TwoClockClient(records))
            self.assertEqual(load_json(out/'kpi.json')['summary'],load_json(fresh/'kpi.json')['summary'])
            self.assertEqual(load_json(out/'kpi.json')['stats']['eventsUnique'],2)

    def test_hour_boundary_does_not_drop_delayed_or_ahead_events(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp);s=fixture(out);start=s['start']
            delayed=delivery(s,eid='delayed');delayed['timestamp']=str((start+3600)*1000-500)
            ahead=delivery(s,eid='ahead');ahead['timestamp']=str((start+3600)*1000+500)
            client=TwoClockClient([(start+3600.5,delayed),(start+3599.5,ahead)])
            result=run_compute(s,out,client=client)
            self.assertEqual(result['events'],2)
            self.assertEqual(sum(len(p) for p in iter_pieces(out)),2)

    def test_recursive_split_keeps_global_event_window_and_half_open_bounds(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp);s=fixture(out);start=s['start']
            records=[]
            for i,(log_delta,event_delta) in enumerate([(800,1801),(1000,1799),(1800,1798),(2000,1),(3599.5,3600.5),(3600,3599.5)]):
                row=delivery(s,eid='fixture-'+str(i));row['timestamp']=str(int((start+event_delta)*1000));records.append((start+log_delta,row))
            outside=delivery(s,eid='out-of-scope');outside['timestamp']=str(s['end']*1000)
            client=TwoClockClient(records+[(start+50,outside)],limit=3)
            Collector(s,out,'fetch',client,page_limit=3).run()
            rows=[r for part in iter_pieces(out,normalized=False) for r in part]
            self.assertEqual(len(rows),6);self.assertEqual(len({r['b_event_id'] for r in rows}),6)
            self.assertGreater(load_json(out/'fetch.checkpoints/manifest.json')['splits'],0)

    def test_fixed_log_window_does_not_pretend_to_cover_arrivals_after_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp);s=fixture(out)
            client=TwoClockClient([(s['end']+1,delivery(s))])
            Collector(s,out,'fetch',client).run()
            m=load_json(out/'fetch.checkpoints/manifest.json')
            self.assertEqual(m['usage']['rows'],0)
            self.assertEqual(m['timeCoverage']['logRange'],[s['start'],s['end']])
            self.assertFalse(m['timeCoverage']['lateArrivalsOutsideLogRangeCovered'])

    def test_old_completed_manifest_and_cached_kpi_are_not_reused(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp);s=fixture(out);run_compute(s,out,client=TwoClockClient([(s['start']+1,delivery(s))]))
            p=out/'fetch.checkpoints/manifest.json';m=load_json(p);m.pop('timePolicy');atomic_json(p,m)
            before=p.read_bytes()
            with self.assertRaisesRegex(ReportError,'COLLECTION_TIME_POLICY_CHANGED'):Collector(s,out,'fetch',TwoClockClient([])).run()
            with self.assertRaisesRegex(ReportError,'COLLECTION_TIME_POLICY_CHANGED'):run_compute(s,out)
            with self.assertRaisesRegex(ReportError,'COLLECTION_TIME_POLICY_CHANGED'):list(iter_pieces(out))
            self.assertEqual(p.read_bytes(),before)

    def test_orphaned_old_part_cannot_be_accepted_under_new_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp);s=fixture(out);Collector(s,out,'fetch',TwoClockClient([])).run()
            manifest=out/'fetch.checkpoints/manifest.json';part=out/'fetch.checkpoints'/load_json(manifest)['pieces'][0]['file']
            value=load_json(part);value.pop('timePolicy');atomic_json(part,value);manifest.unlink()
            with self.assertRaisesRegex(ReportError,'COLLECTION_TIME_POLICY_CHANGED'):Collector(s,out,'fetch',TwoClockClient([])).run()
