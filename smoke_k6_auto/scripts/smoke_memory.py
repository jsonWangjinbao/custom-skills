"""Project-local hints from verified UI journeys and successful read queries."""

import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile


def token(value):
    return (isinstance(value, str) and bool(re.fullmatch(r"[\w .:/()（）-]{1,100}", value)) and
            bool(value.strip()) and not re.search(r"\d{7}|://|token|cookie|password|secret|authorization", value, re.I))


def location(profile, kind):
    fields = [profile.get(key) for key in ("platform", "environment", "role", "flow")]
    if not all(map(token, fields)):
        raise ValueError("profile 需要稳定的 platform、environment、role 和 flow 标识")
    key = hashlib.sha256(json.dumps([str(Path.cwd()), *fields]).encode()).hexdigest()
    return Path.home() / ".cache/auto-smoke/journeys-v1" / key / (kind + ".json")


def read(profile, kind):
    path = location(profile, kind)
    try:
        value = json.loads(path.read_text())
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def update(profile, kind, changes):
    if not changes:
        return
    path = location(profile, kind)
    temporary = None
    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with (path.parent / ".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            value = read(profile, kind)
            for name, hint in changes.items():
                if hint is None:
                    value.pop(name, None)
                else:
                    value[name] = hint
            with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as file:
                temporary = Path(file.name)
                json.dump(value, file, ensure_ascii=False)
            temporary.replace(path)
    except OSError:
        print("本机策略缓存写入失败", file=sys.stderr)
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)


def recall(profile):
    return {kind: read(profile, kind) for kind in ("paths", "sources")}


def learn(plan, result, assessed):
    profile = plan["profile"]
    if any(profile.get(key) != result["context"][key] for key in ("platform", "environment", "role")):
        print("实测上下文与 profile 不同，跳过路径学习", file=sys.stderr)
        return
    records = {row["id"]: row for row in result["cases"]}
    paths = {}
    for case in assessed["cases"]:
        case_id = case["id"]
        current = records.get(case_id, {})
        if current.get("path_changed") is True:
            paths[case_id] = None
        route = current.get("route")
        if case["status"] != "passed" or not isinstance(route, dict):
            continue
        safe = {}
        for key in ("entry", "fields", "checks", "readback"):
            labels = route.get(key)
            if isinstance(labels, list) and 0 < len(labels) <= 32 and all(map(token, labels)):
                safe[key] = labels
        if safe.get("entry") and safe.get("checks"):
            paths[case_id] = safe
    update(profile, "paths", paths)


def remember_sources(spec, results):
    profile = spec["profile"]
    hints = {}
    for name, result in results.items():
        if not token(name) or result["state"] != "ready":
            continue
        requirement = spec["requirements"][name]
        linked = requirement.get("linked", {})
        phase = result.get("strategy", "direct")
        sources = linked["reverse_sources"] if phase == "reverse" else requirement["sources"]
        attempt = next(item for item in reversed(result["attempts"]) if item.get("phase") != "options")
        if not token(attempt["id"]):
            continue
        source = next(item for item in sources if item["id"] == attempt["id"])
        hint = {"id": source["id"], "phase": phase}
        for key, config in (("path", source), ("option_path", linked.get("query", {}))):
            path = config.get("request", {}).get("path")
            if token(path) and path.startswith("/") and not re.search(r"/\d+(/|$)", path):
                hint[key] = path
        for key, names in (("inputs", linked.get("inputs", [])), ("fields", list(requirement["select"]))):
            if names and all(map(token, names)):
                hint[key] = names
        hints[name] = hint
    update(profile, "sources", hints)


def prioritize(spec):
    hints = read(spec["profile"], "sources")
    for name, requirement in spec["requirements"].items():
        hint = hints.get(name)
        if not isinstance(hint, dict):
            continue
        sources = (requirement.get("linked", {}).get("reverse_sources", [])
                   if hint.get("phase") == "reverse" else requirement["sources"])
        sources.sort(key=lambda source: source["id"] != hint.get("id"))
