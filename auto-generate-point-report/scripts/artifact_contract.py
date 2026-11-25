"""决策、案例后续、补点用途和行动结果的交付协议。"""
import sqlite3
from pathlib import Path
from contracts import fields,choices


def text(obj,key):
    if not isinstance(obj.get(key),str) or not obj[key].strip():
        raise ValueError('产物缺字段 '+key)


def validate_artifacts(out,plan,resolve_ref):
    decision=plan.get('decision',{})
    for key in fields('decision'):text(decision,key)
    if decision.get('actionId')!=plan['focus'].get('primaryActionId'):
        raise ValueError('首页决定与主行动不一致')
    story=plan['story'];outcome=story.get('outcome',{})
    text(outcome,'explanation');status=outcome.get('status')
    if status not in choices('storyOutcome'):
        raise ValueError('案例后续状态无效')
    if story['status']!='available':
        if status!='unknown':raise ValueError('无案例不能声称已恢复或未恢复')
    elif status!='unknown':
        db=sqlite3.connect((Path(out)/'evidence.sqlite').resolve().as_uri()+'?mode=ro',uri=True)
        try:
            failures=db.execute("select max(e.ts) from events e join links l on l.event_key=e.key where l.doc=? and e.code=? and e.result in ('fail','validate_fail')",(story['documentKey'],story['actionCode'])).fetchone()[0]
            if failures is None:raise ValueError('案例没有失败，不能评价失败后的恢复')
            successes=db.execute("select e.key from events e join links l on l.event_key=e.key where l.doc=? and e.code=? and e.result='success' and e.ts>?",(story['documentKey'],story['actionCode'],failures)).fetchall()
            if status=='success-after-failure' and (outcome.get('successEventKey') not in story['eventKeys'] or outcome.get('successEventKey') not in {r[0] for r in successes}):
                raise ValueError('案例恢复缺少失败后同动作成功事件')
            if status=='not-observed' and successes:raise ValueError('案例已有后续成功，不能写未见恢复')
        finally:db.close()
    for item in plan['items']:
        if item['kind']=='data':
            gain=item.get('analysisGain',{})
            for key in fields('gain'):text(gain,key)
    previous=plan['previousActions'];records=previous.get('items')
    if not isinstance(records,list):raise ValueError('缺上期行动结果列表')
    if previous['status']=='none' and records:raise ValueError('首次运行不能有上期结果')
    seen=set()
    for record in records:
        for key in fields('previousRecord'):text(record,key)
        if record['id'] in seen:raise ValueError('上期行动重复')
        seen.add(record['id']);state=record.get('state')
        if state not in choices('previousState'):
            raise ValueError('上期行动状态无效')
        if state in ('implemented-awaiting-data','supported','not-supported'):
            text(record,'implementationVersion');sources=record.get('implementationEvidence')
            if not isinstance(sources,list) or not sources:raise ValueError('缺实施证据，不能声称已上线')
            for source in sources:
                
                for key in fields('deploymentEvidence'):text(source,key)
        if state in ('supported','not-supported'):
            refs=record.get('resultEvidence')
            if not isinstance(refs,list) or not refs:raise ValueError('缺结果证据，不能给行动效果定性')
            for ref in refs:resolve_ref(out,ref)
