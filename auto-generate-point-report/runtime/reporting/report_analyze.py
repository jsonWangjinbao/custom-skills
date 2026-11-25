"""SQLite 磁盘去重、双口径统计与有界证据包；不由脚本臆断业务根因。"""
import ipaddress
import json
import math
import os
import sqlite3
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from report_core import PAGE_TYPES, RESULTS, ReportError, validate_configured_scope, ambiguous_step_codes, array, assert_string_keys, atomic_json, canonical, digest, document_keys, load_json, text
from report_collect import iter_pieces
from report_compute import validate_kpi


SCHEMA = """
drop table if exists links;
drop table if exists events;
create table events(key text primary key, fingerprint text, action text, kind text,
    code text, name text, family text, result text, ts integer, account text, store text,
    reason text, fields text, combo text, ip text, data text, regressive integer,
    apiCode text, apiMsg text, apiMs integer, org text, stateFrom text, stateTo text,
    sourceType text, batchCount integer, day text, hour text, storeName text);
create table links(event_key text, doc text, primary key(event_key,doc));
create index event_action on events(action);
create index event_account on events(action,account);
create index event_day on events(day,family);
create index event_cause on events(action,result,apiCode);
create index link_doc on links(doc);
"""

# 入库列顺序单一事实源：normalize_row 返回值与 insert 语句共用，避免两处静默错位。
COLUMNS = ("key fingerprint action kind code name family result ts account store reason fields combo ip data regressive "
           "apiCode apiMsg apiMs org stateFrom stateTo sourceType batchCount day hour storeName").split()
# 接口报文原文保留关键阈值与日期，但不把整段长文本写进证据摘要。
MSG_LIMIT = 240


def quantile(values, q):
    """最近秩法分位：与看板持久化样本的取秩口径同类，不插值，不伪造精度。"""
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, int(math.ceil(q * len(ordered))) - 1))
    return ordered[index]


def percentage(n, d):
    return round(n * 100 / d, 2) if d else None


def manifest_step_excluded(row,scope):
    if scope.get('sourcePolicy')!='node-key-v2':return False
    code=text(row.get('b_event_code'))
    if not scope.get('eventCodes'):return False
    if code not in scope['eventCodes']:return True
    return bool(scope.get('step') and code in ambiguous_step_codes(scope) and text(row.get('b_chain_step'))!=scope['step']['code'])


def normalize_row(row, scope, quality, regressions):
    biz = {k[2:]: v for k, v in row.items() if k.startswith("b_")}
    try:
        timestamp = int(row["timestamp"])
        if timestamp < scope["start"] * 1000 or timestamp >= scope["end"] * 1000:
            raise ValueError()
    except (TypeError, ValueError, KeyError):
        quality["invalidTime"] += 1
        return None
    if row.get("env") != scope["env"] or (scope.get("sourcePolicy") != "node-key-v2" and row.get("app_name") not in scope.get("appNames", [scope["appName"]])):
        quality["scopeMismatch"] += 1
        quality["scopeIdentityMismatch"] += 1
        return None
    family = "page" if row.get("event_type") in PAGE_TYPES and scope.get("sourcePolicy") != "node-key-v2" else "business"
    if family == "business":
        quality["rawBusinessRows"] += 1
    kind = text(biz.get("order_type"))
    code = text(biz.get("event_code")) or text(biz.get("event_name"))
    docs, fallback = document_keys(biz)
    if family == "business":
        valid = kind in scope["nodeKeys"] and (scope.get("sourcePolicy") == "node-key-v2" or row.get("topic") in scope["sls"].get("topics", [scope["sls"]["topic"]]))
        code = text(biz.get("event_code"))
        valid = valid and (not scope["eventCodes"] or code in scope["eventCodes"])
        # 跨页复用码在环节窄化时必须按 chain_step 复核，避免把其他环节的同码行计入本环节。
        if valid and scope["eventCodes"] and scope.get("step") and code in ambiguous_step_codes(scope):
            valid = text(biz.get("chain_step")) == scope["step"]["code"]
        valid = valid and (not scope["businessPageIds"] or row.get("page_id") in scope["businessPageIds"])
        if scope["orderFids"] or scope["orderNos"]:
            fids = {text(x) for x in array(biz.get("order_fids"))} | {text(biz.get("order_fid"))}
            valid = valid and (bool(fids & set(scope["orderFids"])) or text(biz.get("order_no")) in scope["orderNos"])
        if not valid or not code:
            quality["scopeMismatch"] += 1
            quality["businessScopeMismatch"] += 1
            return None
    elif row.get("page_id") not in scope["pageIds"] or scope["orderFids"] or scope["orderNos"]:
        quality["scopeMismatch"] += 1
        quality["pageScopeMismatch"] += 1
        return None
    trace = text(biz.get("trace_id")) or text(biz.get("chain_trace_id"))
    seq = text(biz.get("page_event_seq")) or text(biz.get("chain_seq"))
    eid = text(biz.get("event_id")) or (trace + ":" + seq if trace and seq else "")
    # 顶层 event_id 常是登记码，绝不参与业务去重。页面无唯一键只计原始事件，显式标注。
    key = canonical([row.get("env"), row.get("app_name"), family, eid]) if eid else ""
    result = text(biz.get("action_result"))
    if family == "business":
        quality["businessRows"] += 1
        if not eid:
            quality["unkeyedBusiness"] += 1
        if not docs:
            quality["missingDocument"] += 1
        quality["documentNoFallback"] += int(fallback)
        if result not in RESULTS:
            quality["unknownResult"] += 1
        if not text(biz.get("event_ver")):
            quality["missingEventVersion"] += 1
    else:
        quality["pageRows"] += 1
        quality["unkeyedPage"] += int(not eid)
    field_list = sorted({text(x) for x in array(biz.get("validate_fail_fields")) if text(x)})
    if result == "validate_fail" and not field_list:
        quality["missingValidationFields"] += 1
    reason = text(biz.get("fail_reason")) or text(biz.get("api_msg"))
    if result in ("fail", "validate_fail") and not reason:
        quality["missingReason"] += 1
    account_id = text(biz.get("user_id")) or text(row.get("top_user_id"))
    account = canonical([text(biz.get("company_name")), "id:" + account_id if account_id else "name:" + (text(biz.get("user_name")) or text(row.get("top_user_name")) or "(未知账号)")])
    ip = text(row.get("client_ip")) if scope["includeIp"] else ""
    if ip:
        try:
            ip = str(ipaddress.ip_address(ip))
        except ValueError:
            quality["invalidIp"] += 1
            ip = ""
    if scope["includeIp"] and not ip:
        quality["missingIp"] += 1
    data = {"time": timestamp, "biz": biz, "account": account, "pageId": row.get("page_id"), "eventType": row.get("event_type"), "ip": ip}
    # 顶层用户快照/IP 不进判等；业务载荷标识严格保留，不用展示名替换 ID。
    fp = digest({"time": timestamp, "biz": biz, "pageId": row.get("page_id"), "eventType": row.get("event_type")})
    local = datetime.fromtimestamp(timestamp / 1000, ZoneInfo(scope["timezone"]))
    try:
        api_ms = int(float(text(biz.get("api_duration")) or 0)) or None
    except (TypeError, ValueError):
        api_ms = None
        if text(biz.get("api_duration")):
            quality["invalidDuration"] += 1
    batch = text(biz.get("batch_count"))
    return {"key": key, "fingerprint": fp, "action": canonical([kind, code]) if family == "business" else canonical(["page", row.get("page_id"), row.get("event_type")]), "kind": kind, "code": code, "name": text(biz.get("event_name")), "family": family, "result": result, "ts": timestamp, "account": account, "store": text(biz.get("store_id")) or text(biz.get("store_name")), "reason": reason, "fields": canonical(field_list), "combo": "+".join(field_list), "ip": ip, "data": canonical(data), "docs": docs, "regressive": int(result == "success" and text(biz.get("event_code")) in regressions.get(kind, set())),
            "apiCode": text(biz.get("api_code")), "apiMsg": text(biz.get("api_msg"))[:MSG_LIMIT], "apiMs": api_ms,
            "org": text(biz.get("company_name")), "stateFrom": text(biz.get("order_state")), "stateTo": text(biz.get("order_state_after")),
            "sourceType": text(biz.get("source_type")), "batchCount": int(float(batch)) if batch.replace(".", "", 1).isdigit() else None,
            "day": local.date().isoformat(), "hour": "%02d" % local.hour, "storeName": text(biz.get("store_name"))}


def metrics(db, condition, params):
    counts = dict(db.execute("select result,count(*) from events where " + condition + " group by result", params))
    success, fail, validate, cancel = (counts.get(k, 0) for k in RESULTS)
    total = success + fail + validate
    unknown = sum(n for k, n in counts.items() if k not in RESULTS)
    docs = db.execute("select count(distinct doc), count(distinct case when e.result in ('fail','validate_fail') then doc end),count(distinct e.key) from events e join links l on e.key=l.event_key where " + condition, params).fetchone()
    # 未知结果可能包含缺失的成功分母；只有全结果已知时才给出完整提交率。
    rate_denominator = total if not unknown else 0
    return {"success": success, "fail": fail, "validate_fail": validate, "cancel": cancel, "unknown": unknown, "totalSubmissions": total, "abnormal": fail + validate, "failRate": percentage(fail, rate_denominator), "validationRate": percentage(validate, rate_denominator), "abnormalRate": percentage(fail + validate, rate_denominator), "resultCoveragePct": percentage(total + cancel, total + cancel + unknown), "documentLinkCoveragePct": percentage(docs[2], sum(counts.values())), "involvedDocuments": docs[0], "abnormalDocuments": docs[1], "documentAbnormalRate": percentage(docs[1], docs[0])}


def distribution(db, column, action, limit=15):
    return [{"value": v, "count": n} for v, n in db.execute("select " + column + ",count(*) from events where action=? and result in ('fail','validate_fail') group by " + column + " order by count(*) desc," + column + " limit ?", (action, limit))]


def root_causes(db, action, limit=12):
    """根因下钻：接口层与表单层分开，到 api_code + 报文原文 + 占比；只给 fail_reason 一层不算下钻。"""
    total = db.execute("select count(*) from events where action=? and result in ('fail','validate_fail')", (action,)).fetchone()[0]
    causes = []
    for result_kind, layer in (("fail", "接口"), ("validate_fail", "表单")):
        rows = db.execute("select apiCode,reason,apiMsg,count(*) from events where action=? and result=? group by apiCode,reason,apiMsg order by count(*) desc,apiCode,reason limit ?", (action, result_kind, limit)).fetchall()
        causes += [{"layer": layer, "apiCode": code or "", "reason": reason or "", "message": msg or "", "count": n,
                    "pctOfAbnormal": percentage(n, total)} for code, reason, msg, n in rows]
    return causes


def durations(db, action):
    """前端视角接口耗时（含队列+网络+服务端）；60 秒是常见前端超时上限，触顶意味着结果不可知。"""
    rows = [r[0] for r in db.execute("select apiMs from events where action=? and apiMs is not null", (action,))]
    if not rows:
        return None
    at_limit = db.execute("select count(*),sum(result in ('fail','validate_fail')) from events where action=? and apiMs>=60000", (action,)).fetchone()
    return {"samples": len(rows), "p50Ms": quantile(rows, 0.5), "p90Ms": quantile(rows, 0.9), "maxMs": max(rows),
            "atFrontEndTimeout": at_limit[0], "abnormalAtFrontEndTimeout": at_limit[1] or 0}


def doc_retry_profile(db, action):
    """单据级重试强度：分布 + TOP 单据 + 提交间隔密度，区分「持续连点」与「分散多次」。"""
    rows = db.execute("""select l.doc,sum(e.result in ('fail','validate_fail')) as bad,count(*),min(e.ts),max(e.ts)
        from events e join links l on e.key=l.event_key where e.action=? group by l.doc having bad>0 order by bad desc,l.doc""", (action,)).fetchall()
    if not rows:
        return None
    counts = [r[1] for r in rows]
    stamps = [t for (t,) in db.execute("select e.ts from events e join links l on e.key=l.event_key where e.action=? and l.doc=? order by e.ts,e.key", (action, rows[0][0]))]
    gaps = [b - a for a, b in zip(stamps, stamps[1:])]
    return {"affectedDocuments": len(rows), "abnormalPerDocumentAvg": round(sum(counts) / len(counts), 2),
            "p50": quantile(counts, 0.5), "p90": quantile(counts, 0.9), "max": max(counts),
            "topDocuments": [{"documentKey": doc, "abnormal": bad, "submissions": n, "spanMinutes": round((last - first) / 60000, 2)} for doc, bad, n, first, last in rows[:5]],
            "topDocumentCadence": {"submissions": len(stamps), "medianGapMs": quantile(gaps, 0.5), "minGapMs": min(gaps) if gaps else None}}


def organizations(db, action, limit=10):
    return [{"org": org or "(未上报组织)", "metrics": metrics(db, "action=? and org" + ("=?" if org else "=''") + "", (action, org) if org else (action,))}
            for org, _ in db.execute("select org,count(*) from events where action=? and result in ('fail','validate_fail') group by org order by count(*) desc,org limit ?", (action, limit))]


def daily_profile(db, scope):
    """逐日/逐时分布与归零小时：区分「业务低谷」与「上报中断」的证据底座，不做自动定性。"""
    per_day, cells, by_hour = {}, {}, Counter()
    for day, hour, count, bad, sub in db.execute("select day,hour,count(*),sum(result in ('fail','validate_fail')),sum(result in ('success','fail','validate_fail')) from events where family='business' group by day,hour"):
        slot = per_day.setdefault(day, {"day": day, "events": 0, "abnormal": 0, "submissions": 0, "activeHours": 0})
        slot["events"] += count
        slot["abnormal"] += bad or 0
        slot["submissions"] += sub or 0
        slot["activeHours"] += 1
        cells[(day, hour)] = count
        by_hour[hour] += count
    days = [per_day[day] for day in sorted(per_day)]
    # 归零小时只在完整自然日内判定：被窗口边界截断的日缺小时不等于中断。
    tz = ZoneInfo(scope["timezone"])
    start_ms, end_ms = scope["start"] * 1000, scope["end"] * 1000

    def full_day(day_text):
        midnight = datetime.fromisoformat(day_text).replace(tzinfo=tz)
        return midnight.timestamp() * 1000 >= start_ms and (midnight + timedelta(days=1)).timestamp() * 1000 <= end_ms

    zero = []
    for slot in days:
        if not full_day(slot["day"]):
            continue
        zero += [{"day": slot["day"], "hour": "%02d" % hour} for hour in range(24) if (slot["day"], "%02d" % hour) not in cells]
    ranked = sorted(by_hour.items(), key=lambda item: (-item[1], item[0]))
    return {"days": days, "hours": [{"hour": hour, "events": by_hour[hour]} for hour in sorted(by_hour)],
            "zeroHours": zero, "fullDayCount": sum(1 for slot in days if full_day(slot["day"])),
            "peakHours": [{"hour": hour, "events": count} for hour, count in ranked[:3]],
            "busiestDay": max(days, key=lambda d: d["events"])["day"] if days else None,
            "quietestDay": min(days, key=lambda d: d["events"])["day"] if days else None}


def regression_top(db, limit=15):
    """回退操作 TOP（按节点 regressiveCodes 识别且执行成功），用于量化真实返工。"""
    return [{"code": code, "name": name or code, "count": n} for code, name, n in db.execute(
        "select code,name,count(*) from events where regressive=1 group by code,name order by count(*) desc,name limit ?", (limit,))]


def state_transitions(db, limit=20):
    """事件自报的状态迁移（order_state → order_state_after）；与核心指标的状态边不是同一口径，分开标注。"""
    return [{"from": a, "to": b, "count": n} for a, b, n in db.execute(
        "select stateFrom,stateTo,count(*) from events where family='business' and stateFrom!='' and stateTo!='' group by stateFrom,stateTo order by count(*) desc,stateFrom,stateTo limit ?", (limit,))]


def mask_ip(ip):
    try:
        value = ipaddress.ip_address(ip)
        return ".".join(ip.split(".")[:3]) + ".*" if value.version == 4 else str(ipaddress.ip_network(ip + "/64", strict=False))
    except ValueError:
        return "(缺失)"


def action_evidence(db, action, scope):
    result = {"actionKey": action, "metrics": metrics(db, "action=?", (action,))}
    result["name"] = db.execute("select name from events where action=? order by ts desc limit 1", (action,)).fetchone()[0]
    result["reasons"] = distribution(db, "reason", action)
    result["fieldCombinations"] = distribution(db, "combo", action)
    fields, days, hours = Counter(), Counter(), Counter()
    tz = ZoneInfo(scope["timezone"])
    for timestamp, raw_fields in db.execute("select ts,fields from events where action=? and result in ('fail','validate_fail')", (action,)):
        d = datetime.fromtimestamp(timestamp / 1000, tz)
        days[d.date().isoformat()] += 1
        # 小时键必须零填充字符串：整数键在 JSON 往返后变字符串，数值序与字典序不一致会让 evidenceDigest 对不上。
        hours["%02d" % d.hour] += 1
        fields.update(json.loads(raw_fields))
    result.update({"fields": dict(fields), "days": dict(sorted(days.items())), "hours": dict(sorted(hours.items()))})
    result["accounts"] = []
    for account, n in db.execute("select account,count(*) from events where action=? and result in ('fail','validate_fail') group by account order by count(*) desc,account limit 15", (action,)):
        item = {"accountKey": account, "metrics": metrics(db, "action=? and account=?", (action, account))}
        bounds = db.execute("select min(ts),max(ts) from events where action=? and account=?", (action, account)).fetchone()
        item["activeMs"] = list(bounds)
        # 人员表要能直接读出「主因 + 高峰时段」，不靠报告作者二次汇总。
        item["topReasons"] = [{"reason": reason or "(空)", "count": count} for reason, count in db.execute(
            "select reason,count(*) from events where action=? and account=? and result in ('fail','validate_fail') group by reason order by count(*) desc,reason limit 3", (action, account))]
        item["peakHours"] = [{"hour": hour, "count": count} for hour, count in db.execute(
            "select hour,count(*) from events where action=? and account=? and result in ('fail','validate_fail') group by hour order by count(*) desc,hour limit 3", (action, account))]
        if scope["includeIp"]:
            item["ipCount"] = db.execute("select count(distinct ip) from events where action=? and account=? and ip!=''", (action, account)).fetchone()[0]
            item["ipSources"] = [{"maskedIp": mask_ip(ip), "events": c, "firstMs": first, "lastMs": last, "abnormal": bad} for ip, c, first, last, bad in db.execute("select ip,count(*),min(ts),max(ts),sum(result in ('fail','validate_fail')) from events where action=? and account=? and ip!='' group by ip order by count(*) desc limit 10", (action, account))]
        result["accounts"].append(item)
    # store 列是稳定标识（store_id 优先），storeName 只作展示；两者一起给出，报告不必猜 ID 对应哪个仓。
    result["stores"] = [{"store": store, "storeName": name or "", "metrics": metrics(db, "action=? and store=?", (action, store))}
                        for store, name, n in db.execute("select store,max(storeName),count(*) from events where action=? and result in ('fail','validate_fail') group by store order by count(*) desc,store limit 10", (action,))]
    result["rootCauses"] = root_causes(db, action)
    result["durations"] = durations(db, action)
    result["docRetry"] = doc_retry_profile(db, action)
    result["organizations"] = organizations(db, action)
    docs_sql = """select l.doc, min(e.ts),max(e.ts),
        max(case when e.result in ('fail','validate_fail') then e.ts end) as failed,
        max(case when e.result='success' then e.ts end) as passed,
        sum(e.result in ('fail','validate_fail')) as bad,
        sum(e.result in ('success','fail','validate_fail')) as total
        from events e join links l on e.key=l.event_key where e.action=?
        group by l.doc order by bad desc,l.doc"""
    outcomes = Counter()
    sample = []
    for doc, first, last, failed, passed, bad, total in db.execute(docs_sql, (action,)):
        if bad:
            outcome = "窗口内失败后成功" if passed is not None and passed > failed else "窗口内未见失败后成功"
            outcomes[outcome] += 1
        else:
            outcome = "窗口内未观察到异常"
        if bad and len(sample) < 5:
            count = db.execute("select count(*) from events e join links l on e.key=l.event_key where e.action=? and l.doc=?", (action, doc)).fetchone()[0]
            rows = db.execute("select e.key,e.ts,e.result,e.reason from events e join links l on e.key=l.event_key where e.action=? and l.doc=? order by e.ts,e.key limit 10", (action, doc)).fetchall()
            tail = db.execute("select e.key,e.ts,e.result,e.reason from events e join links l on e.key=l.event_key where e.action=? and l.doc=? order by e.ts desc,e.key desc limit 3", (action, doc)).fetchall()
            sample.append({"documentKey": doc, "totalSubmissions": total, "abnormal": bad, "abnormalRate": percentage(bad, total), "activeMs": [first, last], "spanMinutes": round((last-first)/60000, 2), "outcome": outcome, "eventCount": count, "timelineTruncated": count > 10, "firstEvents": rows, "lastEvents": tail})
    result["docOutcomes"], result["sampleDocs"] = dict(outcomes), sample
    # 重试负担只表述相关性：不直接判定人工连续点击。
    result["abnormalPerAffectedDocument"] = round(result["metrics"]["abnormal"] / result["metrics"]["abnormalDocuments"], 2) if result["metrics"]["abnormalDocuments"] else None
    result["successfulRegressionCount"] = db.execute("select sum(regressive) from events where action=?", (action,)).fetchone()[0] or 0
    return result


def analyze(out):
    out = Path(out)
    snapshot = load_json(out / "scope.snapshot.json")
    scope = snapshot["scope"]
    if scope.get("sourcePolicy"):
        validate_configured_scope(scope, load_json(out / "dictionary.json"))
    kpi_info = validate_kpi(out, scope)
    kpi = load_json(out / "kpi.json")
    # 有效回退口径取自本地计算冻结的同一份配置（含服务端默认兜底），不另写一套默认码。
    regressions = {p["orderType"]: set(p.get("regressiveCodes") or []) for p in kpi["summary"]["config"]["chains"]}
    quality = Counter()
    quality_path = out / "quality.json"
    atomic_json(quality_path, {"complete": False, "fingerprint": snapshot["fingerprint"], "blockers": ["ANALYSIS_IN_PROGRESS"]})
    db_path = out / "evidence.sqlite"
    fd = os.open(str(db_path), os.O_CREAT | os.O_WRONLY, 0o600)
    os.close(fd)
    db = sqlite3.connect(str(db_path))
    try:
        db.executescript(SCHEMA)
        for part, rows in enumerate(iter_pieces(out)):
            for index, row in enumerate(rows):
                quality["rawRows"] += 1
                # The standalone collector intentionally fetches the whole node once.
                # Selected-step exclusions are not unexpected source-scope pollution.
                if manifest_step_excluded(row,scope):
                    quality['excludedByRequestedStep'] += 1
                    continue
                item = normalize_row(row, scope, quality, regressions)
                if not item:
                    continue
                key = item["key"] or canonical(["unkeyed", part, index])
                prior = db.execute("select fingerprint from events where key=?", (key,)).fetchone()
                if prior:
                    quality["duplicates"] += 1
                    quality["conflicts"] += int(prior[0] != item["fingerprint"])
                    continue
                columns = COLUMNS
                item["key"] = key
                db.execute("insert into events values (" + ",".join("?" for _ in columns) + ")", [item[k] for k in columns])
                db.executemany("insert into links values (?,?)", [(key, d) for d in item["docs"]])
            db.commit()
        unique = db.execute("select count(*) from events").fetchone()[0]
        actions = [r[0] for r in db.execute("select action from events where family='business' group by action order by sum(result in ('fail','validate_fail'))+sum(regressive) desc,action limit 30")]
        action_count = db.execute("select count(distinct action) from events where family='business'").fetchone()[0]
        evidence = {"fingerprint": snapshot["fingerprint"], "scope": scope, "uniqueEvents": unique, "businessMetrics": metrics(db, "family='business'", ()), "actionCount": action_count, "actionsTruncated": action_count > len(actions), "actions": [action_evidence(db, a, scope) for a in actions], "pageRawEvents": [dict(zip(("actionKey", "count"), r)) for r in db.execute("select action,count(*) from events where family='page' group by action")]}
        evidence["successfulRegressionCount"] = db.execute("select sum(regressive) from events").fetchone()[0] or 0
        # 节点级下钻维度：逐日/逐时分布与归零小时、回退操作 TOP、事件自报状态迁移。
        evidence["dailyProfile"] = daily_profile(db, scope)
        evidence["regressionTop"] = regression_top(db)
        evidence["stateTransitions"] = state_transitions(db)
        evidence["traceOutcomes"] = kpi.get("traceOutcomes") or {}
        evidence["traceOutcomeRole"] = "任务链结局分布来自本地核心指标计算（同一批事件的 buildTraces），与专项明细分属两次拉取，不互相补全"
        evidence["computeRunId"] = kpi_info["computeRunId"]
        evidence["kpiProvenance"] = {"source": kpi_info["source"], "analyzerVersion": kpi_info["analyzerVersion"],
                                     "analyzerDigest": kpi_info["analyzerDigest"], "configFingerprint": kpi_info["configFingerprint"]}
        evidence["metricsRole"] = "SLS专项明细指标；整节点核心KPI以kpi.json（本地复用看板分析器计算）为准"
        evidence["sharedIpSources"] = []
        if scope["includeIp"]:
            evidence["sharedIpSources"] = [{"maskedIp": mask_ip(ip), "accountCount": n} for ip, n in db.execute("select ip,count(distinct account) from events where family='business' and ip!='' group by ip having count(distinct account)>1 order by count(distinct account) desc,ip limit 15")]
        manifest = load_json(out / "fetch.checkpoints" / "manifest.json")
        # 硬失败只保留完整性/业务族越界；页面族缺失与低比例去重缺口降级为声明式受限项。
        blockers = [k for k in ("invalidTime", "conflicts") if quality[k]]
        if quality["scopeIdentityMismatch"]:
            blockers.append("scopeMismatch")
        business_candidates = quality["businessRows"] + quality["businessScopeMismatch"]
        business_scope_rate = percentage(quality["businessScopeMismatch"], business_candidates)
        unkeyed_rate = percentage(quality["unkeyedBusiness"], quality["businessRows"])
        if not quality["businessRows"]:
            blockers.append("NO_BUSINESS_DATA")
        if business_scope_rate is None or business_scope_rate > 20:
            blockers.append("scopeMismatch")
        if unkeyed_rate is not None and unkeyed_rate > 5:
            blockers.append("unkeyedBusiness")
        declared = []
        if quality["pageScopeMismatch"]:
            declared.append(f"页面族 {quality['pageScopeMismatch']} 条 PAGE_VIEW 缺 page.id 或不在配置页面范围，页面指标声明不可用")
        if quality["businessScopeMismatch"] and "scopeMismatch" not in blockers:
            declared.append(f"业务族 {quality['businessScopeMismatch']} 条事件不在节点/环境/事件码范围（{business_scope_rate}%），已从业务指标剔除")
        if quality["unkeyedBusiness"] and "unkeyedBusiness" not in blockers:
            declared.append(f"业务事件 {quality['unkeyedBusiness']}/{quality['businessRows']}（{unkeyed_rate}%）缺 event_id 与 trace+seq，按物理引用去重")
        warnings = [k for k in ("missingDocument", "documentNoFallback", "unknownResult", "missingEventVersion", "missingReason", "missingValidationFields", "invalidDuration", "unkeyedPage", "missingIp", "invalidIp") if quality[k]]
        warnings.extend(declared + ["迟到/采集端完整性未独立验证", "当前版本不做跨窗对比或环比", "IP不等于人数或设备，账号不等于自然人"] + kpi_info["warnings"])
        if quality["scopeIdentityMismatch"]:
            warnings.append(f"环境/应用身份不符 {quality['scopeIdentityMismatch']} 条，属硬失败范围")
        assert_string_keys(evidence)
        atomic_json(out / "evidence.json", evidence)
        result = {"complete": True, "fingerprint": snapshot["fingerprint"], "kpiDigest": digest(kpi), "manifestDigest": digest(manifest), "evidenceDigest": digest(evidence), "uniqueEvents": unique, "counts": dict(quality), "blockers": blockers, "warnings": warnings, "declaredLimitations": declared, "businessScopeMismatchRate": business_scope_rate, "unkeyedBusinessRate": unkeyed_rate, "queryStartedAt": manifest["queryStartedAt"], "counterBasis": "质量计数以原始投影行为基准，指标基于去重事件"}
        atomic_json(quality_path, result)
        return {"uniqueEvents": unique, "blockers": blockers, "warnings": warnings}
    finally:
        db.close()


def check(out):
    out = Path(out)
    snapshot = load_json(out / "scope.snapshot.json")
    if snapshot["scope"].get("sourcePolicy"):
        validate_configured_scope(snapshot["scope"], load_json(out / "dictionary.json"))
    quality = load_json(out / "quality.json")
    kpi_info = validate_kpi(out, snapshot["scope"])
    if quality.get("kpiDigest") != digest(load_json(out / "kpi.json")):
        raise ReportError("KPI_CHANGED_REANALYZE")
    # 重新核验源片与边界，不把旧证据视为新取数已完成。
    for rows in iter_pieces(out):
        pass
    manifest = load_json(out / "fetch.checkpoints" / "manifest.json")
    evidence = load_json(out / "evidence.json")
    if not quality.get("complete") or quality.get("fingerprint") != snapshot["fingerprint"] or quality.get("manifestDigest") != digest(manifest) or quality.get("evidenceDigest") != digest(evidence):
        raise ReportError("STALE_OR_INCOMPLETE_ANALYSIS")
    if quality["blockers"]:
        raise ReportError("REPORT_BLOCKED:" + ",".join(quality["blockers"]))
    return {"status": "READY_WITH_DECLARED_LIMITATIONS", "warnings": quality["warnings"], "fingerprint": snapshot["fingerprint"],
            "computeRunId": kpi_info["computeRunId"], "analyzerVersion": kpi_info["analyzerVersion"], "analyzerDigest": kpi_info["analyzerDigest"]}
