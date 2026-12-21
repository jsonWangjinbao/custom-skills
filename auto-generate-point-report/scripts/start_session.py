"""Start a new node selection session; existing runs are never inferred or repaired."""
import argparse,json,re,sys,time,uuid
from pathlib import Path
from contracts import CONTRACT, choices
from output_layout import work_dir
from run_request import initialize

RUNTIME=Path(__file__).resolve().parents[1]/'runtime/reporting'
sys.path.insert(0,str(RUNTIME))
from report_core import atomic_json,load_json,list_subapps,list_nodes,build_scope,normalize_scope,source_node_key,SOURCE_POLICY
from report_config import discover
from runtime_support import verify_runtime

def start(args):
    verify_runtime()
    if args.mode!='new':
        if not args.run:raise ValueError('EXPLICIT_RUN_REQUIRED')
        run=Path(args.run).resolve()
        if not run.is_dir():raise ValueError('SELECTED_RUN_NOT_FOUND')
        return {'mode':args.mode,'selectedRun':str(run),'next':'continue-selected-run','automaticChanges':False}
    if args.run:raise ValueError('NEW_SESSION_MUST_NOT_REUSE_OLD_RUN')
    if args.session and args.create_run and Path(args.create_run).exists():
        raise ValueError('NEW_RUN_DIRECTORY_ALREADY_EXISTS')
    if args.session:
        session=Path(args.session).resolve();state=load_json(work_dir(session)/'session.json')
        if state.get('mode')!='new':raise ValueError('NEW_SESSION_REQUIRED')
    else:
        session=Path(args.workspace).resolve()/'.ai-point-report/.sessions'/uuid.uuid4().hex
        work=work_dir(session);work.mkdir(parents=True,mode=0o700)
        if args.dictionary:atomic_json(work/'dictionary.json',load_json(args.dictionary))
        else:discover(None,work/'dictionary.json')
        state={'mode':'new','startedAt':args.now or time.time(),'intent':args.intent or CONTRACT['defaultIntent'],'request':args.request}
        atomic_json(work/'session.json',state)
    dictionary=load_json(work_dir(session)/'dictionary.json')
    result={'mode':'new','session':str(session),'dictionary':str(work_dir(session)/'dictionary.json'),
            'reuseOldRun':False,'automaticChangesToOldRuns':False}
    if not args.app:return dict(result,next='select-subapp',choices=list_subapps(dictionary))
    nodes=list_nodes(dictionary,args.app)
    if not args.node:return dict(result,next='select-node',subApp=args.app,choices=nodes)
    source_node_key(dictionary,args.node,subapp=args.app)
    if not args.range or not args.env:return dict(result,next='select-time-and-env',subApp=args.app,node=args.node,defaultRange='近7天',missing=[k for k in ('range','env') if not getattr(args,k)])
    raw=build_scope(dictionary,args.app,args.node,args.range,args.env,now=state['startedAt'],source_policy=SOURCE_POLICY)
    normalize_scope(raw,now=state['startedAt'])
    if not args.create_run:return dict(result,next='create-new-run',scope=raw)
    target=Path(args.create_run).resolve()
    # Creating a fresh directory is the guard; do not silently bind to an old snapshot.
    target.mkdir(parents=True,mode=0o700,exist_ok=False)
    work=work_dir(target);work.mkdir(mode=0o700)
    atomic_json(work/'dictionary.json',dictionary);atomic_json(work/'scope.json',raw)
    initialize(target,intent=state.get('intent','full'),request=state['request'])
    del result['session']
    if (session.parent.name,session.parent.parent.name)==('.sessions','.ai-point-report') and re.fullmatch(r'[0-9a-f]{32}',session.name):
        try:
            session_work=work_dir(session)
            for name in ('dictionary.json','session.json'):
                (session_work/name).unlink(missing_ok=True)
            session_work.rmdir()
            session.rmdir()
        except OSError:
            result['sessionCleanupPending']=str(session)
    return dict(result,next='compute',run=str(target),dictionary=str(work/'dictionary.json'),scopeFile=str(work/'scope.json'))

def main(argv=None):
    p=argparse.ArgumentParser();p.add_argument('--mode',choices=['new','resume','rewrite','repair'],default='new')
    p.add_argument('--workspace',default=str(Path.cwd()));p.add_argument('--dictionary');p.add_argument('--session');p.add_argument('--run')
    p.add_argument('--request');p.add_argument('--intent',choices=choices('requestIntent'));p.add_argument('--now',type=float);p.add_argument('--app');p.add_argument('--node');p.add_argument('--range');p.add_argument('--env',choices=['test','stage','prod']);p.add_argument('--create-run')
    a=p.parse_args(argv)
    try:result=start(a);print(json.dumps({'ok':True,'data':result},ensure_ascii=False));return 0
    except (OSError,ValueError) as exc:
        error='NEW_RUN_DIRECTORY_ALREADY_EXISTS' if isinstance(exc,FileExistsError) else str(exc)
        print(json.dumps({'ok':False,'error':error},ensure_ascii=False));return 1

if __name__=='__main__':raise SystemExit(main())
