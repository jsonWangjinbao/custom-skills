"""Serialize operations sharing the attached Chrome session."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from urllib.parse import urlsplit

ACTIONS = set("snapshot find click dblclick fill type check uncheck select hover press mousewheel goto go-back go-forward reload requests request response-body screenshot upload eval run-code".split())
READ_ONLY = set("snapshot find requests request response-body screenshot".split())
BACKGROUND = "page.context()[Symbol.for('auto-smoke.background-attach')]"
TAB_LINE = re.compile(r"^- ([0-9]+):(?P<current> \(current\))? \[.*\]\(.*\)(?: .*)?$")


def main(args):
    if not args:
        raise ValueError("指定 probe、tab-list、tab-select、sequence 或页面命令")
    command, *params = args
    tools = Path.home() / ".local/share/auto-smoke/browser-driver"
    local_cli = tools / "node_modules/.bin/playwright-cli"
    cli = os.getenv("AUTO_SMOKE_PLAYWRIGHT_CLI") or (str(local_cli) if local_cli.is_file() else shutil.which("playwright-cli"))
    if not cli:
        raise ValueError("缺少 Playwright CLI，见 references/web.md")
    workspace = Path(os.getenv("AUTO_SMOKE_BROWSER_WORKSPACE", tools / "session")).resolve()
    os.umask(0o077)
    workspace.mkdir(parents=True, exist_ok=True)
    git = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    project = git.stdout.strip() if git.returncode == 0 else str(Path.cwd())
    run_id = os.getenv("AUTO_SMOKE_RUN_ID") or os.getenv("CODEX_THREAD_ID", "")
    if not run_id and command in ACTIONS | {"tab-select", "sequence"}:
        raise ValueError("请将本轮 setup.py 返回的 run_id 作为 AUTO_SMOKE_RUN_ID 传入每次命令")
    owner = hashlib.sha256((project + "\0" + run_id).encode()).hexdigest()
    binding = workspace / ".binding"
    uncertain = workspace / ".uncertain-action"
    action_timeout = float(os.getenv("AUTO_SMOKE_ACTION_TIMEOUT", "60"))
    if not 0 < action_timeout <= 1800:
        raise ValueError("AUTO_SMOKE_ACTION_TIMEOUT 必须大于 0 且不超过 1800 秒")
    if any(p.startswith(("-s=", "--session", "--config")) or p == "-s" for p in params):
        raise ValueError("会话由 auto-smoke 管理")

    timing = os.getenv("AUTO_SMOKE_TIMING") == "1"
    timeline = os.getenv("AUTO_SMOKE_TIMELINE")

    def call(parts, *, timeout=60, quiet=False, phase="playwright"):
        started = time.monotonic()
        wall_start = time.time_ns() // 1_000_000
        try:
            env = dict(os.environ, PLAYWRIGHT_MCP_BACKGROUND="1") if parts[0] == "attach" else None
            result = subprocess.run([cli, *parts], cwd=workspace, timeout=timeout, env=env,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE if quiet else None, text=True)
        finally:
            if timeline:
                event = {"phase": "web", "stage": phase, "start": wall_start, "end": time.time_ns() // 1_000_000}
                try:
                    with open(timeline, "a") as stream:
                        stream.write(json.dumps(event) + "\n")
                except OSError:
                    print("计时文件写入失败", file=sys.stderr)
            if timing:
                elapsed = time.monotonic() - started
                print(f"auto-smoke web {phase} {elapsed:.3f}s", file=sys.stderr)
        if not quiet:
            sys.stdout.write(result.stdout)
        if result.returncode or "### Error" in result.stdout.splitlines():
            raise ValueError("Playwright 命令失败")
        return result.stdout or ""

    def action(parts, *, phase):
        try:
            return call(parts, timeout=action_timeout, phase=phase)
        except subprocess.TimeoutExpired:
            binding.unlink(missing_ok=True)
            if command not in READ_ONLY:
                uncertain.write_text(phase)
                raise ValueError(f"Web {phase} 超时，执行结果未知；远端动作可能仍在执行，禁止重放。"
                                 "先只读核实并确认远端停止，再使用 recover --confirmed-stopped") from None
            raise ValueError(f"Web {phase} 只读检查超时，请重新核实页面") from None

    prefix = ["--session=auto-smoke"]

    def browser_check(body, phase):
        output = call(prefix + ["--raw", "run-code", "async page => { " + body + " }"],
                      quiet=True, timeout=5, phase=phase)
        return output.strip() == "true"

    def select_if_needed(index, *, quiet=False):
        output = call(prefix + ["--raw", "tab-list"], quiet=True, timeout=10, phase="tab_list")
        rows = [TAB_LINE.fullmatch(line) for line in output.splitlines()]
        rows = [row for row in rows if row]
        indices = [int(row[1]) for row in rows]
        current = [int(row[1]) for row in rows if row["current"]]
        if len(current) != 1 or indices != list(range(len(rows))) or int(index) not in indices:
            raise ValueError("无法唯一确认当前 Playwright 页签和目标序号，已暂停操作")
        if current[0] == int(index):
            if not quiet:
                sys.stdout.write(output)
            return
        if not browser_check(f"return {BACKGROUND} === true;", "background_check"):
            raise ValueError("现有 Playwright 连接未确认支持后台换页，已暂停。请在原会话结束后重新 connect")
        call(prefix + ["tab-select", index], timeout=15, quiet=quiet, phase="tab_select")

    def guard_page(token, *, bind=False):
        marker = "page[Symbol.for('auto-smoke.selected-page')]"
        if bind:
            body = f"{marker} = {{ token: '{token}', url: page.url() }}; return true;"
        else:
            body = f"const saved = {marker}; return saved?.token === '{token}' && saved.url === page.url();"
        try:
            if browser_check(body, "page_guard"):
                return
        except (ValueError, subprocess.TimeoutExpired):
            pass
        binding.unlink(missing_ok=True)
        raise ValueError("当前页签或地址已变化，或无法确认页面身份。请重新核对并 tab-select")

    def open_session():
        try:
            output = json.loads(call(["list", "--json"], timeout=5, quiet=True, phase="session_check"))
            browsers = output["browsers"]
            return next((browser for browser in browsers
                         if browser["name"] == "auto-smoke" and browser["status"] == "open"), None)
        except (ValueError, TypeError, KeyError, subprocess.TimeoutExpired):
            raise ValueError("Playwright 连接阻塞：无法确认当前 Chrome 会话") from None

    def require_attached(session):
        if session is None:
            binding.unlink(missing_ok=True)
            raise ValueError("Playwright 连接阻塞：请用 connect 附着已打开的 Chrome")
        if (session.get("attached") is not True or session.get("browserType") != "chrome"
                or session.get("compatible") is False):
            binding.unlink(missing_ok=True)
            raise ValueError("Playwright 连接阻塞：当前会话必须附着到已有 Chrome，且 CLI 版本须兼容")

    start = time.monotonic()
    with (workspace / ".actions.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("已有冒烟动作正在此会话执行，请在完成后继续")
        if uncertain.exists() and command not in READ_ONLY | {"probe", "list", "tab-list", "tab-select", "recover"}:
            raise ValueError("上次动作执行结果未知；禁止继续动作或切换驱动重放，请先只读核实并确认远端停止")
        if command in ACTIONS | {"probe", "sequence", "tab-list", "tab-select", "recover"}:
            if command in ACTIONS:
                saved = binding.read_text().splitlines() if binding.exists() else []
                if len(saved) != 2 or saved[0] != owner or len(saved[1]) != 32 or not saved[1].isalnum():
                    raise ValueError("请先 tab-select 绑定本次业务页，或用 sequence 一次执行")
            require_attached(open_session())
        if command == "probe":
            print("连接就绪", flush=True)
            for stage, parts in [("列页", prefix + ["tab-list"]),
                                 ("页面可读", prefix + ["eval", "document.readyState"])]:
                try:
                    call(parts, timeout=5, quiet=True)
                except (ValueError, subprocess.TimeoutExpired) as error:
                    raise ValueError(f"{stage}阻塞 · {type(error).__name__}") from None
                print(f"{stage}就绪", flush=True)
        elif command == "recover":
            if params != ["--confirmed-stopped"]:
                raise ValueError("需人工确认远端动作已停止并核实业务状态，再使用 recover --confirmed-stopped")
            call(prefix + ["eval", "document.readyState"], timeout=5, quiet=True)
            binding.unlink(missing_ok=True)
            uncertain.unlink(missing_ok=True)
            print("已解除未知执行状态；请重新绑定页签，后续写入仍需核对已有结果")
        elif command == "connect":
            current = open_session()
            if current is not None:
                require_attached(current)
                print("已复用当前 Chrome 连接")
                return
            if sys.platform == "darwin" and subprocess.run(
                    ["pgrep", "-x", "Google Chrome"], capture_output=True).returncode:
                raise ValueError("请先打开目标 Chrome 业务页")
            binding.unlink(missing_ok=True)
            call(["attach", "--extension=chrome", "--session=auto-smoke", "--idle-timeout=0", "--no-tab-group"])
            require_attached(open_session())
            if not browser_check(f"{BACKGROUND} = true; return true;", "background_bind"):
                raise ValueError("后台连接已建立，但无法确认后台换页能力，请先复用当前页签")
        elif command in ("list", "tab-list"):
            call(([] if command == "list" else prefix) + args, timeout=10, phase="tab_list")
        elif command == "tab-select":
            if len(params) != 1 or not params[0].isdigit():
                raise ValueError("tab-select 需要已核实的页签序号")
            select_if_needed(params[0])
            binding.unlink(missing_ok=True)
            token = secrets.token_hex(16)
            guard_page(token, bind=True)
            binding.write_text(owner + "\n" + token)
        elif command == "sequence":
            if len(params) != 3 or not params[0].isdigit():
                raise ValueError("sequence <已核实的页签序号> <实际页的 origin/path[#/route]> <动作文件>")
            index, target, filename = params
            url = urlsplit(target)
            if url.scheme not in ("http","https") or not url.hostname or url.username or url.password or url.query:
                raise ValueError("请提供不含凭据或查询参数的预期业务地址")
            body = Path(filename).read_text()
            token = secrets.token_hex(16)
            # Guard and actions run with the same Page handle, even if focus changes.
            wrapper = """async page => {
              const actual = new URL(page.url()), expected = new URL(%s);
              if (actual.origin !== expected.origin || actual.pathname !== expected.pathname ||
                  ((expected.hash || actual.hash.startsWith('#/')) && actual.hash.split('?')[0] !== expected.hash))
                throw Error('目标页签已变化，动作未执行');
              const fillIfChanged = async (locator, value, options) => {
                if (await locator.inputValue(options) === value) return false;
                await locator.fill(value, options);
                return true;
              };
              const result = await (%s)(page, fillIfChanged);
              page[Symbol.for('auto-smoke.selected-page')] = { token: '%s', url: page.url() };
              return result;
            }""" % (json.dumps(target), body.strip().rstrip(";"), token)
            select_if_needed(index, quiet=True)
            binding.unlink(missing_ok=True)
            with tempfile.NamedTemporaryFile(dir=workspace, suffix=".js", mode="w") as script:
                script.write(wrapper)
                script.flush()
                action(prefix + ["--raw", "run-code", "--filename="+script.name], phase="sequence")
            binding.write_text(owner + "\n" + token)
        elif command in ACTIONS:
            guard_page(saved[1])
            action(prefix + args, phase=command)
        else:
            raise ValueError("未知命令，请查阅 references/web.md")
    if timing:
        print(f"{command} {time.monotonic()-start:.3f}s", file=sys.stderr)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (OSError, ValueError, subprocess.TimeoutExpired) as error:
        sys.exit("连接、只读探测或选页超时，请核实原会话" if isinstance(error, subprocess.TimeoutExpired) else str(error))
