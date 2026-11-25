"""唯一最终检查入口：汇总产物、生产数据和文本证据；不重新查询日志。"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from delivery_check import check_delivery
from output_layout import work_dir,layout_violations
from shared_checks import load_verifier,verify_narrative
from source_guard import inspect_capabilities,output_scope


def find_board(explicit=None):
    # Legacy --board is accepted for existing callers but never read or executed.
    return Path(__file__).resolve().parents[1]/'runtime'


def check(out,board=None):
    out=work_dir(out);out.mkdir(parents=True,exist_ok=True);stages=[]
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


def main(argv=None):
    parser=argparse.ArgumentParser();parser.add_argument('--out',required=True);parser.add_argument('--board');args=parser.parse_args(argv)
    try:result=check(args.out,args.board)
    except (OSError,ValueError,subprocess.TimeoutExpired) as exc:result={'complete':False,'stages':[{'name':'runtime','status':'failed','category':'environment','details':{'error':str(exc)[:300]}}]}
    print(json.dumps(result,ensure_ascii=False));return 0 if result['complete'] else 1


if __name__=='__main__':raise SystemExit(main())
