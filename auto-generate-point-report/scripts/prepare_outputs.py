"""从协议生成待填写骨架；不生成业务结论，不覆盖模型已有产物。"""
import argparse
import json
from pathlib import Path
from output_layout import work_dir
from contracts import CONTRACT,version,fields,report_template

def blank(name):return {key:'' for key in fields(name)}

def prepare(out,delivery_mode=None,review=False):
    out=work_dir(out);scope=json.loads((out/'scope.snapshot.json').read_text(encoding='utf-8'))
    from run_request import load,initialize,digest
    request=load(out) if (out/'request.json').exists() else initialize(out)
    expected='implementation' if request['intent']=='full' else 'report'
    delivery_mode=delivery_mode or expected
    if delivery_mode!=expected:raise ValueError('交付模式与固定目标不一致，不能自行降级')
    if delivery_mode not in CONTRACT['modes']:raise ValueError('未知交付模式')
    review=bool(review)
    for name in ('actions.json','validation.json','report.md','draft-templates.json'):
        if (out/name).exists():raise ValueError('拒绝覆盖已有产物 '+name)
    plan={'requestDigest':digest(request),'schemaVersion':version('actions'),'deliveryMode':delivery_mode,'codeReview':review,'fingerprint':scope['fingerprint'],
      'goals':[],'resultSources':[],'previousActions':{'status':'pending','evidence':'','items':[]},
      'focus':dict(blank('focus'),status='no-action',primaryActionId=None,alternatives=[],trackingPriorityId=None,noTrackingReason=''),
      'decision':dict(blank('decision'),actionId=None),'story':{'status':'unavailable','reason':'','outcome':{'status':'unknown','explanation':''}},'items':[],'noActionReason':''}
    acceptance=dict(blank('acceptance'),functional=[],guardrails=[])
    acceptance['basis']={'status':'proposal','explanation':'目标待业务确认，不用任意阈值证明有效'}
    base=dict(blank('action'),evidence=[],acceptance=acceptance,assessment={'state':'unverified','basis':'observation','eventCodes':[],'eventKeys':[],'question':''})
    templates={'business':dict(base,kind='business',impact={'unit':'','terms':[],'limitation':''}),
       'verification':dict(base,kind='verification',**blank('verificationTask')),
       'data':dict(base,kind='data',**blank('dataTask'),analysisGain=dict(blank('gain'),scope='event-outcome',dependencies=[]))}
    if delivery_mode=='implementation':
        templates['data'].update(trackingSpec=blank('trackingSpec'),implementationTaskIds=[])
        templates['readyTask']=dict(blank('trackingTask'),status='ready',evidence=[],target=dict(blank('target'),commit='',files=[blank('sourceFile')]),blockers=[],
         eventContract=dict(blank('eventContract'),fields=[blank('fieldMapping')],results=[]),implementation={key:[] for key in CONTRACT['lists']['implementation']},
         verification={'cases':[blank('case')],'commands':[],'reporting':[],'payloadExamples':[{'name':'','before':{},'after':{},'expectedEventCount':1,'assertions':[]}],
                       'automation':dict(blank('manual'),status='manual-required')})
        templates['blockedTask']=dict(blank('trackingTask'),status='blocked',evidence=[],target=blank('target'),blockers=[blank('blocker')])
    values={'actions.json':plan,'draft-templates.json':{'notDeliverable':True,'instructions':'仅为待填写骨架，空值必须用本次证据填写；不要把示例当事实。','templates':templates},
      'validation.json':{'schemaVersion':version('validation'),'dataMode':'production','checks':[],'editorialReview':{key:'' for key in fields('validationReview')},'corrections':[],'limitations':[]}}
    for name,value in values.items():(out/name).write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')
    (out/'report.md').write_text(report_template(),encoding='utf-8')
    contexts=CONTRACT['contextSections'] if review or delivery_mode=='implementation' else {'business-model.md':CONTRACT['contextSections']['business-model.md']}
    for name,sections in contexts.items():
        if not (out/name).exists():(out/name).write_text('\n\n'.join('## '+s+'\n\n{{填写本次证据及未知项}}' for s in sections)+'\n',encoding='utf-8')
    return {'deliveryMode':delivery_mode,'codeReview':review,'draftOnly':True,'files':list(values)+['report.md']}


def main():
    p=argparse.ArgumentParser();p.add_argument('--out',required=True);p.add_argument('--mode',choices=tuple(CONTRACT['modes']),default=None);p.add_argument('--code-review',action='store_true');args=p.parse_args()
    try:print(json.dumps(prepare(work_dir(args.out),args.mode,args.code_review),ensure_ascii=False))
    except (OSError,ValueError,KeyError) as exc:p.exit(1,str(exc)+'\n')

if __name__=='__main__':main()
