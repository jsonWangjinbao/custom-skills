#!/usr/bin/env python3
"""Run registered, bounded test-database queries and readback checks."""

import argparse
from datetime import date, datetime
from decimal import Decimal
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import ssl
import subprocess
import sys
import tempfile
import time
import uuid


APP_DATA = Path.home() / ".local/share/auto-smoke"


class DatabaseError(Exception):
    pass


def config_path(environment):
    if not isinstance(environment, str) or not environment.strip():
        raise DatabaseError("database_environment_required")
    identity = f"{Path.cwd().resolve()}\0{environment}"
    key = hashlib.sha256(identity.encode()).hexdigest()
    default = APP_DATA / "databases" / f"{key}.json"
    return Path(os.environ.get("AUTO_SMOKE_DB_CONFIG", str(default))).expanduser()


def load_config(environment):
    filename = config_path(environment)
    try:
        if filename.stat().st_mode & 0o077:
            raise DatabaseError("config_permissions")
        config = json.loads(filename.read_text())
        if config["environment"] != environment or Path(config["project"]).resolve() != Path.cwd().resolve():
            raise DatabaseError("environment_mismatch")
        return config
    except FileNotFoundError:
        raise DatabaseError("database_not_configured") from None
    except (OSError, TypeError, ValueError, KeyError):
        raise DatabaseError("invalid_database_config") from None


def bind(spec, supplied):
    if not isinstance(supplied, dict) or supplied.keys() != spec.keys():
        raise DatabaseError("invalid_database_params")
    result = {}
    for name, rule in spec.items():
        value = supplied[name]
        kind = rule["type"]
        if kind == "integer" and type(value) is int and -(2**63) <= value < 2**63:
            pass
        elif kind == "string" and isinstance(value, str) and 0 < len(value) <= 256:
            pass
        elif kind == "datetime" and isinstance(value, str) and re.fullmatch(
                r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d", value):
            try:
                datetime.fromisoformat(value)
            except ValueError:
                raise DatabaseError("invalid_database_params") from None
        else:
            raise DatabaseError("invalid_database_params")
        if "allowed" in rule and value not in rule["allowed"]:
            raise DatabaseError("database_scope_mismatch")
        result[name] = value
    return result


def secret(connection):
    if "password_env" in connection:
        password = os.environ.get(connection["password_env"])
    else:
        try:
            result = subprocess.run(
                ["security", "find-generic-password", "-s", connection["keychain_service"],
                 "-a", connection["user"], "-w"], check=True, capture_output=True, text=True, timeout=10)
            password = result.stdout.rstrip("\r\n")
        except (OSError, subprocess.SubprocessError):
            password = None
    if not password:
        raise DatabaseError("database_auth_required")
    return password


def driver():
    sys.path.insert(0, str(APP_DATA / "db-driver"))
    try:
        import pymysql
        return pymysql
    except ImportError:
        raise DatabaseError("database_driver_missing") from None


def connection_error(error):
    code = error.args[0] if error.args else None
    if code == 1045:
        return "database_auth_required"
    if code in (1044, 1142):
        return "database_permission_denied"
    if code == 1049:
        return "database_schema_missing"
    if code == 2026 or isinstance(error, ssl.SSLError):
        return "database_tls_invalid"
    if code in (2002, 2003, 2006, 2013, 2055) or isinstance(error, OSError):
        return "database_unreachable"
    return "database_query_error"


def json_scalar(value):
    if isinstance(value, datetime):
        return value.isoformat(sep=" ")
    if isinstance(value, (date, Decimal)):
        return str(value)
    if value is None or type(value) in (str, int, float, bool):
        return value
    raise DatabaseError("unsupported_database_value")


class Reader:
    def __init__(self, environment):
        self.environment = environment
        self.config = None
        self.connections = {}
        self.failed = {}
        self.started = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        for connection in self.connections.values():
            connection.close()

    def get_config(self):
        if self.config is None:
            self.config = load_config(self.environment)
        return self.config

    def connection_spec(self, name):
        spec = self.get_config()["connections"].get(name)
        if spec is None:
            raise DatabaseError("database_connection_missing")
        return spec

    def connect(self, name, pymysql):
        if name not in self.connections:
            spec = self.connection_spec(name)
            if spec.get("tls", "verify") == "verify":
                ssl_options = {"ssl": ssl.create_default_context(cafile=spec.get("ca_file"))}
            elif spec["tls"] == "disabled":
                ssl_options = {"ssl_disabled": True}
            else:
                raise DatabaseError("invalid_tls_mode")
            self.connections[name] = pymysql.connect(
                host=spec["host"], port=spec.get("port", 3306), user=spec["user"], password=secret(spec),
                database=spec["database"], autocommit=True, connect_timeout=3, read_timeout=5,
                write_timeout=5, local_infile=False, cursorclass=pymysql.cursors.SSDictCursor, **ssl_options)
        return self.connections[name]

    def query(self, source):
        if self.started is None:
            self.started = time.monotonic()
        if time.monotonic() - self.started > 15:
            raise DatabaseError("database_budget_exhausted")
        if not isinstance(source, dict) or source.keys() - {"connection", "template", "params", "limit"}:
            raise DatabaseError("invalid_database_source")
        config = self.get_config()
        name = source["connection"]
        self.connection_spec(name)
        template = config["queries"].get(source["template"])
        if template is None:
            raise DatabaseError("database_template_missing")
        if template["connection"] != name:
            raise DatabaseError("database_scope_mismatch")
        if name in self.failed:
            raise DatabaseError(self.failed[name])
        values = bind(template.get("params", {}), source.get("params", {}))
        limit = source.get("limit", template["limit"])
        if type(limit) is not int or not 1 <= limit <= min(100, template["limit"]) or "row_limit" in values:
            raise DatabaseError("invalid_database_limit")
        values["row_limit"] = limit + 1
        sql = template["sql"].strip()
        if not re.match(r"SELECT\b", sql, re.I) or ";" in sql or not re.search(r"\bLIMIT %\(row_limit\)s$", sql, re.I):
            raise DatabaseError("invalid_read_template")
        columns = template["columns"]
        if not columns or not all(re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]*", column) for column in columns):
            raise DatabaseError("invalid_read_columns")
        pymysql = driver()
        try:
            connection = self.connect(name, pymysql)
            with connection.cursor() as cursor:
                cursor.execute("START TRANSACTION READ ONLY")
                try:
                    cursor.execute(sql, values)
                    actual = [column[0] for column in cursor.description]
                    if actual != columns:
                        raise DatabaseError("unexpected_database_columns")
                    raw = cursor.fetchmany(limit + 1)
                finally:
                    connection.rollback()
        except (pymysql.MySQLError, OSError) as error:
            status = connection_error(error)
            if status != "database_query_error":
                self.failed[name] = status
            raise DatabaseError(status) from None
        return [{key: json_scalar(value) for key, value in row.items()} for row in raw[:limit]], len(raw) > limit


def probe(reader, name, pymysql):
    try:
        connection = reader.connect(name, pymysql)
        with connection.cursor() as cursor:
            cursor.execute("START TRANSACTION READ ONLY")
            cursor.execute("SELECT 1 AS ok")
            if cursor.fetchone() != {"ok": 1}:
                raise DatabaseError("database_probe_failed")
        connection.rollback()
    except (pymysql.MySQLError, OSError) as error:
        raise DatabaseError(connection_error(error)) from None


def configure(spec):
    environment, name = spec["environment"], spec["connection"]
    filename = config_path(environment)
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,80}", name):
        raise DatabaseError("invalid_connection_alias")
    try:
        original = filename.read_bytes()
    except FileNotFoundError:
        original = None
    config = (load_config(environment) if original is not None else
              {"project": str(Path.cwd().resolve()), "environment": environment, "connections": {}, "queries": {}})
    settings = spec.get("settings", {})
    if not isinstance(settings, dict) or settings.keys() - {"host", "port", "user", "database", "tls", "ca_file", "password_env"}:
        raise DatabaseError("invalid_connection_settings")
    current = config["connections"].get(name, {})
    connection = {**current, **settings}
    if connection.get("host") != current.get("host") and "tls" not in settings:
        connection["tls"] = "verify"
    for key in ("host", "user", "database"):
        if not isinstance(connection.get(key), str) or not connection[key].strip() or re.search(r"[\x00-\x1f]", connection[key]):
            raise DatabaseError("invalid_connection_settings")
    if not re.fullmatch(r"[A-Za-z0-9_.:-]+", connection["host"]):
        raise DatabaseError("invalid_connection_settings")
    port = connection.get("port", 3306)
    if type(port) is not int or not 1 <= port <= 65535 or connection.get("tls", "verify") not in ("verify", "disabled"):
        raise DatabaseError("invalid_connection_settings")
    variable = settings.get("password_env")
    if "password_env" in settings and (not isinstance(variable, str) or
                                       not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", variable)):
        raise DatabaseError("invalid_connection_settings")
    pymysql = driver()
    pending_keychain = None
    temporary = None
    saved = False
    try:
        if "password_env" in settings:
            connection.pop("keychain_service", None)
        else:
            if sys.platform != "darwin" or not sys.stdin.isatty():
                raise DatabaseError("database_secret_prompt_required")
            connection.pop("password_env", None)
            service = f"auto-smoke.db.{name}.{uuid.uuid4().hex}"
            account = ["-a", connection["user"], "-s", service]
            try:
                subprocess.run(["security", "add-generic-password", *account, "-w"], check=True)
            except (OSError, subprocess.SubprocessError):
                raise DatabaseError("database_secret_store_failed") from None
            pending_keychain = account
            connection["keychain_service"] = service
        config["connections"][name] = connection
        with Reader(environment) as reader:
            reader.config = config
            probe(reader, name, pymysql)
        filename.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with filename.with_suffix(filename.suffix + ".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            latest = filename.read_bytes() if filename.exists() else None
            if latest != original:
                raise DatabaseError("database_config_changed")
            with tempfile.NamedTemporaryFile(mode="w", dir=filename.parent, delete=False) as stream:
                temporary = Path(stream.name)
                json.dump(config, stream, ensure_ascii=False, indent=2)
            temporary.replace(filename)
            saved = True
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)
        if pending_keychain and not saved:
            subprocess.run(["security", "delete-generic-password", *pending_keychain],
                           capture_output=True, check=False)
    return {"state": "configured", "environment": environment, "connection": name}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("query", "readback", "doctor", "configure"))
    parser.add_argument("spec", type=Path)
    args = parser.parse_args()
    try:
        spec = json.loads(args.spec.read_text())
        if args.command == "configure":
            print(json.dumps(configure(spec), ensure_ascii=False))
            return 0
        with Reader(spec["environment"]) as reader:
            if args.command == "doctor":
                reader.connection_spec(spec["connection"])
                probe(reader, spec["connection"], driver())
                output = {"state": "ready"}
            else:
                rows, more = reader.query(spec["db"])
                if args.command == "readback":
                    expected = spec["equals"]
                    passed = (not more and len(rows) == 1 and isinstance(expected, dict) and bool(expected) and
                              all(key in rows[0] and type(rows[0][key]) is type(value) and rows[0][key] == value
                                  for key, value in expected.items()))
                    output = {"state": "matched" if passed else "unverified", "count": len(rows), "more": more}
                else:
                    output = {"state": "ok", "rows": rows, "more": more}
        print(json.dumps(output, ensure_ascii=False))
        return 2 if output["state"] == "unverified" else 0
    except DatabaseError as error:
        print(json.dumps({"state": str(error)}))
        return 2
    except (OSError, ValueError, KeyError, AttributeError, TypeError):
        print(json.dumps({"state": "invalid_database_config"}))
        return 2


if __name__ == "__main__":
    sys.exit(main())
