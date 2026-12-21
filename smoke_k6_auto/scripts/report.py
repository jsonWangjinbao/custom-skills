#!/usr/bin/env python3
"""校验冒烟计划、复测范围和实测记录，按模板输出。"""

import argparse
from collections import Counter
import hashlib
import html
import json
from pathlib import Path
import re
import sys
from urllib.parse import quote

LABELS = {"passed": "通过", "failed": "失败", "partial": "部分覆盖", "blocked": "阻塞",
          "not_run": "未执行", "needs_confirmation": "待确认"}
KINDS = {"execution", "screenshot", "network", "readback"}
CAUSES = {"confirmed": "已确认", "suspected": "疑似", "unknown": "归因待定位"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def text(obj, key):
    value = obj.get(key) if isinstance(obj, dict) else None
    require(isinstance(value, str) and bool(value.strip()), f"{key} 必须填写非空文本")
    return value.strip()


def flag(obj, key):
    require(type(obj.get(key)) is bool, f"{key} 必须为布尔值")
    return obj[key]


def sequence(value, label):
    require(isinstance(value, list), f"{label} 必须为数组")
    return value


def indexed(value, label):
    result = {}
    for row in sequence(value, label):
        key = text(row, "id")
        require(row["id"] == key and re.fullmatch(r"[A-Za-z0-9_-]+", key), f"{label} 编号只能包含字母、数字、下划线或连字符")
        require(key not in result, f"{label} 编号重复：{key}")
        result[key] = row
    return result


def strings(value, label, nonempty=False):
    sequence(value, label)
    require(all(isinstance(item, str) and item.strip() for item in value), f"{label} 必须包含非空文本")
    require(not nonempty or bool(value), f"{label} 不得为空")
    return value


def validate_plan(plan):
    text(plan, "scope")
    text(plan, "target_build")
    cases = indexed(plan.get("cases"), "用例")
    require(bool(cases), "计划至少包含一条用例")
    for case in cases.values():
        for key in ("title", "source", "preconditions", "data"):
            text(case, key)
        flag(case, "source_confirmed")
        strings(case.get("steps"), "操作步骤", True)
        assertions = indexed(case.get("assertions"), "断言")
        require(bool(assertions), f"{case['id']} 至少包含一个断言")
        for item in assertions.values():
            text(item, "expected")
            required = strings(item.get("evidence"), "必需证据", True)
            require(set(required) <= KINDS and len(required) == len(set(required)), "证据类型无效或重复")
            require("execution" in required, "每个断言必须保留 execution 执行证据")
            if flag(item, "visual"):
                require("screenshot" in required, "可视断言必须要求 screenshot")
            na = item.get("not_applicable", {})
            require(isinstance(na, dict) and set(na) <= KINDS - {"execution"}, "不适用类型无效")
            require(not set(na) & set(required), "必需证据不能同时标为不适用")
            for kind in ({"screenshot", "network"} - set(required)) | set(na):
                text(na, kind)
    return cases


def plan_digest(plan):
    validate_plan(plan)
    raw = json.dumps(plan, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def screenshot_readable(ref):
    path = Path(ref)
    if not path.is_absolute():
        return False
    try:
        with path.open("rb") as source:
            head = source.read(16)
        return (head.startswith(b"\x89PNG\r\n\x1a\n") or head.startswith(b"\xff\xd8\xff") or
                (head.startswith(b"RIFF") and head[8:12] == b"WEBP"))
    except OSError:
        return False


def aggregate(statuses):
    if "failed" in statuses:
        return "failed"
    if all(status == "passed" for status in statuses):
        return "passed"
    if any(status in ("passed", "partial") for status in statuses):
        return "partial"
    return next(status for status in ("needs_confirmation", "blocked", "not_run") if status in statuses)


def evaluate(plan, result):
    cases = validate_plan(plan)
    require(result.get("plan_digest") == plan_digest(plan), "计划版本不匹配；不得执行后修改预期或降低取证要求")
    run = text(result, "run_id")
    number = result.get("round")
    require(type(number) is int and number > 0, "round 必须为正整数")
    if "retry_cases" in result:
        subset = strings(result["retry_cases"], "复测范围", True)
        require(number > 1 and len(set(subset)) == len(subset) and set(subset) <= cases.keys(),
                "复测范围需指定原计划中不重复的用例编号")
        cases = {key: case for key, case in cases.items() if key in subset}
    context = result.get("context")
    for key in ("platform", "environment", "driver", "role", "actual_build", "build_evidence"):
        text(context, key)
    build_ok = flag(context, "build_verified") and context["actual_build"] == plan["target_build"]
    actual_cases = indexed(result.get("cases"), "实测用例")
    require(set(actual_cases) <= set(cases), "实测包含计划之外的用例编号")
    keys = {f"{case['id']}/{a['id']}" for case in cases.values() for a in case["assertions"]}
    evidence = indexed(result.get("evidence"), "证据")
    image_paths = set()
    for item in evidence.values():
        require(item.get("kind") in KINDS, "证据类型无效")
        for field in ("ref", "summary", "operation_id"):
            text(item, field)
        require(item.get("run_id") == run and type(item.get("round")) is int and item["round"] == number,
                f"{item['id']} 不是本轮证据")
        targets = strings(item.get("assertions"), "证据覆盖断言", True)
        require(set(targets) <= keys and len(set(targets)) == len(targets), f"{item['id']} 覆盖未知或重复断言")
        if item["kind"] == "screenshot":
            path = str(Path(item["ref"]).resolve())
            require(path not in image_paths, "同图请复用证据编号，不要重复登记")
            image_paths.add(path)
    used, rows, gaps, failed = set(), [], [], set()
    for case_id, case in cases.items():
        current = actual_cases.get(case_id)
        assertions = indexed(current.get("assertions"), "实测断言") if current else {}
        require(set(assertions) <= {a["id"] for a in case["assertions"]}, f"{case_id} 含未知断言")
        ready = flag(current, "preconditions_met") if current else False
        if current and not ready:
            text(current, "reason")
            text(current, "next_step")
        evaluated = []
        for planned in case["assertions"]:
            key = f"{case_id}/{planned['id']}"
            actual = assertions.get(planned["id"], {"status": "not_run", "actual": "未提供执行记录",
                         "reason": "未提供执行记录", "next_step": "核实前置条件后执行本断言", "evidence": []})
            status = actual.get("status")
            require(status in LABELS, f"{key} 状态无效")
            observed = text(actual, "actual")
            require(observed.lower().strip("。.!！ ") not in {"正常", "成功", "通过", "符合预期", "ok", "pass"},
                    f"{key} 实测必须写具体数据或状态")
            if status in ("passed", "failed", "partial"):
                text(current, "actions")
                operation = text(actual, "operation_id")
            else:
                operation = actual.get("operation_id")
            if status not in ("passed", "failed"):
                text(actual, "reason")
                text(actual, "next_step")
            refs = strings(actual.get("evidence"), "断言证据")
            require(len(refs) == len(set(refs)) and set(refs) <= set(evidence), f"{key} 引用了重复或不存在的证据")
            available, local_gaps = set(), []
            for ref in refs:
                item = evidence[ref]
                require(key in item["assertions"] and operation == item["operation_id"], f"{key}/{ref} 操作或覆盖关系不符")
                used.add((ref, key))
                if item["kind"] == "screenshot" and not screenshot_readable(item["ref"]):
                    local_gaps.append(f"{ref} 截图不可读取或不是支持的图片")
                else:
                    available.add(item["kind"])
            if status in ("passed", "failed", "partial"):
                missing = set(planned["evidence"]) - available
                if missing:
                    local_gaps.append("缺必需证据：" + "、".join(sorted(missing)))
            if current and not ready:
                local_gaps.append("前置条件未满足：" + current["reason"])
            if not build_ok:
                local_gaps.append("目标构建未核实或实际为其他构建；目标改动尚未验证")
            if not case["source_confirmed"]:
                local_gaps.append("业务依据待确认：" + case["source"])
            if status not in ("passed", "failed"):
                local_gaps.append(actual["reason"])
            if status == "passed" and local_gaps:
                status = "needs_confirmation" if not case["source_confirmed"] else "partial"
            if status == "failed":
                failed.add(key)
            next_step = actual.get("next_step") or (current or {}).get("next_step") or "补齐列出的条件或证据后复测；结果未知的写入先只读核实"
            gaps.extend(f"{key}：{gap}" for gap in local_gaps)
            evaluated.append(dict(planned, key=key, status=status, actual=observed, evidence=refs,
                                  gaps=local_gaps, next_step=next_step))
        rows.append(dict(case, actions=(current or {}).get("actions", "未执行"), assertions=evaluated,
                         status=aggregate([a["status"] for a in evaluated])))
    require(used == {(e["id"], key) for e in evidence.values() for key in e["assertions"]}, "存在未回写到断言的证据或覆盖关系")
    issues = indexed(result.get("issues"), "问题")
    for issue in issues.values():
        require(issue.get("assertion") in failed, "问题必须关联本轮失败断言")
        for key in ("title", "impact", "cause", "retest"):
            text(issue, key)
        require(issue.get("cause_status") in CAUSES, "问题归因状态无效")
    require({i["assertion"] for i in issues.values()} == failed, "每个失败断言必须有问题明细")
    counts = dict.fromkeys(LABELS, 0)
    counts.update(Counter(row["status"] for row in rows))
    incomplete = bool(gaps) or any(counts[s] for s in LABELS if s not in ("passed", "failed"))
    conclusion = "发现失败" if counts["failed"] else ""
    if incomplete:
        conclusion += ("；" if conclusion else "") + "验证未完成"
    return {"cases": rows, "counts": counts, "gaps": gaps, "conclusion": conclusion or "通过", "issues": issues}


def assess(plan, result, previous=None):
    current = evaluate(plan, result)
    require(result["round"] == 1 or previous is not None, "复测必须提供上一轮记录")
    if previous is not None:
        require(previous.get("run_id") == result["run_id"] and previous.get("round") == result["round"] - 1,
                "上一轮记录必须来自同一任务且轮次连续")
        current["previous"] = evaluate(plan, previous)
        if "retry_cases" in result:
            pending = {case["id"] for case in current["previous"]["cases"] if case["status"] != "passed"}
            require(pending <= set(result["retry_cases"]), "增量复测须覆盖上轮全部失败和未验用例")
            for key in ("platform", "environment", "role"):
                require(result["context"][key] == previous["context"][key], "平台、环境或角色变化时须重新核实全量计划")
        old_images = {str(Path(e["ref"]).resolve()) for e in previous["evidence"] if e["kind"] == "screenshot"}
        new_images = {str(Path(e["ref"]).resolve()) for e in result["evidence"] if e["kind"] == "screenshot"}
        require(not old_images & new_images, "复测截图路径须与上一轮分开，不能覆盖或复用旧现场")
    return current


def retry_scope(plan, previous):
    assessed = evaluate(plan, previous)
    pending = [case for case in assessed["cases"] if case["status"] != "passed"]
    return {
        "run_id": previous["run_id"], "round": previous["round"] + 1,
        "plan_digest": previous["plan_digest"], "retry_cases": [case["id"] for case in pending],
        "review": [{"case": case["id"], "status": case["status"],
                    "assertions": [item["key"] for item in case["assertions"] if item["status"] != "passed"],
                    "preconditions": case["preconditions"]} for case in pending],
    }


def md(value):
    value = html.escape(str(value), quote=False)
    return re.sub(r"([\\`*_\[\]|])", r"\\\1", value).replace("\r", "").replace("\n", "<br>")


def image_destination(ref):
    # Local chat images use a bare absolute path. Escape only characters that
    # could break the Markdown destination or change the URL's meaning.
    return re.sub(r"[\s\x00-\x1f\x7f%#?&<>()\[\]\\\x22\x27]",
                  lambda match: quote(match.group(), safe=""), ref)


def markdown(lines):
    output = ""
    previous = ""
    for line in lines:
        separator = "\n" if line.startswith("|") and previous.startswith("|") else "\n\n"
        output += (separator if output else "") + line
        previous = line
    return output + "\n"


def render_plan(plan):
    validate_plan(plan)
    lines = [f"# 冒烟用例｜{md(plan['scope'])}", f"目标构建：{md(plan['target_build'])}",
             f"用例版本：{plan_digest(plan)[:12]}", "无需额外确认即可执行已明确且已授权的检查；歧义与授权缺口先确认。"]
    for case in plan["cases"]:
        lines += [f"## {case['id']}｜{md(case['title'])}", f"依据：{md(case['source'])}",
                  f"前置条件：{md(case['preconditions'])}；数据：{md(case['data'])}"]
        lines += [f"{i}. {md(step)}" for i, step in enumerate(case["steps"], 1)]
        for a in case["assertions"]:
            na = "；".join(f"{kind} 不适用：{reason}" for kind, reason in a.get("not_applicable", {}).items())
            lines.append(f"- {case['id']}/{a['id']}：{md(a['expected'])}；证据：{', '.join(a['evidence'])}。{md(na)}")
    return markdown(lines)


def timing_lines(path):
    events = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    require(events, "计时文件为空")
    for event in events:
        require(event["phase"] in ("ai", "web", "form", "page", "network", "device") and
                type(event["start"]) is int and type(event["end"]) is int and
                0 <= event["start"] <= event["end"], "计时区间无效")

    def covered(rows):
        total = end = 0
        for row in sorted(rows, key=lambda item: item["start"]):
            total += max(0, row["end"] - max(end, row["start"]))
            end = max(end, row["end"])
        return total

    span = max(event["end"] for event in events) - min(event["start"] for event in events)
    parts = [f"观测区间 {span} ms", f"未标记间隔 {span - covered(events)} ms"]
    for phase, label in (("ai", "模型调用"), ("web", "Playwright 调用"), ("device", "设备操作"),
                         ("page", "页面等待"), ("network", "接口观察"), ("form", "表单执行")):
        rows = [event for event in events if event["phase"] == phase]
        if rows:
            parts.append(f"{label} {covered(rows)} ms")
    forms = [event for event in events if event["phase"] == "form"]
    if forms:
        if all("fieldMs" in event for event in forms):
            parts.append(f"字段执行累计 {sum(event['fieldMs'] for event in forms)} ms")
        if any(event.get("nativeLogMs") for event in forms):
            parts.append(f"原生日志读取 {sum(event.get('nativeLogMs', 0) for event in forms)} ms")
        parts.extend([f"表单驱动累计 {sum(event['driverMs'] for event in forms)} ms",
                      f"表单等待累计 {sum(event['uiWaitMs'] for event in forms)} ms"])
        durations = [value for event in forms for value in event["networkMs"]]
        if durations:
            parts.append(f"请求 {len(durations)} 次，最长 {max(durations)} ms")
    return "，".join(parts) + "。各阶段可能重叠。"


def render_report(plan, result, previous=None, image_mode="embed", timeline=None):
    assessed = assess(plan, result, previous)
    context = result["context"]
    lines = [f"# 冒烟结果｜{md(plan['scope'])}", "## 1. 结论摘要", f"**本轮结论：{assessed['conclusion']}**",
             f"任务：{md(result['run_id'])}；第 {result['round']} 轮" + ("（复测）" if previous else ""),
             f"平台：{md(context['platform'])}；环境：{md(context['environment'])}；驱动：{md(context['driver'])}；角色：{md(context['role'])}",
             f"目标构建：{md(plan['target_build'])}；实际构建：{md(context['actual_build'])}；构建依据：{md(context['build_evidence'])}",
             f"计划 {len(assessed['cases'])} 条；" + "；".join(f"{LABELS[s]} {n}" for s, n in assessed["counts"].items())]
    if "retry_cases" in result:
        skipped = [case["id"] for case in plan["cases"] if case["id"] not in result["retry_cases"]]
        lines[2] = f"**增量复测结论：{assessed['conclusion']}**"
        lines.append(f"原计划 {len(plan['cases'])} 条。本轮未重跑 {'、'.join(skipped) or '无'}。")
    if timeline:
        lines.append(timing_lines(timeline))
    for issue in assessed["issues"].values():
        lines.append(f"- 问题 {issue['id']}（{issue['assertion']}）：{md(issue['title'])}；影响：{md(issue['impact'])}")
    if not assessed["issues"]:
        lines.append("- 未发现已证实的失败；不代表未验部分已通过。" if assessed["gaps"] else "- 本轮必验项均有记录且通过校验。")
    if assessed["gaps"]:
        lines.append(f"- 首要缺口：{md(assessed['gaps'][0])}。共 {len(assessed['gaps'])} 项断言级缺口，完整列表见第 4 节。")
    lines += ["## 2. 用例结果", "| 用例 | 场景 | 结论 | 证据／问题 |", "| --- | --- | --- | --- |"]
    old_cases = {c["id"]: c for c in assessed.get("previous", {}).get("cases", [])}
    for case in assessed["cases"]:
        old = old_cases.get(case["id"])
        state = (LABELS[old["status"]] + " → " if old else "") + LABELS[case["status"]]
        refs = sorted({ref for a in case["assertions"] for ref in a["evidence"]})
        bugs = [i["id"] for i in assessed["issues"].values() if i["assertion"].split("/")[0] == case["id"]]
        lines.append(f"| {case['id']} | {md(case['title'])} | {state} | {', '.join(refs + bugs) or '无，见缺口'} |")
    for case in assessed["cases"]:
        lines += [f"### {case['id']}｜{md(case['title'])}", f"依据：{md(case['source'])}", f"实测操作与数据：{md(case['actions'])}"]
        for a in case["assertions"]:
            lines += [f"- {a['key']} · {LABELS[a['status']]}：预期 {md(a['expected'])}；实测 {md(a['actual'])}；证据 {', '.join(a['evidence']) or '无'}"]
            for kind, reason in a.get("not_applicable", {}).items():
                lines.append(f"  - {kind} 不适用：{md(reason)}")
    lines += ["## 3. 问题明细"]
    def issues_section(evaluation, prefix=""):
        for issue in evaluation["issues"].values():
            case = next(c for c in evaluation["cases"] if c["id"] == issue["assertion"].split("/")[0])
            a = next(a for a in case["assertions"] if a["key"] == issue["assertion"])
            cause_label = "归因待定位" if issue["cause_status"] == "unknown" else f"归因（{CAUSES[issue['cause_status']]}）"
            lines.extend([f"### {prefix}{issue['id']}｜{md(issue['title'])}",
                          f"关联：{a['key']}；影响：{md(issue['impact'])}", f"复现操作与数据：{md(case['actions'])}",
                          f"预期：{md(a['expected'])}；实际：{md(a['actual'])}",
                          f"证据：{', '.join(prefix + ref for ref in a['evidence']) or '缺失'}",
                          f"{cause_label}：{md(issue['cause'])}", f"复测条件：{md(issue['retest'])}"])
            if a["gaps"]:
                lines.append("取证／范围缺口：" + md("；".join(a["gaps"])))
    issues_section(assessed)
    if not assessed["issues"]:
        lines.append("无本轮已证实问题。")
    if previous:
        lines.append("### 上轮问题记录（保留原失败，不覆盖原现场）")
        old_context = previous["context"]
        lines.append(f"第 {previous['round']} 轮环境：{md(old_context['environment'])}；实际构建：{md(old_context['actual_build'])}；构建依据：{md(old_context['build_evidence'])}")
        issues_section(assessed["previous"], f"R{previous['round']}/")
    lines += ["## 4. 未验证项与下一步"]
    for case in assessed["cases"]:
        for a in case["assertions"]:
            if a["gaps"]:
                lines.append(f"- {a['key']}：{md('；'.join(a['gaps']))}。下一步：{md(a['next_step'])}")
    if not assessed["gaps"]:
        lines.append("本轮计划范围内无记录缺口；不代表全站回归或其他平台已验证。")
    lines += ["## 5. 实测证据"]
    def evidence_section(record, selection=None, prefix=""):
        groups = {}
        for item in record["evidence"]:
            if selection is None or item["id"] in selection:
                groups.setdefault(item["assertions"][0].split("/")[0], []).append(item)
        for group in (case["id"] for case in plan["cases"] if case["id"] in groups):
            items = groups[group]
            lines.append(f"### {prefix}{group} 证据")
            for item in items:
                caption = f"{prefix}{item['id']}｜{'、'.join(item['assertions'])}：{item['summary']}"
                lines.append(md(caption))
                if item["kind"] == "screenshot" and screenshot_readable(item["ref"]):
                    ref = item["ref"]
                    label = md(item["id"])
                    if image_mode == "embed":
                        lines.append(f"![{label}]({image_destination(ref)})")
                    else:
                        target = ref.replace("<", "%3C").replace(">", "%3E").replace("\n", "%0A")
                        lines.append(f"[{label}](<{target}>)")
                else:
                    lines.append(f"{item['kind']}：{md(item['ref'])}" + ("（截图不可读取）" if item["kind"] == "screenshot" else ""))
    evidence_section(result)
    if previous:
        failed_refs = {ref for c in assessed["previous"]["cases"] for a in c["assertions"] if a["status"] == "failed" for ref in a["evidence"]}
        evidence_section(previous, failed_refs, f"R{previous['round']}/")
    if not result["evidence"]:
        lines.append("本轮未取得证据，不以示例或历史图片补齐。")
    return markdown(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("plan", "result", "retry", "recall"))
    parser.add_argument("plan", type=Path)
    parser.add_argument("result", type=Path, nargs="?")
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--timeline", type=Path)
    parser.add_argument("--image-mode", choices=("embed", "link"), default="embed")
    args = parser.parse_args(argv)
    def load(path):
        require(path is not None, "result 命令需要实测 JSON")
        value = json.loads(path.read_text(encoding="utf-8"))
        require(isinstance(value, dict), "JSON 顶层必须为对象")
        return value
    try:
        plan = load(args.plan)
        if args.command == "recall":
            from smoke_memory import recall
            print(json.dumps(recall(plan), ensure_ascii=False))
            return 0
        if args.command == "plan":
            print(render_plan(plan), end="")
            print("plan_digest=" + plan_digest(plan), file=sys.stderr)
            if "profile" in plan:
                from smoke_memory import recall
                hints = recall(plan["profile"])
                if any(hints.values()):
                    print("hints=" + json.dumps(hints, ensure_ascii=False), file=sys.stderr)
            return 0
        result = load(args.result)
        if args.command == "retry":
            print(json.dumps(retry_scope(plan, result), ensure_ascii=False))
            return 0
        previous = load(args.previous) if args.previous else None
        assessed = assess(plan, result, previous)
        rendered = render_report(plan, result, previous, args.image_mode, args.timeline)
        if "profile" in plan:
            from smoke_memory import learn
            learn(plan, result, assessed)
        print(rendered, end="")
        return 0 if assessed["conclusion"] == "通过" else 2
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
        print(f"报告校验失败：{error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
