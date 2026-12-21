"""行动方案必须绑定正确范围、可解析证据及验收；不强凑业务发现。"""
import copy
import hashlib
import json
import sys
import tempfile
import sqlite3
import unittest
from pathlib import Path
from types import SimpleNamespace
sys.path.append(str(Path(__file__).resolve().parents[1] / 'scripts'))
from report_context import ARTIFACTS, action_violations, context_violations


def plan():
    return {'schemaVersion': __import__('contracts').version('actions'),'deliveryMode':'implementation','codeReview':True, 'fingerprint': 'scope-one', 'goals': ['减少无效尝试'],
            'resultSources': [{'source': '业务接口定义', 'status': 'definition-only', 'limitation': '未获取历史结果'}],
            'previousActions': {'status': 'none', 'evidence': '首次运行','items':[]},
            'focus': {'status': 'actionable', 'headline': '先修状态入口', 'judgment': '当前入口缺守卫', 'scope': '当前源码，线上版本未知',
                      'primaryActionId': 'B-one', 'priorityReason': '规则和对象已确认', 'alternatives': [], 'trackingPriorityId': None, 'noTrackingReason': '本例无补点'},
            'story': {'status': 'unavailable', 'reason': '尚无可靠单据样本','outcome':{'status':'unknown','explanation':'缺结果证据'}},
            'decision':{'actionId':'B-one','request':'安排状态检查','rationale':'规则明确','cannotConclude':'最终结局未知','ownerRole':'前端'},
            'items': [{'id': 'B-one', 'kind': 'business', 'goal': '减少无效尝试', 'title': '状态守卫',
                       'decisionBasis': '当前代码缺少状态条件；线上版本未知', 'evidence': [{'file': 'evidence.json', 'pointer': '/count'}],
                       'impact': {'unit': '失败尝试', 'terms': [{'file': 'evidence.json', 'pointer': '/count'}], 'limitation': '不代表失败单据'},
                       'action': '增加状态检查', 'ownerRole': '前端', 'status': 'proposed',
                       'acceptance': {'functional': ['合法状态正常执行', '非法状态被阻止'], 'metric': '状态拒绝率', 'denominator': '删除请求',
                                      'window': '核实版本后的完整窗口', 'successCriterion': '同口径下降且正常删除不受阻', 'guardrails': ['合法删除仍可用']}}]}


class ContextTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name)/'.work';self.out.mkdir()
        (self.out/'scope.snapshot.json').write_text(json.dumps({'fingerprint': 'scope-one','scope':{'nodeKeys':['node'],'env':'synthetic'}}))
        (self.out/'evidence.json').write_text(json.dumps({'count': 9, 'notCount': True}))

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, value):
        from run_request import initialize,digest
        request=initialize(self.out,'full')
        value['requestDigest']=digest(request)
        source=self.out/'proof.json';source.write_text(json.dumps({'format':'business-records-v1','source':'synthetic verified business record','records':[{'rule':'state check'}]}))
        for item in value['items']:
            item.setdefault('assessment',{'state':'confirmed','basis':'business-records','eventCodes':[],'eventKeys':[],'proof':{'path':'proof.json','sha256':hashlib.sha256(source.read_bytes()).hexdigest()}})
            item['acceptance'].setdefault('basis',{'status':'proposal','explanation':'synthetic target'})
            if item['kind']=='data' and 'analysisGain' in item:item['analysisGain'].update(scope='event-outcome',dependencies=[])
        (self.out/'actions.json').write_text(json.dumps(value))
        if not any(item['kind']=='data' for item in value['items']):
            from tracking_tasks import write_handoff
            write_handoff(self.out)

    def test_rejects_stale_or_unresolvable_evidence(self):
        for mutate in (lambda v: v.update(fingerprint='old-scope'),
                       lambda v: v['items'][0]['evidence'][0].update(pointer='/missing'),
                       lambda v: v['items'][0]['evidence'][0].update(file='../secret.json'),
                       lambda v: v['items'][0]['impact']['terms'][0].update(pointer='/notCount')):
            v=plan(); mutate(v); self.write(v)
            self.assertTrue(action_violations(self.out))

    def test_verification_requires_both_decision_branches(self):
        v=plan(); item=v['items'][0]; item.update(kind='verification', question='是否并发变更',source='历史状态记录',passDecision='刷新状态')
        v['focus'].update(status='no-action',primaryActionId=None);v['decision']['actionId']=None
        self.write(v); self.assertTrue(action_violations(self.out))
        item['failDecision']='检查入口条件'; self.write(v); self.assertFalse(action_violations(self.out))

    def test_missing_acceptance_rejected(self):
        v=plan(); v['items'][0]['acceptance'].pop('guardrails');self.write(v)
        self.assertTrue(action_violations(self.out))

    def test_tracking_advice_requires_handoff_spec(self):
        v=plan();item=v['items'][0];item.update(kind='data',unlocksDecision='判断最终恢复')
        v['focus'].update(status='no-action',primaryActionId=None,trackingPriorityId='B-one');v['decision']['actionId']=None
        self.write(v);self.assertTrue(action_violations(self.out))
        item['analysisGain']={'before':'关联不足','after':'恢复可查','decision':'定位阻力'}
        item['trackingSpec']={key:'具体规格' for key in ('question','gap','changeType','trigger','fields','linkage','proof')}
        from tracking_tasks import render
        item['implementationTaskIds']=['T-one']
        pack={'schemaVersion':__import__('contracts').version('trackingTasks'),'fingerprint':v['fingerprint'],'tasks':[{'id':'T-one','actionId':'B-one','status':'blocked','goal':'补关联',
              'evidence':item['evidence'],'target':{'repoName':'fixture','rootHint':str(self.out)},
              'blockers':[{'question':'采集入口在哪里','evidenceNeeded':'部署源码'}]}]}
        from tracking_tasks import scope_context
        pack['context']=scope_context(self.out)
        (self.out/'tracking-tasks.json').write_text(json.dumps(pack))
        (self.out/'AI-补点任务.md').write_text(render(pack))
        self.write(v);self.assertFalse(action_violations(self.out))

    def story_plan(self):
        v=plan()
        (self.out/'evidence.json').write_text(json.dumps({'count': 9, 'actions':[{'actionKey':'["type","delete"]','docRetry':{'p50':1}}]}))
        db=sqlite3.connect(self.out/'evidence.sqlite')
        db.executescript("create table events(key text,ts int,code text,result text);create table links(event_key text,doc text);")
        db.executemany('insert into events values (?,?,?,?)',[('view',1,'detail_view',''),('fail',2,'delete','fail'),('extreme1',3,'delete','fail'),('extreme2',4,'delete','fail')])
        db.executemany('insert into links values (?,?)',[('view','doc'),('fail','doc'),('extreme1','extreme'),('extreme2','extreme')]);db.commit();db.close()
        v['story']={'status':'available','actionId':'B-one','documentKey':'doc','actionCode':'delete','eventKeys':['view','fail'],'selection':'typical',
                    'populationMedian':{'file':'evidence.json','pointer':'/actions/0/docRetry/p50'},'representativeness':'异常次数为中位数','limits':'不证明群体结局','outcome':{'status':'not-observed','explanation':'未见成功不是永久失败'}}
        return v

    def test_real_case_passes_but_fabricated_or_reordered_case_fails(self):
        v=self.story_plan();self.write(v);self.assertFalse(action_violations(self.out))
        for mutate in (lambda x:x['story'].update(eventKeys=['fail','view']),
                       lambda x:x['story'].update(documentKey='other'),
                       lambda x:x['story'].update(eventKeys=['fake']),
                       lambda x:x['story'].update(documentKey='extreme',eventKeys=['extreme1','extreme2'])):
            bad=copy.deepcopy(v);mutate(bad);self.write(bad);self.assertTrue(action_violations(self.out))

    def test_priority_cannot_point_to_data_or_ignore_other_business_actions(self):
        v=plan();v['focus']['primaryActionId']='missing';self.write(v);self.assertTrue(action_violations(self.out))
        v=plan();other=copy.deepcopy(v['items'][0]);other['id']='B-two';v['items'].append(other)
        self.write(v);self.assertTrue(action_violations(self.out))
        v['focus']['alternatives']=[{'actionId':'B-two','reason':'影响待验证，次于明确状态规则'}];self.write(v);self.assertFalse(action_violations(self.out))

    def test_no_findings_allowed_and_shared_gate_kept(self):
        v=plan();v['items']=[];v['focus'].update(status='no-action',primaryActionId=None);v['decision']['actionId']=None;self.write(v);self.assertTrue(action_violations(self.out))
        v['noActionReason']='缺少历史状态记录，先补最小证据';self.write(v)
        for name, sections in ARTIFACTS.items():
            (self.out/name).write_text('\n'.join('## '+s+'\n范围受限，未核实。' for s in sections))
        discovery={'schemaVersion':1,'nodeKey':'node','expectedPlatforms':['pc'],'candidates':[]}
        (self.out/'repository-discovery.json').write_text(json.dumps(discovery))
        (self.out/'repository-selection.json').write_text(json.dumps({'schemaVersion':1,'nodeKey':'node',
         'discoveryDigest':hashlib.sha256((self.out/'repository-discovery.json').read_bytes()).hexdigest(),
         'platforms':[{'platform':'pc','status':'unavailable','repositories':[],'reason':'本测试无业务仓库'}]}))
        self.assertFalse(context_violations(self.out))
        from report_context import action_structure
        self.assertTrue(action_structure('## 旧结构'))
