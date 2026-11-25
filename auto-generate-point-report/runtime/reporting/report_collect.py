"""有界只读取数与分片检查点。明细经看板 POST /api/report/rows 代查，本机不持有 SLS 凭据、不拼 SQL。"""
import json
import re
import time
from collections import Counter
from datetime import datetime, timezone
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from pathlib import Path
from urllib.parse import urlparse
from report_core import LIMIT, SOURCE_POLICY, VERSION, ReportError, atomic_json, bind_scope, canonical, digest, load_json

TIME_POLICY = 'partition-log-global-event-v1'

def require_time_policy(value):
    if value.get('timePolicy') != TIME_POLICY:
        raise ReportError('COLLECTION_TIME_POLICY_CHANGED_NEW_RUN_REQUIRED')


class SplitWindow(ReportError):
    pass


class TransientError(ReportError):
    pass


def post_json(url, path, body, headers, timeout, limit):
    """不用 urllib：它固定发送 Connection: close，线上网关对该请求头会截断大块 chunked 响应（curl 加同一头同样复现）。
    保持默认 keep-alive，读完即关闭；不跟随重定向。"""
    parsed = urlparse(url)
    conn = (HTTPSConnection if parsed.scheme == "https" else HTTPConnection)(parsed.netloc, timeout=timeout)
    try:
        conn.request("POST", path, body=body, headers=headers)
        response = conn.getresponse()
        return response.status, response.read(limit)
    finally:
        conn.close()


class BoardRowsClient:
    """看板代查明细：只提交结构化范围，SQL 与日志通道由服务端决定；已完成的断点回放不发起网络请求。"""
    def __init__(self, scope):
        self.scope, self.url, self.bearer = scope, None, None

    def query(self, start, end, params, timeout):
        if self.scope.get("sourcePolicy") != SOURCE_POLICY or len(self.scope.get("nodeKeys", [])) != 1:
            raise ReportError("BOARD_ROWS_REQUIRE_NODE_SCOPE")
        if self.url is None:
            from report_config import board_url
            from report_connection import machine_token
            self.url = board_url(self.scope["boardUrl"])
            self.bearer = machine_token(self.url)
        body = json.dumps(params, ensure_ascii=False).encode("utf-8")
        headers = {"Accept": "application/json", "Content-Type": "application/json", "Authorization": "Bearer " + self.bearer}
        try:
            status, content = post_json(self.url, "/api/report/rows", body, headers, max(1, min(60, timeout)), 40 * 1024 * 1024 + 1)
        except (OSError, HTTPException):
            # 大响应传输中途断连表现为 IncompleteRead（非 OSError），同样按临时错误退避重试。
            raise TransientError("BOARD_TRANSIENT") from None
        if 300 <= status < 400:
            raise ReportError("BOARD_REDIRECT_REJECTED")
        if status != 200:
            try:
                error = json.loads(content[:64 * 1024])
            except (ValueError, UnicodeError):
                error = {}
            code = error.get("code") if isinstance(error, dict) else None
            if status == 413 and code == "REPORT_ROWS_TOO_LARGE":
                raise SplitWindow("WINDOW_FULL")
            # 看板显式声明可否重试时以其为准；网关等非看板响应按状态码判断。
            if isinstance(error, dict) and "retryable" in error:
                transient = error["retryable"] is True
            else:
                transient = status in (429, 502, 503, 504)
            if transient:
                raise TransientError("BOARD_TRANSIENT")
            if status == 404:
                raise ReportError("BOARD_ROWS_API_UNAVAILABLE")
            safe = code if isinstance(code, str) and re.fullmatch(r"[A-Za-z0-9_.]{1,80}", code) else "BOARD_HTTP_" + str(status)
            raise ReportError(safe)
        if len(content) > 40 * 1024 * 1024:
            raise SplitWindow("WINDOW_FULL")
        try:
            payload = json.loads(content)
        except (ValueError, UnicodeError):
            raise ReportError("INVALID_BOARD_JSON") from None
        if not isinstance(payload, dict) or payload.get("success") is not True or not isinstance(payload.get("data"), dict):
            raise ReportError("INVALID_BOARD_ENVELOPE")
        return payload["data"]


class Collector:
    def __init__(self, scope, out, mode, client, clock=time.monotonic, sleep=time.sleep, page_limit=LIMIT, resource_policy=None):
        if mode != "fetch":
            raise ReportError("ONLY_FETCH_SUPPORTED_USE_BOARD_FOR_METRICS")
        self.scope, self.out, self.mode, self.client = scope, Path(out), mode, client
        self.clock, self.sleep, self.limit = clock, sleep, page_limit
        self.fingerprint = bind_scope(self.out, scope)
        self.folder = self.out / (mode + ".checkpoints")
        self.folder.mkdir(exist_ok=True, mode=0o700)
        self.started = clock()
        self.used = Counter()
        self.completed = []
        self.splits = 0
        self.started_at = datetime.now(timezone.utc).isoformat()
        self.policy = resource_policy or scope['budget']

    def guard(self):
        if self.clock() - self.started >= self.policy["seconds"]:
            raise ReportError("TIME_BUDGET")
        for key in ("requests", "rows", "bytes"):
            if self.used[key] > self.policy[key]:
                raise ReportError(key.upper() + "_BUDGET")

    def pause(self, seconds):
        if self.clock() - self.started + seconds >= self.policy["seconds"]:
            raise ReportError("TIME_BUDGET")
        self.sleep(seconds)

    def request_complete(self, start, end):
        params = rows_request(self.scope, start, end)
        deadline = min(self.started + self.policy["seconds"], self.clock() + 120)
        retries = 0
        while self.clock() < deadline:
            self.guard()
            self.used["requests"] += 1
            self.guard()
            try:
                response = self.client.query(start, end, params, max(1, deadline - self.clock()))
            except TransientError:
                retries += 1
                if retries >= 3:
                    raise ReportError("NETWORK_RETRIES_EXHAUSTED") from None
                self.pause(2 ** retries)
                continue
            self.guard()
            rows = response.get("rows")
            if not isinstance(rows, list) or any(not isinstance(r, dict) for r in rows):
                raise ReportError("INVALID_SLS_ROWS")
            payload = len(canonical(rows).encode("utf-8"))
            # SLS 的 x-log-progress 实测返回 InComplete（大写 C，2026-10-26 prod 3/3 复现），
            # 按 "Incomplete" 精确比较会把正常的服务端续扫中间态误判成未知进度而硬失败，故小写归一后比较。
            progress = str(response.get("progress") or "").strip().lower()
            if progress == "complete":
                # 单响应体量只用于判定是否拆窗；字节预算统一在 piece() 按落盘结果计一次。
                if len(rows) >= self.limit or payload > 32 * 1024 * 1024:
                    raise SplitWindow("WINDOW_FULL")
                return rows
            if progress != "incomplete":
                raise ReportError("UNKNOWN_QUERY_PROGRESS")
            if self.clock() + 10 >= deadline:
                raise SplitWindow("INCOMPLETE_TIMEOUT")
            self.pause(10)
        raise SplitWindow("INCOMPLETE_TIMEOUT")

    def piece(self, start, end):
        self.guard()
        path = self.folder / (str(start) + "-" + str(end) + ".json")
        if path.exists():
            entry = load_json(path)
            require_time_policy(entry)
            if entry.get("fingerprint") != self.fingerprint or entry.get("range") != [start, end]:
                raise ReportError("INVALID_CHECKPOINT_SCOPE")
            if entry.get("status") == "split":
                if end - start <= 1:
                    raise ReportError("CORRUPT_CHECKPOINT")
                middle = start + (end - start) // 2
                self.piece(start, middle)
                self.piece(middle, end)
                return
            if entry.get("status") != "complete" or entry.get("sha256") != digest(entry.get("rows")):
                raise ReportError("CORRUPT_CHECKPOINT")
            rows = entry["rows"]
        else:
            try:
                rows = self.request_complete(start, end)
            except SplitWindow:
                if end - start <= 1:
                    raise ReportError("SINGLE_SECOND_EXCEEDS_CAPACITY") from None
                self.splits += 1
                atomic_json(path, {"status": "split", "timePolicy": TIME_POLICY, "fingerprint": self.fingerprint, "range": [start, end]})
                middle = start + (end - start) // 2
                self.piece(start, middle)
                self.piece(middle, end)
                return
            atomic_json(path, {"status": "complete", "timePolicy": TIME_POLICY, "fingerprint": self.fingerprint, "range": [start, end], "sha256": digest(rows), "rows": rows})
        # 字节预算只按「保留下来的投影结果」计一次，首跑与续跑同口径：
        # 续跑曾按片文件大小重计（含 status/fingerprint/sha256 包装），比首跑更严，
        # 使接近上限的窗口一旦被时间预算让出就永久超预算、断点无法推进。
        self.used["rows"] += len(rows)
        self.used["bytes"] += len(canonical(rows).encode("utf-8"))
        self.guard()
        self.completed.append({"file": path.name, "range": [start, end], "rows": len(rows), "sha256": digest(rows)})

    def manifest(self, complete, error=None):
        value = {"schemaVersion": VERSION, "collectionFormat": "standalone-v1", "fingerprint": self.fingerprint, "mode": self.mode, "complete": complete, "queryStartedAt": self.started_at, "pieces": self.completed, "usage": dict(self.used), "splits": self.splits, "error": error}
        value['timePolicy']=TIME_POLICY
        value['timeCoverage']={'logRange':[self.scope['start'],self.scope['end']],
                               'eventRangeMs':[self.scope['start']*1000,self.scope['end']*1000],
                               'lateArrivalsOutsideLogRangeCovered':False}
        atomic_json(self.folder / "manifest.json", value)
        return value

    def run(self):
        old = self.folder/'manifest.json'
        if old.exists():
            value=load_json(old)
            if value.get('collectionFormat')!='standalone-v1':raise ReportError('LEGACY_CHECKPOINT_REQUIRES_NEW_RUN')
            require_time_policy(value)
            self.started_at=value.get('queryStartedAt',self.started_at)
            if value.get('complete') and value.get('fingerprint')==self.fingerprint:
                for _ in iter_pieces(self.out,normalized=False):pass
                return {'complete':True,'pieces':len(value['pieces']),'usage':value['usage'],'reused':True}
        self.manifest(False)
        try:
            for start in range(self.scope["start"], self.scope["end"], 3600):
                self.piece(start, min(start + 3600, self.scope["end"]))
            result = self.manifest(True)
        except (ReportError, ValueError, OSError) as exc:
            self.manifest(False, str(exc) if isinstance(exc, ReportError) else "CHECKPOINT_IO_ERROR")
            raise
        return {"complete": True, "pieces": len(result["pieces"]), "usage": result["usage"]}


def iter_pieces(out, mode="fetch", normalized=True):
    out = Path(out)
    snapshot = load_json(out / "scope.snapshot.json")
    manifest = load_json(out / (mode + ".checkpoints") / "manifest.json")
    require_time_policy(manifest)
    if snapshot.get("fingerprint") != digest(snapshot["scope"]):
        raise ReportError("CORRUPT_SCOPE_SNAPSHOT")
    if not manifest.get("complete") or manifest.get("fingerprint") != snapshot["fingerprint"] or manifest.get("mode") != mode:
        raise ReportError("INCOMPLETE_COLLECTION")
    canonical_ready=normalized and manifest.get('collectionFormat')=='standalone-v1' and (out/'canonical.sqlite').exists()
    if canonical_ready:
        from runtime_support import file_sha
        if file_sha(out/'canonical.sqlite')!=load_json(out/'kpi.json').get('runtimeEvidenceDigest'):raise ReportError('CANONICAL_EVIDENCE_CHANGED')
    cursor = snapshot["scope"]["start"]
    for piece in manifest["pieces"]:
        start, end = piece["range"]
        if start != cursor or end <= start or Path(piece["file"]).name != piece["file"]:
            raise ReportError("INVALID_CHECKPOINT_COVERAGE")
        entry = load_json(out / (mode + ".checkpoints") / piece["file"])
        require_time_policy(entry)
        if entry.get("status") != "complete" or entry.get("fingerprint") != snapshot["fingerprint"] or entry.get("range") != [start, end] or entry.get("sha256") != digest(entry.get("rows")) or entry.get("sha256") != piece["sha256"] or len(entry["rows"]) != piece["rows"]:
            raise ReportError("CORRUPT_CHECKPOINT")
        cursor = end
        if canonical_ready:
            import sqlite3
            db=sqlite3.connect((out/'canonical.sqlite').resolve().as_uri()+'?mode=ro',uri=True)
            try:yield [json.loads(row[0]) for row in db.execute('select row from evidence_rows where part=? order by idx',(piece['file'],))]
            finally:db.close()
        else:
            yield entry["rows"]
    if cursor != snapshot["scope"]["end"]:
        raise ReportError("INVALID_CHECKPOINT_COVERAGE")


def rows_request(scope,start,end):
    """日志分区只作用于 GetLogs（logFrom/logTo），事件时间保持整份报告窗口（eventFrom/eventTo）；SQL 由看板拼接。"""
    return {'env':scope['env'],'nodeKey':(scope.get('nodeKeys') or [None])[0],'eventFrom':scope['start'],'eventTo':scope['end'],
            'logFrom':start,'logTo':end,'fields':scope['fields'],'orderFids':scope.get('orderFids',[]),'orderNos':scope.get('orderNos',[]),
            'includeIp':bool(scope.get('includeIp'))}
