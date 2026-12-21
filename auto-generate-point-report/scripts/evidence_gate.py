"""可复核的证据前提检查；不声称能机械证明所有自然语言因果判断。"""
import argparse
import hashlib
import json
from pathlib import Path
import sqlite3
from run_request import load,digest
from output_layout import work_dir
from contracts import choices,requires_handoff

def proof_file(out,proof):
    if not isinstance(proof,dict):raise ValueError('证据引用须是对象')
    relative=Path(proof.get('path',''));path=(out/relative).resolve()
    if not proof.get('path') or relative.is_absolute() or '..' in relative.parts or not path.is_relative_to(out.resolve()) or not path.is_file():raise ValueError('证据文件不存在或越界')
    data=path.read_bytes()
    if hashlib.sha256(data).hexdigest()!=proof.get('sha256'):raise ValueError('证据文件摘要不符')
    value=json.loads(data)
    if not isinstance(value,dict):raise ValueError('证据文件须是对象')
    if not isinstance(value.get('records'),list) or not value['records'] or any(not isinstance(r,dict) for r in value['records']):raise ValueError('证据记录须为非空对象列表')
    return value

def obj(value):return value if isinstance(value,dict) else {}

def evaluate(out,plan=None):
    out=Path(out);errors=[]
    def add(code,detail):errors.append({'code':code,'detail':detail})
    if plan is None:plan=json.loads((out/'actions.json').read_text(encoding='utf-8'))
    if not isinstance(plan,dict) or not isinstance(plan.get('items'),list) or any(not isinstance(i,dict) for i in plan['items']) or not isinstance(plan.get('resultSources'),list) or any(not isinstance(s,dict) for s in plan['resultSources']) or not isinstance(plan.get('focus'),dict):
        return {'complete':False,'violations':[{'code':'INVALID_ACTION_PLAN','detail':'行动、来源或主判断结构无效'}],'decisionStatus':'unverified'}
    request={'intent':'full','schemaVersion':1}
    try:production=json.loads((out/'validation.json').read_text()).get('dataMode')=='production'
    except (OSError,ValueError):production=False
    try:
        request=load(out)
        if digest(request)!=plan.get('requestDigest'):add('DELIVERY_REQUEST_MISMATCH','行动单与固定用户目标不同')
    except (OSError,ValueError,KeyError) as exc:add('DELIVERY_REQUEST_REQUIRED',str(exc))
    intent=request['intent']
    handoff_required=requires_handoff(plan,request)
    if intent=='full' and plan.get('deliveryMode')!='implementation':add('DELIVERY_DOWNGRADED','完整交付不能通过 report 模式跳过实施包')
    if intent=='report-only' and plan.get('deliveryMode')!='report':add('DELIVERY_REQUEST_MISMATCH','用户只要报告，不能自行扩大交付')
    if handoff_required:
        for name in ('tracking-tasks.json','AI-补点任务.md'):
            if not (out/name).is_file():add('HANDOFF_REQUIRED',name)
    for source in plan.get('resultSources',[]):
        if source.get('kind')=='business-records' and source.get('status')=='available':
            try:
                payload=proof_file(out,source.get('proof',{}))
                if payload.get('format')!='business-records-v1' or not payload.get('source') or not payload.get('records'):raise ValueError('没有实际读取业务记录')
            except (OSError,ValueError,TypeError) as exc:add('BUSINESS_SOURCE_PROOF_REQUIRED',str(exc))
    try:pack=json.loads((out/'tracking-tasks.json').read_text(encoding='utf-8'))
    except (OSError,ValueError):pack={'tasks':[]}
    if not isinstance(pack,dict) or not isinstance(pack.get('tasks'),list) or any(not isinstance(t,dict) for t in pack['tasks']):
        add('INVALID_HANDOFF','任务包结构无效');pack={'tasks':[]}
    if handoff_required and not any(item.get('kind')=='data' for item in plan['items']):
        reason=pack.get('noTasksReason')
        if not isinstance(reason,str) or not reason.strip() or reason!=plan['focus'].get('noTrackingReason'):
            add('HANDOFF_EMPTY_REASON_REQUIRED','本期无补点任务的原因须与行动单一致')
    roots=set()
    if plan.get('codeReview'):
        try:
            discovery=json.loads((out/'repository-discovery.json').read_text());selection=json.loads((out/'repository-selection.json').read_text())
            candidates={c['id']:c for c in discovery['candidates']}
            for platform in selection['platforms']:
                if platform['status']=='confirmed':
                    roots.update(str(Path(candidates[r['candidateId']]['path']).resolve()) for r in platform['repositories'])
        except (OSError,ValueError,KeyError,TypeError):pass
    try:
        db=sqlite3.connect((out/'evidence.sqlite').resolve().as_uri()+'?mode=ro',uri=True)
    except sqlite3.Error:db=None
    for item in plan.get('items',[]):
        key=item.get('id','?');assessment=item.get('assessment',{})
        if not isinstance(assessment,dict):assessment={}
        state=assessment.get('state');basis=assessment.get('basis')
        if state not in choices('assessmentState') or basis not in choices('assessmentBasis'):
            add('ACTION_ASSESSMENT_REQUIRED',key)
        if state=='unverified' and not assessment.get('question','').strip():add('VERIFICATION_QUESTION_REQUIRED',key)
        event_keys=assessment.get('eventKeys',[]);codes=assessment.get('eventCodes',[]);rows=[]
        if not isinstance(event_keys,list) or not isinstance(codes,list):add('INVALID_EVENT_EVIDENCE',key);continue
        try:
            for event_key in event_keys:
                row=db.execute('select key,code,result from events where key=?',(event_key,)).fetchone() if db else None
                if not row or row[1] not in codes:raise ValueError('样本不存在或不是目标动作')
                rows.append(row)
        except (ValueError,sqlite3.Error) as exc:add('TARGET_EVENT_EVIDENCE_INVALID',key+':'+str(exc))
        if basis=='source-code':
            if not plan.get('codeReview'):add('CODE_EVIDENCE_REQUIRED',key)
            try:
                anchors=assessment.get('codeEvidence',[])
                if not anchors:raise ValueError('缺源码锚点')
                for anchor in anchors:
                    root=Path(anchor['root']).resolve();relative=Path(anchor['path']);source=(root/relative).resolve()
                    if str(root) not in roots:raise ValueError('源码不在已核实仓库中')
                    if relative.is_absolute() or '..' in relative.parts or not source.is_relative_to(root) or source.suffix not in ('.ts','.tsx','.js','.jsx','.py'):raise ValueError('源码路径越界')
                    content=source.read_bytes()
                    if hashlib.sha256(content).hexdigest()!=anchor['sha256'] or not anchor.get('symbol') or anchor['symbol'] not in content.decode('utf-8'):raise ValueError('源码锚点已变化')
            except (OSError,ValueError,KeyError,TypeError) as exc:add('CODE_EVIDENCE_REQUIRED',key+':'+str(exc))
        if item.get('kind')=='business':
            if state!='confirmed':add('BUSINESS_ACTION_UNCONFIRMED',key)
            if basis=='observation' or (basis=='raw-events' and not any(r[2] in ('success','fail','validate_fail') for r in rows)):
                add('BUSINESS_ACTION_WITHOUT_OPERATION_OR_RULE',key)
        if state=='confirmed' and basis in ('raw-events','business-records'):
            try:
                payload=proof_file(out,assessment.get('proof',{}))
                if not payload.get('source') or not payload.get('records'):raise ValueError('缺来源或原始记录')
                if basis=='business-records' and payload.get('format')!='business-records-v1':raise ValueError('事件记录不能代替业务记录')
                if basis=='raw-events':
                    if payload.get('format')!='raw-tracker-events-v1' or payload.get('acquisition') not in ('sls-original','sdk-capture','synthetic-fixture'):raise ValueError('投影结果不能冒充原始上报证据')
                    if production and payload.get('acquisition')=='synthetic-fixture':raise ValueError('合成例子不能证明生产缺口')
                    if not rows:raise ValueError('没有已观测目标动作样本')
                    if {row[1] for row in rows}!=set(codes):raise ValueError('不能用一个动作的样本确认其他动作的缺口')
                    records=payload['records'];fields=assessment.get('missingFields',[])
                    if item.get('kind')=='data' and set(codes)&{'view','leave','page_view','page_leave'}:raise ValueError('页面浏览样本不能证明处理动作缺报')
                    for row in rows:
                        event_id=row[0]
                        columns={c[1] for c in db.execute('pragma table_info(events)')}
                        if 'data' in columns:
                            stored=db.execute('select data from events where key=?',(row[0],)).fetchone()
                            event_id=json.loads(stored[0]).get('biz',{}).get('event_id') or event_id
                        sample=next((r for r in records if r.get('event_id')==event_id and r.get('event_code')==row[1]),None)
                        if not sample:raise ValueError('原始样本与明细目标动作不一致')
                        if any(sample.get('biz',{}).get(f) not in (None,'') for f in fields):raise ValueError('所称缺失字段实际有值')
            except (OSError,ValueError,TypeError,KeyError) as exc:add('RAW_OR_BUSINESS_PROOF_REQUIRED',key+':'+str(exc))
        if item.get('kind')=='data':
            tasks=[t for t in pack.get('tasks',[]) if t.get('actionId')==key]
            if state!='confirmed' and any(t.get('status')=='ready' for t in tasks):add('UNVERIFIED_TASK_CANNOT_BE_READY',key)
            if state=='confirmed' and basis=='observation':add('PROJECTION_IS_NOT_CLIENT_PROOF',key)
            if basis=='raw-events' and any(t.get('status')=='ready' and obj(t.get('eventContract')).get('eventCode') not in codes for t in tasks):
                add('TASK_EVENT_NOT_PROVEN',key)
            gain=item.get('analysisGain',{})
            if not isinstance(gain,dict):gain={}
            if gain.get('scope') not in ('event-outcome','business-state') or not isinstance(gain.get('dependencies'),list):add('ANALYSIS_GAIN_SCOPE_REQUIRED',key)
            if gain.get('scope')=='business-state' and (not gain.get('dependencies') or not any(s.get('status')=='available' and s.get('kind')=='business-records' for s in plan.get('resultSources',[]))):
                add('BUSINESS_STATE_SOURCE_REQUIRED',key)
        acceptance=item.get('acceptance',{})
        if not isinstance(acceptance,dict):acceptance={}
        target=acceptance.get('basis',{})
        if not isinstance(target,dict):target={}
        if target.get('status') not in choices('acceptanceBasis') or not target.get('explanation'):
            add('ACCEPTANCE_BASIS_REQUIRED',key)
        elif target['status']!='proposal':
            try:
                payload=proof_file(out,target.get('proof',{}))
                if payload.get('format')!='acceptance-basis-v1' or not payload.get('source') or not payload.get('records'):raise ValueError('缺业务确认或契约依据，事件计数不能代替目标依据')
            except (OSError,ValueError,TypeError) as exc:add('ACCEPTANCE_PROOF_REQUIRED',key+':'+str(exc))
    if db:db.close()
    if any(t.get('status')=='ready' for t in pack.get('tasks',[])) and not plan.get('codeReview'):add('READY_TASK_REQUIRES_CODE_REVIEW','未核实代码不能交付 ready')
    for task in pack.get('tasks',[]):
        if task.get('status')=='ready' and str(Path(obj(task.get('target')).get('rootHint') or '').resolve()) not in roots:
            add('READY_TARGET_NOT_VERIFIED',task.get('id','?'))
    primary=next((i for i in plan.get('items',[]) if i.get('id')==plan.get('focus',{}).get('primaryActionId')),None)
    return {'complete':not errors,'violations':errors,'decisionStatus':'unverified' if errors else 'verification-first' if primary and (primary.get('kind')=='verification' or obj(primary.get('assessment')).get('state')=='unverified') else 'actionable' if primary else 'no-action',
            'limitations':['证据前提通过不证明自然语言因果推断或业务收益正确']}

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--out',required=True);a=p.parse_args()
    result=evaluate(work_dir(a.out));print(json.dumps(result,ensure_ascii=False,indent=2));raise SystemExit(0 if result['complete'] else 1)
