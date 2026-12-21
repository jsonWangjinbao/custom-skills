"""Versioned requirement artifacts and per-worktree runtime state."""
from contextlib import contextmanager
from copy import deepcopy
import fcntl
import json
from pathlib import Path
import re
import sqlite3
import tempfile


def atomic_write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        try:
            file.write(data)
            file.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def read_legacy(path):
    with sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as db:
        return json.loads(db.execute("SELECT data FROM session WHERE id=1").fetchone()[0])


def acceptance_report(card):
    if not any(case.get("checks") or case["history"] for case in card["cases"]):
        return None
    statuses = {case["status"] for case in card["cases"]}
    integration = card["integration_result"]
    if "fail" in statuses or integration == "失败":
        conclusion = "不通过"
    elif statuses != {"pass"} or card["plan_stale"]:
        conclusion = "验收未完成"
    elif card["full_delivery"] and integration not in ("已完成", "不适用"):
        conclusion = "待验证接口"
    else:
        conclusion = "冒烟通过"
    lines = [
        f'# {card["meta"]["name"]} · 验收报告', "",
        f"结论 · {conclusion}", f'目标 · {card["target"] or "未设置"}',
        f'构建 · {card["build"] or "未记录"}', f"接口联调 · {integration}", "",
    ]
    labels = {"pass": "通过", "fail": "不通过", "blocked": "阻塞", "running": "执行中"}
    for case in card["cases"]:
        lines.extend([f'## {case["id"]} {case["title"]}', "",
                      f'依据 · {case["sources"]}', f'功能预期 · {case["expected"]}',
                      f'UI 规则 · {case.get("ui", "")}'])
        for axis, title in (("functional", "功能"), ("ui", "UI")):
            result = case.get("checks", {}).get(axis)
            detail = f'{labels[result["status"]]} · {result["evidence"]}' if result else "待验证"
            lines.append(f"{title} · {detail}")
        for entry in case["history"]:
            for issue in entry.get("issues", []):
                lines.append(f'任务 {entry["job"]} · {issue["side"]} · {issue["reason"]}')
            if entry["op"] == "repair":
                lines.append(f'修复记录 · {entry["note"]}')
            for shot in entry.get("screenshots", []):
                lines.append(f'截图 · [查看证据](../evidence/{shot["id"]}.capture.png)')
        lines.append("")
    return "\n".join(lines).encode()


class Store:
    def __init__(self, directory, runtime):
        self.dir = directory
        self.runtime = runtime
        self.requirements = directory / "requirements"
        self.runtime.mkdir(parents=True, exist_ok=True, mode=0o700)

    def blob(self, folder, name, data):
        path = self.dir / folder / name
        if not path.exists():
            atomic_write(path, data)
        return path.relative_to(self.dir).as_posix()

    def for_cli(self, card):
        card = deepcopy(card)
        for item in card["materials"].values():
            if item["kind"] == "file":
                path = Path(item["path"])
                if path.parts != ("materials", path.name):
                    raise ValueError("上传资料须位于工作台的 materials 目录")
                item["path"] = str(self.dir / path)
        return card

    @contextmanager
    def state(self, change=False):
        mode = fcntl.LOCK_EX if change else fcntl.LOCK_SH
        with (self.runtime / "state.lock").open("a") as lock:
            fcntl.flock(lock, mode)
            runtime_file = self.runtime / "state.json"
            board = dict(revision=0, serial=0, heartbeat=0, stopped=False, owner="", jobs={}, notices={})
            if runtime_file.exists():
                board.update(json.loads(runtime_file.read_text()))
            stored = {
                path.stem: json.loads(path.read_text())
                for path in sorted(self.requirements.glob("*.json"))
            }
            board["items"] = {
                ident: dict(deepcopy(card), project=str(self.dir.parent), job=board["jobs"].get(ident),
                            notice=board["notices"].get(ident, ""))
                for ident, card in stored.items()
            }
            for card in board["items"].values():
                if not card["job"]:
                    for step in card["steps"]:
                        if step["status"] == "进行中":
                            step["status"] = "待重验"
                    for case in card["cases"]:
                        if case["status"] == "running":
                            case["status"] = "pending"
                board["serial"] = max(board["serial"], card.get("last_job", 0))
            yield board
            if change:
                jobs, notices = {}, {}
                for ident, card in board.pop("items").items():
                    artifact = {k: v for k, v in card.items() if k not in
                                ("project", "job", "heartbeat", "stopped", "serial", "notice")}
                    if card["job"]:
                        jobs[ident] = card["job"]
                    if card["notice"]:
                        notices[ident] = card["notice"]
                    if artifact != stored.get(ident):
                        path = self.requirements / (ident + ".json")
                        text = json.dumps(artifact, ensure_ascii=False, indent=2) + "\n"
                        report_path = self.dir / "reports" / (ident + ".md")
                        report = acceptance_report(card)
                        if report is not None:
                            if not report_path.exists() or report_path.read_bytes() != report:
                                atomic_write(report_path, report)
                        else:
                            report_path.unlink(missing_ok=True)
                        atomic_write(path, text.encode())
                board.update(jobs=jobs, notices=notices)
                serialized = json.dumps(board, ensure_ascii=False).encode()
                if not runtime_file.exists() or runtime_file.read_bytes() != serialized:
                    atomic_write(runtime_file, serialized)

    def relocate_materials(self, card, legacy_directory):
        for item in card["materials"].values():
            if item["kind"] == "file":
                source = legacy_directory / Path(item["path"]).name
                if source.is_file():
                    item["path"] = self.blob("materials", source.name, source.read_bytes())
                else:
                    item["path"] = "materials/" + source.name
                    item["status"] = "文件缺失，请重新上传"

    def migrate(self, legacy):
        marker = self.runtime / "migrated"
        database = legacy / "delivery.sqlite"
        if marker.exists() or not database.is_file():
            return
        with (legacy / "server.lock").open("rb") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ValueError("旧版工作台仍在运行，请在旧页面结束工作台，再启动新版以迁移数据")
            old = read_legacy(database)
            with self.state(True) as board:
                for ident, card in old["items"].items():
                    if ident in board["items"]:
                        continue
                    self.relocate_materials(card, legacy)
                    suites = [card["cases"], *(archive["cases"] for archive in card["archives"])]
                    for cases in suites:
                        for case in cases:
                            for entry in case["history"]:
                                for shot in entry.get("screenshots", []):
                                    if re.fullmatch(r"[a-f0-9]{64}", shot["id"]):
                                        name = shot["id"] + ".capture.png"
                                        source = legacy / name
                                        if source.is_file():
                                            self.blob("evidence", name, source.read_bytes())
                    interrupted = card["job"]
                    card["job"] = None
                    if interrupted:
                        card["notice"] = "旧版任务已中断，请核对现场后继续"
                    card["last_job"] = old["serial"]
                    board["items"][ident] = card
                    board["revision"] += 1
            atomic_write(marker, b"1\n")
