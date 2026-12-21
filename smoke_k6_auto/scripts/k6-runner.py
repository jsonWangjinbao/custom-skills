"""Run reviewed smoke interface benchmarks from stdin without writing request data."""
import argparse
import getpass
import importlib.util
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile
from urllib.parse import quote, urlsplit


def validate(c, origin, vus, iterations, case_authorized=False):
    if not isinstance(c, dict) or set(c) - {'method','path','body','expect','status','p95_ms'}:
        raise ValueError
    u = urlsplit(origin)
    if (u.scheme != 'https' and not (u.scheme == 'http' and u.hostname in ('localhost','127.0.0.1','::1'))):
        raise ValueError
    if not u.hostname or u.username is not None or origin != u.scheme + '://' + u.netloc or not re.fullmatch(r'[A-Za-z0-9.\[\]:-]+', u.netloc):
        raise ValueError
    path = c['path']
    if not re.fullmatch(r'/[A-Za-z0-9_./-]+', path) or '..' in path or '//' in path:
        raise ValueError
    if not case_authorized:
        parts = re.split(r'[/_.-]', re.sub(r'([a-z])([A-Z])', r'\1_\2', path).lower())
        if set(parts) & set('add create save delete remove edit update insert write approve audit submit assign allocate cancel confirm transfer import export upload send pay reset change bind batch sync execute generate'.split()):
            raise ValueError
        if not set(parts) & set('query list search get find detail page count select'.split()):
            raise ValueError
    if c['method'] == 'POST' or (case_authorized and c['method'] in ('PUT', 'PATCH')):
        if not isinstance(c.get('body'), dict):
            raise ValueError
    elif case_authorized and c['method'] == 'DELETE':
        if 'body' in c and not isinstance(c['body'], dict):
            raise ValueError
    elif c['method'] != 'GET' or 'body' in c:
        raise ValueError
    if re.search(r'token|cookie|authorization|password|secret|api[_-]?key|sessionid', json.dumps(c), re.I):
        raise ValueError
    if not isinstance(c['expect'], dict) or not c['expect'] or any(
            not re.fullmatch(r'[\w-]+(?:\.[\w-]+)*', k) or type(v) not in (str,int,float,bool)
            for k,v in c['expect'].items()):
        raise ValueError
    status = c.setdefault('status', 200)
    if type(status) != int or not 200 <= status < 300:
        raise ValueError
    if 'p95_ms' in c and (type(c['p95_ms']) != int or c['p95_ms'] <= 0):
        raise ValueError
    if not 1 <= vus <= 100 or not 1 <= iterations <= 100:
        raise ValueError
    return dict(c, url=origin + path, vus=vus, iterations=iterations)


HEADERS = {'SMOKE_ACCESS_TOKEN': 'access-token', 'SMOKE_AUTH': 'authorization'}
WMS = 'https://wms-web.wms.ali-test.xlbsoft.com'


def resolve_auth(origin, mode):
    for source in (['env', 'keychain'] if mode == 'auto' else [mode]):
        pair = {}
        for key, header in HEADERS.items():
            if source == 'env':
                value = os.getenv(key, '')
            elif source == 'prompt':
                try:
                    with open('/dev/tty', 'w') as tty:
                        value = getpass.getpass(header + ': ', stream=tty)
                except (OSError, EOFError):
                    raise ValueError('隐藏输入需要用户在自己的终端执行') from None
            else:
                try:
                    item = subprocess.run(['/usr/bin/security', 'find-generic-password',
                        '-s', 'auto-smoke-k6:' + origin, '-a', header, '-w'],
                        capture_output=True, text=True, timeout=20)
                except (OSError, subprocess.TimeoutExpired):
                    raise ValueError('钥匙串不可用或访问超时') from None
                if item.returncode not in (0, 44):
                    raise ValueError('钥匙串读取失败，请核对访问权限')
                value = item.stdout.rstrip('\n') if not item.returncode else ''
            if not value.strip() or re.search(r'[\r\n]', value):
                break
            pair[key] = value
        if len(pair) == len(HEADERS):
            return source, pair
    raise ValueError('未找到同一来源的完整双头测试凭据')


ALLOWED_HEADERS = {'access-token', 'authorization', 'cookie', 'company-id', 'store-id', 'user-id'}


def checked_headers(headers, dual):
    if not isinstance(headers, dict) or not headers or set(headers) - ALLOWED_HEADERS:
        raise ValueError('鉴权头格式不支持')
    if any(not isinstance(v, str) or not v.strip() or len(v) > 16384 or
           re.search(r'[\x00-\x1f\x7f]', v) for v in headers.values()):
        raise ValueError('鉴权头格式不支持')
    headers = dict(headers)
    if dual:
        if not all(headers.get(h) for h in HEADERS.values()):
            raise ValueError('未找到同一来源的完整双头测试凭据')
        headers.pop('cookie', None)
    elif not any(headers.get(h) for h in ('access-token', 'authorization', 'cookie')):
        raise ValueError('未找到测试鉴权凭据')
    return headers


def plugin_request(action, params):
    spec = importlib.util.spec_from_file_location('micro_local', Path(__file__).with_name('micro-local.py'))
    plugin = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(plugin)
    return plugin.request(action, params)


def plugin_auth(origin, case, expected_origin):
    try:
        environment = plugin_request('getEnvironment', {})
        base = environment['origin']
        if expected_origin and base != expected_origin:
            raise ValueError('插件绑定基座与 --expected-origin 不一致')
        result = plugin_request('getRequestAuth', dict(expectedOrigin=base, origin=origin,
                               method=case['method'], path=case['path']))
        if any(result.get(k) != v for k, v in dict(origin=origin, method=case['method'], path=case['path']).items()):
            raise ValueError('插件鉴权目标与测试接口不一致')
        return result['headers']
    except (KeyError, TypeError, AttributeError):
        raise ValueError('插件鉴权响应无效，请重新加载新版插件并连接') from None


def credentials(origin, case, source, dual, expected_origin=None):
    is_test = urlsplit(origin).scheme == 'https' and urlsplit(origin).hostname.endswith('.ali-test.xlbsoft.com')
    if source == 'plugin' and not is_test:
        raise ValueError('插件鉴权仅支持 HTTPS 测试域，不向其他地址传递凭据')
    sources = (['plugin', 'env', 'keychain'] if is_test else ['env', 'keychain'] if dual else ['env', 'none']) if source == 'auto' else [source]
    errors = []
    for candidate in sources:
        try:
            if candidate == 'none':
                if dual:
                    raise ValueError('双头模式不能跳过鉴权')
                return 'none', {}
            if candidate == 'plugin':
                headers = plugin_auth(origin, case, expected_origin)
            elif candidate == 'env' and not dual:
                headers = {header: os.environ[key] for key, header in dict(HEADERS, SMOKE_COOKIE='cookie').items()
                           if os.environ.get(key)}
            else:
                _, pair = resolve_auth(origin, candidate)
                headers = {HEADERS[k]: v for k, v in pair.items()}
            return candidate, checked_headers(headers, dual)
        except ValueError as error:
            if candidate == 'plugin' and (expected_origin or source == 'plugin'):
                raise
            errors.append(str(error))
    raise ValueError('; '.join(dict.fromkeys(errors)))


def redact_error(value, headers):
    text = value.decode('utf-8', errors='replace') if isinstance(value, bytes) else str(value or '')
    secrets = set(headers.values())
    if headers.get('authorization'):
        secrets.add(re.sub(r'^\S+\s+', '', headers['authorization']))
    for part in headers.get('cookie', '').split(';'):
        _, separator, secret = part.partition('=')
        if separator and secret.strip():
            secrets.add(secret.strip())
    variants = {variant for secret in secrets if secret for variant in (
        secret, json.dumps(secret)[1:-1], json.dumps(secret, ensure_ascii=False)[1:-1], quote(secret, safe=''))}
    for secret in sorted(variants, key=len, reverse=True):
        text = text.replace(secret, '[REDACTED]')
    return text


def execute_case(case, headers, auth):
    env = {k: os.environ[k] for k in ('PATH',) if k in os.environ}
    env['SMOKE_CASE'] = json.dumps(case, allow_nan=False)
    env['SMOKE_HEADERS'] = json.dumps(headers)
    script = Path(__file__).resolve().parents[1] / 'templates/k6-http.js'
    try:
        with tempfile.TemporaryDirectory() as home:
            env['HOME'] = home
            config = Path(home) / 'k6-config.json'
            config.write_text('{}', encoding='utf-8')
            result = subprocess.run(['k6','run','--quiet','--no-usage-report','--config',str(config),str(script)],
                                    env=env, capture_output=True, timeout=330)
    except subprocess.TimeoutExpired as error:
        detail = redact_error(error.stderr, headers)
        raise ValueError(f'k6 执行超时（{error.timeout} 秒）\n{detail}'.rstrip()) from None
    except OSError as error:
        raise ValueError('k6 启动失败：' + redact_error(str(error), headers)) from None
    detail = redact_error(result.stderr, headers)
    if detail:
        print(f'k6 stderr（退出码 {result.returncode}）：\n' + detail, file=sys.stderr)
    if result.returncode not in (0, 99):
        raise ValueError(f'k6 执行失败（退出码 {result.returncode}）\n{detail}'.rstrip())
    try:
        report = json.loads(result.stdout)
        complete = report['complete']
        passed = report['passed'] if complete else False
    except (ValueError, KeyError, TypeError) as error:
        raise ValueError(f'k6 报告解析失败（退出码 {result.returncode}）：' +
                         redact_error(str(error), headers) + '\n' + detail) from None
    if not complete:
        raise ValueError(f'k6 样本不完整（退出码 {result.returncode}）\n{detail}'.rstrip())
    report['auth'] = auth
    report['exit_code'] = result.returncode
    report['passed'] = bool(passed) and result.returncode == 0
    if detail:
        report['stderr'] = detail
    return report


def query_action(item, args):
    action = item.get('query_recovery')
    if not isinstance(action, dict) or set(action) != {'case_id', 'read_only', 'basis', 'tab_index', 'page_url', 'script_path'}:
        raise ValueError('缺少本轮用例的自动查询动作，需由冒烟流程提供，不要求用户手动点击')
    if action['case_id'] not in item['case_ids'] or action['read_only'] is not True or not isinstance(action['basis'], str) or not action['basis'].strip():
        raise ValueError('查询恢复必须关联已确认无副作用的本轮用例，不能重放写入')
    if item['case']['method'] not in ('GET', 'POST'):
        raise ValueError('此接口未提供支持的页面查询动作，不自动重放写入')
    if type(action['tab_index']) is not int or action['tab_index'] < 0:
        raise ValueError('查询恢复需使用已核实的 Playwright 页签序号')
    url = urlsplit(action['page_url'])
    if url.scheme != 'https' or url.username or url.password or url.query or not url.hostname or not url.hostname.endswith('.ali-test.xlbsoft.com'):
        raise ValueError('查询恢复需使用已核实的测试页地址，不含凭据或查询参数')
    if url.scheme + '://' + url.netloc != args.expected_origin:
        raise ValueError('查询页面与 --expected-origin 不一致')
    script = Path(action['script_path'])
    if not script.is_absolute() or not script.is_file():
        raise ValueError('查询恢复需使用本轮已核实的 Playwright 用例文件')
    if not getattr(args, 'run_id', None):
        raise ValueError('查询恢复需要本轮 --run-id 或 AUTO_SMOKE_RUN_ID')
    return action


def recover_query(item, args):
    action = query_action(item, args)
    guard = secrets.token_urlsafe(32)
    before = plugin_request('getEnvironment', dict(expectedOrigin=args.expected_origin, queryGuard=guard))
    if before.get('origin') != args.expected_origin or type(before.get('tabId')) is not int:
        raise ValueError('插件绑定无效，未执行自动查询')
    target = json.dumps(dict(origin=item['origin'], method=item['case']['method'], path=item['case']['path'],
                             status=item['case'].get('status', 200), guard=guard))
    callback = Path(action['script_path']).read_text(encoding='utf-8').strip().rstrip(';')
    wrapper = '''async (page, fillIfChanged) => {
      const target = TARGET;
      const check = async () => {
        const guard = await page.evaluate(() => document.documentElement.getAttribute('data-auto-smoke-query-guard'));
        if (guard !== target.guard) throw Error('插件与 Playwright 不是同一绑定页，未执行查询');
      };
      try {
        await check();
        const [response] = await Promise.all([
          page.waitForResponse(r => {
            const url = new URL(r.url());
            return url.origin === target.origin && url.pathname === target.path && r.request().method() === target.method;
          }, {timeout: 10000}),
          (CALLBACK)(page, fillIfChanged)
        ]);
        await check();
        if (response.status() !== target.status) throw Error('查询响应状态不符');
        return {queryCompleted: true};
      } finally {
        await page.evaluate(guard => {
          if (document.documentElement.getAttribute('data-auto-smoke-query-guard') === guard)
            document.documentElement.removeAttribute('data-auto-smoke-query-guard');
        }, target.guard);
      }
    }'''.replace('TARGET', target).replace('CALLBACK', callback)
    env = {key: os.environ[key] for key in ('PATH', 'HOME', 'AUTO_SMOKE_PLAYWRIGHT_CLI') if key in os.environ}
    env['AUTO_SMOKE_RUN_ID'] = args.run_id
    try:
        with tempfile.TemporaryDirectory() as directory:
            script = Path(directory) / 'query-recovery.js'
            script.write_text(wrapper, encoding='utf-8')
            result = subprocess.run([str(Path(__file__).with_name('web-browser.sh')), 'sequence',
                str(action['tab_index']), action['page_url'], str(script)], env=env, capture_output=True, timeout=70)
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError('自动查询执行失败或超时，未重试；需检查本轮 Playwright 连接和页面证据') from None
    if result.returncode:
        raise ValueError(f'自动查询失败（退出码 {result.returncode}），未重试；需检查本轮页面证据')
    after = plugin_request('getEnvironment', {})
    if (after.get('origin'), after.get('tabId')) != (before['origin'], before['tabId']):
        raise ValueError('自动查询期间插件绑定已变化，停止接口基准')


def interface_catalog(payload, args):
    if not isinstance(payload, dict) or set(payload) != {'interfaces'} or not isinstance(payload['interfaces'], list):
        raise ValueError('需要本轮冒烟 interfaces 清单')
    items = payload['interfaces']
    ids, endpoints = set(), set()
    for item in items:
        if not isinstance(item, dict) or set(item) - {'id', 'origin', 'change', 'case_ids', 'case', 'requirements', 'query_recovery'}:
            raise ValueError('接口清单字段无效，不接受请求头或原始报文')
        if not isinstance(item.get('id'), str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,60}', item['id']) or item['id'] in ids:
            raise ValueError('接口编号无效或重复')
        ids.add(item['id'])
        if item.get('change') not in ('added', 'modified', 'existing', 'unknown'):
            raise ValueError('接口需标记 added/modified/existing/unknown')
        if not isinstance(item.get('case_ids'), list) or not item['case_ids'] or any(
                not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,60}', value) for value in item['case_ids']):
            raise ValueError('接口需关联本轮冒烟用例编号')
        case = item.get('case')
        if not isinstance(case, dict) or not isinstance(case.get('method'), str) or not re.fullmatch(r'[A-Z]{3,12}', case['method']):
            raise ValueError('接口需提供方法与合成测试用例')
        validate(dict(method='GET', path=case.get('path'), expect={'code': 0}), item.get('origin'), 1, 1, True)
        key = (item['origin'], case['method'], case['path'])
        if key in endpoints:
            raise ValueError('同一 origin/方法/路径需合并用例关联，不能重复压测')
        endpoints.add(key)
        requirement = item.get('requirements', {})
        if not isinstance(requirement, dict) or set(requirement) - {'repeatable', 'basis', 'data_strategy'}:
            raise ValueError('重复执行要求字段无效')
        if 'repeatable' in requirement and type(requirement['repeatable']) is not bool:
            raise ValueError('repeatable 必须为布尔值')
        for key in ('basis', 'data_strategy'):
            if key in requirement and (not isinstance(requirement[key], str) or not requirement[key].strip()):
                raise ValueError('需要明确的用例依据和测试数据策略')
        if re.search(r'token|cookie|authorization|password|secret|api[_-]?key|sessionid', json.dumps(item), re.I):
            raise ValueError('清单不能包含凭据')
    selected = set(args.select or [])
    if selected - ids:
        raise ValueError('选择包含未知接口编号')
    if args.scope != 'manual' and selected:
        raise ValueError('--select 仅适用于 --scope manual')
    catalog = []
    for item in items:
        chosen = (item['change'] in ('added', 'modified') if args.scope == 'changed' else
                  True if args.scope == 'all' else item['id'] in selected)
        requirement = item.get('requirements', {})
        reason, status = '', 'ready'
        if requirement.get('repeatable') is False:
            reason, status = '冒烟用例明确禁止重复执行', 'blocked'
        elif requirement.get('repeatable') is not True or not all(requirement.get(key) for key in ('basis', 'data_strategy')):
            reason, status = '缺少重复执行要求、用例依据或测试数据策略，请用户选择并确认', 'pending_confirmation'
        try:
            validate(dict(item['case']), item['origin'], args.vus, args.iterations, True)
            json.dumps(item['case'], allow_nan=False)
        except (ValueError, KeyError, TypeError):
            reason, status = '方法、参数或业务断言不支持，需要补齐合成用例，不能擅自删改参数', 'blocked'
        catalog.append(dict(id=item['id'], origin=item['origin'], method=item['case']['method'], path=item['case']['path'],
                            change=item['change'], case_ids=item['case_ids'], selected=chosen,
                            status=status if chosen else 'not_selected', reason=reason))
    return catalog


def run_suite(payload, args):
    catalog = interface_catalog(payload, args)
    if args.list_interfaces:
        return dict(scope=args.scope, interfaces=catalog, requests=0), 0
    if args.scope == 'manual' and not args.select:
        raise ValueError('请先列出接口，并通过 --select 传入用户选择的编号')
    source = args.auth_source or args.dual_auth or 'plugin'
    interrupted = False
    for item, result in zip(payload['interfaces'], catalog):
        if result['status'] != 'ready':
            continue
        if interrupted:
            result.update(status='not_run', reason='前一接口执行结果异常，需核对数据状态后再继续')
            continue
        case = validate(dict(item['case']), item['origin'], args.vus, args.iterations, True)
        try:
            chosen_source, headers = credentials(item['origin'], case, source,
                bool(args.dual_auth) or item['origin'] == WMS, args.expected_origin)
        except ValueError as error:
            if source == 'plugin' and getattr(error, 'code', None) == 'AUTH_MISSING':
                if args.check_auth or not getattr(args, 'recover_queries', False):
                    result.update(status='query_required', error=str(error), requests=0, case_ids=item['case_ids'])
                    continue
                try:
                    recover_query(item, args)
                    chosen_source, headers = credentials(item['origin'], case, source,
                        bool(args.dual_auth) or item['origin'] == WMS, args.expected_origin)
                    result['query_recovered'] = True
                    result['query_requests'] = None
                except ValueError as recovery_error:
                    result.update(status='blocked', error=str(recovery_error), requests=0, query_requests=None, query_recovery='failed')
                    interrupted = True
                    continue
            else:
                result.update(status='blocked', error=str(error), requests=0)
                continue
        auth = dict(source=chosen_source, configured=bool(headers), header_names=sorted(headers))
        if args.check_auth:
            result.update(status='auth_ready', auth=auth, requests=0)
            continue
        try:
            report = execute_case(case, headers, auth)
            result.update(status='passed' if report['passed'] else 'failed', metrics=report)
            interrupted = not report['passed']
        except ValueError as error:
            result.update(status='blocked', error=redact_error(str(error), headers), requests=None)
            interrupted = True
    selected = [item for item in catalog if item['selected']]
    passed = bool(selected) and all(item['status'] in ('passed', 'auth_ready') for item in selected)
    return dict(scope=args.scope, passed=passed, vus=args.vus, iterations=args.iterations, interfaces=catalog), 0 if passed else 1


LOAD_LIMITS = dict(stress=3600, spike=3600, soak=8 * 3600)


def load_phases(args):
    total, top = args.duration, args.max_rps
    stop = dict(stop_error_rate=args.stop_error_rate, stop_p95_ms=args.stop_p95_ms)
    if args.load_mode == 'stress':
        start = args.start_rps or max(1, top // 10)
        step = args.step_rps or start
        rates = list(range(start, top + 1, step))
        if rates[-1] != top:
            rates.append(top)
        if len(rates) * args.step_seconds > total:
            raise ValueError(f'阶梯 {len(rates)} 档 × {args.step_seconds} 秒超过授权时长 {total} 秒，请调整步长或授权时长')
        spec = [(f'step{index + 1}', rate, args.step_seconds, stop) for index, rate in enumerate(rates)]
    elif args.load_mode == 'spike':
        base = args.base_rps or max(1, top // 10)
        if base >= top:
            raise ValueError('峰值测试的基线速率必须低于速率上限')
        recovery = total - args.base_seconds - args.spike_seconds
        if recovery < 10:
            raise ValueError('授权时长不足以覆盖基线、突增和至少 10 秒恢复阶段')
        guard = dict(stop, stop_p95_ms=None)
        spec = [('base', base, args.base_seconds, guard), ('spike', top, args.spike_seconds, guard),
                ('recovery', base, recovery, guard)]
    else:
        count = -(-total // args.window_seconds)
        spec = [(f'w{index + 1:02d}', top, min(args.window_seconds, total - index * args.window_seconds),
                 stop) for index in range(count)]
    phases, start = [], 0
    for label, rate, seconds, guard in spec:
        phases.append(dict(name=f'p{len(phases) + 1:02d}', label=label, rate=rate, seconds=seconds, start=start,
                           warm=min(10, seconds // 3), pre_vus=min(args.max_vus, rate + 1),
                           max_vus=min(args.max_vus, rate * 8 + 1), **guard))
        start += seconds
    return phases


def remaining_phases(phases, elapsed, round_index):
    rest, offset = [], None
    for phase in phases:
        end = phase['start'] + phase['seconds']
        if end - elapsed < 5:
            continue
        skipped = max(0, elapsed - phase['start'])
        offset = phase['start'] + skipped if offset is None else offset
        seconds = phase['seconds'] - skipped
        rest.append(dict(phase, name=f"{phase['name'].split('_')[0]}_r{round_index}", seconds=seconds,
                         start=phase['start'] + skipped - offset, warm=min(phase['warm'], seconds // 3)))
    return rest


def execute_load(case, phases, headers):
    env = {k: os.environ[k] for k in ('PATH',) if k in os.environ}
    env.update(SMOKE_CASE=json.dumps(case, allow_nan=False), SMOKE_HEADERS=json.dumps(headers),
               SMOKE_LOAD=json.dumps(dict(phases=phases)))
    script = Path(__file__).resolve().parents[1] / 'templates/k6-load.js'
    total = sum(phase['seconds'] for phase in phases)
    try:
        with tempfile.TemporaryDirectory() as home:
            env['HOME'] = home
            config = Path(home) / 'k6-config.json'
            config.write_text('{}', encoding='utf-8')
            result = subprocess.run(['k6', 'run', '--quiet', '--no-usage-report', '--config', str(config), str(script)],
                                    env=env, capture_output=True, timeout=total + 120)
    except subprocess.TimeoutExpired as error:
        raise ValueError(f'k6 执行超时（{error.timeout} 秒）\n{redact_error(error.stderr, headers)}'.rstrip()) from None
    except OSError as error:
        raise ValueError('k6 启动失败：' + redact_error(str(error), headers)) from None
    detail = redact_error(result.stderr, headers)
    try:
        report = json.loads(result.stdout)
        report['phases'], report['elapsed_ms']
    except (ValueError, KeyError, TypeError):
        raise ValueError(f'k6 报告解析失败（退出码 {result.returncode}）\n{detail}'.rstrip()) from None
    if result.returncode not in (0, 99, 108) or (result.returncode == 108 and not report.get('auth_expired')):
        raise ValueError(f'k6 执行失败（退出码 {result.returncode}）\n{detail}'.rstrip())
    report['exit_code'] = result.returncode
    return report


def renew_auth(item, case, args, source, old_headers):
    dual = bool(args.dual_auth) or item['origin'] == WMS
    try:
        _, headers = credentials(item['origin'], case, source, dual, args.expected_origin)
        if headers != old_headers:
            return headers
    except ValueError as error:
        if getattr(error, 'code', None) != 'AUTH_MISSING':
            raise
    if not args.recover_queries:
        raise ValueError('接口返回 401 且插件没有新鉴权；需启用 --recover-queries 由页面查询刷新登录态')
    recover_query(item, args)
    _, headers = credentials(item['origin'], case, source, dual, args.expected_origin)
    if headers == old_headers:
        raise ValueError('页面查询后插件仍是旧鉴权，登录态可能已失效，需要重新登录后再继续')
    return headers


def phase_summary(phase, measured):
    count = measured['requests']
    stats = measured['duration_ms'] or {}
    return dict(label=phase['label'], rate=phase['rate'], seconds=phase['seconds'], requests=count,
                errors=measured['errors'], error_rate=measured['errors'] / count if count else None,
                avg_ms=stats.get('avg'), p95_ms=stats.get('p(95)'), p99_ms=stats.get('p(99)'),
                dropped=measured['dropped'], threshold_crossed=measured['threshold_crossed'])


def run_load(payload, args):
    if args.duration > LOAD_LIMITS[args.load_mode]:
        raise ValueError(f'{args.load_mode} 授权时长超过上限 {LOAD_LIMITS[args.load_mode]} 秒')
    args.scope, args.select = 'manual', [args.target]
    catalog = interface_catalog(payload, args)
    item = next(entry for entry in payload['interfaces'] if entry['id'] == args.target)
    row = next(entry for entry in catalog if entry['id'] == args.target)
    if row['status'] != 'ready':
        return dict(mode=args.load_mode, target=row, passed=False), 1
    host = urlsplit(item['origin']).hostname
    if not (item['origin'].startswith('https://') and host.endswith('.ali-test.xlbsoft.com')) and \
            host not in ('localhost', '127.0.0.1', '::1'):
        raise ValueError('压力、峰值和浸泡测试只允许 HTTPS 测试域或本机回环地址')
    phases = load_phases(args)
    case = validate(dict(item['case']), item['origin'], 1, 1, True)
    source = args.auth_source or args.dual_auth or 'plugin'
    dual = bool(args.dual_auth) or item['origin'] == WMS
    report = dict(mode=args.load_mode, target=dict(id=row['id'], origin=row['origin'], method=row['method'],
                  path=row['path'], case_ids=row['case_ids']), authorized=dict(max_rps=args.max_rps,
                  duration_seconds=args.duration), passed=False, auth_renewals=0, phases=[])
    try:
        source, headers = credentials(item['origin'], case, source, dual, args.expected_origin)
    except ValueError as error:
        if not (source == 'plugin' and getattr(error, 'code', None) == 'AUTH_MISSING' and args.recover_queries):
            report.update(status='blocked', error=str(error), requests=0)
            return report, 1
        try:
            recover_query(item, args)
            source, headers = credentials(item['origin'], case, source, dual, args.expected_origin)
        except ValueError as recovery_error:
            report.update(status='blocked', error=str(recovery_error), requests=0)
            return report, 1
    report['auth'] = dict(source=source, header_names=sorted(headers))
    max_renewals = args.duration // 3600 + 2
    remaining, stop_reason = phases, None
    while remaining:
        try:
            result = execute_load(case, remaining, headers)
        except ValueError as error:
            report.update(status='blocked', error=redact_error(str(error), headers))
            return report, 1
        for phase, measured in zip(remaining, result['phases']):
            if result['auth_expired'] and not (measured['requests'] or measured['errors'] or measured['dropped']):
                continue
            report['phases'].append(phase_summary(phase, measured))
        if result['auth_expired']:
            ran = sum(measured['requests'] for measured in result['phases'])
            if source != 'plugin' or report['auth_renewals'] >= max_renewals or not ran:
                report.update(status='blocked', error='接口返回 401，鉴权续期次数已用尽或续期后立即失效，停止测试')
                return report, 1
            try:
                headers = renew_auth(item, case, args, source, headers)
            except ValueError as error:
                report.update(status='blocked', error=redact_error(str(error), headers))
                return report, 1
            report['auth_renewals'] += 1
            remaining = remaining_phases(remaining, result['elapsed_ms'] // 1000, report['auth_renewals'])
            continue
        if result['exit_code'] == 99:
            stop_reason = next((phase['label'] for phase in report['phases'] if phase['threshold_crossed']), 'threshold')
        break
    report['stop_reason'] = stop_reason
    measured = [phase for phase in report['phases'] if phase['requests']]
    if args.load_mode == 'stress':
        degraded = [phase['rate'] for phase in measured if phase['threshold_crossed']]
        first = min(degraded) if degraded else None
        stable = [phase['rate'] for phase in measured if not phase['threshold_crossed'] and (first is None or phase['rate'] < first)]
        report['last_stable_rps'] = max(stable) if stable else None
        report['first_degraded_rps'] = first
        report['status'] = 'completed'
        report['passed'] = True
    elif args.load_mode == 'spike':
        recovery = [phase for phase in measured if phase['label'] == 'recovery']
        report['recovered'] = bool(recovery) and not any(phase['threshold_crossed'] for phase in recovery)
        report['status'] = 'completed' if not stop_reason else 'stopped'
        report['passed'] = report['recovered'] and not stop_reason
    else:
        if len(measured) >= 2 and measured[0]['p95_ms'] and measured[-1]['p95_ms']:
            report['p95_growth'] = round(measured[-1]['p95_ms'] / measured[0]['p95_ms'], 2)
        report['status'] = 'completed' if not stop_reason else 'stopped'
        report['passed'] = not stop_reason
    return report, 0 if report['passed'] else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--test-origin')
    parser.add_argument('--confirmed-read-only', action='store_true')
    parser.add_argument('--confirmed-case', action='store_true', help='单接口按已确认的冒烟用例重复执行，不按读写路径筛选')
    parser.add_argument('--suite', action='store_true', help='从本轮冒烟接口清单按接口串行执行')
    parser.add_argument('--scope', choices=['changed', 'all', 'manual'], default='changed')
    parser.add_argument('--select', action='append', help='手工选择的接口编号，可重复传入')
    parser.add_argument('--list-interfaces', action='store_true', help='列出全部接口与选择状态，不采集鉴权、不发送请求')
    parser.add_argument('--vus', type=int, default=1)
    parser.add_argument('--iterations', type=int, default=5)
    parser.add_argument('--authorized-load', action='store_true')
    parser.add_argument('--dual-auth', choices=['auto', 'env', 'prompt', 'keychain'])
    parser.add_argument('--auth-source', choices=['auto', 'plugin', 'env', 'keychain', 'prompt', 'none'],
                        help='套件默认 plugin；单接口默认 auto，不混用来源')
    parser.add_argument('--expected-origin', help='校验插件绑定的测试基座源地址')
    parser.add_argument('--check-auth', action='store_true', help='读取相同 stdin 用例，仅检查鉴权，不发送请求')
    parser.add_argument('--recover-queries', action='store_true', help='套件缺鉴权时自动执行本轮已确认查询动作一次，禁止恢复写入')
    parser.add_argument('--run-id', default=os.getenv('AUTO_SMOKE_RUN_ID'), help='自动查询使用的本轮 Playwright 运行标识')
    load = parser.add_argument_group('压力/峰值/浸泡（默认禁用，每次需用户明确授权）')
    load.add_argument('--load-mode', choices=['stress', 'spike', 'soak'])
    load.add_argument('--authorize-load-test', action='store_true', help='确认用户本次已明确授权目标接口、速率上限和持续时间')
    load.add_argument('--target', help='用户授权的接口编号')
    load.add_argument('--max-rps', type=int, help='用户授权的每秒请求上限')
    load.add_argument('--duration', type=int, help='用户授权的总时长（秒）')
    load.add_argument('--start-rps', type=int)
    load.add_argument('--step-rps', type=int)
    load.add_argument('--step-seconds', type=int, default=60)
    load.add_argument('--base-rps', type=int)
    load.add_argument('--base-seconds', type=int, default=60)
    load.add_argument('--spike-seconds', type=int, default=30)
    load.add_argument('--window-seconds', type=int, default=300)
    load.add_argument('--max-vus', type=int, default=200)
    load.add_argument('--stop-error-rate', type=float, default=0.05)
    load.add_argument('--stop-p95-ms', type=int)
    a = parser.parse_args()
    if a.load_mode:
        if not a.authorize_load_test or not a.target or a.max_rps is None or a.duration is None:
            parser.error('压力/峰值/浸泡测试默认禁用：需用户明确授权目标接口、速率上限和持续时间，'
                         '并传入 --authorize-load-test --target --max-rps --duration')
        numbers = [a.start_rps, a.step_rps, a.base_rps, a.stop_p95_ms]
        if not 1 <= a.max_rps <= 1000 or a.duration < 30 or not 1 <= a.max_vus <= 1000 or \
                any(value is not None and value < 1 for value in numbers) or \
                any(value is not None and value > a.max_rps for value in (a.start_rps, a.step_rps, a.base_rps)) or \
                min(a.step_seconds, a.base_seconds, a.spike_seconds, a.window_seconds) < 10 or \
                not 0 <= a.stop_error_rate <= 1:
            parser.error('负载参数无效：速率 1-1000 且不超过授权上限，时长至少 30 秒，各阶段至少 10 秒')
        if a.check_auth or a.list_interfaces or a.select or a.scope != 'changed':
            parser.error('负载模式只针对单个授权接口，不能与预检、列出或范围参数混用')
        try:
            report, code = run_load(json.load(sys.stdin), a)
        except (ValueError, KeyError, TypeError, StopIteration) as error:
            parser.error('拒绝执行：' + (str(error) or '请检查接口清单与负载参数'))
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return code
    if a.authorize_load_test or a.target or a.max_rps or a.duration:
        parser.error('负载授权参数需要 --load-mode')
    if not 1 <= a.vus <= 100 or not 1 <= a.iterations <= 100:
        parser.error('用户数和每人次数必须为 1 到 100')
    if (a.vus > 1 or a.iterations > 5) and not a.authorized_load:
        parser.error('超出单用户 5 次基准，需要明确授权负载')
    if not a.suite and (a.list_interfaces or a.select or a.scope != 'changed' or a.recover_queries):
        parser.error('范围和接口选择参数需要 --suite')
    if not a.suite and (not a.test_origin or not (a.confirmed_read_only or a.confirmed_case or a.check_auth)):
        parser.error('单接口需要 --test-origin 和 --confirmed-read-only 或 --confirmed-case')
    try:
        payload = json.load(sys.stdin)
        if a.suite:
            report, code = run_suite(payload, a)
            print(json.dumps(report, indent=2, ensure_ascii=False))
            return code
        case = validate(payload, a.test_origin, a.vus, a.iterations, a.confirmed_case)
        json.dumps(case, allow_nan=False)
    except (ValueError, KeyError, TypeError) as error:
        parser.error('拒绝执行：' + (str(error) or '请检查测试地址、参数和断言格式'))
    source = a.auth_source or a.dual_auth or 'auto'
    try:
        source, headers = credentials(a.test_origin, case, source, bool(a.dual_auth) or a.test_origin == WMS, a.expected_origin)
    except ValueError as error:
        parser.error(str(error) + '，未发送请求')
    auth = dict(source=source, configured=bool(headers), header_names=sorted(headers))
    if a.check_auth:
        print(json.dumps(dict(auth, requests=0), ensure_ascii=False))
        return 0
    try:
        report = execute_case(case, headers, auth)
    except ValueError as error:
        sys.exit(str(error))
    print(json.dumps(report, indent=2))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    sys.exit(main())
