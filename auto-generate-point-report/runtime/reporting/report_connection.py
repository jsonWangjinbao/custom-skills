"""机器凭据与看板仓库定位；不读取项目 .env 原文、不请求用户 Cookie、不再启动本地服务。"""
import os
import re
from pathlib import Path
from urllib.parse import urlparse

from report_core import ReportError, load_json

# 公开协议标识：线上未部署机器密钥时兜底，可读取配置白名单、应用发现与看板代查明细（rows）。
PUBLIC_REPORT_TOKEN = "xlb-chain-board-auto-point-report-v1"


def local_host(url):
    return urlparse(url).hostname in ("localhost", "127.0.0.1", "::1")


def machine_token(url):
    """机器密钥来自安全运行环境或私有连接文件；缺失时回退公开只读令牌（线上）。
    本地仅在令牌文件已存在时读取，不再生成。"""
    bearer = os.environ.get("TRACKING_REPORT_TOKEN", "").strip()
    if bearer:
        return bearer
    # 与 auto-point-sync 相同的私有连接文件；仅读取报告机器密钥，不读取或输出其余值。
    file = Path.home() / ".config/xlb/chain-board.env"
    if file.exists():
        if file.stat().st_mode & 0o077:
            raise ReportError("REPORT_CLIENT_CONFIG_PERMISSIONS")
        for line in file.read_text().splitlines():
            match = re.fullmatch(r"\s*TRACKING_REPORT_TOKEN\s*=\s*(.*?)\s*", line)
            if match:
                return match[1].strip("\"'")
    # 未配置机器密钥：使用公开只读令牌，线上接口仍可用，无需使用者操作。
    return PUBLIC_REPORT_TOKEN
