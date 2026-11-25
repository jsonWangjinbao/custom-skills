"""One local collection feeds both the pinned analyzer and evidence; no board checkout."""
import hashlib,json,os,subprocess,time
from pathlib import Path
from report_core import ReportError,bind_scope,digest,load_json,require_quality,validate_kpi_view,expected_compute_scope
from runtime_support import ROOT,resource_policy,verify_runtime
from report_collect import BoardRowsClient,Collector,iter_pieces,require_time_policy,TIME_POLICY

RESUME_EXIT=3

def heap_mb(scope):
    configured=scope.get('memoryMb')
    if configured:return configured
    try:physical=os.sysconf('SC_PHYS_PAGES')*os.sysconf('SC_PAGE_SIZE')//1048576
    except (ValueError,OSError,AttributeError):physical=8192
    return max(512,min(16384,int(physical*0.6)))

def compute_command(project,dictionary,snapshot,out,heap):
    return ['node','--max-old-space-size='+str(heap),str(ROOT/'compute.cjs')]

def validate_kpi(out, scope):
    out = Path(out)
    manifest_path=out/'fetch.checkpoints/manifest.json'
    if manifest_path.exists():require_time_policy(load_json(manifest_path))
    path = out / "kpi.json"
    if not path.exists():
        raise ReportError("KPI_RESULT_REQUIRED_RUN_COMPUTE_FIRST")
    raw = path.read_bytes()
    # 同级摘要绑定落盘字节；缺摘要或被改过的产物一律当陈旧结果，不拿它当核心 KPI。
    marker = out / "kpi.sha256"
    if not marker.exists() or marker.read_text().strip() != hashlib.sha256(raw).hexdigest():
        raise ReportError("STALE_OR_INCOMPLETE_KPI_RESULT")
    kpi = json.loads(raw)
    if not isinstance(kpi, dict) or kpi.get("fingerprint") != digest(scope):
        raise ReportError("STALE_OR_INCOMPLETE_KPI_RESULT")
    if kpi.get('runtimeMode')=='standalone-v1':
        require_time_policy({'timePolicy':kpi.get('collectionTimePolicy')})
        if not manifest_path.exists() or not load_json(manifest_path).get('complete'):
            raise ReportError('INCOMPLETE_COLLECTION')
    validate_kpi_view(kpi, scope)
    require_quality(kpi)
    stats = kpi.get("stats") or {}
    return {"complete": True, "computeRunId": kpi["computeRunId"], "source": kpi["source"],
            "analyzerVersion": kpi["analyzerVersion"], "analyzerDigest": kpi["analyzerDigest"],
            "configFingerprint": kpi["configFingerprint"], "events": stats.get("eventsUnique"),
            "duplicatesAbsorbed": stats.get("duplicatesAbsorbed"), "runs": stats.get("runs"),
            "peakRssMb": stats.get("peakRssMb"), "seconds": stats.get("seconds"),
            "warnings": kpi.get("warnings") or []}



def run_compute(scope,out,project=None,runner=None,client=None,overrides=None):
    out=Path(out);fingerprint=bind_scope(out,scope);verify_runtime()
    if (out/'kpi.json').exists():return validate_kpi(out,scope)
    policy=resource_policy(scope,out,overrides)
    if not (out/'dictionary.json').is_file():raise ReportError('COMPUTE_INPUT_MISSING')
    Collector(scope,out,'fetch',client or BoardRowsClient(scope),resource_policy=policy).run()
    manifest=load_json(out/'fetch.checkpoints/manifest.json')
    dataset=digest({'pieces':manifest['pieces'],'timePolicy':manifest['timePolicy'],'analyzer':hashlib.sha256((ROOT/'analyzer.cjs').read_bytes()).hexdigest()})
    header={'out':str(out.resolve()),'scope':scope,'fingerprint':fingerprint,'dictionary':load_json(out/'dictionary.json'),
            'fixed':expected_compute_scope(scope),'dataset':dataset,'memoryMb':policy.get('memoryMb',heap_mb(scope)),'seconds':policy['seconds'],'parts':len(manifest['pieces']),
            'collectionTimePolicy':manifest['timePolicy'],'timeCoverage':manifest['timeCoverage']}
    command=compute_command(None,None,None,out,header['memoryMb'])
    # stderr is persisted privately; only known error codes are returned to the model.
    with open(out/'compute.log','w') as log:
        os.chmod(out/'compute.log',0o600)
        process=subprocess.Popen(command,stdin=subprocess.PIPE,stdout=log,stderr=log,text=True)
        local_started=time.monotonic()
        try:
            process.stdin.write(json.dumps(header,ensure_ascii=False)+'\n')
            for part,rows in zip(manifest['pieces'],iter_pieces(out,normalized=False)):
                process.stdin.write(json.dumps({'part':part})+'\n')
                for row in rows:process.stdin.write(json.dumps({'row':row},ensure_ascii=False)+'\n')
                process.stdin.write('{"endPart":true}\n')
            process.stdin.close()
            code=process.wait(timeout=max(1,policy['seconds']-(time.monotonic()-local_started)))
        except (BrokenPipeError,subprocess.TimeoutExpired):
            process.kill();process.wait();code=1
        except BaseException:
            process.kill();process.wait();raise
        finally:
            if process.stdin and not process.stdin.closed:
                try:process.stdin.close()
                except OSError:pass
    if code:
        content=(out/'compute.log').read_text()
        import re
        codes=[]
        for line in content.splitlines():
            try:
                value=json.loads(line).get('error','')
                if re.fullmatch('[A-Z][A-Z0-9_]{1,79}',value):codes.append(value)
            except (ValueError,AttributeError):pass
        error=codes[-1] if codes else 'LOCAL_MEMORY_PRESSURE' if 'heap out of memory' in content.lower() else 'LOCAL_COMPUTE_FAILED'
        raise ReportError(error,{'log':'compute.log','retry':'same-run'})
    return validate_kpi(out,scope)
