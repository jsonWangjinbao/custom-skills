"""Standalone local pipeline. Remote board access: configuration GETs and structured rows POSTs."""
import argparse,json,re,sys
from pathlib import Path
from report_core import (ReportError,SOURCE_POLICY,atomic_json,load_json,build_scope,normalize_scope,
                         list_nodes,list_subapps,validate_configured_scope,bind_scope)
from report_config import discover
from report_collect import BoardRowsClient,Collector,rows_request
from report_compute import run_compute
from report_analyze import analyze,check
from runtime_support import capabilities,resource_policy,run_lock

def parser():
    cli=argparse.ArgumentParser();sub=cli.add_subparsers(dest='command',required=True)
    sub.add_parser('capabilities')
    p=sub.add_parser('discover');p.add_argument('--url');p.add_argument('--out',required=True)
    for cmd in ('subapps','nodes'):
        p=sub.add_parser(cmd);p.add_argument('--dictionary',required=True)
        if cmd=='nodes':p.add_argument('--app',required=True)
    p=sub.add_parser('scope')
    for flag in ('dictionary','app','node','range','env','out'):p.add_argument('--'+flag,required=True)
    p.add_argument('--source-policy',choices=[SOURCE_POLICY],default=SOURCE_POLICY);p.add_argument('--now',type=float)
    p.add_argument('--step');p.add_argument('--fid',action='append',default=[]);p.add_argument('--include-ip',action='store_true')
    for cmd in ('compute','fetch'):
        p=sub.add_parser(cmd);p.add_argument('--scope',required=True);p.add_argument('--out',required=True);p.add_argument('--dry-run',action='store_true')
        for field in ('bytes','rows','requests','seconds'):p.add_argument('--budget-'+field,type=int)
        p.add_argument('--memory-mb',type=int)
    for cmd in ('analyze','check'):
        p=sub.add_parser(cmd);p.add_argument('--out',required=True)
    return cli

def main(argv=None):
    a=parser().parse_args(argv)
    try:
        if a.command=='capabilities':result=capabilities()
        elif a.command=='discover':
            result=discover(a.url,a.out)
        elif a.command=='subapps':
            groups=list_subapps(load_json(a.dictionary));result={'subApps':groups,'total':len(groups)}
        elif a.command=='nodes':
            nodes=list_nodes(load_json(a.dictionary),a.app);result={'nodes':nodes,'subApp':a.app,'total':len(nodes)}
        elif a.command=='scope':
            value=build_scope(load_json(a.dictionary),a.app,a.node,a.range,a.env,step=a.step,order_fids=a.fid,include_ip=a.include_ip,now=a.now,source_policy=SOURCE_POLICY)
            normalize_scope(value,now=a.now);atomic_json(a.out,value);result=value
        elif a.command in ('compute','fetch'):
            scope=normalize_scope(load_json(a.scope));out=Path(a.out);out.mkdir(parents=True,exist_ok=True,mode=0o700)
            validate_configured_scope(scope,load_json(out/'dictionary.json'))
            if a.dry_run:result={'scope':scope,'request':rows_request(scope,scope['start'],min(scope['start']+3600,scope['end'])),'networkCalled':False,'runtime':'standalone-v1'}
            else:
                with run_lock(out/'.run.lock'):
                    overrides={key:getattr(a,'budget_'+key) for key in ('bytes','rows','requests','seconds') if getattr(a,'budget_'+key) is not None}
                    if a.memory_mb is not None:overrides['memoryMb']=a.memory_mb
                    policy=resource_policy(scope,out,overrides)
                    if a.command=='compute':result=run_compute(scope,out,overrides=policy)
                    else:result=Collector(scope,out,'fetch',BoardRowsClient(scope),resource_policy=policy).run()
        elif a.command=='analyze':result=analyze(a.out)
        elif a.command=='check':result=check(a.out)
        print(json.dumps({'ok':True,'data':result},ensure_ascii=False));return 0
    except (ReportError,ValueError,OSError) as exc:
        # Never echo SDK messages, credential lines or raw payloads.
        code=str(exc) if isinstance(exc,ReportError) or re.fullmatch('[A-Z][A-Z0-9_]{1,79}',str(exc)) else 'LOCAL_RUNTIME_ERROR'
        print(json.dumps({'ok':False,'error':code,'details':getattr(exc,'details',None)},ensure_ascii=False));return 1

if __name__=='__main__':raise SystemExit(main())
