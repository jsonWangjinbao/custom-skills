"""Self-contained local runtime. Production rows are fetched through the board; no local log credentials."""
import hashlib,json,os,subprocess
from pathlib import Path
from contextlib import contextmanager

ROOT=Path(__file__).resolve().parents[1]

@contextmanager
def run_lock(path):
    from report_core import ReportError
    with open(path,'a+b') as lock:
        os.chmod(path,0o600)
        try:
            if os.name=='nt':
                import msvcrt
                lock.seek(0)
                if not lock.read(1):lock.write(b'0');lock.flush()
                lock.seek(0);msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:raise ReportError('RUN_ALREADY_ACTIVE') from None
        try:yield
        finally:
            if os.name=='nt':lock.seek(0);msvcrt.locking(lock.fileno(),msvcrt.LK_UNLCK,1)
            else:fcntl.flock(lock,fcntl.LOCK_UN)

def file_sha(file):
    sha=hashlib.sha256()
    with open(file,'rb') as stream:
        for chunk in iter(lambda:stream.read(1048576),b''):sha.update(chunk)
    return sha.hexdigest()

def sls_defaults():
    file=ROOT/'sls-defaults.json'
    return json.loads(file.read_text()) if file.exists() else {}

def verify_runtime():
    manifest=json.loads((ROOT/'manifest.json').read_text())
    for name,expected in manifest['files'].items():
        if hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=expected:raise ValueError('RUNTIME_FILE_CHANGED:'+name)
    return manifest

def capabilities():
    verify_runtime()
    run=subprocess.run(['node',str(ROOT/'compute.cjs'),'capabilities'],capture_output=True,text=True,timeout=15)
    if run.returncode:raise ValueError('STANDALONE_RUNTIME_INCOMPATIBLE')
    result=json.loads(run.stdout)
    # Check the executable request builder, not just a declared version string.
    from report_collect import rows_request,TIME_POLICY
    sample={'start':1,'end':10000,'env':'prod','nodeKeys':['synthetic'],'sourcePolicy':'node-key-v2',
            'fields':['event_code'],'eventCodes':[],'businessPageIds':[],'pageIds':[],
            'orderFids':[],'orderNos':[],'includeIp':False,'sls':{'topic':'unused'}}
    request=rows_request(sample,3600,7200)
    if (request['eventFrom'],request['eventTo'],request['logFrom'],request['logTo'])!=(1,10000,3600,7200):
        raise ValueError('COLLECTION_TIME_POLICY_INCOMPATIBLE')
    result['collectionTimePolicy']=TIME_POLICY
    return result

def resource_policy(scope,out,overrides=None):
    from report_core import atomic_json,load_json,ReportError
    path=Path(out)/'resource-policy.json'
    saved=load_json(path) if path.exists() else {}
    value={**scope['budget'],**saved,**(overrides or {})}
    if set(value)-{'bytes','rows','requests','seconds','memoryMb'} or any(type(v) is not int or not 0<v<=9007199254740991 for v in value.values()):raise ReportError('INVALID_RESOURCE_POLICY')
    if value.get('memoryMb',512)<128:raise ReportError('MEMORY_BUDGET_MINIMUM_128_MB')
    atomic_json(path,value)
    return value
