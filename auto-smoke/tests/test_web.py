import fcntl
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
spec = importlib.util.spec_from_file_location("web_session", SCRIPTS / "web-session.py")
web_session = importlib.util.module_from_spec(spec)
spec.loader.exec_module(web_session)


class WebTests(unittest.TestCase):
    def test_old_attachment_never_selects_another_tab_and_background_binding_expires(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            action = root / "action.js"
            action.write_text("async page => 'done'")
            current = 0
            extra_current = False
            attached = True
            marked = False
            calls = []

            def driver(command, **kwargs):
                nonlocal current, attached, marked
                calls.append(command)
                stdout = ""
                if "list" in command:
                    browsers = [{"name": "auto-smoke", "status": "open", "browserType": "chrome",
                                 "attached": True}] if attached else []
                    stdout = json.dumps({"browsers": browsers})
                elif "tab-list" in command:
                    stdout = "\n".join(
                        f"- {index}:{' (current)' if current == index or extra_current else ''} [Fixture](https://test.invalid/)"
                        for index in range(2))
                elif "tab-select" in command:
                    current = int(command[-1])
                elif "attach" in command:
                    self.assertEqual(kwargs["env"]["PLAYWRIGHT_MCP_BACKGROUND"], "1")
                    attached = True
                elif "run-code" in command:
                    script = command[-1]
                    if " === true" in script:
                        stdout = json.dumps(marked)
                    elif "background-attach" in script:
                        marked = True
                        stdout = "true"
                    else:
                        stdout = "true"
                if kwargs.get("env") is not None:
                    self.assertIn("attach", command)
                return subprocess.CompletedProcess(command, 0, stdout, "")

            with patch.dict(os.environ, AUTO_SMOKE_PLAYWRIGHT_CLI="fixture-cli", AUTO_SMOKE_RUN_ID="focus",
                            AUTO_SMOKE_BROWSER_WORKSPACE=temp), patch.object(web_session.subprocess, "run", side_effect=driver):
                web_session.main(["connect"])
                web_session.main(["tab-select", "0"])
                web_session.main(["sequence", "0", "https://test.invalid/", str(action)])
                for command in (["tab-select", "1"], ["sequence", "1", "https://test.invalid/", str(action)]):
                    with self.assertRaisesRegex(ValueError, "后台换页"):
                        web_session.main(command)
                self.assertFalse(any("tab-select" in call for call in calls))
                self.assertFalse(any("attach" in call for call in calls))
                extra_current = True
                with self.assertRaisesRegex(ValueError, "唯一确认"):
                    web_session.main(["tab-select", "0"])
                extra_current = False
                self.assertFalse(any("tab-select" in call for call in calls))
                attached = False
                web_session.main(["connect"])
                web_session.main(["tab-select", "1"])
                self.assertEqual(sum("tab-select" in call for call in calls), 1)
                marked = False
                with self.assertRaisesRegex(ValueError, "后台换页"):
                    web_session.main(["tab-select", "0"])
                self.assertEqual(sum("tab-select" in call for call in calls), 1)

    def test_target_and_private_worktree_override(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            def git(*args):
                return subprocess.check_output(["git", *args], cwd=root, text=True)
            def resolve(cwd):
                return subprocess.run([sys.executable, SCRIPTS/"web-target.py"], cwd=cwd, capture_output=True, text=True)
            git("init","-q")
            self.assertEqual(json.loads(resolve(root).stdout)["status"],"discover")
            other=root/"linked"
            git("worktree","add","--orphan","-b","smoke-fixture","-q",str(other))
            for checkout, port in [(root,8019),(other,8020)]:
                gd=Path(subprocess.check_output(["git","rev-parse","--absolute-git-dir"],cwd=checkout,text=True).strip())
                cfg=gd/"auto-smoke/web-target.json"
                cfg.parent.mkdir()
                spec=dict(mode="host-local",app="sample",local_origin=f"http://localhost:{port}",remote_app_origin="https://app.example",entry_url="https://base.example/?token=SENSITIVE#/orders?code=SENSITIVE",extra="SENSITIVE")
                cfg.write_text(json.dumps(spec))
                out=resolve(checkout)
                self.assertNotIn("SENSITIVE",out.stdout+out.stderr)
                self.assertEqual(json.loads(out.stdout)["local_origin"],spec["local_origin"])
                self.assertEqual(json.loads(out.stdout)["entry_url"],"https://base.example/#/orders")
            spec["local_origin"]+="/wrong"
            cfg.write_text(json.dumps(spec))
            self.assertNotEqual(resolve(other).returncode,0)

    def test_session_contention_and_binding(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace=Path(tmp)
            launcher=SCRIPTS/"web-session.py"
            cli=workspace/"node_modules/.bin/playwright-cli"
            cli.parent.mkdir(parents=True)
            cli.write_text("""#!/bin/sh
printf '%s\n' "$*" >> calls
if [ "$1" = list ]; then
    if [ -f list-error ]; then exit 1; fi
    cat browsers.json
fi
if [ "$3" = run-code ] && [ "$2" = --raw ]; then
    case "$4" in
        "async page"*) echo true ;;
    esac
fi
if [ "$2" = tab-select ]; then printf '%s\n' "$3" > current; fi
if [ "$3" = tab-list ]; then
    current=$(cat current 2>/dev/null || echo 0)
    for index in 0 1; do
        marker=""
        if [ "$index" = "$current" ]; then marker=" (current)"; fi
        printf -- '- %s:%s [Fixture](https://test.example.invalid/)\n' "$index" "$marker"
    done
fi
""")
            cli.chmod(0o700)
            browsers=workspace/"browsers.json"
            def session(attached):
                browsers.write_text(json.dumps({"browsers": [
                    {"name": "auto-smoke", "status": "open", "browserType": "chrome",
                     "attached": attached, "compatible": True},
                ]}))
            def call(owner,*args,timing=False):
                return subprocess.run([sys.executable,launcher,*args],cwd=workspace,capture_output=True,text=True,
                                      env=dict(os.environ,AUTO_SMOKE_PLAYWRIGHT_CLI=str(cli),AUTO_SMOKE_RUN_ID=owner,AUTO_SMOKE_BROWSER_WORKSPACE=tmp,AUTO_SMOKE_TIMING="1" if timing else "0"))
            session(True)
            self.assertEqual(call("a","tab-select","0").returncode,0)
            self.assertNotEqual(call("b","click","e1").returncode,0)
            with (workspace/".actions.lock").open("a") as lock:
                fcntl.flock(lock,fcntl.LOCK_EX)
                self.assertNotEqual(call("b","tab-select","1").returncode,0)
            self.assertEqual(call("b","tab-select","1").returncode,0)
            self.assertNotEqual(call("a","click","e1").returncode,0)
            self.assertEqual(call("b","click","e1").returncode,0)

            calls=workspace/"calls"
            actions=workspace/"actions.js"
            actions.write_text("async page => 'done'")
            calls.write_text("")
            grouped=call("b","sequence","1","https://test.example.invalid/",str(actions),timing=True)
            self.assertEqual(grouped.returncode,0,grouped.stderr)
            self.assertEqual(grouped.stdout,"")
            invocations=calls.read_text().splitlines()
            self.assertEqual(len(invocations),3)
            self.assertEqual(invocations[:2],["list --json","--session=auto-smoke --raw tab-list"])
            self.assertIn("run-code --filename=",invocations[2])
            self.assertEqual([line.split()[2] for line in grouped.stderr.splitlines()[:3]],
                             ["session_check","tab_list","sequence"])

            calls.write_text("")
            session(False)
            blocked=call("b","click","e1")
            self.assertNotEqual(blocked.returncode,0)
            self.assertIn("必须附着到已有 Chrome",blocked.stderr)
            self.assertEqual(calls.read_text().splitlines(),["list --json"])

            calls.write_text("")
            (workspace/"list-error").touch()
            blocked=call("b","sequence","1","https://test.example.invalid/","unused.js")
            self.assertNotEqual(blocked.returncode,0)
            self.assertIn("Playwright 连接阻塞",blocked.stderr)
            self.assertEqual(calls.read_text().splitlines(),["list --json"])

    def test_same_url_new_tab_and_changed_address_refuse_single_action(self):
        with tempfile.TemporaryDirectory() as tmp:
            saved = {}
            actions = []
            active = "one"
            url = "https://test.invalid/orders?record=private"
            original = subprocess.run

            def driver(command, **kwargs):
                stdout = ""
                if command[0] == "git":
                    stdout = tmp
                elif "list" in command:
                    stdout = json.dumps({"browsers": [{"name": "auto-smoke", "status": "open",
                                                       "browserType": "chrome", "attached": True}]})
                elif "tab-list" in command:
                    index = 0 if active == "one" else 1
                    stdout = f"- 0:{' (current)' if index == 0 else ''} [A]({url})\n"
                    stdout += f"- 1:{' (current)' if index == 1 else ''} [B]({url})\n"
                elif "run-code" in command:
                    program = """const key = Symbol.for('auto-smoke.selected-page');
                    const page = { url: () => process.argv[2], [key]: JSON.parse(process.argv[3]) };
                    eval('(' + process.argv[1] + ')')(page).then(ok => console.log(JSON.stringify([ok, page[key]])));"""
                    output = original(["node", "-e", program, command[-1], url, json.dumps(saved.get(active))],
                                      capture_output=True, text=True, check=True)
                    ok, saved[active] = json.loads(output.stdout)
                    stdout = json.dumps(ok)
                elif "click" in command:
                    actions.append(active)
                return subprocess.CompletedProcess(command, 0, stdout, "")

            with patch.dict(os.environ, AUTO_SMOKE_PLAYWRIGHT_CLI="fixture-cli", AUTO_SMOKE_RUN_ID="one",
                            AUTO_SMOKE_BROWSER_WORKSPACE=tmp), patch.object(web_session.subprocess, "run", side_effect=driver):
                web_session.main(["tab-select", "0"])
                self.assertNotIn("private", (Path(tmp) / ".binding").read_text())
                web_session.main(["click", "e1"])
                active = "two"
                with self.assertRaisesRegex(ValueError, "页面身份"):
                    web_session.main(["click", "e1"])
                web_session.main(["tab-select", "1"])
                url += "2"
                with self.assertRaisesRegex(ValueError, "页面身份"):
                    web_session.main(["click", "e1"])
                self.assertEqual(actions, ["one"])

    def test_missing_run_id_cannot_share_another_chats_binding(self):
        with tempfile.TemporaryDirectory() as tmp, \
             patch.dict(os.environ, AUTO_SMOKE_PLAYWRIGHT_CLI="fixture-cli", AUTO_SMOKE_RUN_ID="",
                        CODEX_THREAD_ID="", AUTO_SMOKE_BROWSER_WORKSPACE=tmp):
            with self.assertRaisesRegex(ValueError, "AUTO_SMOKE_RUN_ID"):
                web_session.main(["tab-select", "0"])
            self.assertFalse((Path(tmp) / ".binding").exists())

    def test_sequence_executes_guard_before_business_action(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            action = root / "action.js"
            action.write_text("""async (page, fillIfChanged) => {
              const input = {
                value: "before",
                changes: 0,
                async inputValue() { return this.value },
                async fill(value) { this.changes++; this.value = value }
              };
              if (await fillIfChanged(input, "before")) throw Error("unnecessary fill");
              if (!await fillIfChanged(input, "after")) throw Error("fill missing");
              if (await fillIfChanged(input, "after") || input.changes !== 1) throw Error("repeated fill");
              page.acted = true;
            }""")
            real_run = subprocess.run
            actual = "https://test.invalid/#/orders"

            def driver(command, **kwargs):
                if command[0] == "git":
                    return subprocess.CompletedProcess(command, 0, tmp, "")
                if "list" in command:
                    return subprocess.CompletedProcess(command, 0, json.dumps({"browsers": [
                        {"name": "auto-smoke", "status": "open", "attached": True, "browserType": "chrome"}
                    ]}), "")
                if "tab-list" in command:
                    return subprocess.CompletedProcess(command, 0, f"- 0: (current) [Fixture]({actual})\n", "")
                if "run-code" in command:
                    filename = next(arg.split("=", 1)[1] for arg in command if arg.startswith("--filename="))
                    program = """const page = {url: () => process.argv[1], acted: false};
                    const action = eval(require('node:fs').readFileSync(process.argv[2], 'utf8'));
                    action(page).then(() => {
                      if (!page.acted) process.exitCode = 3;
                    }).catch(error => {
                      process.stdout.write(error.message);
                      process.exitCode = page.acted ? 4 : 2;
                    });"""
                    result = real_run(["node", "-e", program, actual, filename], capture_output=True, text=True, timeout=3)
                    outcomes.append(result)
                    return result
                return subprocess.CompletedProcess(command, 0, "", "")

            with patch.dict(os.environ, AUTO_SMOKE_PLAYWRIGHT_CLI="fixture-cli", AUTO_SMOKE_RUN_ID="one",
                            AUTO_SMOKE_BROWSER_WORKSPACE=tmp), patch.object(web_session.subprocess, "run", side_effect=driver):
                outcomes = []
                web_session.main(["sequence", "0", actual, str(action)])
                self.assertEqual(outcomes[-1].returncode, 0)
                for actual in ("https://other.invalid/#/orders", "https://test.invalid/#/wrong", "https://test.invalid/wrong#/orders"):
                    with self.assertRaisesRegex(ValueError, "Playwright 命令失败"):
                        web_session.main(["sequence", "0", "https://test.invalid/#/orders", str(action)])
                    self.assertEqual(outcomes[-1].returncode, 2)
                    self.assertIn("动作未执行", outcomes[-1].stdout)

    def test_action_timeout_blocks_replay_until_explicit_recovery(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cli = root / "cli"
            cli.write_text("#!/usr/bin/env python3\n" + '''import json, sys, time
from pathlib import Path
args = sys.argv[1:]
if "list" in args:
    print(json.dumps({"browsers": [{"name": "auto-smoke", "status": "open", "attached": True, "browserType": "chrome"}]}))
elif "tab-list" in args:
    print("- 0: (current) [Fixture](https://test.invalid/)")
elif "run-code" in args and args[-1].startswith("async page"):
    print("true")
elif "run-code" in args or "click" in args:
    with Path("actions").open("a") as out: out.write("started\\n")
    time.sleep(3)
''')
            cli.chmod(0o700)
            action = root / "action.js"
            action.write_text("async page => {}")
            env = dict(os.environ, AUTO_SMOKE_PLAYWRIGHT_CLI=str(cli), AUTO_SMOKE_RUN_ID="one",
                       AUTO_SMOKE_BROWSER_WORKSPACE=tmp, AUTO_SMOKE_ACTION_TIMEOUT="0.15")
            def call(*args):
                return subprocess.run([sys.executable, SCRIPTS / "web-session.py", *args],
                                      env=env, capture_output=True, text=True, timeout=10)
            for args in [("sequence", "0", "https://test.invalid/", str(action)), ("click", "e1")]:
                self.assertEqual(call("tab-select", "0").returncode, 0)
                result = call(*args)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("执行结果未知", result.stderr)
                self.assertFalse((root / ".binding").exists())
                before = (root / "actions").read_text()
                self.assertEqual(call("probe").returncode, 0)
                self.assertEqual(call("tab-select", "0").returncode, 0)
                self.assertEqual(call("snapshot").returncode, 0)
                for replay in [("click", "e1"), ("sequence", "0", "https://test.invalid/", str(action)), ("eval", "1")]:
                    self.assertNotEqual(call(*replay).returncode, 0)
                self.assertEqual((root / "actions").read_text(), before)
                self.assertNotEqual(call("recover").returncode, 0)
                self.assertEqual(call("recover", "--confirmed-stopped").returncode, 0)
                self.assertFalse((root / ".binding").exists())


if __name__=="__main__":
    unittest.main()
