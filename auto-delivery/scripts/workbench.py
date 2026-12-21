#!/usr/bin/env python3
"""Project- and chat-scoped smoke workbench. Requires Python 3.9+."""
import argparse
import subprocess
import base64
import binascii
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time
from urllib.parse import urlsplit
import webbrowser

sys.dont_write_bytecode = True
import delivery
from storage import Store, read_legacy

ASSETS = Path(__file__).resolve().parents[1] / "assets"
SLOTS = ("requirement", "prototype", "api")
STATES = ("pending", "running", "pass", "fail", "blocked")
LIMIT = 32 * 1024 * 1024
FILE_LIMIT = 7 * 1024 * 1024


def require(condition, message):
    if not condition:
        raise ValueError(message)


def http_url(value):
    u = urlsplit(value)
    require(u.scheme in ("https", "http") and u.hostname and not u.username and not u.password, "请输入有效的 HTTP(S) 地址")
    return value


def initial():
    return dict(project=str(Path.cwd()), description="", materials={}, cases=[], target="", mode="existing",
                job=None, serial=0, revision=0, heartbeat=0, notice="", stopped=False)


def string(obj, key):
    value = obj.get(key)
    require(isinstance(value, str) and value.strip(), "缺少 " + key)
    return value.strip()


def material(store, item):
    require(isinstance(item, dict), "资料格式错误")
    if item.get("kind") == "url":
        return dict(kind="url", name=http_url(string(item, "name")), status="已收到")
    name = Path(string(item, "name")).name
    data = base64.b64decode(string(item, "data"), validate=True)
    require(0 < len(data) <= FILE_LIMIT, "请选择 7 MiB 以内的非空文件")
    suffix = Path(name).suffix.lower()
    require(re.fullmatch(r"\.[a-z0-9]{1,10}", suffix), "文件缺少有效扩展名")
    path = store.blob("materials", hashlib.sha256(data).hexdigest() + suffix, data)
    return dict(kind="file", name=name, path=path, status="已收到")


def apply_event(s, job_id, e):
    job = s["job"]
    require(job and job["id"] == job_id and job["claimed"], "任务已失效")
    kind, op = job["kind"], string(e, "op")
    if op == "material" and kind == "generate":
        slot = e.get("slot")
        require(slot in s["materials"], "本轮未提交该资料")
        s["materials"][slot]["status"] = string(e, "status")
    elif op == "cases" and kind == "generate":
        raw = e.get("cases")
        require(isinstance(raw, list) and raw, "至少需要一条用例")
        require(all(item["status"] == "已读取" for item in s["materials"].values()), "请先核对本轮提交的资料")
        cases = []
        for i, item in enumerate(raw, 1):
            case = {k: string(item, k) for k in ("title", "priority", "precondition", "expected", "sources")}
            steps = item.get("steps")
            require(isinstance(steps, list) and steps and all(isinstance(x, str) and x.strip() for x in steps), "缺少操作步骤")
            cases.append(dict(case, id=f"SM-{i:02}", steps=steps, status="pending", history=[]))
        s.update(cases=cases, job=None, notice="用例已生成")
    elif op in ("result", "repair") and kind in ("run", "fix"):
        case = next((x for x in s["cases"] if x["id"] == e.get("case")), None)
        require(case, "未知用例")
        entry = dict(job=job_id, op=op, at=int(time.time()))
        if op == "repair":
            require(kind == "fix", "请先启动修复")
            entry["note"] = string(e, "note")
        else:
            status = e.get("status")
            require(status in STATES[1:], "状态无效")
            if status != "running":
                entry["actual"] = string(e, "actual")
                entry["evidence"] = string(e, "evidence")
            if status == "fail":
                issues = e.get("issues")
                require(isinstance(issues, list) and issues, "缺少问题归因")
                for issue in issues:
                    require(issue.get("side") in ("前端", "后端", "待定位"), "未知归因")
                    string(issue, "reason")
                entry["issues"] = issues
            entry["status"] = case["status"] = status
        case["history"].append(entry)
    elif op in ("done", "error"):
        if op == "done":
            require(kind != "generate" and all(c["status"] not in STATES[:2] for c in s["cases"]), "尚有用例未完成")
        s.update(job=None, notice=string(e, "note"))
    elif op == "progress":
        s["notice"] = string(e, "note")
    else:
        raise ValueError("当前任务不支持此事件")
    s["heartbeat"] = time.time()
    s["revision"] += 1


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, data, mime="application/json"):
        if not isinstance(data, bytes):
            data = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' blob:; frame-ancestors 'none'; object-src 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(data)

    def authorized(self):
        return self.headers.get("Host") == self.server.host

    def do_GET(self):
        if urlsplit(self.path).path in ("/", "/app.js", "/style.css") and self.headers.get("Host") == self.server.host:
            file, mime = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
                          "/style.css": ("style.css", "text/css")}[urlsplit(self.path).path]
            self.reply(200, (ASSETS / file).read_bytes(), mime)
        elif re.fullmatch(r"/evidence/[a-f0-9]{64}", self.path) and self.authorized():
            path = self.server.store.dir / "evidence" / (self.path.rsplit("/",1)[1] + ".capture.png")
            if path.is_file():
                self.reply(200, path.read_bytes(), "image/png")
            else:
                self.reply(404, "截图不存在")
        elif self.path in ("/state", "/events") and self.authorized():
            if self.path == "/state":
                self.reply(200, self.snapshot())
            else:
                self.stream()
        else:
            self.reply(403, "请通过启动时打印的本机地址访问")

    def snapshot(self):
        with self.server.store.state() as board:
            shared = dict(project=str(Path.cwd()), heartbeat=board["heartbeat"], stopped=board["stopped"])
            ident = self.headers.get("X-Requirement")
            if ident and ident in board["items"]:
                card = board["items"][ident]
                for item in card["materials"].values():
                    item.pop("path", None)
                return dict(card, **{k:v for k,v in shared.items() if k != "project"})
            items = [dict(id=c["id"], meta=c["meta"], updated=c["updated"],
                          steps=[s["status"] for s in c["steps"]]) for c in board["items"].values()]
            return dict(shared, items=items, revision=board["revision"])

    def stream(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        previous = -1
        last = 0
        try:
            while True:
                state = self.snapshot()
                if state["revision"] != previous or time.monotonic() - last >= 5:
                    message = "data: " + json.dumps(state, ensure_ascii=False) + "\n\n"
                    self.wfile.write(message.encode())
                    self.wfile.flush()
                    previous, last = state["revision"], time.monotonic()
                if state["stopped"]:
                    break
                time.sleep(0.35)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_POST(self):
        if self.path != "/command" or not self.authorized() or self.headers.get("Origin") != "http://" + self.server.host:
            return self.reply(403, "会话不匹配")
        try:
            n = int(self.headers.get("Content-Length", 0))
            require(0 < n <= LIMIT, "资料过大")
            req = json.loads(self.rfile.read(n))
            require(isinstance(req, dict), "无效指令")
            with self.server.store.state(True) as s:
                require(not s["stopped"], "工作台已关闭")
                if req.get("kind") == "stop":
                    require(not any(c["job"] for c in s["items"].values()), "请先完成正在执行的任务")
                    s["stopped"] = True
                    s["revision"] += 1
                    ident = None
                else:
                    ident = delivery.command(self.server.store,s,req,initial,material,http_url)
            self.reply(200, {"id": ident})
        except (ValueError, TypeError, KeyError, binascii.Error) as err:
            self.reply(400, str(err))


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--session", default=os.environ.get("CODEX_THREAD_ID", ""))
    p.add_argument("action", choices=["serve", "wait", "event", "state", "import-legacy"])
    p.add_argument("--open", action="store_true")
    p.add_argument("--job", type=int)
    p.add_argument("--file", type=Path)
    p.add_argument("--item")
    p.add_argument("--timeout", type=int, default=25)
    a = p.parse_args()
    require(a.session, "请提供 --session，会话恢复时沿用相同值")
    git = subprocess.run(["git", "rev-parse", "--show-toplevel", "--absolute-git-dir", "--git-common-dir"],
                         capture_output=True, text=True)
    if git.returncode == 0:
        root, git_dir, common = map(Path, git.stdout.splitlines())
        runtime = git_dir / "auto-delivery"
    else:
        root = common = Path.cwd()
        key = hashlib.sha256(str(root).encode()).hexdigest()[:32]
        runtime = Path(tempfile.gettempdir()) / ("auto-delivery-" + key)
    key = hashlib.sha256(str(common.resolve()).encode()).hexdigest()[:32]
    os.umask(0o077)
    legacy_root = Path(os.environ.get("SMOKE_DATA_DIR", Path.home()/".local"/"share"/"auto-smoke-test"))
    store = Store(root / ".auto-delivery", runtime)
    if a.action == "serve":
        store.migrate(legacy_root / key)
    if a.action == "import-legacy":
        # Import only the explicitly named previous session of this worktree.
        legacy_key = hashlib.sha256((str(Path.cwd()) + "\0" + a.session).encode()).hexdigest()[:32]
        path = Path(tempfile.gettempdir()) / ("auto-smoke-"+legacy_key) / "session.sqlite"
        require(path.is_file(),"找不到该旧会话")
        old = read_legacy(path)
        with store.state(True) as board:
            require(not any(c.get("legacy")==legacy_key for c in board["items"].values()),"已导入")
            meta=dict(name=a.session,iteration="历史需求",branch="",iteration_branch="",link="")
            card=delivery.create(board,meta,initial)
            for field in ("description","cases","materials","target","mode"):
                if field in old:
                    card[field]=old[field]
            store.relocate_materials(card, path.parent)
            card.update(legacy=legacy_key,plan_stale=True)
            delivery.record(card,0,"待重验","历史记录已导入，请解析 UI 验收规则","系统")
            delivery.touch(board,card)
            print(card["id"])
        return
    if a.action == "serve":
        import fcntl
        with (store.runtime / "server.lock").open("a") as lock:
            endpoint = store.runtime / "endpoint.json"
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                with store.state() as board:
                    require(not board["stopped"] and endpoint.exists(), "服务正在切换，请稍后重试")
                info = json.loads(endpoint.read_text())
                print(info["url"], flush=True)
                print("复用现有工作台，执行命令使用 --session "+info["session"], flush=True)
                if a.open:
                    webbrowser.open(info["url"])
                return
            with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
                with store.state(True) as board:
                    board.update(owner=a.session,stopped=False,heartbeat=0)
                server.store = store
                server.host = "127.0.0.1:" + str(server.server_port)
                url = "http://" + server.host + "/"
                temp_endpoint = endpoint.with_suffix(".tmp")
                temp_endpoint.write_text(json.dumps(dict(url=url, session=a.session)))
                temp_endpoint.replace(endpoint)
                print(url, flush=True)
                if a.open:
                    webbrowser.open(url)
                server.timeout = 1
                while True:
                    server.handle_request()
                    with store.state() as s:
                        if s["stopped"]:
                            break
    elif a.action == "state":
        with store.state() as board:
            if a.item:
                output = store.for_cli(board["items"][a.item])
            else:
                output = dict(board, items={key: store.for_cli(card) for key, card in board["items"].items()})
            print(json.dumps(output, ensure_ascii=False))
    elif a.action == "event":
        event = json.loads(a.file.read_text() if a.file else sys.stdin.read())
        with store.state(True) as board:
            require(board["owner"] == a.session, "请使用当前服务的 session")
            images = event.pop("screenshots", [])
            require(isinstance(images,list) and (not images or event.get("op")=="result"),"截图须关联用例结果")
            captures = []
            for shot in images:
                path = Path(shot["path"])
                require(path.is_file() and path.stat().st_size <= 12*1024*1024,"请选择 12 MiB 以内的 PNG 截图")
                data = path.read_bytes()
                require(data.startswith(b"\x89PNG\r\n\x1a\n"),"截图须为 PNG")
                digest = hashlib.sha256(data).hexdigest()
                store.blob("evidence", digest + ".capture.png", data)
                captures.append(dict(id=digest, label=string(shot,"label")))
            delivery.event(board, a.job, event, apply_event)
            if captures:
                card = next(c for c in board["items"].values()
                            if any(r.get("job")==a.job for case in c["cases"] for r in case["history"]))
                case = next(c for c in card["cases"] if c["id"]==event["case"])
                case["history"][-1]["screenshots"] = captures
            board["heartbeat"] = time.time()
    else:
        end = time.monotonic() + min(55, max(0, a.timeout))
        while True:
            with store.state(True) as board:
                require(board["owner"] == a.session, "请使用当前服务的 session")
                board["heartbeat"] = time.time()
                if board["stopped"]:
                    print("STOP")
                    return
                for card in board["items"].values():
                    if card["job"]:
                        if not card["job"]["claimed"]:
                            card["job"]["claimed"] = True
                            card["notice"] = "AI 已领取任务"
                            delivery.touch(board,card)
                        print(json.dumps(store.for_cli(card), ensure_ascii=False))
                        return
            if time.monotonic() >= end:
                print("WAIT")
                return
            time.sleep(0.75)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError) as err:
        sys.exit(str(err))
