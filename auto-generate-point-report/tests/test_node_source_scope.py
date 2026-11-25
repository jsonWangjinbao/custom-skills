"""节点标识决定业务范围；合成测试不查询生产日志。"""
import copy,io,json,os,runpy,subprocess,sys,tempfile,unittest
from pathlib import Path
from collections import Counter
from contextlib import redirect_stdout
from unittest.mock import patch
from test_report import BOARD_PROJECT
from test_config import dictionary
from report_core import SOURCE_POLICY,ReportError,atomic_json,build_scope,normalize_scope,validate_configured_scope,expected_compute_scope
from report_collect import rows_request
from report_analyze import normalize_row
SKILL=Path(__file__).resolve().parents[1]
sys.path.append(str(SKILL/'scripts'))
from source_guard import inspect_capabilities,require_scope_policy

def fixture():
 d=dictionary();d['apps']=[]
 for profile in d['nodes'][0]['platforms'].values():
  profile['appNames']=[]
  for page in profile['pages']:page['pagePath']='fixture/index.tsx'
 return d

def scope(d=None):
 return normalize_scope(build_scope(d or fixture(),'SCM','delivery_note','近三天','prod',now=1794542400,source_policy=SOURCE_POLICY),now=1794542400)

class NodeKeyScopeTests(unittest.TestCase):
 def test_no_application_bindings_or_global_apps_are_required(self):
  d=fixture();s=scope(d);validate_configured_scope(s,d)
  self.assertNotIn('appName',s);self.assertNotIn('nodeApps',s)
  self.assertNotIn('app',expected_compute_scope(s));self.assertNotIn('client_platform',s['fields'])
 def test_rows_request_uses_exact_type_without_apps_platform_or_topic(self):
  s=scope();params=rows_request(s,s['start'],s['start']+3600)
  self.assertEqual(params['nodeKey'],'delivery_note')
  self.assertFalse({'appName','appNames','topic','topics','platform','sls'}&set(params))
 def test_unregistered_event_and_unknown_app_platform_stay_in_node(self):
  s=scope();r={'timestamp':(s['start']+1)*1000,'env':'prod','app_name':'ANY-APP','topic':'ANY-TOPIC',
    'event_type':'CLICK','b_order_type':'delivery_note','b_event_code':'unregistered','b_event_id':'SYNTHETIC',
    'b_action_result':'success','b_order_fid':'SYNTHETIC-ORDER'}
  for changes in ({},{'app_name':''},{'source_platform':'desktop'},{'event_type':'PAGE_VIEW'}):
   self.assertIsNotNone(normalize_row(dict(r,**changes),s,Counter(),{}))
  for changes in ({'b_order_type':None},{'b_order_type':'quality_report'},{'env':'test'}):
   self.assertIsNone(normalize_row(dict(r,**changes),s,Counter(),{}))
 def test_cli_scope_does_not_discover_metadata(self):
  ns=runpy.run_path(str(BOARD_PROJECT/'reporting/point_report.py'))
  def forbidden(*a,**kw):raise AssertionError('must not scan metadata')
  with tempfile.TemporaryDirectory() as tmp:
   out=Path(tmp);atomic_json(out/'dictionary.json',fixture())
   args=['scope','--dictionary',str(out/'dictionary.json'),'--app','SCM','--node','delivery_note','--range','近三天','--env','prod','--now','1794542400','--out',str(out/'scope.json'),'--source-policy',SOURCE_POLICY]
   with patch.dict(ns['main'].__globals__,{'read_apps':forbidden}),redirect_stdout(io.StringIO()):self.assertEqual(ns['main'](args),0)
   self.assertEqual(json.loads((out/'scope.json').read_text())['sourcePolicy'],SOURCE_POLICY)
 def test_frozen_node_and_fingerprint_cannot_be_changed(self):
  d=fixture();s=scope(d);d['nodes'][0]['name']='changed'
  with self.assertRaisesRegex(ReportError,'CONFIG_FINGERPRINT_MISMATCH'):validate_configured_scope(s,d)
  s['nodeKeys']=['missing']
  with self.assertRaisesRegex(ReportError,'REPORT_CONFIG_SCOPE_MISMATCH'):validate_configured_scope(s,d)
 def test_python_dictionary_roundtrips_through_actual_ts_adapter(self):
  d=fixture();payload=json.dumps({'dictionary':d,'scope':expected_compute_scope(scope(d))})
  code='''const {readFileSync}=require('node:fs');const {assertConfiguredReportScope,reportConfigToTracking}=require('./analyzer.cjs');const input=JSON.parse(readFileSync(0,'utf8'));reportConfigToTracking(input.dictionary);assertConfiguredReportScope(input.dictionary,input.scope);console.log('OK');'''
  r=subprocess.run(['node','-e',code],cwd=BOARD_PROJECT,input=payload,capture_output=True,text=True,timeout=15)
  self.assertEqual(r.returncode,0,r.stderr)
 def test_old_binding_based_policy_is_not_silently_reused(self):
  with self.assertRaisesRegex(ValueError,'CONFIGURED_NODE_SCOPE_REQUIRED'):require_scope_policy({'sourcePolicy':'configured-node-v1','nodeKeys':['delivery_note']})
  caps=inspect_capabilities(BOARD_PROJECT);self.assertFalse(caps['applicationBindingRequired'])
  self.assertEqual(caps['eventDedupePolicy'],'semantic-app-v1')
