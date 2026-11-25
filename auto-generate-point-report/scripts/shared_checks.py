"""共享统计校验的显式只读适配器；不替换共享模块函数或状态。"""
import hashlib
import importlib.util
import json
import inspect
from pathlib import Path
import sys

API=('collect_numbers','mask_quoted','depth_violations','privacy_violations','precision_violations','trace_violations','DATE_TIME')

def load_verifier(board):
    board=Path(__file__).resolve().parents[1]/'runtime';file=board/'reporting/report_verify.py'
    spec=importlib.util.spec_from_file_location('report_shared_verify_'+hashlib.sha256(str(file).encode()).hexdigest()[:12],file)
    if spec is None or spec.loader is None:raise ValueError('SHARED_VERIFIER_NOT_AVAILABLE')
    module=importlib.util.module_from_spec(spec)
    sys.path.insert(0,str(file.parent))
    try:spec.loader.exec_module(module)
    finally:sys.path.pop(0)
    missing=[name for name in API if not hasattr(module,name)]
    if missing:raise ValueError('SHARED_VERIFIER_INCOMPATIBLE:'+','.join(missing))
    counts={'collect_numbers':4,'mask_quoted':1,'depth_violations':3,'privacy_violations':1,'precision_violations':1,'trace_violations':3}
    for name,count in counts.items():
        try:inspect.signature(getattr(module,name)).bind(*([None]*count))
        except (TypeError,ValueError) as exc:raise ValueError('SHARED_VERIFIER_INCOMPATIBLE:'+name) from exc
    return module


def verify_narrative(out,verifier):
    out=Path(out);text=(out/'report.md').read_text(encoding='utf-8')
    numbers,timed,counters=set(),set(),[]
    for name in ('evidence.json','kpi.json','quality.json','scope.snapshot.json'):
        value=json.loads((out/name).read_text(encoding='utf-8'))
        if name=='scope.snapshot.json':value=value['scope']
        verifier.collect_numbers(value,numbers,timed,counters)
    masked=verifier.mask_quoted(verifier.DATE_TIME.sub('　',text))
    evidence=json.loads((out/'evidence.json').read_text(encoding='utf-8'))
    violations=(verifier.depth_violations(text,evidence,masked)+verifier.privacy_violations(masked)+verifier.precision_violations(masked)+verifier.trace_violations(masked,numbers,timed))
    return {'complete':not violations,'violations':violations,'universeSize':len(numbers)}
