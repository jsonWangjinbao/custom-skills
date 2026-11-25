import copy
import hashlib
import json
import tempfile
import sys
import unittest
from pathlib import Path
sys.path.append(str(Path(__file__).resolve().parents[1] / "scripts"))
from tracking_tasks import load_tasks, render


class TrackingTasksTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.out=Path(self.tmp.name)
        self.source=self.out/'page.ts';self.source.write_text('function saveOrUpdate() {}')
        self.plan={'fingerprint':'scope','items':[{'id':'D-one','kind':'data','implementationTaskIds':['T-one']}]}
        self.task={'id':'T-one','actionId':'D-one','status':'ready','goal':'保存关联','evidence':[{'file':'evidence.json','pointer':'/n'}],
          'target':{'repoName':'fixture','rootHint':str(self.out),'commit':'fixture-version','files':[{'path':'page.ts','symbol':'saveOrUpdate','sha256':hashlib.sha256(self.source.read_bytes()).hexdigest()}]},
          'blockers':[], 'eventContract':{'mode':'reuse','nodeKey':'node','platform':'pc','eventCode':'save','eventVersion':'1','wrapper':'existing.trackAction','trigger':'请求结果返回后','relation':'原动作只发一次',
          'fields':[{'name':'order_fid','type':'string','source':'成功响应','when':'新增成功','missing':'不伪造'}],'results':['成功、失败、异常保持既有行为']},
          'implementation':{'steps':['修改本地快照'],'preserve':['返回与异常不变'],'outOfScope':['不修改业务接口']},
          'verification':{'cases':[{'given':'新增成功','when':'响应返回','then':'单次事件包含响应 fid'}],'commands':['隔离场景验证，不调用生产'],'reporting':['diff 与事件断言'],'payloadExamples':[{'name':'新增','before':{},'after':{'order_fid':'Q-a'},'expectedEventCount':1,'assertions':['结果关联正确']}],'automation':{'status':'manual-required','reason':'无可用运行环境','procedure':'mock API 捕获载荷与数量','expected':'单个事件且 fid 正确'}}}

    def tearDown(self):
        self.tmp.cleanup()

    def load(self,task=None):
        pack={'schemaVersion':__import__('contracts').version('trackingTasks'),'fingerprint':'scope','tasks':[task or self.task]}
        (self.out/'tracking-tasks.json').write_text(json.dumps(pack))
        return load_tasks(self.out,self.plan,lambda out,ref:1)

    def test_ready_has_self_contained_spec(self):
        pack=self.load();prompt=render(pack)
        self.assertEqual(json.loads(prompt.split('```json\n')[1].split('\n```')[0]),pack)

    def test_stale_source_and_outside_path_rejected(self):
        self.source.write_text('changed')
        with self.assertRaises(ValueError):self.load()
        bad=copy.deepcopy(self.task);bad['target']['files'][0]['path']='../page.ts'
        with self.assertRaises(ValueError):self.load(bad)

    def test_ready_cannot_have_unknown_rule_or_missing_mapping(self):
        for mutate in (lambda x:x.update(blockers=[{'question':'未知','evidenceNeeded':'规则'}]),
                       lambda x:x['eventContract']['fields'][0].pop('source'),
                       lambda x:x['verification']['cases'][0].pop('then')):
            bad=copy.deepcopy(self.task);mutate(bad)
            with self.assertRaises(ValueError):self.load(bad)

    def test_blocked_can_be_delivered_without_fabricating_contract(self):
        bad={k:v for k,v in self.task.items() if k not in ('eventContract','implementation','verification')}
        bad.update(status='blocked',blockers=[{'question':'SDK 入口在哪','evidenceNeeded':'对应线上版本源码'}])
        self.assertEqual(self.load(bad)['tasks'][0]['status'],'blocked')

    def test_every_data_item_must_map_all_tasks(self):
        self.plan['items'][0]['implementationTaskIds']=[]
        with self.assertRaises(ValueError):self.load()
