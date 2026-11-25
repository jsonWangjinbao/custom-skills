"""从同一行动单生成重点与行动段，避免正文另造优先级或把假设写成实施。"""
import argparse
import json
import re
from pathlib import Path
from output_layout import work_dir

def sections(plan):
    primary=plan['focus'].get('primaryActionId');items=plan['items']
    ordered=sorted(enumerate(items),key=lambda p:(p[1]['id']!=primary,p[0]))
    decision=plan['decision'];focus=plan['focus']
    selected=next((item for item in items if item['id']==primary),None)
    title=selected['title'] if selected else ''
    lead=f"本期先做：{title[1:] if title.startswith('先') else title}。" if selected else '本期没有已证实需要实施的业务改造。'
    focus_text='\n\n'.join((lead,focus['judgment'],'建议：'+decision['request']+' 依据：'+decision['rationale'],'判断边界：'+decision['cannotConclude']))
    actions=[]
    for number,(_,item) in enumerate(ordered,1):
        assessment=item.get('assessment',{});pending=assessment.get('state')!='confirmed'
        label='先核实，暂不实施' if pending else '有依据的行动'
        action=assessment.get('question','待补核实问题') if pending else item['action']
        acceptance=item['acceptance'];proposal=acceptance.get('basis',{}).get('status')=='proposal'
        criterion=acceptance['successCriterion'].rstrip('。；;')
        actions.append(f"{number}. {item['title']}（{item['ownerRole']}；{label}）：{action}\n\n   {'验收建议（目标待确认）' if proposal else '验收依据已记录'}：{criterion}；观察窗口：{acceptance['window']}。")
    return {'本期重点':focus_text,'本期行动':'\n\n'.join(actions) if actions else plan.get('noActionReason','无合格行动')}

def tracking_section(plan):
    item=next((item for item in plan['items'] if item['id']==plan['focus'].get('trackingPriorityId')),None)
    if not item:return plan['focus'].get('noTrackingReason','本期没有已确认的补点事项。')
    assessment=item['assessment'];gain=item['analysisGain']
    if assessment['state']=='unverified':
        return '当前是待核实问题，不能直接实施补点。\n\n先核实：'+assessment['question']+'\n\n核实并完成验收后，才能讨论已观测处理动作的关联与结果；不能只靠补字段推导应处理商品、库存或超期积压。'
    if gain['scope']=='event-outcome':
        after='核实契约并完成验收后，可分析已上报目标动作的关联与结果；业务库存和超期积压需要独立业务数据。'
    else:after='还需接入并核对以下业务来源，才能计算业务状态：'+'、'.join(gain['dependencies'])+'。'
    return '已确认的缺口：'+item['title']+'\n\n现在能知道：'+gain['before']+'\n\n补齐后的边界：'+after+'\n\n用途：'+gain['decision']

def render(text,plan):
    content=sections(plan);content['最值得补的埋点']=tracking_section(plan)
    if plan.get('deliveryMode')=='implementation' and any(item['kind']=='data' for item in plan['items']):
        content['最值得补的埋点']+='\n\n[AI 补点任务：只执行 ready，blocked 先取证](AI-补点任务.md)'
    for heading,body in content.items():
        pattern=r'(?m)^## '+re.escape(heading)+r'\s*\n[\s\S]*?(?=^## |\Z)'
        replacement='## '+heading+'\n\n'+body+'\n\n'
        text,count=re.subn(pattern,lambda m:replacement,text,count=1)
        if count!=1:raise ValueError('缺报告段落 '+heading)
    return text

def check(out,plan):
    text=(Path(out)/'report.md').read_text(encoding='utf-8')
    return text==render(text,plan)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--out',required=True);a=p.parse_args();out=work_dir(a.out)
    plan=json.loads((out/'actions.json').read_text(encoding='utf-8'));path=out/'report.md';path.write_text(render(path.read_text(encoding='utf-8'),plan),encoding='utf-8')
