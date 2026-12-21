#!/usr/bin/env python3
"""Initialize only the toolchain selected for this smoke run."""

import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import uuid

EXTENSION_ID = "mmlmfjhmonkocbjadbfplnigmagldckm"
PLAYWRIGHT = ("browser-driver", "@playwright/cli@0.1.25", "playwright-cli")
AGENT_DEVICE = ("mobile-driver", "agent-device@0.21.46", "agent-device")
WECHAT = ("wechat-driver", "miniprogram-automator@0.13.0", None)
WECHAT_CLI = "/Applications/wechatwebdevtools.app/Contents/MacOS/cli"


def run(*args, cwd=None, timeout=8):
    try:
        return subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=timeout, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return None


def executable(path):
    return path and shutil.which(str(path))


def chrome_profiles():
    user = Path.home()
    if sys.platform == "darwin":
        return user / "Library/Application Support/Google/Chrome"
    return Path(os.getenv("XDG_CONFIG_HOME", user / ".config")) / "google-chrome"


def chrome_available():
    if sys.platform == "darwin":
        return any(
            executable(root / "Google Chrome.app/Contents/MacOS/Google Chrome")
            for root in (Path("/Applications"), Path.home() / "Applications")
        )
    return executable("google-chrome") or executable("google-chrome-stable")


def prepare(args, data, project):
    if args.target == "k6":
        found = bool(run("k6", "version"))
        return {"state": "ready" if found else "needs_setup",
                "missing": [] if found else ["k6"], "installed": []}
    missing, installed = [], []
    minimum = (22, 12) if args.target in ("ios", "android") else (20, 0)
    node_ready = False
    if args.target != "web-mcp":
        node = run("node", "--version")
        release = re.fullmatch(r"v(\d+)\.(\d+)\.\d+(?:[-+].*)?", (node or "").strip())
        node_ready = bool(release and tuple(map(int, release.groups())) >= minimum)

    def available(package, override=None):
        folder, _, binary = package
        if binary:
            local = executable(data / folder / "node_modules/.bin" / binary)
            system = executable(binary)
            preferred = (system or local) if package == AGENT_DEVICE else (local or system)
            driver = executable(override) if override else preferred
            return driver and run(driver, "--version") is not None
        return run("node", "-e", "require.resolve('miniprogram-automator', {paths:process.argv.slice(1)})",
                   str(project), str(data / folder)) is not None

    def tool(package, override=None):
        folder, release, _ = package
        if not node_ready or available(package, override):
            return
        if override:
            missing.append("driver-override")
            return
        if not args.check_only and shutil.which("npm"):
            result = run("npm", "install", "--prefix", str(data / folder), "--save-exact",
                         "--no-audit", "--no-fund", release, timeout=180)
            if result is not None and available(package, override):
                installed.append(release)
                return
        missing.append(release)

    if args.target != "web-mcp" and not node_ready:
        missing.append("node-" + ".".join(map(str, minimum)))

    if args.target.startswith("web-"):
        if not chrome_available():
            missing.append("google-chrome")
        manifest = chrome_profiles() / args.profile / "Extensions" / EXTENSION_ID
        if not any(p.is_file() for p in manifest.glob("*/manifest.json")):
            missing.append("playwright-chrome-extension")
        if args.target == "web-cli":
            tool(PLAYWRIGHT, os.getenv("AUTO_SMOKE_PLAYWRIGHT_CLI"))
        elif not args.mcp_available:
            missing.append("playwright-mcp")
    elif args.target in ("ios", "android"):
        if args.target == "ios":
            developer_dir = run("xcode-select", "-p")
            if not developer_dir or run("xcrun", "--find", "simctl") is None:
                missing.append("xcode-simctl")
        elif run("adb", "version") is None:
            missing.append("android-adb")
        tool(AGENT_DEVICE, os.getenv("AUTO_SMOKE_AGENT_DEVICE"))
    else:
        default_cli = executable(WECHAT_CLI) or executable("wechat-devtools")
        if not args.existing_ide and not (executable(args.wechat_cli) if args.wechat_cli else default_cli):
            missing.append("wechat-devtools")
        tool(WECHAT)
    return {"state": "needs_setup" if missing else "ready", "missing": missing, "installed": installed}


def ensure(args, data):
    project = Path(args.project_path).resolve() if args.target == "wechat" else None
    scope = {
        "web-cli": args.profile,
        "web-mcp": f"{args.host}:{args.profile}",
        "wechat": f"{project}:{args.wechat_cli or ('connect' if args.existing_ide else 'launch')}",
    }.get(args.target, "")
    key = hashlib.sha256(scope.encode()).hexdigest()[:24]
    directory = data / "ready-v1"
    marker = directory / f"{args.target}-{key}"
    if not args.recheck and marker.is_file():
        return {"state": "ready", "cached": True}

    os.umask(0o077)
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / ".setup.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not args.recheck and marker.is_file():
            return {"state": "ready", "cached": True}
        marker.unlink(missing_ok=True)
        result = prepare(args, data, project)
        if result["state"] == "ready":
            with tempfile.NamedTemporaryFile(dir=directory, delete=False) as temporary:
                Path(temporary.name).replace(marker)
    return dict(result, cached=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", choices=("web-cli", "web-mcp", "ios", "android", "wechat", "k6"))
    parser.add_argument("--host", choices=("codex", "qoder", "other"), default="other")
    parser.add_argument("--profile", default="Default")
    parser.add_argument("--mcp-available", action="store_true")
    parser.add_argument("--project-path", default=".")
    parser.add_argument("--wechat-cli")
    parser.add_argument("--existing-ide", action="store_true")
    parser.add_argument("--check-only", action="store_true")
    parser.add_argument("--recheck", action="store_true")
    args = parser.parse_args()
    if not args.profile or args.profile in (".", "..") or Path(args.profile).name != args.profile:
        parser.error("provide a Chrome profile directory name")
    result = dict(ensure(args, Path.home() / ".local/share/auto-smoke"),
                  run_id=os.getenv("AUTO_SMOKE_RUN_ID") or os.getenv("CODEX_THREAD_ID") or uuid.uuid4().hex,
                  skill_dir=str(Path(__file__).resolve().parents[1]))
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["state"] == "ready" else 2


if __name__ == "__main__":
    sys.exit(main())
