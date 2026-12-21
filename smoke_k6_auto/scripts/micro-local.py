#!/opt/homebrew/bin/python3
"""Chrome native messaging host and local CLI for a user-bound test tab."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import select
import socket
import struct
import sys
import uuid

ROOT = Path.home() / '.local/share/auto-smoke/micro-local'
SOCKET = str(ROOT / 'control.sock')
HOST = 'com.autosmoke.micro_local'
ACTIONS = ('getEnvironment','switchEnvironment','getMicroApps','setLocalMapping',
           'getPerformance','getErrors','getNetworkSummary','getRequestAuth')
MANIFEST = Path.home() / 'Library/Application Support/Google/Chrome/NativeMessagingHosts' / (HOST+'.json')


def install(value):
    if not re.fullmatch('[a-p]{32}', value):
        folder = Path(value).resolve()
        if not (folder / 'manifest.json').exists():
            sys.exit('需要插件目录或扩展 ID')
        digest = hashlib.sha256(os.fsencode(folder)).hexdigest()[:32]
        value = ''.join(chr(97+int(n,16)) for n in digest)
    manifest = dict(name=HOST, description='auto-smoke local test tab',
                    path=str(Path(__file__).resolve()), type='stdio',
                    allowed_origins=['chrome-extension://' + value + '/'])
    MANIFEST.parent.mkdir(exist_ok=True, parents=True)
    MANIFEST.write_text(json.dumps(manifest, indent=2))
    print('已注册插件 ID', value)


def send_native(message):
    data = json.dumps(message).encode()
    sys.stdout.buffer.write(struct.pack('=I', len(data)) + data)
    sys.stdout.buffer.flush()


def host(origin):
    if origin not in json.loads(MANIFEST.read_text())['allowed_origins']:
        sys.exit(1)
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    ROOT.chmod(0o700)
    lock = (ROOT/'lock').open('w')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        send_native(dict(event='connection-error'))
        return
    Path(SOCKET).unlink(missing_ok=True)
    with socket.socket(socket.AF_UNIX) as server:
        server.bind(SOCKET)
        server.listen(3)
        send_native(dict(event='ready', protocol=2))
        while True:
            ready = select.select([server, sys.stdin.buffer], [], [])[0]
            if sys.stdin.buffer in ready:
                return
            conn, _ = server.accept()
            with conn:
                conn.settimeout(5)
                try:
                    msg = json.loads(conn.makefile('rb').readline(16384))
                    if msg['action'] not in ACTIONS:
                        continue
                    msg['id'] = uuid.uuid4().hex
                    send_native(msg)
                    if not select.select([sys.stdin.buffer], [], [], 35)[0]:
                        return
                    header = sys.stdin.buffer.read(4)
                    if len(header) != 4:
                        return
                    size, = struct.unpack('=I', header)
                    if size > 1024*1024:
                        return
                    result = sys.stdin.buffer.read(size)
                    if json.loads(result)['id'] == msg['id']:
                        conn.sendall(result)
                except (OSError, ValueError, KeyError, TypeError):
                    continue


class PluginError(ValueError):
    def __init__(self, message, code=None):
        super().__init__(message)
        self.code = code


def request(action, params):
    if action not in ACTIONS:
        raise ValueError('不支持的插件操作')
    try:
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(40)
            client.connect(SOCKET)
            client.sendall(json.dumps(dict(action=action, params=params)).encode()+b'\n')
            reply = json.load(client.makefile('rb'))
    except (OSError, ValueError):
        raise ValueError('插件未连接或操作结果未知，请检查绑定，写入前先查询当前状态') from None
    if 'error' in reply:
        raise PluginError(reply['error'], reply.get('code'))
    return reply['result']


def main():
    os.umask(0o077)
    if len(sys.argv)>1 and sys.argv[1].startswith('chrome-extension://'):
        return host(sys.argv[1])
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=(*ACTIONS,'install'))
    parser.add_argument('params', nargs='?', default='{}')
    args = parser.parse_args()
    if args.action == 'install':
        return install(args.params)
    try:
        result = request(args.action, json.loads(args.params))
    except (ValueError, KeyError, TypeError) as error:
        sys.exit(str(error) if isinstance(error, ValueError) else '插件响应无效')
    if args.action == 'getRequestAuth':
        result = dict(configured=True, headerNames=sorted(result['headers']),
                      origin=result['origin'], method=result['method'], path=result['path'])
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
