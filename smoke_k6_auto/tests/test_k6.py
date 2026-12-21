from contextlib import contextmanager
import fcntl
import http.server
import importlib.util
import io
import os
import select
import socket
import ssl
import struct
import tempfile
from unittest.mock import patch
import json
from pathlib import Path
import shutil
import subprocess
import sys
import threading
import unittest


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        valid = (self.headers.get('access-token') == 'demo-access' and
                 self.headers.get('authorization') == 'Bearer demo-auth' and
                 not self.headers.get('cookie'))
        if self.path == '/plugin/query':
            valid = (self.headers.get('authorization') == 'Bearer demo-auth' and
                     self.headers.get('cookie') == 'session=demo-cookie' and
                     self.headers.get('company-id') == 'demo-company' and
                     self.headers.get('store-id') == 'demo-store' and
                     self.headers.get('user-id') == 'demo-user')
        self.send_response(200 if self.path not in ('/dual/query', '/plugin/query') or valid else 401)
        self.end_headers()
        self.wfile.write(b'{"code":0,"data":[{"id":"TEST-001"}]}')

    do_POST = do_GET

    def log_message(self, *args):
        pass


class Performance(unittest.TestCase):
    def run_case(self, case, *extra):
        with http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                return subprocess.run([sys.executable, str(Path(__file__).resolve().parents[1] /
                    'scripts/k6-runner.py'), '--confirmed-read-only', '--test-origin',
                    f'http://127.0.0.1:{server.server_port}', '--iterations', '1', *extra],
                    input=json.dumps(case), capture_output=True, text=True, timeout=20)
            finally:
                server.shutdown()

    @unittest.skipUnless(shutil.which('k6'), 'requires k6')
    def test_dual(self):
        case = dict(method='POST', path='/dual/query', body={}, expect={'code':0})
        with patch.dict(os.environ, SMOKE_AUTH='Bearer demo-auth', SMOKE_ACCESS_TOKEN='demo-access',
                        SMOKE_COOKIE='ignored'):
            r = self.run_case(case, '--dual-auth', 'auto', '--vus', '2', '--authorized-load')
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertGreater(json.loads(r.stdout)['requests_per_second'], 0)
            self.assertNotIn('demo-', r.stdout + r.stderr)
            del os.environ['SMOKE_ACCESS_TOKEN']
            self.assertEqual(self.run_case(case, '--dual-auth', 'env').returncode, 2)

    def test_denied(self):
        case = dict(method='POST', path='/orders/query', body={}, expect={'code':0})
        for change in [dict(path='/orders/delete'), dict(path='/orders/queryAndSave'),
                       dict(body={'token':'fake'}), dict(path='//example.org/query')]:
            self.assertEqual(self.run_case(dict(case, **change)).returncode, 2)
        self.assertEqual(self.run_case(case, '--vus', '2').returncode, 2)

    @unittest.skipUnless(shutil.which('k6'), 'requires k6')
    def test_real_k6(self):
        case = dict(method='GET', path='/orders/query', expect={'data.0.id':'TEST-001'})
        good = self.run_case(case)
        self.assertEqual(good.returncode, 0, good.stderr)
        self.assertTrue(json.loads(good.stdout)['passed'])
        bad = self.run_case(dict(case, expect={'code':1}))
        self.assertEqual(bad.returncode, 1, bad.stderr)
        self.assertFalse(json.loads(bad.stdout)['passed'])
        post = self.run_case(dict(case, method='POST', body={}), '--vus','2','--authorized-load')
        self.assertEqual(json.loads(post.stdout)['requests'], 2)
        self.assertEqual(post.returncode, 0)


SKILL = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('k6_runner', SKILL / 'scripts/k6-runner.py')
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)
BASE = 'https://base.ali-test.xlbsoft.com'
API = 'https://api.ali-test.xlbsoft.com'
CASE = dict(method='POST', path='/plugin/query', body={}, expect={'code': 0})
PLUGIN_HEADERS = {'authorization': 'Bearer demo-auth', 'cookie': 'session=demo-cookie',
                  'company-id': 'demo-company', 'store-id': 'demo-store', 'user-id': 'demo-user'}


class RunnerDiagnostics(unittest.TestCase):
    def run_runner(self, outcome, check_auth=False):
        output, errors = io.StringIO(), io.StringIO()
        configs = []

        def execute(command, **kwargs):
            self.assertEqual(command.count('--config'), 1)
            config = Path(command[command.index('--config') + 1])
            configs.append(config)
            self.assertEqual(config.read_text(), '{}')
            self.assertEqual(config.parent, Path(kwargs['env']['HOME']))
            self.assertEqual(json.loads(kwargs['env']['SMOKE_HEADERS']), PLUGIN_HEADERS)
            self.assertNotIn('SMOKE_AUTH', kwargs['env'])
            if isinstance(outcome, BaseException):
                raise outcome
            return outcome

        flag = '--check-auth' if check_auth else '--confirmed-read-only'
        with patch.object(runner, 'credentials', return_value=('plugin', PLUGIN_HEADERS)), \
             patch.object(sys, 'argv', ['k6-runner.py', '--test-origin', API, flag]), \
             patch.object(sys, 'stdin', io.StringIO(json.dumps(CASE))), \
             patch.object(sys, 'stdout', output), patch.object(sys, 'stderr', errors), \
             patch.object(runner.subprocess, 'run', side_effect=execute) as process:
            try:
                code = runner.main()
            except SystemExit as error:
                code = 1
                print(error.code, file=errors)
            self.assertEqual(process.call_count, 0 if check_auth else 1)
        for config in configs:
            self.assertFalse(config.exists())
        self.assertNotIn('demo-', output.getvalue() + errors.getvalue())
        return code, output.getvalue(), errors.getvalue()

    def test_temporary_empty_config_and_success(self):
        report = dict(complete=True, passed=True, requests=5)
        code, output, errors = self.run_runner(subprocess.CompletedProcess(['k6'], 0, json.dumps(report).encode(), b''))
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(output)['auth']['source'], 'plugin')
        self.assertEqual(errors, '')

    def test_check_auth_does_not_launch_k6(self):
        code, output, errors = self.run_runner(None, check_auth=True)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(output)['requests'], 0)
        self.assertEqual(errors, '')

    def test_startup_error_preserves_stderr_and_exit_code(self):
        detail = ('could not load config: invalid character; Authorization: Bearer demo-auth; '
                  'Cookie: session=demo-cookie; company-id: demo-company; '
                  'encoded=Bearer%20demo-auth; token=demo-auth')
        code, output, errors = self.run_runner(subprocess.CompletedProcess(['k6'], 104, b'private response', detail.encode()))
        self.assertEqual(code, 1)
        self.assertEqual(output, '')
        self.assertIn('退出码 104', errors)
        self.assertIn('could not load config: invalid character', errors)
        self.assertIn('[REDACTED]', errors)
        self.assertNotIn('private response', errors)

    def test_timeout_preserves_partial_stderr_not_stdout(self):
        timeout = subprocess.TimeoutExpired(['k6'], 330, output=b'private response',
                                            stderr=b'connection timed out: demo-auth')
        code, output, errors = self.run_runner(timeout)
        self.assertEqual(code, 1)
        self.assertEqual(output, '')
        self.assertIn('330', errors)
        self.assertIn('connection timed out', errors)
        self.assertNotIn('private response', errors)

    def test_missing_executable_preserves_os_error(self):
        code, _, errors = self.run_runner(FileNotFoundError(2, 'No such file or directory', 'k6'))
        self.assertEqual(code, 1)
        self.assertIn('k6 启动失败', errors)
        self.assertIn('No such file or directory', errors)

    def test_report_errors_preserve_stderr(self):
        for report, message in [(b'not JSON: private response', '报告解析失败'),
                                (b'{}', '报告解析失败'), (b'{"complete": false}', '样本不完整')]:
            with self.subTest(report=report):
                code, output, errors = self.run_runner(subprocess.CompletedProcess(['k6'], 0, report, b'summary warning'))
                self.assertEqual(code, 1)
                self.assertEqual(output, '')
                self.assertIn(message, errors)
                self.assertIn('summary warning', errors)
                self.assertNotIn('private response', errors)

    def test_threshold_failure_keeps_report_and_stderr(self):
        report = dict(complete=True, passed=False, requests=5)
        code, output, errors = self.run_runner(subprocess.CompletedProcess(['k6'], 99, json.dumps(report).encode(),
                                                                          b'thresholds crossed: demo-auth'))
        self.assertEqual(code, 1)
        self.assertFalse(json.loads(output)['passed'])
        self.assertIn('退出码 99', errors)
        self.assertIn('thresholds crossed', errors)

    def test_escaped_credentials_are_redacted(self):
        headers = {'authorization': 'Bearer demo-"quoted"', 'cookie': 'a=demo-cookie; b=demo-other'}
        detail = json.dumps(headers) + '\n' + 'demo-"quoted" demo-cookie demo-other'
        self.assertNotIn('demo-', runner.redact_error(detail, headers))


@contextmanager
def bridge(home, response_headers=None):
    root = Path(home) / '.local/share/auto-smoke/micro-local'
    root.mkdir(parents=True, mode=0o700)
    calls = []
    with socket.socket(socket.AF_UNIX) as server:
        server.bind(str(root / 'control.sock'))
        server.listen(3)
        server.settimeout(10)

        def serve():
            for _ in range(2):
                conn, _ = server.accept()
                with conn:
                    msg = json.loads(conn.makefile('rb').readline())
                    calls.append(msg)
                    if msg['action'] == 'getEnvironment':
                        result = dict(origin=BASE, tabId=7)
                    else:
                        p = msg['params']
                        result = dict(origin=p['origin'], method=p['method'], path=p['path'],
                                      capturedAt=0, headers=response_headers or PLUGIN_HEADERS)
                    conn.sendall(json.dumps(dict(result=result)).encode())

        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        yield calls
        thread.join(timeout=10)
        if thread.is_alive():
            raise AssertionError('plugin bridge did not complete')


class Auth(unittest.TestCase):
    def test_missing_auth_code_survives_native_ipc(self):
        micro_spec = importlib.util.spec_from_file_location('micro_auth_error', SKILL / 'scripts/micro-local.py')
        micro = importlib.util.module_from_spec(micro_spec)
        micro_spec.loader.exec_module(micro)
        with patch.object(micro.socket, 'socket') as socket_factory:
            client = socket_factory.return_value.__enter__.return_value
            client.makefile.return_value = io.StringIO(json.dumps(dict(error='采集记录缺失', code='AUTH_MISSING')))
            with self.assertRaises(micro.PluginError) as caught:
                micro.request('getRequestAuth', dict(expectedOrigin=BASE, origin=API, method='POST', path='/plugin/query'))
            self.assertEqual(caught.exception.code, 'AUTH_MISSING')
            self.assertEqual(str(caught.exception), '采集记录缺失')

    def test_plugin_ipc_precheck_and_redaction(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as home, bridge(home) as calls:
            env = dict(os.environ, HOME=home, SMOKE_AUTH='must-not-mix')
            result = subprocess.run([sys.executable, str(SKILL / 'scripts/k6-runner.py'),
                '--test-origin', API, '--auth-source', 'plugin', '--expected-origin', BASE,
                '--check-auth'], input=json.dumps(CASE), capture_output=True, text=True, env=env, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)
            data = json.loads(result.stdout)
            self.assertEqual(data['source'], 'plugin')
            self.assertEqual(data['requests'], 0)
            self.assertEqual(data['header_names'], sorted(PLUGIN_HEADERS))
            self.assertNotIn('demo-', result.stdout + result.stderr)
            self.assertNotIn('must-not-mix', result.stdout + result.stderr)
            self.assertEqual(calls[1]['params'], dict(expectedOrigin=BASE, origin=API,
                                                    method='POST', path='/plugin/query'))

    def test_source_isolation_and_pinned_binding(self):
        with patch.object(runner, 'plugin_auth', return_value={'access-token': 'demo-access'}), \
             patch.dict(os.environ, {'SMOKE_AUTH': 'Bearer demo-auth'}, clear=True):
            with self.assertRaises(ValueError):
                runner.credentials(API, CASE, 'plugin', True)
            with self.assertRaises(ValueError):
                runner.credentials(API, CASE, 'auto', True, BASE)
        with patch.object(runner, 'plugin_auth', side_effect=ValueError('binding mismatch')), \
             patch.dict(os.environ, {'SMOKE_AUTH': 'Bearer demo-auth'}, clear=True):
            with self.assertRaisesRegex(ValueError, 'binding mismatch'):
                runner.credentials(API, CASE, 'auto', False, BASE)
            self.assertEqual(runner.credentials(API, CASE, 'auto', False)[0], 'env')
        with self.assertRaises(ValueError):
            runner.credentials('https://example.org', CASE, 'plugin', False)

    def test_header_validation_and_prompt_errors(self):
        for headers in [{'Authorization': 'secret'}, {'authorization': 'bad\r\nheader'},
                        {'authorization': 'x' * 16385}, {'authorization': ''},
                        {'authorization': 'bad\x00header'}, {'company-id': 'demo-company'}]:
            with self.assertRaises(ValueError):
                runner.checked_headers(headers, False)
        dual = runner.checked_headers(dict(PLUGIN_HEADERS, **{'access-token': 'demo-access'}), True)
        self.assertNotIn('cookie', dual)
        self.assertIn('company-id', dual)
        with patch('builtins.open', side_effect=OSError), self.assertRaisesRegex(ValueError, '终端'):
            runner.resolve_auth(API, 'prompt')

    def test_cli_never_prints_headers(self):
        micro_spec = importlib.util.spec_from_file_location('micro_cli', SKILL / 'scripts/micro-local.py')
        micro = importlib.util.module_from_spec(micro_spec)
        micro_spec.loader.exec_module(micro)
        payload = dict(headers=PLUGIN_HEADERS, origin=API, method='POST', path='/plugin/query')
        output = io.StringIO()
        with patch.object(micro, 'request', return_value=payload), \
             patch.object(sys, 'argv', ['micro-local.py', 'getRequestAuth']), \
             patch.object(sys, 'stdout', output), patch.object(micro.os, 'umask'):
            micro.main()
        self.assertEqual(json.loads(output.getvalue())['headerNames'], sorted(PLUGIN_HEADERS))
        self.assertNotIn('demo-', output.getvalue())

    @unittest.skipUnless(shutil.which('k6') and shutil.which('openssl'), 'requires k6 and openssl')
    def test_plugin_to_real_k6_with_cookie_and_tenant_headers(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as home, \
             http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
            cert, key = str(Path(home) / 'cert.pem'), str(Path(home) / 'key.pem')
            subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes',
                '-keyout', key, '-out', cert, '-days', '1', '-subj', '/CN=localhost'],
                check=True, capture_output=True, timeout=15)
            tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            tls.load_cert_chain(cert, key)
            server.socket = tls.wrap_socket(server.socket, server_side=True)
            config = Path(home) / 'k6.json'
            config.write_text(json.dumps(dict(insecureSkipTLSVerify=True,
                hosts={'api.ali-test.xlbsoft.com': f'127.0.0.1:{server.server_port}'})))
            threading.Thread(target=server.serve_forever, daemon=True).start()
            real_run = subprocess.run

            def local_k6(command, **kwargs):
                self.assertEqual(command[0], 'k6')
                self.assertNotIn('SMOKE_AUTH', kwargs['env'])
                self.assertEqual(json.loads(kwargs['env']['SMOKE_HEADERS']), PLUGIN_HEADERS)
                command = list(command)
                config_index = command.index('--config') + 1
                self.assertEqual(Path(command[config_index]).read_text(), '{}')
                command[config_index] = str(config)
                return real_run(command, **kwargs)

            output = io.StringIO()
            try:
                with bridge(home), patch.dict(os.environ, HOME=home, SMOKE_AUTH='must-not-mix'), \
                     patch.object(sys, 'argv', ['k6-runner.py', '--test-origin', API,
                        '--auth-source', 'plugin', '--expected-origin', BASE,
                        '--confirmed-read-only', '--iterations', '1']), \
                     patch.object(sys, 'stdin', io.StringIO(json.dumps(CASE))), \
                     patch.object(sys, 'stdout', output), patch.object(runner.subprocess, 'run', local_k6):
                    self.assertEqual(runner.main(), 0)
                report = json.loads(output.getvalue())
                self.assertTrue(report['passed'])
                self.assertEqual(report['requests'], 1)
                self.assertEqual(report['auth']['source'], 'plugin')
                self.assertNotIn('demo-', output.getvalue())
            finally:
                server.shutdown()


class NativeHost(unittest.TestCase):
    def start(self, home):
        extension = 'a' * 32
        env = dict(os.environ, HOME=home)
        script = str(SKILL / 'scripts/micro-local.py')
        installed = subprocess.run([sys.executable, script, 'install', extension],
                                   env=env, capture_output=True, timeout=5)
        self.assertEqual(installed.returncode, 0)
        return subprocess.Popen([sys.executable, script, 'chrome-extension://' + extension + '/'],
            env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def frame(self, process):
        self.assertTrue(select.select([process.stdout], [], [], 5)[0], 'native frame timeout')
        header = process.stdout.read(4)
        self.assertEqual(len(header), 4)
        return json.loads(process.stdout.read(struct.unpack('=I', header)[0]))

    def stop(self, process):
        if process.poll() is None:
            process.stdin.close()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.terminate()
                process.wait(timeout=5)
        for stream in (process.stdin, process.stdout, process.stderr):
            stream.close()

    def test_ready_and_bidirectional_native_frames(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as home:
            process = self.start(home)
            try:
                self.assertEqual(self.frame(process), dict(event='ready', protocol=2))
                with socket.socket(socket.AF_UNIX) as client:
                    client.settimeout(5)
                    client.connect(home + '/.local/share/auto-smoke/micro-local/control.sock')
                    client.sendall(json.dumps(dict(action='getEnvironment', params={})).encode() + b'\n')
                    message = self.frame(process)
                    self.assertEqual(message['action'], 'getEnvironment')
                    reply = dict(id=message['id'], result=dict(origin=BASE, tabId=7))
                    data = json.dumps(reply).encode()
                    process.stdin.write(struct.pack('=I', len(data)) + data)
                    process.stdin.flush()
                    self.assertEqual(json.loads(client.makefile('rb').read()), reply)
            finally:
                self.stop(process)

    def test_busy_host_reports_conflict_without_replacing_socket(self):
        with tempfile.TemporaryDirectory(dir='/tmp') as home:
            root = Path(home) / '.local/share/auto-smoke/micro-local'
            root.mkdir(parents=True)
            marker = root / 'control.sock'
            marker.write_text('existing connection')
            with (root / 'lock').open('w') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                process = self.start(home)
                try:
                    self.assertEqual(self.frame(process), dict(event='connection-error'))
                    self.assertEqual(process.wait(timeout=5), 0)
                    self.assertEqual(process.stderr.read(), b'')
                    self.assertEqual(marker.read_text(), 'existing connection')
                finally:
                    self.stop(process)


class SuiteTests(unittest.TestCase):
    def setUp(self):
        self.auth = self.enterContext(patch.object(
            runner, 'credentials', return_value=('plugin', dict(PLUGIN_HEADERS))))
        self.execute = self.enterContext(patch.object(
            runner, 'execute_case', side_effect=self.success_report))
        self.process = self.enterContext(patch.object(
            runner.subprocess, 'run', side_effect=AssertionError('suite tests must not launch processes')))
        self.enterContext(patch.object(
            runner, 'plugin_auth', side_effect=AssertionError('suite tests must not fetch real credentials')))
        self.enterContext(patch.object(
            runner, 'resolve_auth', side_effect=AssertionError('suite tests must not fetch real credentials')))

    def args(self, **changes):
        values = dict(scope='changed', select=None, list_interfaces=False, check_auth=False,
                      vus=1, iterations=1, auth_source=None, dual_auth=None, expected_origin=None)
        return runner.argparse.Namespace(**dict(values, **changes))

    def interface(self, identifier='API1', **changes):
        values = dict(id=identifier, origin=API, change='added', case_ids=['S01'],
                      case=dict(method='POST', path='/orders/create-' + identifier,
                                body={'reference': 'isolated-' + identifier}, expect={'code': 0}),
                      requirements=dict(repeatable=True, basis='S01明确允许重复执行该接口',
                                        data_strategy='隔离可幂等测试数据'))
        return dict(values, **changes)

    def payload(self, *items):
        return dict(interfaces=list(items))

    def success_report(self, case, headers, auth):
        return dict(complete=True, passed=True, requests=case['vus'] * case['iterations'],
                    requests_per_second=2.5, p95_ms=12.0, auth=dict(auth), exit_code=0)

    def assert_no_execution(self):
        self.auth.assert_not_called()
        self.execute.assert_not_called()
        self.process.assert_not_called()

    def test_catalog_scope_selects_changes_not_read_or_write_methods(self):
        items = [self.interface('API1'), self.interface('API2', change='modified'),
                 self.interface('API3', change='existing'), self.interface('API4', change='unknown')]
        for scope, selection, expected in [
                ('changed', None, [True, True, False, False]),
                ('all', None, [True, True, True, True]),
                ('manual', ['API4', 'API2'], [False, True, False, True])]:
            with self.subTest(scope=scope):
                catalog = runner.interface_catalog(self.payload(*items), self.args(scope=scope, select=selection))
                self.assertEqual([item['id'] for item in catalog], ['API1', 'API2', 'API3', 'API4'])
                self.assertEqual([item['selected'] for item in catalog], expected)
                self.assertEqual([item['status'] for item in catalog],
                                 ['ready' if chosen else 'not_selected' for chosen in expected])
        self.assert_no_execution()

    def test_run_all_scopes_executes_only_selected_interfaces_in_catalog_order(self):
        for scope, selection, expected in [
                ('changed', None, ['API1', 'API2']),
                ('all', None, ['API1', 'API2', 'API3', 'API4']),
                ('manual', ['API4', 'API2'], ['API2', 'API4'])]:
            with self.subTest(scope=scope):
                self.auth.reset_mock()
                self.execute.reset_mock()
                items = [self.interface('API1'), self.interface('API2', change='modified'),
                         self.interface('API3', change='existing'), self.interface('API4', change='unknown')]
                report, code = runner.run_suite(self.payload(*items), self.args(scope=scope, select=selection))
                self.assertEqual(code, 0)
                self.assertTrue(report['passed'])
                self.assertEqual(report['scope'], scope)
                self.assertEqual([item['id'] for item in report['interfaces'] if item['status'] == 'passed'], expected)
                self.assertEqual([call.args[0]['path'] for call in self.execute.call_args_list],
                                 ['/orders/create-' + identifier for identifier in expected])
                self.assertEqual(self.auth.call_count, len(expected))
                self.assertEqual(self.execute.call_count, len(expected))
                for item in report['interfaces']:
                    if item['id'] not in expected:
                        self.assertEqual(item['status'], 'not_selected')
                        self.assertNotIn('metrics', item)
        self.process.assert_not_called()

    def test_cli_defaults_to_changed_scope_and_plugin_auth(self):
        items = [self.interface('API1'), self.interface('API2', change='existing')]
        output = io.StringIO()
        with patch.object(sys, 'argv', ['k6-runner.py', '--suite', '--iterations', '1']), \
             patch.object(sys, 'stdin', io.StringIO(json.dumps(self.payload(*items)))), \
             patch.object(sys, 'stdout', output):
            self.assertEqual(runner.main(), 0)
        report = json.loads(output.getvalue())
        self.assertEqual(report['scope'], 'changed')
        self.assertEqual([item['status'] for item in report['interfaces']], ['passed', 'not_selected'])
        self.assertEqual(self.auth.call_count, 1)
        self.assertEqual(self.auth.call_args.args[2], 'plugin')
        self.assertEqual(self.execute.call_count, 1)
        self.assertNotIn('demo-', output.getvalue())
        self.process.assert_not_called()

    def test_list_interfaces_is_safe_metadata_without_authentication_or_execution(self):
        item = self.interface()
        item['case']['body'] = {'private_fixture': 'body-marker-987'}
        item['case']['expect'] = {'data.0.id': 'expect-marker-987'}
        item['requirements']['basis'] = 'basis-marker-987'
        item['requirements']['data_strategy'] = 'strategy-marker-987'
        for scope in ('changed', 'all', 'manual'):
            with self.subTest(scope=scope):
                report, code = runner.run_suite(self.payload(item), self.args(scope=scope, list_interfaces=True))
                self.assertEqual(code, 0)
                self.assertEqual(report['requests'], 0)
                self.assertEqual(report['scope'], scope)
                self.assertNotIn('passed', report)
                catalog = report['interfaces'][0]
                self.assertEqual(set(catalog), {'id', 'origin', 'method', 'path', 'change', 'case_ids',
                                               'selected', 'status', 'reason'})
                self.assertEqual(catalog['method'], 'POST')
                self.assertEqual(catalog['case_ids'], ['S01'])
                self.assertEqual(catalog['status'], 'not_selected' if scope == 'manual' else 'ready')
                serialized = json.dumps(report)
                for value in ('body-marker-987', 'expect-marker-987', 'basis-marker-987',
                              'strategy-marker-987', *PLUGIN_HEADERS.values()):
                    self.assertNotIn(value, serialized)
        self.assert_no_execution()

    def test_manual_requires_selection_for_execution_but_not_listing(self):
        for selection in (None, []):
            with self.subTest(selection=selection), self.assertRaises(ValueError):
                runner.run_suite(self.payload(self.interface()), self.args(scope='manual', select=selection))
        self.assert_no_execution()

    def test_unknown_or_wrong_scope_selection_is_rejected_before_execution(self):
        for scope, selection in [('manual', ['MISSING']), ('manual', ['API1', 'MISSING']),
                                 ('changed', ['API1']), ('all', ['API1'])]:
            with self.subTest(scope=scope, selection=selection), self.assertRaises(ValueError):
                runner.run_suite(self.payload(self.interface()), self.args(scope=scope, select=selection))
        self.assert_no_execution()

    def test_duplicate_id_or_endpoint_is_rejected_even_if_not_selected(self):
        first = self.interface(change='existing')
        for second in [self.interface(origin=BASE),
                       self.interface('API2', case=dict(first['case']))]:
            with self.subTest(second=second), self.assertRaises(ValueError):
                runner.run_suite(self.payload(first, second), self.args())
        self.assert_no_execution()

    def test_endpoint_identity_includes_origin_and_method_and_multiple_case_ids_execute_once(self):
        first = self.interface(case_ids=['S01', 'S02'])
        second = self.interface('API2', origin=BASE, case=dict(first['case']))
        third = self.interface('API3', case=dict(first['case'], method='PUT'))
        report, code = runner.run_suite(self.payload(first, second, third), self.args())
        self.assertEqual(code, 0)
        self.assertEqual([item['status'] for item in report['interfaces']], ['passed'] * 3)
        self.assertEqual(report['interfaces'][0]['case_ids'], ['S01', 'S02'])
        self.assertEqual(self.execute.call_count, 3)
        self.assertEqual(self.auth.call_count, 3)
        self.assertEqual([call.args[0]['url'] for call in self.execute.call_args_list],
                         [API + first['case']['path'], BASE + first['case']['path'], API + first['case']['path']])

    def test_repeated_manual_selection_never_retries_an_interface(self):
        report, code = runner.run_suite(self.payload(self.interface()),
                                        self.args(scope='manual', select=['API1', 'API1']))
        self.assertEqual(code, 0)
        self.assertEqual(len(report['interfaces']), 1)
        self.auth.assert_called_once()
        self.execute.assert_called_once()

    def test_approved_read_and_write_cases_preserve_parameters_and_use_authorized_validation(self):
        cases = [dict(method='GET', path='/orders/query', expect={'code': 0}),
                 dict(method='POST', path='/orders/create', body={'reference': 'isolated-create'}, expect={'code': 0}),
                 dict(method='PUT', path='/orders/update', body={'reference': 'isolated-update'}, expect={'code': 0}),
                 dict(method='PATCH', path='/orders/edit', body={'reference': 'isolated-edit'}, expect={'code': 0}),
                 dict(method='DELETE', path='/orders/delete', body={'reference': 'isolated-delete'}, expect={'code': 0}),
                 dict(method='DELETE', path='/orders/remove', expect={'code': 0})]
        items = [self.interface('API' + str(index + 1), case=case) for index, case in enumerate(cases)]
        before = json.dumps(items, sort_keys=True)
        with patch.object(runner, 'validate', wraps=runner.validate) as validate:
            report, code = runner.run_suite(self.payload(*items), self.args())
        self.assertEqual(code, 0)
        self.assertEqual([item['status'] for item in report['interfaces']], ['passed'] * len(cases))
        self.assertEqual(self.execute.call_count, len(cases))
        self.assertEqual(json.dumps(items, sort_keys=True), before)
        for original, call in zip(cases, self.execute.call_args_list):
            executed = call.args[0]
            for key, value in original.items():
                self.assertEqual(executed[key], value)
            self.assertEqual('body' in executed, 'body' in original)
            self.assertEqual(executed['url'], API + original['path'])
            self.assertEqual((executed['vus'], executed['iterations']), (1, 1))
        for call in validate.call_args_list:
            authorized = call.kwargs.get('case_authorized', call.args[4] if len(call.args) > 4 else False)
            self.assertIs(authorized, True)

    def test_missing_or_incomplete_requirements_wait_without_authentication(self):
        for requirements in [None, {}, {'repeatable': True},
                             {'repeatable': True, 'basis': 'S01明确允许'},
                             {'repeatable': True, 'data_strategy': '隔离数据'}]:
            with self.subTest(requirements=requirements):
                item = self.interface()
                if requirements is None:
                    del item['requirements']
                else:
                    item['requirements'] = requirements
                report, code = runner.run_suite(self.payload(item), self.args())
                result = report['interfaces'][0]
                self.assertEqual(code, 1)
                self.assertFalse(report['passed'])
                self.assertTrue(result['selected'])
                self.assertEqual(result['status'], 'pending_confirmation')
                self.assertTrue(result['reason'])
                self.assertNotIn('metrics', result)
        self.assert_no_execution()

    def test_nonrepeatable_requirements_block_without_authentication_or_execution(self):
        for requirements in [{'repeatable': False},
                             dict(repeatable=False, basis='S01禁止重复', data_strategy='隔离数据')]:
            with self.subTest(requirements=requirements):
                report, code = runner.run_suite(self.payload(self.interface(requirements=requirements)), self.args())
                self.assertEqual(code, 1)
                self.assertFalse(report['passed'])
                result = report['interfaces'][0]
                self.assertTrue(result['selected'])
                self.assertEqual(result['status'], 'blocked')
                self.assertIn('禁止重复', result['reason'])
                self.assertNotIn('metrics', result)
        self.assert_no_execution()

    def test_ready_interface_executes_but_pending_and_not_selected_interfaces_do_not(self):
        pending = self.interface('API2')
        del pending['requirements']
        report, code = runner.run_suite(self.payload(self.interface(), pending,
            self.interface('API3', change='existing', requirements={'repeatable': False})), self.args())
        self.assertEqual(code, 1)
        self.assertFalse(report['passed'])
        self.assertEqual([item['status'] for item in report['interfaces']],
                         ['passed', 'pending_confirmation', 'not_selected'])
        self.auth.assert_called_once()
        self.execute.assert_called_once()

    def test_invalid_case_is_blocked_instead_of_silently_rewriting_or_executing(self):
        for case in [dict(method='POST', path='/orders/create', expect={'code': 0}),
                     dict(method='PATCH', path='/orders/edit', body=[], expect={'code': 0}),
                     dict(method='DELETE', path='/orders/delete', body='invalid', expect={'code': 0}),
                     dict(method='GET', path='/orders/query', body={}, expect={'code': 0}),
                     dict(method='OPTIONS', path='/orders/query', expect={'code': 0}),
                     dict(method='POST', path='/orders/create', body={}, expect={}),
                     dict(method='POST', path='/orders/create', body={}, expect={'code': 0}, unexpected=True)]:
            with self.subTest(case=case):
                before = json.dumps(case, sort_keys=True)
                report, code = runner.run_suite(self.payload(self.interface(case=case)), self.args())
                self.assertEqual(code, 1)
                self.assertEqual(report['interfaces'][0]['status'], 'blocked')
                self.assertTrue(report['interfaces'][0]['reason'])
                self.assertEqual(json.dumps(case, sort_keys=True), before)
        self.assert_no_execution()

    def test_malformed_catalog_and_credentials_in_payload_are_rejected(self):
        invalid_items = [self.interface(id='bad id'), self.interface(change='invalid'),
                         self.interface(case_ids=[]), self.interface(case_ids=['bad id']),
                         self.interface(requirements={'repeatable': 'true'}),
                         self.interface(requirements={'repeatable': True, 'basis': ''}),
                         self.interface(requirements={'repeatable': True, 'data_strategy': '  '}),
                         self.interface(requirements={'repeatable': True, 'extra': 'invalid'}),
                         self.interface(headers={'authorization': 'Bearer fake-sensitive'}),
                         self.interface(origin='https://user:fake-sensitive@api.ali-test.xlbsoft.com'),
                         self.interface(case=dict(method='GET', path='//example.org/query', expect={'code': 0})),
                         self.interface(case=dict(method='POST', path='/orders/create',
                                                  body={'password': 'fake-sensitive'}, expect={'code': 0})),
                         self.interface(requirements=dict(repeatable=True, basis='authorization=fake-sensitive',
                                                          data_strategy='隔离数据'))]
        invalid_payloads = [None, [], {}, {'interfaces': {}}, {'interfaces': [], 'extra': True},
                            {'interfaces': [None]}, *[self.payload(item) for item in invalid_items]]
        for payload in invalid_payloads:
            with self.subTest(payload=payload), self.assertRaises((ValueError, KeyError, TypeError)):
                runner.run_suite(payload, self.args(list_interfaces=True))
        self.assert_no_execution()

    def test_per_interface_credentials_and_metrics_are_not_mixed(self):
        items = [self.interface(), self.interface('API2', origin=BASE)]
        headers = [{'authorization': 'Bearer fake-one', 'company-id': 'fake-company-one'},
                   {'authorization': 'Bearer fake-two', 'cookie': 'session=fake-cookie-two'}]
        metrics = [dict(complete=True, passed=True, requests=6, requests_per_second=3.0, p95_ms=17.0, exit_code=0),
                   dict(complete=True, passed=True, requests=6, requests_per_second=5.0, p95_ms=29.0, exit_code=0)]
        self.auth.side_effect = [('plugin', headers[0]), ('env', headers[1])]

        def execute(case, supplied_headers, auth):
            index = 0 if case['url'].startswith(API + '/') else 1
            self.assertEqual(supplied_headers, headers[index])
            self.assertEqual(auth, dict(source=('plugin', 'env')[index], configured=True,
                                        header_names=sorted(headers[index])))
            return dict(metrics[index], auth=dict(auth))

        self.execute.side_effect = execute
        report, code = runner.run_suite(self.payload(*items), self.args(vus=2, iterations=3, expected_origin=BASE))
        self.assertEqual(code, 0)
        self.assertEqual((report['vus'], report['iterations']), (2, 3))
        self.assertEqual(self.auth.call_count, 2)
        self.assertEqual(self.execute.call_count, 2)
        for index, (item, call) in enumerate(zip(items, self.auth.call_args_list)):
            origin, case, source, dual, expected_origin = call.args
            self.assertEqual((origin, source, dual, expected_origin), (item['origin'], 'plugin', False, BASE))
            self.assertEqual(case['url'], item['origin'] + item['case']['path'])
            self.assertEqual((case['vus'], case['iterations']), (2, 3))
            result = report['interfaces'][index]
            self.assertEqual(result['id'], item['id'])
            self.assertEqual(result['metrics'], dict(metrics[index], auth=dict(
                source=('plugin', 'env')[index], configured=True, header_names=sorted(headers[index]))))
        serialized = json.dumps(report)
        for value in [*headers[0].values(), *headers[1].values()]:
            self.assertNotIn(value, serialized)
        self.process.assert_not_called()

    def test_auth_source_dual_mode_and_expected_origin_are_forwarded_per_interface(self):
        for options, source, dual in [({}, 'plugin', False),
                                      ({'auth_source': 'env'}, 'env', False),
                                      ({'dual_auth': 'keychain'}, 'keychain', True),
                                      ({'auth_source': 'plugin', 'dual_auth': 'env'}, 'plugin', True)]:
            with self.subTest(options=options):
                self.auth.reset_mock()
                self.execute.reset_mock()
                report, code = runner.run_suite(self.payload(self.interface()),
                                                self.args(expected_origin=BASE, **options))
                self.assertEqual(code, 0)
                self.assertTrue(report['passed'])
                self.assertEqual(self.auth.call_args.args[2:], (source, dual, BASE))
                self.auth.assert_called_once()
                self.execute.assert_called_once()
        self.auth.reset_mock()
        runner.run_suite(self.payload(self.interface(origin=runner.WMS)), self.args())
        self.assertEqual(self.auth.call_args.args[2:], ('plugin', True, None))

    def test_failed_report_keeps_metrics_and_stops_only_remaining_ready_interfaces(self):
        pending = self.interface('API4', requirements={})
        items = [self.interface(), self.interface('API2'), self.interface('API3'), pending,
                 self.interface('API5', change='existing')]
        first = dict(complete=True, passed=True, requests=1, requests_per_second=4.0)
        failed = dict(complete=True, passed=False, requests=1, requests_per_second=1.0, exit_code=99)
        self.execute.side_effect = [first, failed]
        report, code = runner.run_suite(self.payload(*items), self.args())
        self.assertEqual(code, 1)
        self.assertFalse(report['passed'])
        self.assertEqual([item['status'] for item in report['interfaces']],
                         ['passed', 'failed', 'not_run', 'pending_confirmation', 'not_selected'])
        self.assertEqual(report['interfaces'][0]['metrics'], first)
        self.assertEqual(report['interfaces'][1]['metrics'], failed)
        self.assertTrue(report['interfaces'][2]['reason'])
        self.assertNotIn('metrics', report['interfaces'][2])
        self.assertEqual(self.auth.call_count, 2)
        self.assertEqual(self.execute.call_count, 2)
        self.process.assert_not_called()

    def test_execution_exception_redacts_credentials_has_unknown_requests_and_never_retries(self):
        headers = {'authorization': 'Bearer fake-"quoted"', 'cookie': 'a=fake-cookie; b=fake-other',
                   'company-id': 'fake-company', 'store-id': 'fake-store', 'user-id': 'fake-user'}
        detail = (json.dumps(headers) + '\n' + 'fake-"quoted" fake-cookie fake-other fake-company ' +
                  'fake-store fake-user Bearer%20fake-%22quoted%22')
        self.auth.return_value = ('plugin', headers)
        for message in ('k6 执行超时（330 秒）', 'k6 启动失败', 'k6 报告解析失败', 'k6 样本不完整'):
            with self.subTest(message=message):
                self.auth.reset_mock()
                self.execute.reset_mock()
                self.execute.side_effect = ValueError(message + '\n' + detail)
                pending = self.interface('API3', requirements={})
                report, code = runner.run_suite(self.payload(self.interface(), self.interface('API2'), pending,
                    self.interface('API4', change='existing')), self.args())
                self.assertEqual(code, 1)
                self.assertFalse(report['passed'])
                self.assertEqual([item['status'] for item in report['interfaces']],
                                 ['blocked', 'not_run', 'pending_confirmation', 'not_selected'])
                blocked = report['interfaces'][0]
                self.assertIn('requests', blocked)
                self.assertIsNone(blocked['requests'])
                self.assertNotIn('metrics', blocked)
                self.assertIn(message, blocked['error'])
                self.assertIn('[REDACTED]', blocked['error'])
                self.assertNotIn('fake-', json.dumps(report))
                self.auth.assert_called_once()
                self.execute.assert_called_once()
        self.process.assert_not_called()

    def test_auth_failure_has_zero_requests_and_allows_other_interfaces_to_continue(self):
        self.auth.side_effect = [ValueError('插件绑定不一致'), ('plugin', dict(PLUGIN_HEADERS))]
        report, code = runner.run_suite(self.payload(self.interface(), self.interface('API2')), self.args())
        self.assertEqual(code, 1)
        self.assertFalse(report['passed'])
        self.assertEqual([item['status'] for item in report['interfaces']], ['blocked', 'passed'])
        blocked = report['interfaces'][0]
        self.assertEqual(blocked['requests'], 0)
        self.assertIn('插件绑定不一致', blocked['error'])
        self.assertNotIn('metrics', blocked)
        self.assertEqual(self.auth.call_count, 2)
        self.execute.assert_called_once()
        self.assertEqual(self.execute.call_args.args[0]['path'], '/orders/create-API2')
        self.process.assert_not_called()

    def test_check_auth_returns_auth_ready_without_any_execution(self):
        for scope, selection in [('changed', None), ('all', None), ('manual', ['API2'])]:
            with self.subTest(scope=scope):
                self.auth.reset_mock()
                items = [self.interface(), self.interface('API2', change='existing')]
                report, code = runner.run_suite(self.payload(*items),
                    self.args(scope=scope, select=selection, check_auth=True))
                self.assertEqual(code, 0)
                self.assertTrue(report['passed'])
                chosen = [item for item in report['interfaces'] if item['selected']]
                self.assertEqual(self.auth.call_count, len(chosen))
                for item in chosen:
                    self.assertEqual(item['status'], 'auth_ready')
                    self.assertEqual(item['requests'], 0)
                    self.assertEqual(item['auth'], dict(source='plugin', configured=True,
                                                       header_names=sorted(PLUGIN_HEADERS)))
                    self.assertNotIn('metrics', item)
                self.assertNotIn('demo-', json.dumps(report))
        self.execute.assert_not_called()
        self.process.assert_not_called()

    def test_check_auth_failure_and_pending_requirements_still_do_not_execute(self):
        self.auth.side_effect = [ValueError('鉴权不可用'), ('plugin', dict(PLUGIN_HEADERS))]
        report, code = runner.run_suite(self.payload(self.interface(), self.interface('API2'),
            self.interface('API3', requirements={})), self.args(check_auth=True))
        self.assertEqual(code, 1)
        self.assertFalse(report['passed'])
        self.assertEqual([item['status'] for item in report['interfaces']],
                         ['blocked', 'auth_ready', 'pending_confirmation'])
        self.assertEqual(report['interfaces'][0]['requests'], 0)
        self.assertEqual(report['interfaces'][1]['requests'], 0)
        self.assertEqual(self.auth.call_count, 2)
        self.execute.assert_not_called()
        self.process.assert_not_called()

    def test_empty_or_unchanged_only_suite_does_not_claim_success_or_execute(self):
        for items in [[], [self.interface(change='existing')], [self.interface(change='unknown')]]:
            with self.subTest(items=items):
                report, code = runner.run_suite(self.payload(*items), self.args())
                self.assertEqual(code, 1)
                self.assertFalse(report['passed'])
                self.assertTrue(all(item['status'] == 'not_selected' for item in report['interfaces']))
        self.assert_no_execution()


class QueryRecoveryTests(unittest.TestCase):
    class AuthMissing(ValueError):
        code = 'AUTH_MISSING'

    BUSINESS_VALUE = 'private-query-value-987'
    CALLBACK = ('async (page, fillIfChanged) => { '
                'await fillIfChanged(page, "[data-testid=query-input]", "private-query-value-987"); '
                'await page.locator("[data-testid=query-button]").click(); }')

    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.script = Path(directory) / 'query-case.js'
        self.script.write_text(self.CALLBACK + ';\n', encoding='utf-8')
        self.process = self.enterContext(patch.object(
            runner.subprocess, 'run', side_effect=AssertionError('unexpected real process')))
        self.plugin = self.enterContext(patch.object(
            runner, 'plugin_request', side_effect=AssertionError('unexpected real plugin request')))
        self.wrappers = []

    def args(self, **changes):
        values = dict(scope='changed', select=None, list_interfaces=False, check_auth=False,
                      vus=1, iterations=1, auth_source='plugin', dual_auth=None,
                      recover_queries=True, run_id='run-query', expected_origin=BASE)
        return runner.argparse.Namespace(**dict(values, **changes))

    def interface(self, identifier='API1', **changes):
        values = dict(id=identifier, origin=API, change='added', case_ids=['S01'],
                      case=dict(method='POST', path='/orders/query-' + identifier,
                                body={}, expect={'code': 0}),
                      requirements=dict(repeatable=True, basis='S01明确允许重复查询',
                                        data_strategy='隔离的只读测试数据'),
                      query_recovery=dict(case_id='S01', read_only=True,
                                          basis='用例确定无副作用查询', tab_index=0,
                                          page_url=BASE, script_path=str(self.script)))
        return dict(values, **changes)

    def payload(self, *items):
        return dict(interfaces=list(items))

    @contextmanager
    def suite_mocks(self, outcomes, mock_recovery=True):
        def execute(case, headers, auth):
            return dict(complete=True, passed=True, requests=case['vus'] * case['iterations'],
                        requests_per_second=2.5, p95_ms=12.0, auth=dict(auth), exit_code=0)

        with patch.object(runner, 'credentials', side_effect=outcomes) as auth, \
             patch.object(runner, 'execute_case', side_effect=execute) as k6:
            if mock_recovery:
                with patch.object(runner, 'recover_query', return_value=None) as recovery:
                    yield auth, k6, recovery
            else:
                yield auth, k6, None

    def native_result(self, item=None, args=None, returncode=0, after=None):
        item, args = item or self.interface(), args or self.args()
        events = []
        binding = dict(origin=BASE, tabId=7)

        def plugin(action, params):
            events.append((action, dict(params)))
            self.assertEqual(action, 'getEnvironment')
            if len(events) == 1:
                self.assertEqual(params['expectedOrigin'], BASE)
                self.assertIsInstance(params['queryGuard'], str)
                self.assertTrue(params['queryGuard'])
            else:
                self.assertEqual(events[-2][0], 'sequence')
                self.assertEqual(params, {})
            return dict(binding if len(events) == 1 or after is None else after)

        def process(command, **kwargs):
            self.assertEqual(len(events), 1, 'native guard must be installed before sequence')
            events.append(('sequence', None))
            self.assertIsInstance(command, list)
            self.assertEqual(command[:4], [str(SKILL / 'scripts/web-browser.sh'), 'sequence',
                                          str(item['query_recovery']['tab_index']),
                                          item['query_recovery']['page_url']])
            self.assertEqual(len(command), 5)
            self.assertFalse(kwargs.get('shell', False))
            self.assertTrue(kwargs['capture_output'])
            self.assertEqual(kwargs['timeout'], 70)
            self.assertEqual(kwargs['env']['AUTO_SMOKE_RUN_ID'], args.run_id)
            self.assertLessEqual(set(kwargs['env']),
                                 {'PATH', 'HOME', 'AUTO_SMOKE_PLAYWRIGHT_CLI', 'AUTO_SMOKE_RUN_ID'})
            wrapper = Path(command[4])
            self.assertTrue(wrapper.is_absolute())
            self.assertNotEqual(wrapper, self.script)
            self.assertTrue(wrapper.is_file())
            self.wrappers.append((wrapper, wrapper.read_text(encoding='utf-8')))
            return subprocess.CompletedProcess(command, returncode,
                                               self.BUSINESS_VALUE.encode(), self.BUSINESS_VALUE.encode())

        self.plugin.side_effect = plugin
        self.process.side_effect = process
        return events

    def assert_wrappers_deleted(self):
        self.assertTrue(self.wrappers)
        for wrapper, _ in self.wrappers:
            self.assertFalse(wrapper.exists())
            self.assertFalse(wrapper.parent.exists())
        self.assertTrue(self.script.exists(), 'the existing case callback must not be deleted')

    def test_only_auth_missing_from_plugin_source_triggers_recovery(self):
        coded_error = ValueError('ordinary coded auth failure')
        coded_error.code = 'AUTH_INVALID'
        binding_error = ValueError('binding mismatch')
        binding_error.code = 'BINDING_MISMATCH'
        combinations = [('plugin', self.AuthMissing('matching query has not been captured'), True),
                        ('plugin', ValueError('AUTH_MISSING in text is not a code'), False),
                        ('plugin', coded_error, False), ('plugin', binding_error, False)]
        combinations += [(source, self.AuthMissing('missing query'), False)
                         for source in ('auto', 'env', 'keychain', 'prompt', 'none')]
        for source, error, allowed in combinations:
            with self.subTest(source=source, code=getattr(error, 'code', None)), \
                 self.suite_mocks([error, ('plugin', {'authorization': 'synthetic-auth'})]) as mocks:
                auth, k6, recovery = mocks
                report, code = runner.run_suite(self.payload(self.interface()), self.args(auth_source=source))
                self.assertEqual(code, 0 if allowed else 1)
                self.assertEqual(auth.call_count, 2 if allowed else 1)
                self.assertEqual(recovery.call_count, 1 if allowed else 0)
                self.assertEqual(k6.call_count, 1 if allowed else 0)
                self.assertEqual(report['interfaces'][0]['status'], 'passed' if allowed else 'blocked')
        self.process.assert_not_called()
        self.plugin.assert_not_called()

    def test_recovery_requires_explicit_flag(self):
        with self.suite_mocks([self.AuthMissing('missing query')]) as (auth, k6, recovery):
            report, code = runner.run_suite(self.payload(self.interface()), self.args(recover_queries=False))
            self.assertEqual(code, 1)
            result = report['interfaces'][0]
            self.assertEqual((result['status'], result['requests']), ('query_required', 0))
            auth.assert_called_once()
            k6.assert_not_called()
            recovery.assert_not_called()
        self.process.assert_not_called()
        self.plugin.assert_not_called()

    def test_check_auth_and_listing_never_recover_or_execute(self):
        for options, calls in [(dict(check_auth=True), 1), (dict(list_interfaces=True), 0)]:
            for with_action in (True, False):
                with self.subTest(options=options, with_action=with_action), \
                     self.suite_mocks([self.AuthMissing('missing query')]) as mocks:
                    auth, k6, recovery = mocks
                    item = self.interface()
                    if not with_action:
                        del item['query_recovery']
                    report, code = runner.run_suite(self.payload(item), self.args(**options))
                    self.assertEqual(code, 1 if calls else 0)
                    self.assertEqual(auth.call_count, calls)
                    k6.assert_not_called()
                    recovery.assert_not_called()
                    result = report['interfaces'][0]
                    self.assertNotIn('metrics', result)
                    self.assertNotIn('query_recovered', result)
                    if calls:
                        self.assertEqual((result['status'], result['requests']), ('query_required', 0))
                    else:
                        self.assertEqual(report['requests'], 0)
                        self.assertNotIn(str(self.script), json.dumps(report))
        self.process.assert_not_called()
        self.plugin.assert_not_called()

    def test_query_action_accepts_only_verified_case_and_returns_existing_action(self):
        for case in [dict(method='GET', path='/orders/query', expect={'code': 0}),
                     dict(method='POST', path='/orders/query', body={}, expect={'code': 0})]:
            with self.subTest(method=case['method']):
                item = self.interface(case=case)
                self.assertIs(runner.query_action(item, self.args()), item['query_recovery'])
        self.process.assert_not_called()
        self.plugin.assert_not_called()

    def test_invalid_action_never_runs_native_guard_browser_or_k6(self):
        mutations = [('missing action', None), ('missing field', {'basis': None}),
                     ('not read only', {'read_only': False}), ('truthy not bool', {'read_only': 1}),
                     ('unrelated case', {'case_id': 'S99'}), ('empty basis', {'basis': ' '}),
                     ('invalid basis', {'basis': True}), ('negative tab', {'tab_index': -1}),
                     ('boolean tab', {'tab_index': True}), ('wrong page origin', {'page_url': API}),
                     ('page query', {'page_url': BASE + '/orders?reference=synthetic'}),
                     ('non test page', {'page_url': 'https://example.org'}),
                     ('relative script', {'script_path': 'query-case.js'}),
                     ('missing script', {'script_path': str(self.script.parent / 'missing.js')}),
                     ('write method', {}), ('missing run id', {}), ('missing expected origin', {})]
        for label, changes in mutations:
            with self.subTest(label=label), \
                 self.suite_mocks([self.AuthMissing('missing query')], mock_recovery=False) as mocks:
                auth, k6, _ = mocks
                item, args = self.interface(), self.args()
                if changes is None:
                    del item['query_recovery']
                else:
                    item['query_recovery'].update(changes)
                    if label == 'missing field':
                        del item['query_recovery']['basis']
                if label == 'write method':
                    item['case'].update(method='PUT', path='/orders/update', body={})
                elif label == 'missing run id':
                    args.run_id = None
                elif label == 'missing expected origin':
                    args.expected_origin = None
                with self.assertRaises(ValueError):
                    runner.query_action(item, args)
                report, code = runner.run_suite(self.payload(item), args)
                self.assertEqual(code, 1)
                self.assertEqual((report['interfaces'][0]['status'], report['interfaces'][0]['requests']),
                                 ('blocked', 0))
                auth.assert_called_once()
                k6.assert_not_called()
                self.plugin.assert_not_called()
                self.process.assert_not_called()

    def test_pending_and_blocked_requirements_never_attempt_recovery(self):
        for requirements, status in [(None, 'pending_confirmation'), ({}, 'pending_confirmation'),
                                     ({'repeatable': True}, 'pending_confirmation'),
                                     ({'repeatable': False}, 'blocked')]:
            with self.subTest(requirements=requirements), \
                 self.suite_mocks([self.AuthMissing('missing query')]) as (auth, k6, recovery):
                item = self.interface()
                if requirements is None:
                    del item['requirements']
                else:
                    item['requirements'] = requirements
                report, code = runner.run_suite(self.payload(item), self.args())
                self.assertEqual(code, 1)
                self.assertEqual(report['interfaces'][0]['status'], status)
                self.assertNotIn('metrics', report['interfaces'][0])
                auth.assert_not_called()
                k6.assert_not_called()
                recovery.assert_not_called()
        self.process.assert_not_called()
        self.plugin.assert_not_called()

    def test_success_recovers_once_then_refetches_credentials_and_keeps_metrics_per_interface(self):
        items = [self.interface(), self.interface('API2')]
        events = []
        headers = {'authorization': 'synthetic-query-auth'}
        with self.suite_mocks([]) as (auth, k6, recovery):
            def credentials(origin, case, source, dual, expected_origin):
                events.append(('credentials', case['path']))
                self.assertEqual((origin, source, dual, expected_origin), (API, 'plugin', False, BASE))
                if len(events) == 1:
                    raise self.AuthMissing('missing query')
                return 'plugin', dict(headers)

            def recover(item, args):
                events.append(('recover', item['case']['path']))
                self.assertEqual(item, items[0])
                self.assertEqual((args.run_id, args.expected_origin), ('run-query', BASE))

            def execute(case, supplied_headers, supplied_auth):
                events.append(('k6', case['path']))
                self.assertEqual(supplied_headers, headers)
                self.assertEqual(supplied_auth['source'], 'plugin')
                return dict(complete=True, passed=True, requests=1,
                            p95_ms=11 if case['path'] == items[0]['case']['path'] else 29)

            auth.side_effect, recovery.side_effect, k6.side_effect = credentials, recover, execute
            report, code = runner.run_suite(self.payload(*items), self.args())
            self.assertEqual(code, 0)
            first_path, second_path = [item['case']['path'] for item in items]
            self.assertEqual(events, [('credentials', first_path), ('recover', first_path),
                                      ('credentials', first_path), ('k6', first_path),
                                      ('credentials', second_path), ('k6', second_path)])
            recovery.assert_called_once()
            self.assertEqual(auth.call_count, 3)
            self.assertEqual(k6.call_count, 2)
            first, second = report['interfaces']
            self.assertIs(first['query_recovered'], True)
            self.assertNotIn('query_recovered', second)
            self.assertEqual(first['metrics'], dict(complete=True, passed=True, requests=1, p95_ms=11))
            self.assertEqual(second['metrics'], dict(complete=True, passed=True, requests=1, p95_ms=29))
            self.assertNotIn(headers['authorization'], json.dumps(report))
        self.process.assert_not_called()
        self.plugin.assert_not_called()

    def test_second_auth_missing_blocks_without_recovery_loop(self):
        with self.suite_mocks([self.AuthMissing('first missing'), self.AuthMissing('second missing')]) as mocks:
            auth, k6, recovery = mocks
            report, code = runner.run_suite(self.payload(self.interface()), self.args())
            self.assertEqual(code, 1)
            self.assertFalse(report['passed'])
            result = report['interfaces'][0]
            self.assertEqual((result['status'], result['requests']), ('blocked', 0))
            self.assertIn('second missing', result['error'])
            self.assertNotIn('query_recovered', result)
            self.assertNotIn('metrics', result)
            self.assertEqual(auth.call_count, 2)
            recovery.assert_called_once()
            k6.assert_not_called()
        self.process.assert_not_called()
        self.plugin.assert_not_called()

    def test_k6_auth_failure_does_not_replay_page_query(self):
        with self.suite_mocks([('plugin', {'authorization': 'synthetic-auth'})]) as mocks:
            auth, k6, recovery = mocks
            k6.side_effect = self.AuthMissing('ordinary benchmark authentication failure')
            report, code = runner.run_suite(self.payload(self.interface()), self.args())
            self.assertEqual(code, 1)
            self.assertEqual(report['interfaces'][0]['status'], 'blocked')
            self.assertNotIn('metrics', report['interfaces'][0])
            auth.assert_called_once()
            k6.assert_called_once()
            recovery.assert_not_called()
        self.process.assert_not_called()
        self.plugin.assert_not_called()

    def test_native_guard_precedes_fixed_sequence_and_wrapper_is_removed(self):
        from contextlib import redirect_stdout, redirect_stderr

        item, args = self.interface(), self.args()
        item['case']['status'] = 201
        events = self.native_result(item, args)
        output, errors = io.StringIO(), io.StringIO()
        with redirect_stdout(output), redirect_stderr(errors):
            self.assertIsNone(runner.recover_query(item, args))
        self.assertEqual([event[0] for event in events], ['getEnvironment', 'sequence', 'getEnvironment'])
        self.assertEqual(self.plugin.call_count, 2)
        self.process.assert_called_once()
        self.assert_wrappers_deleted()
        self.assertEqual(output.getvalue() + errors.getvalue(), '')
        wrapper = self.wrappers[0][1]
        target = json.loads(wrapper.partition('const target = ')[2].partition(';')[0])
        self.assertEqual(target, dict(origin=API, method='POST', path=item['case']['path'],
                                      status=201, guard=events[0][1]['queryGuard']))
        self.assertIn("document.documentElement.getAttribute('data-auto-smoke-query-guard')", wrapper)
        self.assertIn("if (guard !== target.guard) throw Error", wrapper)
        first_guard = wrapper.index('await check();')
        wait = wrapper.index('page.waitForResponse')
        callback = wrapper.index('(' + self.CALLBACK + ')(page, fillIfChanged)')
        self.assertLess(first_guard, wait)
        self.assertLess(wait, callback)
        self.assertIn('const [response] = await Promise.all([', wrapper)
        self.assertIn('url.origin === target.origin', wrapper)
        self.assertIn('url.pathname === target.path', wrapper)
        self.assertIn('r.request().method() === target.method', wrapper)
        self.assertIn('{timeout: 10000}', wrapper)
        self.assertIn('response.status() !== target.status', wrapper)
        self.assertGreater(wrapper.rindex('await check();'), callback)
        self.assertIn('finally {', wrapper)
        self.assertIn("document.documentElement.removeAttribute('data-auto-smoke-query-guard')", wrapper)
        self.assertIn('return {queryCompleted: true}', wrapper)
        self.assertNotIn('console.', wrapper)
        self.assertNotIn('response.json(', wrapper)
        self.assertNotIn('response.text(', wrapper)

    def test_wrapper_rejects_failed_matching_response_without_waiting_for_success(self):
        self.native_result()
        runner.recover_query(self.interface(), self.args())
        self.assert_wrappers_deleted()
        predicate = self.wrappers[0][1].partition('page.waitForResponse(r => {')[2].partition('}, {timeout:')[0]
        self.assertTrue(predicate)
        self.assertIn('url.origin === target.origin', predicate)
        self.assertIn('url.pathname === target.path', predicate)
        self.assertIn('r.request().method() === target.method', predicate)
        self.assertNotIn('r.status() === target.status', predicate)
        self.assertIn("if (response.status() !== target.status) throw Error('查询响应状态不符')",
                      self.wrappers[0][1])

    def test_invalid_native_binding_prevents_sequence(self):
        for binding in [dict(origin=API, tabId=7), dict(origin=BASE),
                        dict(origin=BASE, tabId=True), dict(origin=BASE, tabId='7')]:
            with self.subTest(binding=binding):
                self.plugin.reset_mock()
                self.plugin.side_effect = None
                self.plugin.return_value = binding
                with self.assertRaisesRegex(ValueError, '绑定'):
                    runner.recover_query(self.interface(), self.args())
                self.plugin.assert_called_once()
                self.assertEqual(self.plugin.call_args.args[0], 'getEnvironment')
                self.process.assert_not_called()
                self.assertEqual(self.wrappers, [])

    def test_native_guard_error_prevents_sequence(self):
        self.plugin.side_effect = ValueError('native queryGuard rejected')
        with self.assertRaisesRegex(ValueError, 'queryGuard rejected'):
            runner.recover_query(self.interface(), self.args())
        self.plugin.assert_called_once()
        self.process.assert_not_called()
        self.assertEqual(self.wrappers, [])

    def test_binding_change_after_sequence_blocks_all_subsequent_k6(self):
        for after in [dict(origin=API, tabId=7), dict(origin=BASE, tabId=8)]:
            with self.subTest(after=after):
                self.native_result(after=after)
                self.process.reset_mock()
                with self.suite_mocks([self.AuthMissing('missing query'),
                                       ('plugin', {'authorization': 'synthetic-auth'})],
                                      mock_recovery=False) as (auth, k6, _):
                    report, code = runner.run_suite(self.payload(self.interface(), self.interface('API2')),
                                                   self.args())
                    self.assert_wrappers_deleted()
                    self.process.assert_called_once()
                    self.assertEqual(code, 1)
                    self.assertIn('绑定已变化', report['interfaces'][0]['error'])
                    self.assertNotIn('metrics', report['interfaces'][0])
                    self.assertEqual([item['status'] for item in report['interfaces']], ['blocked', 'not_run'])
                    auth.assert_called_once()
                    k6.assert_not_called()

    def test_failed_sequence_is_private_and_not_retried(self):
        from contextlib import redirect_stdout, redirect_stderr

        self.native_result(returncode=17)
        output, errors = io.StringIO(), io.StringIO()
        with redirect_stdout(output), redirect_stderr(errors), self.assertRaisesRegex(ValueError, '17.*未重试') as caught:
            runner.recover_query(self.interface(), self.args())
        self.assertNotIn(self.BUSINESS_VALUE, str(caught.exception) + output.getvalue() + errors.getvalue())
        self.plugin.assert_called_once()
        self.process.assert_called_once()
        self.assert_wrappers_deleted()

    def test_timeout_and_os_failure_are_private_cleanup_and_never_retry(self):
        from contextlib import redirect_stdout, redirect_stderr

        outcomes = [subprocess.TimeoutExpired(['web-browser.sh'], 70,
                                              output=self.BUSINESS_VALUE.encode(),
                                              stderr=self.BUSINESS_VALUE.encode()),
                    OSError(self.BUSINESS_VALUE)]
        for outcome in outcomes:
            with self.subTest(outcome=type(outcome).__name__):
                self.native_result()
                original = self.process.side_effect

                def fail(command, **kwargs):
                    original(command, **kwargs)
                    raise outcome

                self.process.side_effect = fail
                self.process.reset_mock()
                self.plugin.reset_mock()
                output, errors = io.StringIO(), io.StringIO()
                with redirect_stdout(output), redirect_stderr(errors), self.assertRaisesRegex(ValueError, '未重试') as caught:
                    runner.recover_query(self.interface(), self.args())
                self.assertNotIn(self.BUSINESS_VALUE, str(caught.exception) + output.getvalue() + errors.getvalue())
                self.process.assert_called_once()
                self.plugin.assert_called_once()
                self.assert_wrappers_deleted()

    def test_failed_or_timed_out_recovery_never_refetches_auth_or_runs_k6(self):
        for outcome in ('failure', 'timeout'):
            with self.subTest(outcome=outcome):
                self.native_result(returncode=23 if outcome == 'failure' else 0)
                if outcome == 'timeout':
                    original = self.process.side_effect

                    def fail(command, **kwargs):
                        original(command, **kwargs)
                        raise subprocess.TimeoutExpired(command, 70, output=self.BUSINESS_VALUE.encode(),
                                                        stderr=self.BUSINESS_VALUE.encode())

                    self.process.side_effect = fail
                self.process.reset_mock()
                self.plugin.reset_mock()
                with self.suite_mocks([self.AuthMissing('missing query')], mock_recovery=False) as (auth, k6, _):
                    report, code = runner.run_suite(self.payload(self.interface()), self.args())
                    self.assertEqual(code, 1)
                    self.assertEqual(report['interfaces'][0]['status'], 'blocked')
                    self.assertNotIn(self.BUSINESS_VALUE, json.dumps(report))
                    auth.assert_called_once()
                    k6.assert_not_called()
                    self.process.assert_called_once()
                    self.plugin.assert_called_once()
                    self.assert_wrappers_deleted()


class LoadModeTests(unittest.TestCase):
    LOCAL = 'http://127.0.0.1:9'

    def payload(self, **requirements):
        item = dict(id='API1', origin=self.LOCAL, change='modified', case_ids=['S01'],
                    case=dict(method='GET', path='/orders/query', expect={'code': 0}),
                    requirements=requirements or dict(repeatable=True, basis='S01允许重复查询', data_strategy='无副作用查询'))
        return dict(interfaces=[item])

    def args(self, mode, **changes):
        values = dict(load_mode=mode, target='API1', max_rps=20, duration=60, start_rps=None, step_rps=None,
                      step_seconds=10, base_rps=None, base_seconds=10, spike_seconds=10, window_seconds=20,
                      max_vus=200, stop_error_rate=0.05, stop_p95_ms=None, auth_source='plugin', dual_auth=None,
                      expected_origin=None, recover_queries=False, run_id=None, vus=1, iterations=1,
                      scope='changed', select=None, list_interfaces=False, check_auth=False)
        return runner.argparse.Namespace(**dict(values, **changes))

    def result(self, phases, auth_expired=0, exit_code=0, elapsed_ms=0, crossed=()):
        return dict(phases=[dict(requests=p['rate'], errors=0, auth_expired=0, dropped=0,
                                 duration_ms={'avg': 10, 'p(95)': 20, 'p(99)': 30},
                                 threshold_crossed=p['label'] in crossed) for p in phases],
                    auth_expired=auth_expired, exit_code=exit_code, elapsed_ms=elapsed_ms)

    def run_cli(self, *argv):
        errors = io.StringIO()
        with patch.object(sys, 'argv', ['k6-runner.py', *argv]), patch.object(sys, 'stdin', io.StringIO(json.dumps(self.payload()))), \
             patch.object(sys, 'stderr', errors), patch.object(runner, 'execute_load') as load, \
             patch.object(runner, 'credentials') as auth, self.assertRaises(SystemExit) as caught:
            runner.main()
        load.assert_not_called()
        auth.assert_not_called()
        return caught.exception.code, errors.getvalue()

    def test_disabled_by_default_without_explicit_authorization(self):
        for argv in [['--load-mode', 'soak', '--target', 'API1', '--max-rps', '5', '--duration', '60'],
                     ['--load-mode', 'stress', '--authorize-load-test', '--max-rps', '5', '--duration', '60'],
                     ['--load-mode', 'spike', '--authorize-load-test', '--target', 'API1', '--duration', '60'],
                     ['--load-mode', 'soak', '--authorize-load-test', '--target', 'API1', '--max-rps', '5'],
                     ['--authorize-load-test', '--target', 'API1', '--max-rps', '5', '--duration', '60']]:
            with self.subTest(argv=argv):
                code, errors = self.run_cli(*argv)
                self.assertEqual(code, 2)
                self.assertTrue('默认禁用' in errors or '需要 --load-mode' in errors)

    def test_invalid_limits_rejected_before_any_request(self):
        base = ['--authorize-load-test', '--target', 'API1', '--duration', '60']
        for argv in [['--load-mode', 'stress', '--max-rps', '0'], ['--load-mode', 'stress', '--max-rps', '1001'],
                     ['--load-mode', 'stress', '--max-rps', '10', '--start-rps', '20'],
                     ['--load-mode', 'soak', '--max-rps', '10', '--window-seconds', '5'],
                     ['--load-mode', 'soak', '--max-rps', '10', '--check-auth']]:
            with self.subTest(argv=argv):
                self.assertEqual(self.run_cli(*base, *argv)[0], 2)
        with self.assertRaisesRegex(ValueError, '上限'):
            runner.run_load(self.payload(), self.args('soak', duration=8 * 3600 + 1))
        with self.assertRaisesRegex(ValueError, '上限'):
            runner.run_load(self.payload(), self.args('stress', duration=3601))

    def test_phase_plans_follow_authorized_rate_and_duration(self):
        stress = runner.load_phases(self.args('stress', start_rps=5, step_rps=5, duration=40))
        self.assertEqual([p['rate'] for p in stress], [5, 10, 15, 20])
        self.assertEqual([p['start'] for p in stress], [0, 10, 20, 30])
        self.assertTrue(all(p['stop_error_rate'] == 0.05 for p in stress))
        with self.assertRaisesRegex(ValueError, '超过授权时长'):
            runner.load_phases(self.args('stress', start_rps=1, step_rps=1, duration=60))
        spike = runner.load_phases(self.args('spike', base_rps=2, duration=40))
        self.assertEqual([(p['label'], p['rate'], p['seconds']) for p in spike],
                         [('base', 2, 10), ('spike', 20, 10), ('recovery', 2, 20)])
        self.assertTrue(all(p['stop_p95_ms'] is None for p in spike))
        with self.assertRaisesRegex(ValueError, '基线'):
            runner.load_phases(self.args('spike', base_rps=20))
        soak = runner.load_phases(self.args('soak', max_rps=3, duration=50, window_seconds=20))
        self.assertEqual([(p['rate'], p['seconds']) for p in soak], [(3, 20), (3, 20), (3, 10)])
        self.assertTrue(all(p['rate'] <= 20 and p['max_vus'] <= 200 for p in stress + spike + soak))

    def test_remaining_phases_resume_after_elapsed_time(self):
        phases = runner.load_phases(self.args('soak', max_rps=3, duration=60, window_seconds=20))
        rest = runner.remaining_phases(phases, 25, 1)
        self.assertEqual([(p['label'], p['seconds'], p['start']) for p in rest], [('w02', 15, 0), ('w03', 20, 15)])
        self.assertEqual(runner.remaining_phases(phases, 58, 1), [])

    def test_pending_or_forbidden_requirements_never_run(self):
        for requirements in [dict(repeatable=False), dict(repeatable=True)]:
            with self.subTest(requirements=requirements), patch.object(runner, 'execute_load') as load, \
                 patch.object(runner, 'credentials') as auth:
                report, code = runner.run_load(self.payload(**requirements), self.args('soak'))
                self.assertEqual(code, 1)
                self.assertFalse(report['passed'])
                load.assert_not_called()
                auth.assert_not_called()

    def test_remote_non_test_origin_rejected(self):
        payload = self.payload()
        payload['interfaces'][0]['origin'] = 'https://example.org'
        with patch.object(runner, 'execute_load') as load, self.assertRaisesRegex(ValueError, '测试域'):
            runner.run_load(payload, self.args('soak'))
        load.assert_not_called()

    def test_stress_reports_last_stable_and_first_degraded_rate(self):
        args = self.args('stress', start_rps=5, step_rps=5, duration=40)
        phases = runner.load_phases(args)
        with patch.object(runner, 'credentials', return_value=('plugin', {'authorization': 'Bearer fake-one'})), \
             patch.object(runner, 'execute_load', return_value=self.result(phases, exit_code=99, crossed=('step3',))):
            report, code = runner.run_load(self.payload(), args)
        self.assertEqual(code, 0)
        self.assertEqual((report['last_stable_rps'], report['first_degraded_rps'], report['stop_reason']), (10, 15, 'step3'))
        self.assertNotIn('fake-one', json.dumps(report))

    def test_spike_recovery_and_soak_growth(self):
        args = self.args('spike', base_rps=2, duration=40)
        phases = runner.load_phases(args)
        with patch.object(runner, 'credentials', return_value=('plugin', {'authorization': 'Bearer fake'})), \
             patch.object(runner, 'execute_load', return_value=self.result(phases, exit_code=99, crossed=('recovery',))):
            report, code = runner.run_load(self.payload(), args)
        self.assertEqual(code, 1)
        self.assertFalse(report['recovered'])
        args = self.args('soak', max_rps=3, duration=40, window_seconds=20)
        phases = runner.load_phases(args)
        result = self.result(phases)
        result['phases'][1]['duration_ms']['p(95)'] = 60
        with patch.object(runner, 'credentials', return_value=('plugin', {'authorization': 'Bearer fake'})), \
             patch.object(runner, 'execute_load', return_value=result):
            report, code = runner.run_load(self.payload(), args)
        self.assertEqual((code, report['p95_growth']), (0, 3.0))

    def test_401_renews_from_plugin_and_resumes_remaining_time(self):
        args = self.args('soak', max_rps=3, duration=60, window_seconds=20)
        phases = runner.load_phases(args)
        first = self.result(phases[:1], auth_expired=1, exit_code=108, elapsed_ms=25000)
        first['phases'] += [dict(requests=0, errors=0, auth_expired=0, dropped=0, duration_ms=None, threshold_crossed=False)] * 2
        calls = []

        def load(case, remaining, headers):
            calls.append((dict(headers), [(p['label'], p['seconds']) for p in remaining]))
            return first if len(calls) == 1 else self.result(remaining)

        tokens = iter([('plugin', {'authorization': 'Bearer fake-old'}), ('plugin', {'authorization': 'Bearer fake-new'})])
        with patch.object(runner, 'credentials', side_effect=lambda *a: next(tokens)), \
             patch.object(runner, 'execute_load', side_effect=load), patch.object(runner, 'recover_query') as recover:
            report, code = runner.run_load(self.payload(), args)
        self.assertEqual(code, 0)
        self.assertEqual(report['auth_renewals'], 1)
        recover.assert_not_called()
        self.assertEqual([c[0]['authorization'] for c in calls], ['Bearer fake-old', 'Bearer fake-new'])
        self.assertEqual(calls[1][1], [('w02', 15), ('w03', 20)])
        self.assertEqual([p['label'] for p in report['phases']], ['w01', 'w02', 'w03'])
        self.assertNotIn('fake-', json.dumps(report))

    def test_401_with_same_plugin_token_uses_page_query_then_stops_if_still_stale(self):
        args = self.args('soak', max_rps=3, duration=60, window_seconds=20, recover_queries=True,
                         run_id='run', expected_origin='https://base.ali-test.xlbsoft.com')
        phases = runner.load_phases(args)
        expired = self.result(phases[:1], auth_expired=1, exit_code=108, elapsed_ms=25000)
        same = ('plugin', {'authorization': 'Bearer fake-same'})
        with patch.object(runner, 'credentials', return_value=same), \
             patch.object(runner, 'execute_load', return_value=expired) as load, \
             patch.object(runner, 'recover_query') as recover:
            report, code = runner.run_load(self.payload(), args)
        self.assertEqual(code, 1)
        self.assertEqual(report['status'], 'blocked')
        self.assertIn('旧鉴权', report['error'])
        recover.assert_called_once()
        load.assert_called_once()
        args.recover_queries = False
        with patch.object(runner, 'credentials', return_value=same), \
             patch.object(runner, 'execute_load', return_value=expired), \
             patch.object(runner, 'recover_query') as recover:
            report, code = runner.run_load(self.payload(), args)
        self.assertEqual(code, 1)
        self.assertIn('--recover-queries', report['error'])
        recover.assert_not_called()

    def test_401_renewal_is_bounded_and_immediate_failure_stops(self):
        args = self.args('soak', max_rps=3, duration=60, window_seconds=20)
        phases = runner.load_phases(args)
        immediate = self.result(phases[:1], auth_expired=1, exit_code=108, elapsed_ms=1000)
        immediate['phases'][0]['requests'] = 0
        tokens = iter([('plugin', {'authorization': 'Bearer fake-%d' % index}) for index in range(10)])
        with patch.object(runner, 'credentials', side_effect=lambda *a: next(tokens)), \
             patch.object(runner, 'execute_load', return_value=immediate) as load:
            report, code = runner.run_load(self.payload(), args)
        self.assertEqual((code, report['status'], report['auth_renewals']), (1, 'blocked', 0))
        load.assert_called_once()
