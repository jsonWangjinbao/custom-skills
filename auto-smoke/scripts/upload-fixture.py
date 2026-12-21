#!/usr/bin/env python3
"""Prepare synthetic files without using the user's personal documents."""

import argparse
import binascii
from functools import partial
import http.server
import json
from pathlib import Path
import re
import shlex
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import uuid
import zlib
from urllib.parse import quote

MEDIA = {".png", ".jpg", ".jpeg", ".gif", ".heic", ".heif", ".mp4", ".mov"}
VIDEO = {".mp4", ".mov"}
SCENE_IMAGES = {".png", ".jpg", ".jpeg"}


def png():
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", binascii.crc32(tag + data))
    row = b"\0" + b"\x2f\x8a\xff" * 80 + b"\xff\xc3\x2f" * 80
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 160, 96, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(row * 96)) + chunk(b"IEND", b""))


def pdf(marker):
    stream = f"BT /F1 16 Tf 40 100 Td (Synthetic smoke fixture {marker}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 560 160] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream",
    ]
    body = bytearray(b"%PDF-1.4\n")
    positions = []
    for index, obj in enumerate(objects, 1):
        positions.append(len(body))
        body.extend(f"{index} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = len(body)
    body.extend(f"xref\n0 {len(objects)+1}\n0000000000 65535 f \n".encode())
    for position in positions:
        body.extend(f"{position:010} 00000 n \n".encode())
    body.extend(f"trailer\n<< /Size {len(objects)+1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return body


def create(kind):
    marker = uuid.uuid4().hex[:10]
    path = Path(tempfile.mkdtemp(prefix="auto-smoke-upload-")) / f"auto-smoke-{marker}.{kind}"
    content = {"png": png, "pdf": lambda: pdf(marker),
               "csv": lambda: f"id,name\nSMOKE-{marker},fixture\n".encode(),
               "txt": lambda: f"Synthetic smoke fixture {marker}\n".encode()}
    path.write_bytes(content[kind]())
    return {"path": str(path), "name": path.name, "bytes": path.stat().st_size}


def run(*command, stdin=None):
    try:
        return subprocess.run(command, stdin=stdin, check=True, capture_output=True, text=True, timeout=25).stdout
    except (subprocess.SubprocessError, OSError) as error:
        if isinstance(error, subprocess.CalledProcessError) and error.stderr:
            raise ValueError(error.stderr.strip()) from None
        raise ValueError(f"{command[0]} failed: {error}") from None


def stage(platform, device, picker, path):
    if not path.is_file() or path.stat().st_size == 0:
        raise ValueError("Provide a nonempty synthetic fixture.")
    if picker == "media" and path.suffix.lower() not in MEDIA:
        raise ValueError("The media picker requires an image or video.")
    if platform == "ios":
        if picker != "media":
            raise ValueError("Use serve-files and Simulator Safari for iOS Files.")
        devices = json.loads(run("xcrun", "simctl", "list", "devices", "booted", "-j"))["devices"]
        if not any(item["udid"] == device for runtime, items in devices.items()
                   if ".iOS-" in runtime for item in items):
            raise ValueError("Select a booted iOS Simulator UDID.")
        run("xcrun", "simctl", "addmedia", device, str(path))
        return {"location": "Photos / Recents", "name": path.name}

    if not re.fullmatch(r"emulator-\d+", device):
        raise ValueError("Select an Android emulator serial.")
    root = "Pictures" if picker == "media" else "Download"
    folder = f"auto-smoke-{uuid.uuid4().hex[:10]}"
    destination = f"/sdcard/{root}/{folder}/{path.name}"
    run("adb", "-s", device, "shell", "mkdir", "-p", shlex.quote(f"/sdcard/{root}/{folder}"))
    with path.open("rb") as file:
        run("adb", "-s", device, "shell", "-T", "cat > " + shlex.quote(destination), stdin=file)
    written = run("adb", "-s", device, "shell", "wc -c < " + shlex.quote(destination)).strip()
    if written != str(path.stat().st_size):
        raise ValueError("The staged file size differs from the source fixture.")
    if picker == "media":
        run("adb", "-s", device, "shell", "content", "call", "--uri", "content://media",
            "--method", "scan_file", "--arg", shlex.quote(destination))
        collection = "video" if path.suffix.lower() in VIDEO else "images"
        indexed_path = destination.replace("/sdcard/", "/storage/emulated/0/", 1)
        for _ in range(4):
            result = run("adb", "-s", device, "shell", "content", "query", "--uri",
                         f"content://media/external/{collection}/media", "--projection", "_data")
            if any(row.partition("_data=")[2] == indexed_path for row in result.splitlines()):
                break
            time.sleep(0.25)
        else:
            raise ValueError(f"File staged under Pictures/{folder}, but MediaStore could not index it. Use Files if supported.")
    return {"location": f"{root}/{folder}", "name": path.name, "device_path": destination}


def camera_scene(device, surface, path):
    if not re.fullmatch(r"emulator-\d+", device):
        raise ValueError("Select an Android emulator serial.")
    if not path.is_file() or path.stat().st_size == 0 or path.suffix.lower() not in SCENE_IMAGES:
        raise ValueError("Choose a local PNG or JPEG for the virtual scene.")
    original_name = path.name
    if any(char.isspace() for char in str(path)):
        # The emulator console treats whitespace as argument separators.
        staged = Path(tempfile.mkdtemp(prefix="auto-smoke-scene-", dir="/tmp")) / ("scene" + path.suffix.lower())
        shutil.copyfile(path, staged)
        path = staged
    result = run("adb", "-s", device, "emu", "virtualscene-image", surface, str(path))
    if any(line.startswith("KO") for line in result.splitlines()) or "OK" not in result.splitlines():
        raise ValueError("The emulator did not accept the image. Check virtualscene support and the active camera.")
    return {"state": "scene_image_loaded", "surface": surface, "name": original_name, "scene_path": str(path)}


class Download(http.server.BaseHTTPRequestHandler):
    def __init__(self, *args, fixture, route, **kwargs):
        self.fixture = fixture
        self.route = route
        super().__init__(*args, **kwargs)

    def do_GET(self):
        if self.path != self.route:
            self.send_error(404)
            return
        with self.fixture.open("rb") as file:
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            filename = re.sub(r"[^\w.-]", "_", self.fixture.name, flags=re.ASCII)
            self.send_header("Content-Disposition",
                             f'attachment; filename="{filename}"; filename*=UTF-8\'\'{quote(self.fixture.name, safe="")}')
            self.send_header("Content-Length", str(self.fixture.stat().st_size))
            self.end_headers()
            shutil.copyfileobj(file, self.wfile)

    def log_message(self, *_):
        pass


def serve_files(path, ttl):
    if not path.is_file() or path.stat().st_size == 0:
        raise ValueError("Provide a nonempty synthetic fixture.")
    route = "/" + uuid.uuid4().hex + "/" + quote(path.name)
    handler = partial(Download, fixture=path, route=route)
    with http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        print(json.dumps({"url": f"http://127.0.0.1:{server.server_port}{route}", "name": path.name}), flush=True)
        deadline = time.monotonic() + ttl
        while time.monotonic() < deadline:
            server.timeout = min(1, deadline - time.monotonic())
            if server.timeout <= 0:
                break
            server.handle_request()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    generate = commands.add_parser("create")
    generate.add_argument("kind", choices=("png", "pdf", "csv", "txt"))
    transfer = commands.add_parser("stage")
    transfer.add_argument("platform", choices=("ios", "android"))
    transfer.add_argument("device")
    transfer.add_argument("picker", choices=("media", "files"))
    transfer.add_argument("file", type=Path)
    camera = commands.add_parser("camera-scene")
    camera.add_argument("device")
    camera.add_argument("surface", choices=("wall", "table"))
    camera.add_argument("file", type=Path)
    server = commands.add_parser("serve-files")
    server.add_argument("file", type=Path)
    server.add_argument("--ttl", type=int, choices=range(5, 181), default=120, metavar="5..180")
    args = parser.parse_args()
    if args.command == "serve-files":
        serve_files(args.file.resolve(), args.ttl)
        return
    if args.command == "create":
        result = create(args.kind)
    elif args.command == "stage":
        result = stage(args.platform, args.device, args.picker, args.file.resolve())
    else:
        result = camera_scene(args.device, args.surface, args.file.resolve())
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except (ValueError, OSError) as error:
        sys.exit(str(error))
