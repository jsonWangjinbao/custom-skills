"""AI-host launcher: prepare a workspace runtime, then execute one skill command."""
import argparse,hashlib,importlib.util,json,os,platform,shutil,subprocess,sys,tarfile,tempfile,zipfile
from pathlib import Path
from urllib.request import urlopen

SKILL=Path(__file__).resolve().parents[1]
SCRIPTS=SKILL/'scripts'

def digest(file):
    h=hashlib.sha256()
    with open(file,'rb') as stream:
        for chunk in iter(lambda:stream.read(1048576),b''):h.update(chunk)
    return h.hexdigest()

def usable_node(candidate):
    if not candidate:return False
    try:
        r=subprocess.run([str(candidate),'-p','process.versions.node'],capture_output=True,text=True,timeout=10)
        return r.returncode==0 and tuple(map(int,r.stdout.strip().split('.'))) >= (22,13,0)
    except (OSError,ValueError,subprocess.TimeoutExpired):return False

def install_node(cache,fetch=None):
    config=json.loads((SKILL/'runtime/toolchains.json').read_text())
    system={'Darwin':'darwin','Linux':'linux','Windows':'win'}.get(platform.system())
    arch={'arm64':'arm64','aarch64':'arm64','x86_64':'x64','amd64':'x64'}.get(platform.machine().lower())
    key=str(system)+'-'+str(arch)
    if key not in config['artifacts']:raise ValueError('UNSUPPORTED_AI_HOST_PLATFORM')
    folder='node-v'+config['nodeVersion']+'-'+key;spec=config['artifacts'][key]
    target=Path(cache)/folder/('node.exe' if system=='win' else 'node')
    if usable_node(target):return target
    target.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    with tempfile.TemporaryDirectory(dir=cache) as tmp:
        archive=Path(tmp)/('node.'+spec['extension'])
        url='https://nodejs.org/download/release/v'+config['nodeVersion']+'/'+folder+'.'+spec['extension']
        if fetch:fetch(url,archive)
        else:
            with urlopen(url,timeout=60) as source,open(archive,'wb') as out:shutil.copyfileobj(source,out,1048576)
        if digest(archive)!=spec['sha256']:raise ValueError('NODE_ARCHIVE_CHECKSUM_MISMATCH')
        member=folder+('/node.exe' if system=='win' else '/bin/node')
        output=Path(tmp)/target.name
        if spec['extension']=='zip':
            with zipfile.ZipFile(archive) as package,package.open(member) as binary,open(output,'wb') as out:shutil.copyfileobj(binary,out)
        else:
            with tarfile.open(archive,'r:gz') as package:
                info=package.getmember(member)
                if not info.isfile():raise ValueError('NODE_ARCHIVE_INVALID')
                with package.extractfile(info) as binary,open(output,'wb') as out:shutil.copyfileobj(binary,out)
        os.chmod(output,0o700)
        if not target.exists() or not usable_node(target):os.replace(output,target)
    if not usable_node(target):raise ValueError('NODE_RUNTIME_UNUSABLE')
    return target

def main(argv=None):
    p=argparse.ArgumentParser();p.add_argument('--cache')
    p.add_argument('--script',default='point_report.py');p.add_argument('args',nargs=argparse.REMAINDER);a=p.parse_args(argv)
    if sys.version_info<(3,9):raise ValueError('AI_HOST_PYTHON_3_9_REQUIRED')
    script=SCRIPTS/a.script
    if Path(a.script).name!=a.script or not script.is_file() or a.script in ('run.py','package_skill.py','build_runtime.cjs'):raise ValueError('INVALID_SKILL_COMMAND')
    manifest=json.loads((SKILL/'runtime/manifest.json').read_text())
    for file,expected in manifest['files'].items():
        if digest(SKILL/'runtime'/file)!=expected:raise ValueError('RUNTIME_FILE_CHANGED')
    node=shutil.which('node')
    if usable_node(node):
        node=Path(node)
    else:
        cache_home=Path(os.environ.get('XDG_CACHE_HOME','')).expanduser()
        if not cache_home.is_absolute():cache_home=Path.home()/'.cache'
        cache=Path(a.cache).expanduser().resolve() if a.cache else cache_home/'auto-generate-point-report/runtime'
        cache.mkdir(parents=True,exist_ok=True,mode=0o700)
        node=install_node(cache)
    # Python 侧仅用标准库，直接复用 AI 宿主解释器，不创建 venv、不安装依赖。
    python=Path(sys.executable)
    env=dict(os.environ,PATH=str(node.parent)+os.pathsep+os.environ.get('PATH',''),PYTHONDONTWRITEBYTECODE='1')
    args=a.args[1:] if a.args[:1]==['--'] else a.args
    return subprocess.run([str(python),str(script),*args],env=env).returncode

if __name__=='__main__':
    try:raise SystemExit(main())
    except (ValueError,OSError,subprocess.SubprocessError) as exc:
        message=str(exc);code=message if message.replace('_','').isalnum() and message.isupper() else 'AI_RUNTIME_PREPARATION_FAILED'
        print(json.dumps({'ok':False,'error':code,'hint':'需要 AI 执行环境具备 Python 3.9+、联网和可写工作目录；安装过程不输出密钥。'},ensure_ascii=False));raise SystemExit(1)
