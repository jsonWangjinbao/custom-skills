"""报告成品的机械化门禁：结构、根因深度、隐私、精度与数字溯源；只读产物，不改报告。

设计原则：
- 只判可机械判定的部分，不评价观点好坏；判不了的（业务解释是否成立）留给 check 的 blockers 与人工。
- 数字溯源采用「底稿数值 + 单位换算 + 比率 + 连续子段和 + 报告内算式」的白名单，命中不了即视为不可溯源，
  逼迫自行汇总的数字在报告里写出算式，从而可复核。
"""
import re
from pathlib import Path

from report_core import ReportError, load_json

SECTIONS = ("口径说明", "核心指标总览", "问题清单", "页面交互优化清单", "埋点价值小结", "数据质量与受限项")
PROBLEM_POINTS = ("现象", "数据证据", "业务影响", "根因归纳", "建议", "为什么只有埋点能看见")
NO_FINDING_STATEMENT = "未发现有充分证据支持的高影响问题"
# 计数字段：用于连续子段和（报告常写「TOP 6 合计」）。
COUNT_KEYS = ("count", "events", "abnormal", "fail", "validate_fail", "success", "unknown", "cancel",
              "totalSubmissions", "abnormalDocuments", "involvedDocuments", "docTotal", "closedCount",
              "actionTotal", "actionSuccess", "submissions", "samples", "eventCount")

DATE_TIME = re.compile(r"\d{4}-\d{2}-\d{2}|\d{1,2}:\d{2}(:\d{2})?|\d{4}/\d{1,2}/\d{1,2}")
QUOTED = re.compile(r"[「『\"“]([^」』\"”]{6,})[」』\"”]")
IPV4 = re.compile(r"(?<![A-Za-z0-9_.])((?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)\.){3}(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)(?![A-Za-z0-9_.])")
PHONE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
PERCENT = re.compile(r"(?<![A-Za-z0-9_.])(\d+(?:\.\d+)?)\s*%")
# 整数溯源阈值：3 位以上（≥100）；带小数点的数字不当整数校验（如 119.4 分钟），避免拿整数部分误判。
BIGINT = re.compile(r"(?<![A-Za-z0-9_.\-])(\d{1,3}(?:,\d{3})+|\d{3,})(?![A-Za-z0-9_,]|\.\d)")
LONG_DECIMAL_PCT = re.compile(r"(?<![A-Za-z0-9_.])(\d+\.\d{5,})\s*%")
SUM_EXPR = re.compile(r"(?<![A-Za-z0-9_.])(\d{1,3}(?:,\d{3})+|\d+)((?:\s*\+\s*(?:\d{1,3}(?:,\d{3})+|\d+))+)(?![A-Za-z0-9_]|\.\d)")
PROBLEM_HEAD = re.compile(r"^###\s*问题\s*\d+", re.MULTILINE)
# 只有「紧跟计数的引号」才当接口报文校验（报告里报文引用固定写成「…」×N）；
# 组织名、行为描述、建议的 UI 文案同样用「」，不能一并要求溯源。
MESSAGE_WITH_COUNT = re.compile(r"[「『\"“]([^」』\"”]{6,})[」』\"”]\s*[×xX]\s*\d+")
SENTENCE_SPLIT = re.compile(r"[。；;\n]")


def _plain_variants(value):
    """不涉单位的写法：原值、四舍五入、比率转百分数。"""
    out = set()
    number = float(value)
    for digits in (0, 1, 2, 3, 4):
        out.add(round(number, digits))
        if 0 < abs(number) <= 1:
            out.add(round(number * 100, digits))
    return out


def _time_variants(value):
    """毫秒转秒/分/时：只对带时间单位的报告数字生效，否则任意百分数都能被某个换算值巧合命中。"""
    out = set()
    number = float(value)
    if abs(number) < 1000:
        return out
    for digits in (0, 1, 2, 3):
        out.add(round(number / 1000, digits))
        out.add(round(number / 60000, digits))
        out.add(round(number / 3600000, digits))
    return out


def collect_numbers(value, numbers, timed, counters):
    """递归收集底稿里的全部数值与数字串；按列表收集计数序列，供连续子段和。"""
    if isinstance(value, bool) or value is None:
        return
    if isinstance(value, (int, float)):
        numbers.update(_plain_variants(value))
        timed.update(_time_variants(value))
        if isinstance(value, int) and 0 < value < 10 ** 7:
            counters.append(value)
        return
    if isinstance(value, str):
        if re.fullmatch(r"\d{1,19}", value):
            numbers.update(_plain_variants(int(value)))
            timed.update(_time_variants(int(value)))
            if 0 < int(value) < 10 ** 7:
                counters.append(int(value))
        # 账号 ID、单号、store_id 嵌在字符串里（如 accountKey、documentKey）；同样属于可溯源标识。
        for run in re.findall(r"\d{4,}", value):
            numbers.add(int(run))
        return
    if isinstance(value, list):
        local = []
        for item in value:
            if isinstance(item, dict):
                for key, sub in item.items():
                    if key in COUNT_KEYS and isinstance(sub, int) and not isinstance(sub, bool):
                        local.append(sub)
                    collect_numbers(sub, numbers, timed, counters)
            else:
                collect_numbers(item, numbers, timed, counters)
        # 连续子段和：覆盖「TOP N 合计」「其中三类合计」这类报告写法。
        for start in range(len(local)):
            running = 0
            for end in range(start, len(local)):
                running += local[end]
                if running < 10 ** 7:
                    numbers.update(_plain_variants(running))
                    counters.append(running)
        return
    if isinstance(value, dict):
        for item in value.values():
            collect_numbers(item, numbers, timed, counters)


def _matches(token, numbers, timed=frozenset(), allow_time=False):
    clean = token.replace(",", "")
    value = float(clean)
    # 必须按报告写法自身的精度比对：若允许四舍五入到 0 位，35.62% 会因为底稿存在整数 36 而误放行。
    digits = min(len(clean.split(".")[1]), 4) if "." in clean else 0
    pool = numbers | timed if allow_time else numbers
    return round(value, digits) in pool


TIME_UNIT = re.compile(r"^\s*(秒|毫秒|分钟|分|小时|ms|s\b|h\b)")


def _allow_time(text, end):
    return bool(TIME_UNIT.match(text[end:end + 6]))


def _sentence_has_fraction(sentence, target, numbers):
    """百分数不能直接溯源时，要求同一句里给出分子/分母：两个可溯源整数且比值等于该百分数。
    这比全局两两比值严格（后者几乎能凑出任意百分数，校验形同虚设），也迫报告自证算式。"""
    ints = [int(token.replace(",", "")) for token in re.findall(r"(?<![A-Za-z0-9_.])(\d{1,3}(?:,\d{3})+|\d+)(?![A-Za-z0-9_,])", sentence)]
    known = [value for value in ints if _matches(str(value), numbers)]
    for numerator in known:
        for denominator in known:
            if denominator and round(numerator / denominator * 100, 2) == round(target, 2):
                return True
            if denominator and round(numerator / denominator * 100, 1) == round(target, 1) and target == round(target, 1):
                return True
    return False


def mask_quoted(text):
    """把引号内报文原文替换为等长占位：报文里的数字与小数位不参与溯源与精度校验。"""
    def replacer(match):
        return "「" + "＃" * len(match.group(1)) + "」"
    return QUOTED.sub(replacer, text)


def structure_violations(text):
    violations = []
    headings = [line.strip() for line in text.splitlines() if line.strip().startswith("## ")]
    for index, keyword in enumerate(SECTIONS):
        if not any(keyword in heading for heading in headings):
            violations.append({"code": "REPORT_SECTION_MISSING", "detail": keyword})
    ordered = [heading for heading in headings if any(keyword in heading for keyword in SECTIONS)]
    positions = [next(i for i, h in enumerate(headings) if h == heading) for heading in ordered]
    if positions != sorted(positions):
        violations.append({"code": "REPORT_SECTION_ORDER", "detail": "六节顺序与模板不一致"})
    blocks = re.split(r"^###\s*", text, flags=re.MULTILINE)[1:]
    problems = [block for block in blocks if block.startswith("问题")]
    if not problems and NO_FINDING_STATEMENT not in text:
        violations.append({"code": "REPORT_NO_PROBLEMS_AND_NO_STATEMENT", "detail": "没有问题小节，也没有写明「未发现有充分证据支持的高影响问题」"})
    for block in problems:
        title = block.splitlines()[0]
        for point in PROBLEM_POINTS:
            if point not in block:
                violations.append({"code": "REPORT_PROBLEM_POINT_MISSING", "detail": f"{title[:40]} 缺 {point}"})
        if not re.search(r"^\s*6\.", block, flags=re.MULTILINE):
            violations.append({"code": "REPORT_PROBLEM_POINT_MISSING", "detail": f"{title[:40]} 六点未编号到 6"})
    return violations


def depth_violations(text, evidence, masked):
    """根因深度：底稿里有业务码，报告就必须写到业务码；引号内报文必须能在底稿找到。"""
    violations = []
    codes, messages = set(), []
    for action in evidence.get("actions") or []:
        for cause in action.get("rootCauses") or []:
            if cause.get("apiCode"):
                codes.add(str(cause["apiCode"]))
            if cause.get("message"):
                messages.append(cause["message"])
    if codes and not any(code in text for code in codes):
        violations.append({"code": "REPORT_ROOT_CAUSE_NOT_DRILLED", "detail": f"底稿存在业务码 {sorted(codes)[:5]}，报告未引用任何一个"})
    for quote in [match.group(1) for match in MESSAGE_WITH_COUNT.finditer(text)]:
        cleaned = re.sub(r"\s+", "", quote)
        # 允许省略号截断：每段（≥6 字）都必须是某条报文原文的子串。
        fragments = [part for part in re.split(r"…|\.\.\.", cleaned) if len(part) >= 6]
        if not fragments:
            continue
        pool = [re.sub(r"\s+", "", message) for message in messages]
        for fragment in fragments:
            if not any(fragment in message for message in pool):
                violations.append({"code": "REPORT_MESSAGE_UNTRACEABLE", "detail": f"带计数的报文引用在底稿里找不到：{quote[:60]}"})
                break
    return violations


def privacy_violations(text):
    violations = []
    for match in IPV4.finditer(text):
        violations.append({"code": "REPORT_FULL_IP_LEAKED", "detail": match.group(0)})
    for match in PHONE.finditer(text):
        violations.append({"code": "REPORT_PHONE_LEAKED", "detail": match.group(0)[:3] + "********"})
    return violations


def precision_violations(masked):
    return [{"code": "REPORT_RATIO_PRECISION", "detail": match.group(0)} for match in LONG_DECIMAL_PCT.finditer(masked)]


def trace_violations(masked, numbers, timed):
    violations = []
    # 报告内算式：各项可溯源才把和加入白名单，等价于要求自行汇总必须写出算式。
    for head, tail in SUM_EXPR.findall(masked):
        parts = [head] + [part.strip() for part in tail.split("+") if part.strip()]
        if len(parts) > 1 and all(_matches(part, numbers) for part in parts):
            numbers.update(_plain_variants(sum(int(part.replace(",", "")) for part in parts)))
    for sentence in SENTENCE_SPLIT.split(masked):
        for match in PERCENT.finditer(sentence):
            percent = match.group(1)
            if _matches(percent, numbers) or _sentence_has_fraction(sentence, float(percent), numbers):
                continue
            violations.append({"code": "REPORT_PERCENT_UNTRACEABLE",
                               "detail": f"{percent}% 既不在底稿也不在同句分子/分母里；写成 a/b 或把分母写进同一句"})
    for match in BIGINT.finditer(masked):
        # HTTP 状态码是协议事实不是底稿数据（报告里必然出现 HTTP 200），不当数字溯源。
        if re.search(r"HTTP\s*$", masked[max(0, match.start() - 8):match.start()], re.IGNORECASE):
            continue
        if not _matches(match.group(1), numbers, timed, _allow_time(masked, match.end())):
            violations.append({"code": "REPORT_NUMBER_UNTRACEABLE", "detail": match.group(0)})
    return violations


def verify_report(out):
    out = Path(out)
    path = out / "report.md"
    if not path.exists():
        raise ReportError("REPORT_FILE_REQUIRED")
    text = path.read_text(encoding="utf-8")
    snapshot = load_json(out / "scope.snapshot.json")
    evidence = load_json(out / "evidence.json")
    kpi = load_json(out / "kpi.json")
    quality = load_json(out / "quality.json") if (out / "quality.json").exists() else {}
    numbers, timed, counters = set(), set(), []
    for source in (evidence, kpi, quality, snapshot["scope"]):
        collect_numbers(source, numbers, timed, counters)
    masked = mask_quoted(DATE_TIME.sub("　", text))
    violations = (structure_violations(text) + depth_violations(text, evidence, masked)
                  + privacy_violations(masked) + precision_violations(masked)
                  + trace_violations(masked, numbers, timed))
    result = {"complete": not violations, "report": str(path), "violationCount": len(violations),
              "violations": violations[:40], "universeSize": len(numbers)}
    if violations:
        # 违规码并入异常码（沿用 REPORT_BLOCKED: 的约定），调用方无需展开 details 就知道踩了哪条规则。
        codes = ",".join(sorted({item["code"] for item in violations}))
        raise ReportError("REPORT_GATE_FAILED:" + codes, {"count": len(violations), "violations": violations[:20]})
    return result
