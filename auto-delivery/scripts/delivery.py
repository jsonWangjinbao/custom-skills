"""Project board, requirement revisions and the four delivery stages."""
import copy
import time
import uuid

STEPS = ("需求输入", "开发", "接口联调", "冒烟验收")
STAGE = {"generate": 0, "develop": 1, "integrate": 2, "run": 3, "fix": 3}
STATUSES = ("未开始", "进行中", "已完成", "阻塞", "失败", "待重验", "不适用")
META = ("name", "iteration", "iteration_branch", "branch", "link")


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


def metadata(data, http_url):
    result = {}
    for k in META:
        v = data.get(k, "")
        check(isinstance(v, str), "基本信息格式错误")
        result[k] = v.strip()
    check(result["name"] and result["iteration"], "请输入需求名称和迭代")
    if result["link"]:
        http_url(result["link"])
    return result


def record(card, step, status, note, actor):
    check(step in range(4) and status in STATUSES, "无效的步骤或状态")
    check(status != "不适用" or step == 2, "仅联调可标记为不适用")
    stage = card["steps"][step]
    card["log"].append(dict(step=step, before=stage["status"], status=status,
                            note=note, actor=actor, at=int(time.time())))
    stage["status"] = status


def create(board, meta, initial):
    card = initial()
    card.update(id=uuid.uuid4().hex, meta=meta, updated=int(time.time()), version=1,
                steps=[dict(status="未开始", notes="") for _ in STEPS], log=[], archives=[],
                plan_stale=False, build="", auto=False, full_delivery=False, integration_result="未验证")
    board["items"][card["id"]] = card
    return card


def invalidate(card, first, note):
    if first <= 2:
        card["integration_result"] = "待重验"
    for i in range(first, 4):
        if card["steps"][i]["status"] != "未开始":
            record(card, i, "待重验", note, "系统")
    for case in card["cases"]:
        case["status"] = "pending"
        case["checks"] = {}


def queue(board, card, kind):
    check(not any(c["job"] for c in board["items"].values()), "已有任务运行中，请完成后再启动")
    board["serial"] += 1
    card["last_job"] = board["serial"]
    card["job"] = dict(id=board["serial"], kind=kind, claimed=False, version=card["version"])
    record(card, STAGE[kind], "进行中", "已提交任务", "系统")
    card["notice"] = "已提交，等待当前聊天领取"
    if kind == "run":
        for c in card["cases"]:
            c.update(status="pending", checks={})


def command(store, board, req, initial, material, http_url):
    kind = req.get("kind")
    if kind == "create":
        card = create(board, metadata(req.get("meta", {}), http_url), initial)
        board["revision"] += 1
        return card["id"]
    card = board["items"].get(req.get("id"))
    check(card and card["revision"] == req.get("revision"), "此需求已更新，请刷新后再提交")
    check(not card["job"], "当前需求有任务运行中")
    step = req.get("step", 0)
    check(type(step) is int and step in range(4), "步骤无效")
    if step == 0:
        prior = card["meta"]
        meta = metadata(req.get("meta", prior), http_url)
        changed = any(prior[k] != meta[k] for k in ("link", "branch", "iteration_branch"))
        desc = req.get("description", card["description"])
        check(isinstance(desc, str), "描述须为文本")
        changed |= desc.strip() != card["description"]
        card.update(description=desc.strip(), meta=meta)
        for slot, value in req.get("materials", {}).items():
            check(slot in ("api", "requirement", "prototype"), "未知资料")
            old = card["materials"].get(slot)
            new = material(store, value) if value is not None else None
            if new == old or (new and old and all(new.get(k) == old.get(k) for k in ("name","kind","path"))):
                continue
            changed = True
            if new:
                card["materials"][slot] = new
            else:
                card["materials"].pop(slot, None)
        if changed:
            card["version"] += 1
            card["plan_stale"] = bool(card["cases"])
            invalidate(card, 0, "需求或分支已变更")
        for ident, rules in req.get("rules", {}).items():
            case = next((c for c in card["cases"] if c["id"] == ident), None)
            check(case and isinstance(rules, dict), "未知验收项")
            values = {k: str(rules.get(k, "")).strip() for k in ("expected", "ui")}
            check(all(values.values()), "请填写功能预期和 UI 规则")
            if any(case.get(k) != v for k,v in values.items()):
                card["version"] += 1
                case["history"].append(dict(op="revision", note="原验收规则："+case["expected"]+" / "+case.get("ui",""), job="—"))
                case.update(**values, checks={}, status="pending")
                card["integration_result"] = "待重验"
                for i in (1,2,3):
                    if card["steps"][i]["status"] != "未开始":
                        record(card,i,"待重验",ident+" 验收规则变更","系统")
    if "notes" in req:
        check(isinstance(req["notes"], str), "步骤记录须为文本")
        card["steps"][step]["notes"] = req["notes"].strip()
    target = req.get("target", card["target"]).strip()
    build = req.get("build", card["build"]).strip()
    if target:
        http_url(target)
    if target != card["target"] or build != card["build"]:
        invalidate(card, 2, "目标环境或构建变更")
    card.update(target=target, build=build)
    mode = req.get("mode", card["mode"])
    check(mode in ("existing","isolated"), "浏览器模式无效")
    card["mode"] = mode
    if kind == "save":
        status = req.get("status", card["steps"][step]["status"])
        check(status != "阻塞" or card["steps"][step]["notes"], "请填写阻塞原因")
        if status == "已完成" and step == 3:
            check(card["cases"] and all(c["status"]=="pass" for c in card["cases"]),
                  "当前用例的功能与 UI 全部实测通过后才能完成验收")
        record(card, step, status, card["steps"][step]["notes"] or "保存步骤", "用户")
        card["notice"] = "已保存"
    else:
        if kind == "deliver":
            card["auto"] = True
            card["full_delivery"] = True
            kind = "develop"
        else:
            card["auto"] = False
        check(kind in STAGE, "未知任务")
        if kind == "generate":
            check(card["description"] or card["materials"] or card["meta"]["link"], "请填写描述或提供资料")
        else:
            check(card["cases"] and not card["plan_stale"], "请先解析当前版本的需求")
        if kind in ("run","fix"):
            check(card["target"], "请填写验收地址")
        if kind == "fix":
            check(any(c["status"] == "fail" for c in card["cases"]), "没有待修复的失败用例")
        if kind in ("develop", "integrate"):
            invalidate(card, STAGE[kind]+1, "开始新的"+STEPS[STAGE[kind]]+"轮次")
        queue(board,card,kind)
    touch(board,card)
    return card["id"]


def touch(board, card):
    card["revision"] += 1
    card["updated"] = int(time.time())
    board["revision"] += 1


def event(board, job_id, e, apply_event):
    card = next((c for c in board["items"].values() if c["job"] and c["job"]["id"] == job_id), None)
    check(card and card["job"]["claimed"], "任务已失效")
    kind, op = card["job"]["kind"], e.get("op")
    step = STAGE[kind]
    if op == "cases" and kind == "generate":
        for c in e["cases"]:
            check(isinstance(c.get("ui"), str) and c["ui"].strip(), "每条用例须提供适用的 UI 验收规则")
        if card["cases"]:
            card["archives"].append(dict(job=job_id, cases=copy.deepcopy(card["cases"])))
        apply_event(card,job_id,e)
        for case, item in zip(card["cases"],e["cases"]):
            case.update(ui=item["ui"], checks={})
        card["plan_stale"] = False
        record(card,0,"已完成","验收清单已生成","AI")
        invalidate(card,1,"验收清单已更新")
    elif op == "done" and kind in ("develop","integrate"):
        note = e.get("note","").strip()
        check(note, "请填写执行证据与结论")
        status = e.get("status","已完成")
        check(status in ("已完成","阻塞","失败","不适用"), "阶段结论无效")
        if e.get("target"):
            from urllib.parse import urlsplit
            check(urlsplit(e["target"]).scheme in ("http","https") and urlsplit(e["target"]).hostname, "目标地址无效")
            card["target"] = e["target"]
        card["build"] = e.get("build",card["build"])
        card["steps"][step]["notes"] = note
        card.update(job=None,notice=note)
        record(card,step,status,note,"AI")
        if step == 2:
            card["integration_result"] = status
        if card["auto"] and (status in ("已完成","不适用") or (step == 2 and card["target"])):
            if kind == "develop":
                queue(board,card,"integrate")
            elif card["target"]:
                queue(board,card,"run")
            else:
                record(card,3,"阻塞","请填写验收地址，再启动冒烟","系统")
    elif op == "result" and e.get("status") != "running" and kind in ("run","fix"):
        checks = e.get("checks",{})
        for axis in ("functional","ui"):
            item = checks.get(axis,{})
            check(item.get("status") in ("pass","fail","blocked") and str(item.get("evidence","")).strip(),
                  "功能与 UI 都须有结论和证据")
        statuses = [v["status"] for v in (checks["functional"],checks["ui"])]
        e["status"] = "fail" if "fail" in statuses else "blocked" if "blocked" in statuses else "pass"
        e["evidence"] = "；".join(checks[k]["evidence"] for k in ("functional","ui"))
        apply_event(card,job_id,e)
        case = next(c for c in card["cases"] if c["id"] == e["case"])
        if e.get("build") and e["build"] != card["build"]:
            for other in card["cases"]:
                if other is not case:
                    other.update(status="pending", checks={})
            card["build"] = e["build"]
            card["integration_result"] = "待重验"
            if card["steps"][2]["status"] not in ("未开始","不适用"):
                record(card,2,"待重验","验收构建已更新","系统")
        case["checks"] = checks
        case["history"][-1].update(checks=checks,build=card["build"],target=card["target"])
    else:
        check(op in ("material","progress","error","result","repair","done"), "事件无效")
        apply_event(card,job_id,e)
        if op == "done":
            statuses = {c["status"] for c in card["cases"]}
            status = "失败" if "fail" in statuses else "阻塞" if "blocked" in statuses else "已完成"
            record(card,step,status,e["note"],"AI")
        elif op == "error":
            record(card,step,"阻塞",e["note"],"AI")
    touch(board,card)
