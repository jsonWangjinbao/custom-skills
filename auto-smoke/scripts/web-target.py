#!/usr/bin/env python3
"""Read the configured smoke target for the current Git checkout."""

import json
from pathlib import Path
import subprocess
import sys
from urllib.parse import urlsplit


def resolve():
    git = subprocess.run(
        ["git", "rev-parse", "--path-format=absolute", "--show-toplevel", "--absolute-git-dir", "--git-common-dir"],
        capture_output=True,
        text=True,
    )
    root = Path.cwd()
    paths = []
    if git.returncode == 0:
        root, private, common = map(Path, git.stdout.splitlines())
        paths.append(private / "auto-smoke" / "web-target.json")
        paths.append(common.resolve() / "auto-smoke" / "web-target.json")
    paths.append(root / ".auto-smoke" / "web-target.json")

    config = next((path for path in paths if path.is_file()), None)
    if config is None:
        return {"status": "discover", "project": str(root)}

    try:
        target = json.loads(config.read_text(encoding="utf-8"))
        if not isinstance(target, dict) or target.get("mode") not in ("host-local", "standalone"):
            raise ValueError("mode 应为 host-local 或 standalone")
        keys = ("entry_url",)
        if target["mode"] == "host-local":
            if not isinstance(target.get("app"), str) or not target["app"].strip():
                raise ValueError("host-local 需填写 app")
            keys += ("remote_app_origin", "local_origin")
        clean = {"mode": target["mode"]}
        if target["mode"] == "host-local":
            clean["app"] = target["app"]
        for key in keys:
            value = target.get(key)
            url = urlsplit(value) if isinstance(value, str) else None
            if not url or url.scheme not in ("http", "https") or not url.hostname or url.username or url.password:
                raise ValueError(f"{key} 应为不含账号或密码的 HTTP(S) 地址")
            if key.endswith("_origin") and (url.path not in ("", "/") or url.query or url.fragment):
                raise ValueError(f"{key} 只能包含协议、主机及端口")
            try:
                url.port
            except ValueError:
                raise ValueError(f"{key} 端口无效") from None
            fragment = url.fragment.partition("?")[0] if url.fragment.startswith("/") else ""
            clean[key] = url._replace(query="", fragment=fragment).geturl()
        return dict(clean, status="configured", source=str(config))
    except (ValueError, OSError) as error:
        raise ValueError(f"{config} 配置无效。{error}") from error


if __name__ == "__main__":
    try:
        print(json.dumps(resolve(), ensure_ascii=False))
    except (OSError, ValueError) as error:
        sys.exit(str(error))
