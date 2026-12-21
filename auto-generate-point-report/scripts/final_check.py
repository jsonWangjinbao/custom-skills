"""唯一最终检查入口：汇总产物、生产数据和文本证据；不重新查询日志。"""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from delivery_check import check_delivery
from output_layout import LAYOUT,work_dir,layout_violations
from shared_checks import load_verifier,verify_narrative
from source_guard import inspect_capabilities,output_scope


def find_board(explicit=None):
    # Legacy --board is accepted for existing callers but never read or executed.
    return Path(__file__).resolve().parents[1]/'runtime'


def check(out,board=None):
    out=work_dir(out)
    if not out.is_dir():
        raise ValueError('底稿目录不存在。已经清理的报告需要重新取数才能完整复核')
    stages=[]
    def stage(name,status,category,details):stages.append({'name':name,'status':status,'category':category,'details':details})
    try:
        local=check_delivery(out);stage('artifacts','passed' if local['complete'] else 'failed','artifact',local)
    except (OSError,ValueError,TypeError,KeyError,AttributeError) as exc:
        stage('artifacts','failed','artifact',{'error':str(exc)[:300]});local={'complete':False}
    try:
        issues=layout_violations(out);stage('layout','failed' if issues else 'passed','artifact',{'violations':issues})
    except (OSError,ValueError,KeyError,TypeError) as exc:
        stage('layout','failed','artifact',{'error':str(exc)[:300]})
    from evidence_gate import evaluate
    try:
        decision_evidence=evaluate(out);stage('decision-evidence','passed' if decision_evidence['complete'] else 'failed','evidence',decision_evidence)
    except (OSError,ValueError,KeyError,TypeError) as exc:
        decision_evidence={'decisionStatus':'unverified'};stage('decision-evidence','failed','evidence',{'error':str(exc)[:300]})
    production=False
    if local['complete']:
        validation=json.loads((out/'validation.json').read_text(encoding='utf-8'));production=validation['dataMode']=='production'
        if not production:
            stage('data','not-run','synthetic',{'reason':'合成协议检查不代表生产统计已验证'})
            stage('narrative','not-run','synthetic',{'reason':'生产文本溯源由共享数据底稿校验，本例不伪造该证据'})
        else:
            try:
                project=find_board(board);inspect_capabilities(project);verifier=load_verifier(project)
            except (OSError,ValueError,ImportError,AttributeError) as exc:
                stage('environment','failed','environment',{'error':str(exc)[:300]})
            else:
                try:output_scope(out)
                except (ValueError,OSError,KeyError) as exc:
                    stage('data','failed','data',{'error':str(exc)[:300]})
                    command=None
                else:
                    command=[sys.executable,str(project/'reporting/point_report.py'),'check','--out',str(out)]
                if command:
                    run=subprocess.run(command,cwd=project,capture_output=True,text=True,timeout=120)
                    try:result=json.loads(run.stdout)
                    except ValueError:result={'error':'SHARED_CHECK_OUTPUT_INVALID','exitCode':run.returncode}
                    stage('data','passed' if run.returncode==0 and result.get('ok') else 'failed','data',result)
                if command and stages[-1]['status']=='passed':
                    try:
                        result=verify_narrative(out,verifier);stage('narrative','passed' if result['complete'] else 'failed','narrative',result)
                    except (OSError,ValueError,TypeError,KeyError,AttributeError) as exc:stage('narrative','failed','narrative',{'error':str(exc)[:300]})
    existing={s['name'] for s in stages}
    for name in ('data','narrative'):
        if name not in existing:stage(name,'not-run','dependency',{'reason':'前置检查失败，未继续此阶段'})
    failures=[s for s in stages if s['status']=='failed']
    result={'complete':not failures,'businessValueVerified':False,'decisionStatus':decision_evidence['decisionStatus'],'productionStatisticsVerified':production and any(s['name']=='data' and s['status']=='passed' for s in stages),
            'stages':stages,'limitations':['机械检查不证明业务判断、因果收益或跨模型分析质量']}
    (out/'final-check.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    return result


def finish(out, board=None, keep_work=False):
    """Validate delivery and remove only this run's working directory."""
    out = work_dir(out)
    lock = out/'.run.lock'
    if not out.is_dir() or out.parent.is_symlink() or lock.is_symlink():
        raise ValueError('底稿目录不存在或运行目录包含符号链接')

    sys.path.insert(0, str(find_board()/'reporting'))
    try:
        from report_core import ReportError
        from runtime_support import run_lock
    finally:
        sys.path.pop(0)

    try:
        with run_lock(lock):
            result = check(out, board)
            if not result['complete']:
                return result
            result['report'] = str(out.parent/LAYOUT['report'])
            result['workDirectory'] = 'kept'
            if keep_work:
                return result
            if os.name != 'nt':
                shutil.rmtree(out)
            else:
                for path in out.iterdir():
                    if path == lock:
                        continue
                    if path.is_dir() and not path.is_symlink():
                        shutil.rmtree(path)
                    else:
                        path.unlink()
        if os.name == 'nt':
            lock.unlink()
            out.rmdir()
    except ReportError as exc:
        raise ValueError(str(exc)) from exc
    result['workDirectory'] = 'removed'
    return result


def main(argv=None):
    parser=argparse.ArgumentParser();parser.add_argument('--out',required=True);parser.add_argument('--board')
    parser.add_argument('--finish',action='store_true',help='通过检查后完成交付并清理本次底稿')
    parser.add_argument('--keep-work',action='store_true',help='完成交付时保留底稿，供续跑或复核')
    args=parser.parse_args(argv)
    try:
        if args.finish:
            result=finish(args.out,args.board,args.keep_work)
        else:
            result=check(args.out,args.board)
    except (OSError,ValueError,subprocess.TimeoutExpired) as exc:result={'complete':False,'stages':[{'name':'runtime','status':'failed','category':'environment','details':{'error':str(exc)[:300]}}]}
    print(json.dumps(result,ensure_ascii=False));return 0 if result['complete'] else 1


if __name__=='__main__':raise SystemExit(main())
