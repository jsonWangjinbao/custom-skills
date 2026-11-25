"""Check the packaged runtime without board source, network or credential disclosure."""
import argparse,json,shutil,subprocess,sys
from pathlib import Path
from output_layout import internal_file
from source_guard import inspect_capabilities


def inspect(board=None,business=None):
    business=Path(business or Path.cwd()).expanduser().resolve();missing=[]
    if sys.version_info<(3,9):missing.append('PYTHON_3_9_REQUIRED')
    if not business.is_dir():missing.append('BUSINESS_PROJECT_NOT_FOUND')
    if not shutil.which('node'):missing.append('NODE_22_13_REQUIRED')
    else:
        run=subprocess.run(['node','-p','JSON.stringify(process.versions.node)'],capture_output=True,text=True,timeout=10)
        try:
            version=tuple(map(int,json.loads(run.stdout).split('.')))
            if version<(22,13,0):missing.append('NODE_22_13_REQUIRED')
        except (ValueError,TypeError):missing.append('NODE_VERSION_UNREADABLE')
    contract=None
    try:contract=inspect_capabilities()
    except (ValueError,OSError) as exc:missing.append(str(exc))
    runtime=Path(__file__).resolve().parents[1]/'runtime'
    return {'complete':not missing,'productionReady':not missing,'runtimeMode':'standalone-v1','runtimePath':str(runtime),'businessProject':str(business),'missing':missing,
            'fetchVia':'board-rows-api','sourceContract':contract,
            'limitations':['未验证网络、看板可达性或采集完整性','AI 宿主需 Python 3.9+；run.py 自动准备 Node 22.13+，Python 仅用标准库','生产明细经看板 /api/report/rows 代查，本机不持有 SLS 凭据']}


def main():
    p=argparse.ArgumentParser();p.add_argument('--board',help=argparse.SUPPRESS);p.add_argument('--business',default=str(Path.cwd()));p.add_argument('--out');a=p.parse_args()
    result=inspect(None,a.business)
    if a.out:
        file=internal_file(a.out);file.parent.mkdir(parents=True,exist_ok=True);file.write_text(json.dumps(result,ensure_ascii=False,indent=2))
    print(json.dumps(result,ensure_ascii=False));return 0 if result['complete'] else 1
if __name__=='__main__':raise SystemExit(main())
