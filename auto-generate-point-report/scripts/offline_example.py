"""生成完整合成协议样例，不含生产数据、用户路径或外部仓库依赖。"""
import argparse
import hashlib
import json
import sqlite3
from pathlib import Path
from tracking_tasks import render,scope_context
from report_context import ARTIFACTS
from contracts import version,CONTRACT


def generate(out,delivery_mode="implementation",scenario='ready'):
    from output_layout import work_dir
    out=work_dir(out);out.mkdir(parents=True,exist_ok=True)
    if any(out.iterdir()):
        raise ValueError('示例目录必须为空，避免覆盖已有报告')
    def write(name,value):
        (out/name).write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')
    from run_request import initialize,digest
    request=initialize(out,'report-only' if delivery_mode=='report' else 'full','Synthetic explicit report-only' if delivery_mode=='report' else 'Synthetic full delivery')
    fingerprint='synthetic-example-not-production'
    write('scope.snapshot.json',{'fingerprint':fingerprint,'scope':{'nodeKeys':['sample_order'],'env':'synthetic'}})
    write('evidence.json',{'synthetic':True,'actions':[{'actionKey':'["sample_order","delete"]','rootCauses':[{'apiCode':'RULE_STATE','message':'当前状态不允许删除','count':2}], 'docRetry':{'p50':1}}]})
    write('kpi.json',{'synthetic':True,'note':'不是生产计算结果，不能通过生产完整性门禁'})
    write('quality.json',{'synthetic':True,'complete':False,'note':'只用于离线协议演示'})
    db=sqlite3.connect(out/'evidence.sqlite')
    db.executescript('create table events(key text primary key,ts integer,code text,result text);create table links(event_key text,doc text);')
    db.executemany('insert into events values (?,?,?,?)',[('sample-view',1,'detail_view',''),('sample-fail',2,'delete','fail'),('sample-other',3,'delete','fail'),('sample-save',4,'save','success')])
    db.executemany('insert into links values (?,?)',[('sample-view','sample-doc-a'),('sample-fail','sample-doc-a'),('sample-other','sample-doc-b')]);db.commit();db.close()
    source=out/'sample-business';source.mkdir();code='def emit_save(response):\n    return {"event_code": "save", "action_result": "success"}\n';(source/'page.py').write_text(code)
    evidence={'file':'evidence.json','pointer':'/actions/0/rootCauses/0/count'}
    proof={'format':'raw-tracker-events-v1','acquisition':'synthetic-fixture','source':'synthetic raw events, not production','records':[{'event_id':'sample-fail','event_code':'delete','biz':{'action_result':'fail'}},{'event_id':'sample-save','event_code':'save','biz':{'action_result':'success'}}]}
    proof_dir=out/'audit-evidence';proof_dir.mkdir();proof_path=proof_dir/'raw.json';proof_path.write_text(json.dumps(proof))
    proof_ref={'path':'audit-evidence/raw.json','sha256':hashlib.sha256(proof_path.read_bytes()).hexdigest()}
    acceptance={'basis':{'status':'proposal','explanation':'Synthetic proposal, no claimed production efficacy'},'functional':['草稿可删除，其他状态不可删除'],'metric':'状态拒绝','denominator':'删除请求','window':'合成示例，无线上效果','successCriterion':'通过用例且合法操作正常','guardrails':['不关闭所有删除入口']}
    base={'goal':'减少可预判的无效操作','decisionBasis':'合成规则与代码证据，不可推广生产','evidence':[evidence],'action':'增加明确的状态判断','ownerRole':'示例前端','acceptance':acceptance,'status':'proposed'}
    business=dict(base,id='B-state',kind='business',title='先检查状态',impact={'unit':'合成拒绝事件','terms':[evidence],'limitation':'不是生产业务影响'})
    data=dict(base,id='D-link',kind='data',title='关联结果',unlocksDecision='判断失败后是否恢复',implementationTaskIds=['T-link'],trackingSpec={x:'合成示例中的明确规格' for x in ('question','gap','changeType','trigger','fields','linkage','proof')})
    business['assessment']={'state':'confirmed','basis':'raw-events','eventCodes':['delete'],'eventKeys':['sample-fail'],'proof':proof_ref}
    data['assessment']={'state':'confirmed','basis':'raw-events','eventCodes':['save'],'eventKeys':['sample-save'],'missingFields':['order_fid'],'proof':proof_ref}
    plan={'requestDigest':digest(request),'schemaVersion':version('actions'),'deliveryMode':delivery_mode,'codeReview':delivery_mode=='implementation','fingerprint':fingerprint,'goals':[base['goal']],
      'resultSources':[{'source':'合成测试夹具','status':'available','limitation':'不是权威生产状态'}],
      'previousActions':{'status':'none','evidence':'首次合成示例','items':[]},'items':[business,data],
      'focus':{'status':'actionable','headline':'先检查单据状态','judgment':'合成规则可前置','scope':'仅合成样例','primaryActionId':'B-state','priorityReason':'规则明确可验收','alternatives':[],'trackingPriorityId':'D-link'},
      'story':{'status':'available','actionId':'B-state','actionCode':'delete','documentKey':'sample-doc-a','eventKeys':['sample-view','sample-fail'],'selection':'typical','populationMedian':{'file':'evidence.json','pointer':'/actions/0/docRetry/p50'},'representativeness':'异常次数与合成中位数一致','limits':'不是用户真实行为'}}
    plan['decision']={'actionId':'B-state','request':'安排示例前端补齐状态检查','rationale':'规则可提前识别，合法操作仍须保留','cannotConclude':'不能判断生产办理结果','ownerRole':'示例业务负责人'}
    plan['story']['outcome']={'status':'not-observed','explanation':'合成窗口内未见同动作后续成功，不等于单据永久失败'}
    data['analysisGain']={'scope':'event-outcome','dependencies':[],'before':'只知道发生拒绝','after':'能关联失败后的同动作成功','decision':'决定哪些阻力需要优先处理；最终状态仍须核实'}
    write('actions.json',plan)
    file_hash=hashlib.sha256(code.encode()).hexdigest()
    write('repository-discovery.json',{'schemaVersion':version('repositoryDiscovery'),'nodeKey':'sample_order','expectedPlatforms':['pc'],'candidates':[{'id':'fixture','path':str(source.resolve())}], 'status':'found','limited':False})
    write('repository-selection.json',{'schemaVersion':version('repositorySelection'),'nodeKey':'sample_order','discoveryDigest':hashlib.sha256((out/'repository-discovery.json').read_bytes()).hexdigest(),
      'platforms':[{'platform':'pc','status':'confirmed','repositories':[{'candidateId':'fixture','evidence':[{'file':'page.py','kind':'tracking','symbol':'emit_save','sha256':file_hash},{'file':'page.py','kind':'business','symbol':'return','sha256':file_hash}]}],'reason':'Synthetic source only, not a production repository'}]})
    task={'id':'T-link','actionId':'D-link','status':'ready','goal':'仅演示结果关联的实施规格','evidence':[evidence],
      'target':{'repoName':'sample-business','rootHint':str(source.resolve()),'commit':'synthetic-fixture','files':[{'path':'page.py','symbol':'emit_save','sha256':hashlib.sha256(code.encode()).hexdigest()}]},'blockers':[],
      'eventContract':{'mode':'reuse','nodeKey':'sample_order','platform':'pc','eventCode':'save','eventVersion':'example-1','wrapper':'示例采集封装','trigger':'返回成功后','relation':'同次动作与单据关联','fields':[{'name':'order_fid','type':'string','source':'合成 response.data.fid','when':'业务成功','missing':'不伪造'}],'results':['成功、失败与异常均保留业务行为']},
      'implementation':{'steps':['在示例封装中补入结果 fid'],'preserve':['业务返回不变'],'outOfScope':['不实施生产代码']},
      'verification':{'cases':[{'given':'合成成功响应','when':'保存返回','then':'一个事件含对应 fid'}],'commands':['只在合成环境验证'],'reporting':['diff 和载荷断言']}}
    acceptance_dir=out/'acceptance';acceptance_dir.mkdir()
    harness=acceptance_dir/'verify_save.py'
    harness.write_text("import importlib.util,sys\nspec=importlib.util.spec_from_file_location('candidate',sys.argv[1])\nmodule=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)\nevent=module.emit_save({'code':0,'data':{'fid':'Q-case'}})\nassert event['event_code']=='save'\nassert event['order_fid']=='Q-case', '缺少结果单据标识'\nprint('载荷断言通过；仅合成示例')\n",encoding='utf-8')
    task['verification']['payloadExamples']=[{'name':'合成新增成功','before':{'event_code':'save','action_result':'success'},'after':{'event_code':'save','action_result':'success','order_fid':'Q-case'},'expectedEventCount':1,'assertions':['不增加第二个事件','单据标识来自响应，不改业务结果']}]
    task['verification']['automation']={'status':'provided','files':[{'path':'acceptance/verify_save.py','sha256':hashlib.sha256(harness.read_bytes()).hexdigest()}],
      'command':'python3 acceptance/verify_save.py sample-business/page.py','expectedBefore':'缺少 order_fid，验收应失败','expectedAfter':'对实际候选 emit_save 输出断言通过；仍不是生产验证'}
    pack={'context':scope_context(out),'schemaVersion':version('trackingTasks'),'fingerprint':fingerprint,'tasks':[task]};write('tracking-tasks.json',pack)
    (out/'AI-补点任务.md').write_text(render(pack),encoding='utf-8')
    for name,sections in ARTIFACTS.items():
        (out/name).write_text('# 合成协议示例\n\n'+'\n\n'.join('## '+s+'\n\n仅合成证据，按业务执行规范替换为本次实际依据。' for s in sections),encoding='utf-8')
    (out/'report.md').write_text('''# 合成示例：先检查单据状态

## 本期重点

本期建议：安排示例前端补齐状态检查。规则可提前识别；目前不能判断生产办理结果。

## 真实单据经过

合成单据查看详情后删除被拒绝；窗口内未见同动作后续成功，不能据此认定永久失败。其异常次数与合成中位数一致。

## 本期行动

示例前端增加状态判断，同时验证合法操作可用。本例没有其他业务候选，不凑数量。

## 最值得补的埋点

现在只知道发生拒绝；补齐后可关联同动作是否恢复，支持确定优先处理的阻力；[AI 交接任务](AI-补点任务.md) 仅为协议示例。

## 上期进展与待查事项

无真实实施或收益数据。

## 证据与口径

全部为合成样例，不能替代生产 check/report-check。
[行动底稿](actions.json) · [业务模型](business-model.md) · [审计](tracking-audit.md)
''',encoding='utf-8')
    write('validation.json',{'schemaVersion':version('validation'),'dataMode':'synthetic',
      'checks':[{'name':'合成夹具生成','status':'passed','evidence':'offline_example.py 在空目录生成的产物'}],
      'editorialReview':{'priority':'合成规则明确，只是格式例子','case':'SQLite 合成记录，不能当真实用户','tracking':'展示完整规格，不代表生产可实施','readability':'只演示结构，不是独立读者测试'},
      'corrections':[],'limitations':['未验证生产数据或模型判断，不得声称跨模型同效']})
    if delivery_mode=='report':
        import shutil
        data.pop('trackingSpec',None);data.pop('implementationTaskIds',None)
        write('actions.json',plan)
        for name in ('tracking-tasks.json','AI-补点任务.md','tracking-audit.md','repository-discovery.json','repository-selection.json'):
            (out/name).unlink()
        shutil.rmtree(source);shutil.rmtree(acceptance_dir)
        report=out/'report.md';report.write_text(report.read_text().replace('[AI 交接任务](AI-补点任务.md)','本模式仅给补点方向，不生成实施包').replace(' · [审计](tracking-audit.md)',''),encoding='utf-8')
    if scenario=='insufficient-evidence':
        if delivery_mode!='implementation':raise ValueError('Insufficient-evidence handoff requires full delivery')
        plan['codeReview']=False
        verification=dict(business,id='V-check',kind='verification',title='先核对一次保存的业务结果与原始上报',question='真实保存是否发生，原始载荷与投影是否一致？',source='已发生操作的业务记录、原始上报、当前查询投影',passDecision='确认缺口后补点',failDecision='已有字段则修正查询或保持现状')
        verification.pop('impact',None)
        verification['assessment']={'state':'unverified','basis':'observation','eventCodes':[],'eventKeys':[],'question':'对照一次真实保存的业务结果、原始载荷与查询投影，先确认缺口在哪里。'}
        data['assessment']={'state':'unverified','basis':'observation','eventCodes':['save'],'eventKeys':[],'question':'尚无保存样本与当前源码，先核实保存是否发生、已有字段与采集封装。'}
        data['analysisGain'].update(before='目前只知道有页面浏览',after='确认契约并补齐后，才能分析已观测操作结果',decision='先核实再决定是否修改埋点')
        plan['items']=[verification,data];plan['focus'].update(primaryActionId='V-check',headline='先核实处理结果是否可观测',judgment='尚未证实客户端漏报；不据浏览量改入口',priorityReason='缺少目标动作、源码和原始载荷证据')
        plan['decision'].update(actionId='V-check',request='先核对一次真实操作，不先改入口或盲目补字段',rationale='当前信息无法区分未操作、投影未取回或采集缺失',cannotConclude='不能评价推广、入口或业务处理效果')
        plan['story']={'status':'unavailable','reason':'没有可核实的目标操作案例','outcome':{'status':'unknown','explanation':'不编造操作结局'}}
        write('actions.json',plan)
        pack['tasks']=[{'id':'T-link','actionId':'D-link','status':'blocked','goal':'先确认保存链路的观测缺口','evidence':[evidence],
          'target':{'repoName':'未定位的目标业务仓库','rootHint':'待在已知代码根目录核实'},
          'blockers':[{'question':'保存是否发生、源代码与字段契约是什么？','evidenceNeeded':'一次已确认业务操作、对应原始报文和目标页面实现；不能拿页面浏览字段证明保存缺报'}]}]
        write('tracking-tasks.json',pack);(out/'AI-补点任务.md').write_text(render(pack),encoding='utf-8')
        write('repository-discovery.json',{'schemaVersion':version('repositoryDiscovery'),'nodeKey':'sample_order','expectedPlatforms':['pc'],'candidates':[],'status':'not-found','limited':True,'searchedRoots':[],'errors':['合成受限场景；未声明实际生产代码已不可得']})
        write('repository-selection.json',{'schemaVersion':version('repositorySelection'),'nodeKey':'sample_order','discoveryDigest':hashlib.sha256((out/'repository-discovery.json').read_bytes()).hexdigest(),
          'platforms':[{'platform':'pc','status':'unavailable','repositories':[],'reason':'仅合成受限场景，没有伪造可执行代码位置'}]})
        report=out/'report.md';report.write_text(report.read_text().replace('合成示例：先检查单据状态','合成受限示例：先核实观测能力').replace('合成单据查看详情后删除被拒绝；窗口内未见同动作后续成功，不能据此认定永久失败。其异常次数与合成中位数一致。','本示例没有可靠的目标操作案例，不能把浏览记录当作真实处理过程。').replace('现在只知道发生拒绝；补齐后可关联同动作是否恢复，支持确定优先处理的阻力；','目前只确认存在观测盲区；先核实来源再决定是否补点；'))
    from render_decisions import render as render_decisions
    report=out/'report.md';report.write_text(render_decisions(report.read_text(),plan),encoding='utf-8')
    from delivery_index import render_index
    (out/'交付入口.md').write_text(render_index(out),encoding='utf-8')
    from output_layout import publish
    publish(out)
    return out


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--out',required=True);parser.add_argument('--mode',choices=tuple(CONTRACT['modes']),default='implementation');parser.add_argument('--scenario',choices=('ready','insufficient-evidence'),default='ready');args=parser.parse_args()
    try:
        from output_layout import LAYOUT
        print(generate(args.out,args.mode,args.scenario).parent/LAYOUT['report'])
    except (ValueError,OSError) as exc:parser.exit(1,str(exc)+'\n')


if __name__=='__main__':main()
