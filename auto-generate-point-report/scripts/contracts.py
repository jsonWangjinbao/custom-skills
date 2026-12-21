"""协议的唯一机器可读来源；模型说明和模板由同一文件生成。"""
import json
from pathlib import Path
CONTRACT=json.loads((Path(__file__).resolve().parents[1]/'contracts/delivery.json').read_text(encoding='utf-8'))

def version(name):return CONTRACT['versions'][name]
def fields(name):return tuple(CONTRACT['requiredText'][name])
def choices(name):return tuple(CONTRACT['enums'][name])
def lists(name):return tuple(CONTRACT['lists'][name])
def mode(plan):
    value=plan.get('deliveryMode')
    if value not in choices('deliveryMode'):raise ValueError('缺交付模式 report/implementation')
    return value

def code_review(plan):
    if not isinstance(plan.get('codeReview'),bool):raise ValueError('须声明 codeReview 是否已读代码')
    return plan['codeReview']

def required_files(plan):
    result=set(CONTRACT['modes'][mode(plan)]['requiredFiles'])
    if code_review(plan) or (mode(plan)=='implementation' and any(item.get('kind')=='data' for item in plan.get('items',[]))):result.update(CONTRACT['codeReviewFiles'])
    return sorted(result)

def requires_handoff(plan, request):
    return request['intent']=='full' and (
        request['schemaVersion'] >= 2 or any(item.get('kind')=='data' for item in plan.get('items',[]))
    )

def report_template():
    lines=['# {{节点与主判断}}｜{{实际日期范围}}｜{{环境}}','']
    for section,hint in zip(CONTRACT['reportSections'],CONTRACT['sectionGuidance']):lines+=['## '+section,'','{{'+hint+'}}','']
    lines+=['<details>','<summary>技术依据与复核</summary>','','{{仅本轮相关证据，不复制旧报告全文。}}','','</details>','']
    return '\n'.join(lines)

def reference():
    lines=['# 交付协议（自动生成，请修改 contracts/delivery.json）','',f"actions v{version('actions')}；tracking-tasks v{version('trackingTasks')}；validation v{version('validation')}。",'']
    for name,value in CONTRACT['modes'].items():lines += ['## '+name,'',value['description'],'','必需文件：'+ '、'.join(value['requiredFiles'])+'。','']
    layout=CONTRACT['outputLayout']
    lines+=['## 目录分层','',f"默认交付 {layout['report']} 和 {layout['implementationDirectory']}/。运行期间协议文件集中在 {layout['workDirectory']}/，通过最终检查后按交付选项清理。",'']
    lines+=[f"默认 intent={CONTRACT['defaultIntent']}。request.json 固定交付目标，actions.requestDigest 绑定它。有 data 项时，按证据分为 ready 和 blocked。没有 data 项时，实施包说明本期无补点任务及原因。证据规则见 evidence-rules.md。",'']
    lines+=['根对象必需字段：'+', '.join(CONTRACT['rootRequired'])+'。','']
    lines+=['## 字段与枚举','','这些是机器可检查的结构约束；业务语义和反证要求见 actions/focus/artifacts/tracking-tasks。','']
    for name,values in CONTRACT['requiredText'].items():lines += ['- '+name+' 必填文本：'+', '.join(values)]
    lines+=['']
    for name,values in CONTRACT['enums'].items():lines += ['- '+name+'：'+', '.join(values)]
    lines+=['','报告章节：'+' → '.join(CONTRACT['reportSections'])+'。','']
    return '\n'.join(lines)
