"""将交付目标与模型撰写的 actions 分离；首次创建后不得静默降级。"""
import argparse
import hashlib
import json
from pathlib import Path
from output_layout import work_dir
from contracts import CONTRACT,choices,version

def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()

DEFAULT_REQUESTS = {
    'report-only': '生成业务节点报告',
    'full': '生成业务节点报告及有依据的 AI 补点实施包',
}

def initialize(out,intent=None,request=None):
    intent=intent or CONTRACT['defaultIntent']
    if intent not in choices('requestIntent'):raise ValueError('缺交付目标或用户原话')
    if request is None:request=DEFAULT_REQUESTS[intent]
    if not request.strip():raise ValueError('缺交付目标或用户原话')
    out=work_dir(out);out.mkdir(parents=True,exist_ok=True);path=out/'request.json'
    value={'schemaVersion':version('request'),'intent':intent,'request':request}
    if path.exists():
        old=load(out)
        if old['intent']!=intent or old['request']!=request:raise ValueError('DELIVERY_REQUEST_ALREADY_FIXED：交付目标已固定，变更需新运行目录')
        return old
    with path.open('x',encoding='utf-8') as fp:json.dump(value,fp,ensure_ascii=False,indent=2)
    return value

def load(out):
    value=json.loads((Path(out)/'request.json').read_text(encoding='utf-8'))
    if value.get('schemaVersion') not in (1,version('request')) or value.get('intent') not in choices('requestIntent') or not value.get('request','').strip():raise ValueError('INVALID_DELIVERY_REQUEST')
    return value

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--out',required=True);p.add_argument('--intent',choices=choices('requestIntent'),default=CONTRACT['defaultIntent']);p.add_argument('--request',required=True);a=p.parse_args()
    try:print(json.dumps(initialize(a.out,a.intent,a.request),ensure_ascii=False))
    except (OSError,ValueError) as exc:p.exit(1,str(exc)+'\n')
