"""配置字典获取：线上机器接口优先，本地一次性导出兜底；只取配置，不取数、不计算、不聚合。"""
import ipaddress
import json
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

from report_core import DEFAULT_BOARD_URL, ReportError, atomic_json, digest, sanitize_config
from report_connection import local_host, machine_token

API_PREFIX = "/api/report"
API_VERSION = 1
LOCAL_CONFIG_SOURCE = "local-config-dump"


def board_url(url):
    parsed = urlparse(url)
    if not parsed.hostname or parsed.username or parsed.password or parsed.fragment or parsed.query:
        raise ReportError("INVALID_BOARD_URL")
    host = parsed.hostname.rstrip(".").lower()
    if not local_host(url) and (host == "localhost" or host.endswith((".localhost", ".local"))):
        raise ReportError("UNTRUSTED_LOCAL_BOARD")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if address and (address.is_loopback or address.is_private or address.is_unspecified) and not local_host(url):
        raise ReportError("UNTRUSTED_LOCAL_BOARD")
    if parsed.scheme != "https" and not (parsed.scheme == "http" and local_host(url)):
        raise ReportError("BOARD_REQUIRES_HTTPS")
    path = parsed.path.rstrip("/")
    if path not in ("", "/api/config/bundle"):
        raise ReportError("USE_BOARD_BASE_URL")
    return parsed.scheme + "://" + parsed.netloc


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ReportError("BOARD_REDIRECT_REJECTED")


class BoardHttpError(ReportError):
    def __init__(self, status):
        super().__init__("BOARD_HTTP_" + str(status))
        self.status = status


class BoardClient:
    """只读配置客户端：GET 幂等可重试，不再有创建查询的 POST 语义。"""

    def __init__(self, url=DEFAULT_BOARD_URL, seconds=120, clock=time.monotonic, sleep=time.sleep, bearer=None):
        self.url = board_url(url)
        self.clock, self.sleep = clock, sleep
        self.deadline = clock() + seconds
        self.requests = 0
        self.bytes = 0
        self.opener = build_opener(NoRedirect())
        self.bearer = machine_token(self.url) if bearer is None else bearer

    def pause(self, seconds):
        if self.clock() + seconds >= self.deadline:
            raise ReportError("BOARD_TIME_BUDGET_RESUME_SAME_RUN")
        self.sleep(seconds)

    def get(self, path):
        if path not in (API_PREFIX+'/ping',API_PREFIX+'/config'):
            raise ReportError('CONFIG_ONLY_API_BOUNDARY')
        if not path.startswith(API_PREFIX + "/"):
            raise ReportError("INVALID_BOARD_PATH")
        for attempt in range(3):
            if self.clock() >= self.deadline or self.requests >= 100:
                raise ReportError("BOARD_REQUEST_BUDGET")
            self.requests += 1
            headers = {"Accept": "application/json"}
            if self.bearer:
                headers["Authorization"] = "Bearer " + self.bearer
            try:
                request = Request(self.url + path, headers=headers, method="GET")
                with self.opener.open(request, timeout=max(1, min(30, self.deadline - self.clock()))) as response:
                    content = response.read(8 * 1024 * 1024 + 1)
                self.bytes += len(content)
                if len(content) > 8 * 1024 * 1024:
                    raise ReportError("BOARD_RESPONSE_BYTE_BUDGET")
                payload = json.loads(content)
                if not isinstance(payload, dict) or payload.get("success") is not True or "data" not in payload:
                    raise ReportError("INVALID_BOARD_ENVELOPE")
                return payload["data"]
            except HTTPError as exc:
                if exc.code in (429, 502, 503, 504) and attempt < 2:
                    self.pause(2 * (attempt + 1))
                    continue
                raise BoardHttpError(exc.code) from None
            except (URLError, TimeoutError, OSError):
                if attempt < 2:
                    self.pause(2 * (attempt + 1))
                    continue
                raise ReportError("BOARD_TRANSPORT_ERROR") from None
            except (ValueError, UnicodeError):
                raise ReportError("INVALID_BOARD_JSON") from None


def ping(client):
    data = client.get(API_PREFIX + "/ping")
    if not isinstance(data, dict) or data.get("api") != "point-report" or data.get("version") != API_VERSION:
        raise ReportError("REPORT_PROTOCOL_VERSION_MISMATCH")
    return data


def resolve_config(url=None, project=None, factory=None, runner=None):
    """Only read remote configuration. Never inspect or invoke a local board checkout."""
    client=(factory or BoardClient)(board_url(url or DEFAULT_BOARD_URL))
    ping(client)
    return client.get(API_PREFIX+'/config'), {'kind':'online-http','selected':client.url,'fallback':False,'reason':'explicit' if url else 'online'}


def discover(url, out, project=None, factory=None, runner=None):
    payload, connection = resolve_config(url, project=project, factory=factory, runner=runner)
    if not isinstance(payload, dict) or not isinstance(payload.get("nodes"), list):
        raise ReportError("INVALID_CONFIG_RESPONSE")
    result = sanitize_config(payload.get("common"), payload["nodes"])
    from runtime_support import sls_defaults
    defaults=sls_defaults()
    for field in ('project','logstore'):
        if not result['sls'].get(field) and defaults.get(field):result['sls'][field]=defaults[field]
    result["configSource"] = connection
    # boardUrl 现在是"配置来源"标识：线上为地址，本地导出为固定标记，不再代表可查询的服务实例。
    result["boardUrl"] = connection["selected"] if connection["kind"] == "online-http" else LOCAL_CONFIG_SOURCE
    atomic_json(out, result)
    return {"nodes": len(result["nodes"]), "apps": len(result["apps"]), "connection": connection, "out": str(out),
            "configFingerprintPreview": digest({k: v for k, v in result.items() if k != "retrievedAt"})[:16]}


def read_apps(dictionary, params=None, **kwargs):
    # App discovery would query production logs on the server; node-key-v2 needs none.
    return dictionary.get('apps') or []


def local_config_payload(*args,**kwargs):
    raise ReportError("LOCAL_BOARD_NOT_USED")
