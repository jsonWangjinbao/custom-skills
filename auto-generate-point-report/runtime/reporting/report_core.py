"""范围契约、配置字典和私有原子产物；取数 SQL 由看板服务端拼接；仅用标准库。"""
import hashlib
import json
import os
import re
import subprocess
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

VERSION = 3
SOURCE_POLICY = "node-key-v2"


def report_source_capabilities():
    from runtime_support import capabilities
    return capabilities()


def configured_node_apps(node):
    """仅使用节点的显式应用绑定，不以全局登记或观测日志代替节点范围。"""
    sources = []
    for platform, profile in (node.get("platforms") or {}).items():
        if platform not in ("pc", "rn") or not isinstance(profile, dict):
            continue
        if not any((page.get("events") or page.get("extraEvents")) for page in profile.get("pages") or []):
            continue
        names = strings(profile.get("appNames", []), "NODE_APP_NAMES")
        if not names:
            raise ReportError("NODE_APP_BINDING_MISSING", {"nodeKey": node["nodeKey"], "platform": platform})
        sources.extend({"name": name, "platform": platform} for name in names)
    if not sources:
        raise ReportError("NODE_APP_BINDING_MISSING", {"nodeKey": node["nodeKey"]})
    return sorted(sources, key=lambda app: (app["name"], app["platform"]))


def source_platform_sql():
    def clean(expr):
        return "nullif(nullif(lower(trim(" + expr + ")), ''), 'null')"
    return "coalesce(" + clean("json_extract_scalar(biz, '$.client_platform')") + ", " + clean("json_extract_scalar(app, '$.platform')") + ", '')"


def configured_source_predicate(apps):
    platform = source_platform_sql()
    return "(" + " or ".join("(json_extract_scalar(app, '$.name') = " + sql_string(a["name"]) + " and " + platform + " in (" + ("'pc', 'web'" if a["platform"] == "pc" else "'rn', 'app'") + "))" for a in apps) + ")"


def validate_configured_scope(scope, dictionary):
    if scope.get("sourcePolicy") != SOURCE_POLICY or len(scope.get("nodeKeys", [])) != 1:
        raise ReportError("CONFIGURED_NODE_SCOPE_REQUIRED")
    node = next((node for node in dictionary.get("nodes", []) if node.get("nodeKey") == scope["nodeKeys"][0]), None)
    if not node or node.get("tracked") is not True:
        raise ReportError("REPORT_CONFIG_SCOPE_MISMATCH")
    if any(scope.get(key) for key in ("appName", "appNames", "nodeApps")):
        raise ReportError("NODE_SCOPE_MUST_NOT_FILTER_APPS")
    if scope.get("configFingerprint") != digest({k: v for k, v in dictionary.items() if k != "retrievedAt"}):
        raise ReportError("CONFIG_FINGERPRINT_MISMATCH")
DEFAULT_BOARD_URL = "https://xlb-chain-board--scm.ali-dev.xlbsoft.com"
PAGE_TYPES = ("PAGE_VIEW", "ERROR_JS", "ERROR_PROMISE", "ERROR_CUSTOM")
RESULTS = ("success", "fail", "validate_fail", "cancel")
LIMIT = 10000
# bytes 计的是「保留下来的投影结果」的 canonical 字节数（见 report_collect.piece），不是片文件字节也不是网络传输字节：
# 同一批数据落盘后因为 indent=2 与 status/sha256 包装会膨胀约 31%（实测 0.759 GiB → 0.997 GiB），
# 预算默认 2 GiB；可通过独立 resource-policy.json 调整，预算不再是不可提高的硬上限。
DEFAULT_BUDGET = {"requests": 1000, "rows": 1000000, "bytes": 2147483648, "seconds": 1800}
DENIED_FIELDS = {"phone", "api_params", "api_response", "error_stack", "component_stack", "password", "token", "api_key", "access_key_id", "access_key_secret"}


class ReportError(Exception):
    """只携带可公开错误码（及可选候选项），不输出请求或凭据。"""

    def __init__(self, code, details=None):
        super().__init__(code)
        self.details = details


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def digest(value):
    return hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()


def load_json(path):
    with open(path, encoding="utf-8") as fp:
        return json.load(fp)


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    temp = path.with_name(path.name + ".tmp")
    fd = os.open(str(temp), os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fp:
        json.dump(value, fp, ensure_ascii=False, sort_keys=True, indent=2)
    os.replace(temp, path)


def assert_string_keys(value, path="$"):
    """JSON 往返后整数键会变成字符串键，而 sort_keys 对两者排序不同（数值序 vs 字典序），
    导致 digest(内存对象) != digest(落盘回读)，check 会误判产物陈旧。写入前先拦住。"""
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise ReportError("NON_STRING_JSON_KEY", {"path": path, "key": repr(key), "type": type(key).__name__})
            assert_string_keys(item, path + "." + key)
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            assert_string_keys(item, path + "[" + str(index) + "]")


def text(value):
    if value is None or isinstance(value, (dict, list, bool)):
        return ""
    value = str(value).strip()
    return "" if value == "null" else value


def array(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            return []
    return value if isinstance(value, list) else []


def strings(value, label, required=False):
    if not isinstance(value, list) or len(value) > 200:
        raise ReportError("INVALID_" + label)
    if any(not isinstance(x, str) or not x.strip() or len(x) > 200 or any(ord(c) < 32 for c in x) for x in value):
        raise ReportError("INVALID_" + label)
    result = sorted(set(x.strip() for x in value))
    if required and not result:
        raise ReportError("MISSING_" + label)
    return result


def normalize_scope(raw, now=None):
    if not isinstance(raw, dict):
        raise ReportError("INVALID_SCOPE")
    allowed = {"target", "env", "from", "to", "timezone", "appName", "appNames", "nodeKeys", "step", "sls", "eventCodes", "pageIds", "businessPageIds", "orderFids", "orderNos", "includeIp", "events", "fields", "budget", "boardUrl", "nodeConfig", "configFingerprint", "sourcePolicy", "nodeApps"}
    if set(raw) - allowed:
        raise ReportError("UNKNOWN_SCOPE_FIELDS")
    scope = {"schemaVersion": VERSION}
    if raw.get("sourcePolicy") == SOURCE_POLICY and any(raw.get(key) for key in ("appName", "appNames", "nodeApps")):
        raise ReportError("NODE_SCOPE_MUST_NOT_FILTER_APPS")
    for key in (("target",) if raw.get("sourcePolicy") == SOURCE_POLICY else ("target", "appName")):
        if not text(raw.get(key)) or not isinstance(raw[key], str) or len(raw[key]) > 200:
            raise ReportError("MISSING_" + key)
        scope[key] = raw[key].strip()
    if "appNames" in raw:
        scope["appNames"] = strings(raw["appNames"], "appNames", required=True)
        if scope["appName"] not in scope["appNames"]:
            raise ReportError("INVALID_APP_SCOPE")
    if raw.get("env") not in ("dev", "test", "stage", "prod"):
        raise ReportError("INVALID_ENV")
    scope["env"] = raw["env"]
    if "sourcePolicy" in raw:
        if raw["sourcePolicy"] != SOURCE_POLICY:
            raise ReportError("UNSUPPORTED_SOURCE_POLICY")
        if any(raw.get(key) for key in ("appName", "appNames", "nodeApps")):
            raise ReportError("NODE_SCOPE_MUST_NOT_FILTER_APPS")
        scope["sourcePolicy"] = SOURCE_POLICY
    elif "nodeApps" in raw:
        raise ReportError("UNSUPPORTED_SOURCE_POLICY")
    try:
        tz = ZoneInfo(raw.get("timezone", "Asia/Shanghai"))
        dates = [datetime.fromisoformat(raw[k].replace("Z", "+00:00")) for k in ("from", "to")]
        if any(d.tzinfo is None or d.microsecond for d in dates):
            raise ValueError()
        start, end = [int(d.timestamp()) for d in dates]
        if not 0 < end - start <= 31 * 86400 or start <= 0:
            raise ValueError()
        if end > (now if now is not None else datetime.now(timezone.utc).timestamp()):
            raise ReportError("FUTURE_END_USE_QUERY_TIME")
    except (KeyError, TypeError, ValueError, OSError) as exc:
        raise ReportError("INVALID_TIME_RANGE") from exc
    scope.update({"timezone": str(tz), "from": dates[0].isoformat(), "to": dates[1].isoformat(), "start": start, "end": end})
    for key in ("nodeKeys", "eventCodes", "pageIds", "businessPageIds", "orderFids", "orderNos", "fields"):
        scope[key] = strings(raw.get(key, []), key, key == "nodeKeys")
    # order_type 是业务方自定义标识，允许大写（如 AMS/POS 的 POS）；事件码与字段名仍强制小写。
    if any(not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,63}", x) for x in scope["nodeKeys"]):
        raise ReportError("INVALID_IDENTIFIER")
    for key in ("eventCodes", "fields"):
        if any(not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", x) for x in scope[key]):
            raise ReportError("INVALID_IDENTIFIER")
    if set(scope["fields"]) & DENIED_FIELDS or any(re.search(r"(^|_)(phone|password|token|secret|credential)(_|$)", f) for f in scope["fields"]):
        raise ReportError("SENSITIVE_FIELD_NOT_ALLOWED")
    if "fields" not in raw:
        raise ReportError("MISSING_CONFIG_FIELD_WHITELIST")
    if not {"event_code", "event_id", "order_type", "action_result", "trace_id"}.issubset(scope["fields"]):
        raise ReportError("REQUIRED_ANALYSIS_FIELDS_DISABLED")
    sls = raw.get("sls", {})
    if not isinstance(sls, dict) or not {"project", "logstore", "topic"}.issubset(sls) or set(sls) - {"project", "logstore", "topic", "topics"}:
        raise ReportError("INVALID_SLS_CHANNEL")
    if any(not isinstance(sls.get(k), str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,200}", sls[k]) for k in ("project", "logstore", "topic")):
        raise ReportError("INVALID_SLS_CHANNEL")
    if any("replace-with" in sls[k] for k in ("project", "logstore", "topic")):
        raise ReportError("SCOPE_EXAMPLE_NOT_CONFIGURED")
    scope["sls"] = {k: sls[k] for k in ("project", "logstore", "topic")}
    if "topics" in sls:
        topics = strings(sls["topics"], "SLS_TOPICS", required=True)
        if any(not re.fullmatch(r"[A-Za-z0-9_-]{1,200}", v) for v in topics) or sls["topic"] not in topics:
            raise ReportError("INVALID_SLS_CHANNEL")
        scope["sls"]["topics"] = topics
    step = raw.get("step")
    if step is not None and (not isinstance(step, dict) or set(step) != {"code", "name"} or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", text(step.get("code"))) or not text(step.get("name"))):
        raise ReportError("INVALID_STEP")
    scope["step"] = step
    scope["boardUrl"] = text(raw.get("boardUrl")) or DEFAULT_BOARD_URL
    scope["nodeConfig"] = raw.get("nodeConfig") or {}
    scope["configFingerprint"] = text(raw.get("configFingerprint"))
    if not isinstance(scope["nodeConfig"], dict):
        raise ReportError("INVALID_NODE_CONFIG")
    if type(raw.get("includeIp", False)) is not bool:
        raise ReportError("INVALID_INCLUDE_IP")
    scope["includeIp"] = raw.get("includeIp", False)
    events = raw.get("events", [])
    if not isinstance(events, list) or len(events) > 500:
        raise ReportError("INVALID_EVENTS")
    scope["events"] = []
    for e in events:
        if not isinstance(e, dict) or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", text(e.get("code"))):
            raise ReportError("INVALID_EVENT_CODE")
        if e.get("terminal") and e.get("terminalKind") not in ("fulfill", "close"):
            raise ReportError("MISSING_TERMINAL_KIND")
        scope["events"].append({k: e[k] for k in ("code", "name", "type", "step", "terminal", "terminalKind", "regressive", "eventVer") if k in e})
    scope["events"].sort(key=lambda x: x["code"])
    budget = raw.get("budget", {})
    if not isinstance(budget, dict) or set(budget) - set(DEFAULT_BUDGET):
        raise ReportError("INVALID_BUDGET")
    scope["budget"] = {}
    for key, default in DEFAULT_BUDGET.items():
        value = budget.get(key, default)
        if type(value) is not int or not 0 < value <= 9007199254740991:
            raise ReportError("INVALID_BUDGET")
        scope["budget"][key] = value
    return scope


def bind_scope(out, scope):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True, mode=0o700)
    path = out / "scope.snapshot.json"
    value = {"fingerprint": digest(scope), "scope": scope}
    if path.exists() and load_json(path) != value:
        raise ReportError("SCOPE_CHANGED_USE_NEW_DIRECTORY")
    if not path.exists():
        atomic_json(path, value)
    return value["fingerprint"]


def sql_string(value):
    return "'" + value.replace("'", "''") + "'"


def ambiguous_step_codes(scope):
    """同一事件码在节点内承载多个环节时，码级过滤不足以窄化，必须补 chain_step 约束。"""
    steps = {}
    for e in scope.get("events") or []:
        if e.get("code") and e.get("step"):
            steps.setdefault(e["code"], set()).add(e["step"])
    return {code for code, values in steps.items() if len(values) > 1}


def document_keys(biz):
    kind = text(biz.get("order_type"))
    fids = {text(x) for x in array(biz.get("order_fids")) if text(x)}
    fid = text(biz.get("order_fid"))
    if fid:
        fids.add(fid)
    if fids:
        return [canonical([kind, "fid", f]) for f in sorted(fids)], False
    number = text(biz.get("order_no"))
    return ([canonical([kind, "no", number])] if number else []), bool(number)


PROFILE_KEYS = ("regressiveCodes", "fulfillCodes", "closeCodes", "intentSteps")


def sanitize_config(common, nodes):
    """/api/report/config 的 common + nodes → 分析字典；不持久化 llm 等其余配置。"""
    if not isinstance(common, dict) or not isinstance(nodes, list):
        raise ReportError("INVALID_CONFIG_RESPONSE")
    common = common.get("common", common)
    fields = []
    for f in common.get("bizFields") or []:
        name = f if isinstance(f, str) else f.get("name") if isinstance(f, dict) and f.get("enabled") is not False else None
        if isinstance(name, str) and re.fullmatch(r"[a-z][a-z0-9_]{0,63}", name):
            fields.append(name)
    profile = common.get("defaultProfile") or {}
    result = {
        "sls": {k: (common.get("sls") or {}).get(k) for k in ("topic", "project", "logstore")},
        "apps": [{k: a.get(k) for k in ("name", "platform", "label", "topic") if k in a} for a in common.get("apps") or [] if isinstance(a, dict)],
        "bizFields": fields,
        "chainSteps": [{k: s.get(k) for k in ("code", "name")} for s in common.get("chainSteps") or [] if isinstance(s, dict)],
        "defaultProfile": {k: profile.get(k) for k in PROFILE_KEYS if isinstance(profile.get(k), list)},
        "nodes": [],
        "retrievedAt": datetime.now(timezone.utc).isoformat(),
    }
    for node in nodes:
        if not isinstance(node, dict) or not isinstance(node.get("nodeKey"), str):
            raise ReportError("INVALID_CONFIG_NODE")
        clean = {k: node.get(k) for k in ("nodeKey", "name", "category", "tracked", "pageId", "pageRoute", "stepOrder", "stepNames", "stateNames") + PROFILE_KEYS}
        clean["pages"] = []
        clean["platforms"] = {}
        for platform in ("pc", "rn"):
            profile = (node.get("platforms") or {}).get(platform)
            if not isinstance(profile, dict):
                continue
            clean["platforms"][platform] = {"appNames": list(profile.get("appNames") or []), "pages": []}
            for page in profile.get("pages") or []:
                item = {k: page.get(k) for k in ("pageCode", "pageName", "pagePath", "pageId", "pageRoute", "eventVer")}
                item["platform"] = platform
                item["events"] = [{k: e[k] for k in ("code", "name", "type", "step", "terminal", "terminalKind", "regressive") if k in e} for e in (page.get("events") or []) + (page.get("extraEvents") or []) if isinstance(e, dict)]
                clean["pages"].append(item)
                profile_page = {k: v for k, v in item.items() if k not in ("platform", "events")}
                for field in ("events", "extraEvents"):
                    profile_page[field] = [{k: e[k] for k in ("code", "name", "type", "step", "terminal", "terminalKind", "regressive") if k in e} for e in page.get(field) or [] if isinstance(e, dict)]
                clean["platforms"][platform]["pages"].append(profile_page)
        result["nodes"].append(clean)
    return result


def _norm(value):
    return re.sub(r"\s+", "", str(value or "")).lower()


def _unique(hits, code, candidates):
    if len(hits) == 1:
        return hits[0]
    raise ReportError(code, candidates if not hits else hits)


def usable_nodes(dictionary):
    """已接入且页面事件字典非空的节点；顶层 pageId 不代表已接入，判据是平台页面里的事件数。"""
    return [n for n in dictionary["nodes"] if n.get("tracked") is True and any(p["events"] for p in n["pages"])]


def list_subapps(dictionary):
    """配置侧的子应用分组（节点 category）与可用节点数；配置中心 apps 常为空，分组只能取自节点。"""
    counts = {}
    for node in usable_nodes(dictionary):
        key = node.get("category") or ""
        counts[key] = counts.get(key, 0) + 1
    return [{"subApp": k, "nodes": v} for k, v in sorted(counts.items(), key=lambda x: (-x[1], x[0]))]


def match_subapp(dictionary, token):
    groups = list_subapps(dictionary)
    if not groups:
        raise ReportError("NO_TRACKED_NODES_IN_CONFIG")
    t = _norm(token)
    exact = [g for g in groups if t == _norm(g["subApp"])]
    fuzzy = [g for g in groups if t and t in _norm(g["subApp"])]
    hits = exact or fuzzy
    # 候选一律回显分组与可用节点数，供上层直接出重选卡。
    if len(hits) != 1:
        raise ReportError("SUBAPP_NOT_UNIQUE", hits or groups)
    return hits[0]["subApp"]


def list_nodes(dictionary, subapp):
    """所选子应用下的节点清单；PC 与 RN 页面同属一个节点范围，聚合分析不拆端。"""
    name = match_subapp(dictionary, subapp)
    nodes = []
    for node in usable_nodes(dictionary):
        if (node.get("category") or "") != name:
            continue
        pages = [{"platform": p["platform"], "pageCode": p.get("pageCode"), "pageName": p.get("pageName"),
                  "events": len(p["events"])} for p in node["pages"]]
        nodes.append({"nodeKey": node["nodeKey"], "name": node["name"], "subApp": name,
                      "platforms": sorted({p["platform"] for p in pages}),
                      "events": sum(p["events"] for p in pages), "pages": pages})
    if not nodes:
        raise ReportError("NO_NODES_FOR_SUBAPP", list_subapps(dictionary))
    return sorted(nodes, key=lambda x: (-x["events"], x["nodeKey"]))


def _node_names(node):
    return {_norm(node.get("nodeKey")), _norm(node.get("name"))} - {""}


def match_node(nodes, token):
    t = _norm(token)
    exact = [n for n in nodes if t in _node_names(n)]
    fuzzy = [n for n in nodes if t and any(t in x for x in _node_names(n))]
    return exact or fuzzy


def source_node_key(dictionary, token, subapp=None):
    nodes = usable_nodes(dictionary)
    if subapp is not None:
        # 子应用已知时先按分组收窄，避免跳分组同名节点互相干扰。
        name = match_subapp(dictionary, subapp)
        nodes = [n for n in nodes if (n.get("category") or "") == name]
    hits = match_node(nodes, token)
    if len(hits) != 1 and "-" in str(token):
        hits = match_node(nodes, str(token).rsplit("-", 1)[0])
    return _unique(hits, "NODE_NOT_UNIQUE", nodes)["nodeKey"]


def match_step(node, chain_steps, token):
    t = _norm(token)
    names = dict((s.get("code"), s.get("name")) for s in chain_steps)
    names.update(node.get("stepNames") or {})
    codes = set(node.get("stepOrder") or []) | {e.get("step") for p in node["pages"] for e in p["events"]}
    steps = [{"code": c, "name": names.get(c) or c} for c in sorted(x for x in codes if x)]
    exact = [s for s in steps if t in (_norm(s["code"]), _norm(s["name"]))]
    fuzzy = [s for s in steps if t and t in _norm(s["name"])]
    return _unique(exact or fuzzy, "STEP_NOT_UNIQUE", steps)


def resolve_range(value, now, tz):
    """今天 / 近三天 / 近 7 天截至查询时刻；自定义为自然日半开区间，末日为今天则截至查询时刻。"""
    current = datetime.fromtimestamp(int(now), tz)
    today = current.date()
    day = lambda d: datetime(d.year, d.month, d.day, tzinfo=tz)
    presets = {"today": 1, "今天": 1, "3d": 3, "近三天": 3, "近3天": 3, "7d": 7, "近7天": 7, "近七天": 7}
    key = _norm(value)
    if key in presets:
        return day(today - timedelta(days=presets[key] - 1)), current
    match = re.fullmatch(r"\s*(\d{4}-\d{2}-\d{2})\s*(?:至|到|~|～|--?|—)\s*(\d{4}-\d{2}-\d{2})\s*", str(value))
    if not match:
        raise ReportError("INVALID_RANGE_INPUT")
    try:
        first, last = (date.fromisoformat(x) for x in match.groups())
    except ValueError:
        raise ReportError("INVALID_RANGE_INPUT") from None
    if first > last or last > today or (last - first).days >= 31:
        raise ReportError("INVALID_RANGE_INPUT")
    return day(first), current if last == today else day(last + timedelta(days=1))


def build_scope(dictionary, app, node, range_value, env, step=None, order_fids=(), order_nos=(), include_ip=False, now=None, timezone_name="Asia/Shanghai", page_id_overrides=None, source_policy=None):
    """问卷答案 + 配置字典 → scope；事件码、pageId、字段均由配置推导，不手填。"""
    sub_app = match_subapp(dictionary, app)
    if source_policy not in (None, SOURCE_POLICY):
        raise ReportError("UNSUPPORTED_SOURCE_POLICY")
    if source_policy is None and not dictionary["apps"]:
        raise ReportError("NO_APPS_IN_CONFIG")
    if source_policy is None and dictionary.get("appsSource") != "observed-node-metadata":
        # 子应用是配置侧分组，配置未提供应用↔节点外键；来源必须按所选 nodeKey 从日志发现，不拿整份应用清单当节点来源。
        raise ReportError("APP_SOURCES_NOT_NODE_SCOPED")
    # 来源已按所选 nodeKey 精确发现，PC 与 RN 全部保留；不再按应用名二次匹配。
    # category 是配置侧的子应用分组；节点页面不按平台收窄，PC 与 RN 聚合进同一节点范围。
    pool = [n for n in usable_nodes(dictionary) if (n.get("category") or "") == sub_app]
    exact = [n for n in pool if _norm(node) in _node_names(n)]
    hits = exact
    if not hits and "-" in str(node) and step is None:
        node, step = str(node).rsplit("-", 1)
        hits = match_node(pool, node)
    if not hits:
        hits = match_node(pool, node)
    if len(hits) != 1:
        raise ReportError("NODE_NOT_UNIQUE", [{"nodeKey": n["nodeKey"], "name": n["name"], "category": n.get("category")} for n in hits or pool])
    node_item = hits[0]
    app_items = [] if source_policy else dictionary["apps"]
    app_item = sorted(app_items, key=lambda a: (a.get("name") or "", a.get("platform") or ""))[0] if app_items else None
    pages = list(node_item["pages"])
    if not any(p["events"] for p in pages):
        raise ReportError("NO_EVENTS_FOR_NODE")
    profile = {k: node_item.get(k) if node_item.get(k) is not None else dictionary["defaultProfile"].get(k) for k in PROFILE_KEYS}
    events = {}
    for page in pages:
        for e in page["events"]:
            kind = "fulfill" if e["code"] in (profile["fulfillCodes"] or []) else "close" if e["code"] in (profile["closeCodes"] or []) else e.get("terminalKind") if profile["fulfillCodes"] is None and profile["closeCodes"] is None else None
            entry = {"code": e["code"], "name": e.get("name") or e["code"], "type": e.get("type"), "step": e.get("step"), "terminal": bool(kind), "terminalKind": kind, "regressive": e["code"] in profile["regressiveCodes"] if profile["regressiveCodes"] is not None else bool(e.get("regressive")), "eventVer": page.get("eventVer")}
            # 同一事件码可在不同页面承载不同环节（如 RN 清空商品/清空预约商品）；只有同页同码不同环节才是配置冲突。
            key = (page.get("platform"), page.get("pageCode"), e["code"])
            if key in events and events[key]["step"] != entry["step"]:
                raise ReportError("AMBIGUOUS_EVENT_STEP", {"code": e["code"], "pageCode": page.get("pageCode")})
            events.setdefault(key, entry)
    step_item = match_step(node_item, dictionary["chainSteps"], step) if step else None
    codes = sorted({e["code"] for e in events.values() if step_item and e["step"] == step_item["code"]})
    if step_item and not codes:
        raise ReportError("NO_EVENTS_FOR_STEP", step_item)
    tz = ZoneInfo(timezone_name)
    start, end = resolve_range(range_value, now if now is not None else datetime.now(timezone.utc).timestamp(), tz)
    if any(not dictionary.get("sls", {}).get(k) for k in ("topic", "project", "logstore")):
        raise ReportError("MISSING_SLS_CHANNEL_IN_CONFIG")
    overrides = page_id_overrides or {}
    page_ids = sorted({x for x in [node_item.get("pageId")] + [overrides.get(p.get("pageCode")) or p.get("pageId") for p in pages] if x})
    target = node_item["name"] + ("-" + step_item["name"] if step_item else "")
    app_names = sorted({a["name"] for a in app_items})
    topics = [dictionary["sls"]["topic"]] if source_policy else sorted({a.get("topic") or dictionary["sls"]["topic"] for a in app_items})
    sls = dict(dictionary["sls"])
    sls["topic"] = topics[0]
    if len(topics) > 1:
        sls["topics"] = topics
    return {**({"sourcePolicy": SOURCE_POLICY} if source_policy else {}), "target": target, "env": env, "from": start.isoformat(), "to": end.isoformat(), "timezone": timezone_name,
            **({"appName": app_item["name"], **({"appNames": app_names} if len(app_names) > 1 else {})} if app_item else {}),
            "nodeKeys": [node_item["nodeKey"]], "step": step_item, "sls": sls,
            "eventCodes": codes, "pageIds": page_ids, "orderFids": list(order_fids), "orderNos": list(order_nos), "includeIp": include_ip,
            "events": [{k: v for k, v in e.items() if v is not None} for e in sorted(events.values(), key=lambda item: (item["code"], item["step"] or ""))],
            "fields": [f for f in dictionary["bizFields"] if f not in DENIED_FIELDS and not re.search(r"(^|_)(phone|password|token|secret|credential)(_|$)", f)],
            "boardUrl": dictionary.get("boardUrl") or DEFAULT_BOARD_URL, "configFingerprint": digest({k: v for k, v in dictionary.items() if k != "retrievedAt"}),
            "nodeConfig": {"nodeKey": node_item["nodeKey"], "name": node_item["name"], "category": node_item.get("category"), "stepOrder": node_item.get("stepOrder") or [], "stepNames": node_item.get("stepNames") or {}, **profile}}


# ── 本地核心指标产物（kpi.json）校验：纯函数，不做 IO ──

KPI_DIMENSIONS = ("docKpis", "flowKpis", "funnel", "docTypeStats", "regressions", "failures")


def expected_compute_scope(scope):
    """scope → 本地计算应有的固定范围（毫秒、左闭右开、单据用 nodeKey:FID 联合键）。"""
    if scope["orderNos"]:
        raise ReportError("COMPUTE_SAMPLE_REQUIRES_FID_NOT_ORDER_NUMBER")
    if len(scope["nodeKeys"]) > 100 or len(scope["orderFids"]) > 100:
        raise ReportError("COMPUTE_TARGET_LIMIT")
    if scope["orderFids"] and len(scope["nodeKeys"]) != 1:
        raise ReportError("SAMPLE_FID_REQUIRES_SINGLE_NODE")
    expected = {"store": "sls", "from": scope["start"] * 1000, "to": scope["end"] * 1000,
                "env": scope["env"], "orderTypes": scope["nodeKeys"]}
    if scope.get("appName"):
        expected["app"] = scope["appName"]
    if len(scope.get("appNames", [])) > 1:
        expected["apps"] = scope["appNames"]
    if scope.get("sourcePolicy") == SOURCE_POLICY:
        expected.update({"sourcePolicy": SOURCE_POLICY})
    else:
        expected["topics"] = scope["sls"].get("topics", [scope["sls"]["topic"]])
    if scope["orderFids"]:
        expected["orderFids"] = [scope["nodeKeys"][0] + ":" + fid for fid in scope["orderFids"]]
    return expected


def validate_node_profile(summary, scope):
    """结果里的节点口径必须与生成 scope 的配置一致；不一致说明配置已变，必须重新 discover。"""
    expected = scope.get("nodeConfig") or {}
    if not expected:
        raise ReportError("MISSING_CONFIG_DERIVED_SCOPE")
    profile = next((p for p in (summary.get("config") or {}).get("chains", []) if p.get("orderType") == expected["nodeKey"]), None)
    if not profile:
        raise ReportError("KPI_NODE_PROFILE_MISSING")
    for key in ("stepOrder", "stepNames") + PROFILE_KEYS:
        if expected.get(key) is not None and profile.get(key) != expected[key]:
            raise ReportError("CONFIG_CHANGED_REDISCOVER", {"field": key})


def validate_kpi_view(kpi, scope):
    if not isinstance(kpi, dict) or kpi.get("complete") is not True or kpi.get("source") != "local-compute":
        raise ReportError("INVALID_KPI_VIEW")
    if not all(text(kpi.get(k)) for k in ("computeRunId", "analyzerVersion", "analyzerDigest", "configFingerprint")):
        raise ReportError("INVALID_KPI_VIEW")
    if kpi.get("fingerprint") != digest(scope):
        raise ReportError("KPI_FINGERPRINT_MISMATCH")
    if kpi.get("configFingerprint") != scope["configFingerprint"]:
        raise ReportError("CONFIG_CHANGED_REDISCOVER", {"field": "configFingerprint"})
    actual = kpi.get("scope") or {}
    expected = expected_compute_scope(scope)
    for key in ("store", "from", "to", "env", "app"):
        if actual.get(key) != expected.get(key):
            raise ReportError("KPI_SCOPE_MISMATCH", {"field": key})
    for key in ("apps", "topics"):
        if sorted(actual.get(key) or []) != sorted(expected.get(key) or []):
            raise ReportError("KPI_SCOPE_MISMATCH", {"field": key})
    for key in ("sourcePolicy", "nodeApps"):
        if actual.get(key) != expected.get(key):
            raise ReportError("KPI_SCOPE_MISMATCH", {"field": key})
    if sorted(actual.get("orderTypes") or []) != sorted(expected["orderTypes"]) or sorted(actual.get("orderFids") or []) != sorted(expected.get("orderFids") or []):
        raise ReportError("KPI_TARGET_MISMATCH")
    if actual.get("compare") or actual.get("chain") or actual.get("parentResultId"):
        raise ReportError("UNEXPECTED_KPI_SCOPE")
    summary = kpi.get("summary")
    if not isinstance(summary, dict) or not isinstance(kpi.get("quality"), dict):
        raise ReportError("KPI_WITHOUT_COMPLETE_RESULT")
    # 本地产物必须完整未分页；出现分页标记说明拿到的是看板传输态，不能当完整维度使用。
    if summary.get("dimensions") or summary.get("displayPage") or any((item or {}).get("edgePage") or (item or {}).get("reasonPage") for item in summary.get("docKpis") or []):
        raise ReportError("KPI_PAGINATED_INCOMPLETE")
    for key in ("docKpis", "flowKpis", "funnel", "docTypeStats"):
        if not isinstance(summary.get(key), list):
            raise ReportError("KPI_DIMENSION_MISSING", {"dimension": key})
    bottlenecks = summary.get("bottlenecks") or {}
    for key in ("regressiveByStep", "failByEvent"):
        if not isinstance(bottlenecks.get(key), list):
            raise ReportError("KPI_DIMENSION_MISSING", {"dimension": key})
    validate_node_profile(summary, scope)


def require_quality(kpi):
    """业务质量与时间覆盖必须完整；覆盖段用毫秒，需无缝铺满固定窗口。"""
    quality = kpi["quality"]
    window = kpi["scope"]
    status = quality.get("componentStatus") or {}
    if quality.get("complete") is not True or quality.get("source") != window.get("store") or status.get("business") != "ready":
        raise ReportError("KPI_BUSINESS_INCOMPLETE")
    if status.get("compare") != "unsupported" or status.get("pageStats") != "unsupported" or status.get("jsErrors") != "unsupported":
        raise ReportError("KPI_COMPONENT_STATUS_UNDECLARED")
    coverage = sorted(quality.get("coverage") or [], key=lambda x: x["from"])
    cursor = window["from"]
    for segment in coverage:
        if segment.get("complete") is not True or segment.get("from") != cursor or segment.get("to", cursor) <= cursor:
            raise ReportError("KPI_COVERAGE_INCOMPLETE")
        cursor = segment["to"]
    if cursor != window["to"]:
        raise ReportError("KPI_COVERAGE_INCOMPLETE")
