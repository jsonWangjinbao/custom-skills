#!/usr/bin/env python3
"""Check test-data dependencies using approved read responses, grouped by case."""

from contextlib import nullcontext
import hashlib
import json
import os
from pathlib import Path
import re
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


MISSING = object()
DATABASE_ACTIONS = {
    'database_not_configured': 'provide_connection',
    'database_connection_missing': 'provide_connection',
    'database_auth_required': 'update_credentials',
    'database_schema_missing': 'verify_database_name',
    'database_unreachable': 'verify_network_or_endpoint',
    'database_tls_invalid': 'verify_tls',
}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def field(value, path):
    for key in path:
        if isinstance(value, dict) and isinstance(key, str):
            value = value.get(key, MISSING)
        elif isinstance(value, list) and type(key) is int and 0 <= key < len(value):
            value = value[key]
        else:
            return MISSING
    return value


def matches(value, check):
    actual = field(value, check['path'])
    op = check['op']
    if op == 'eq':
        expected = check['value']
        return type(actual) is type(expected) and actual == expected
    if op == 'nonempty':
        return isinstance(actual, (str, list, dict)) and bool(actual)
    if op == 'number':
        return type(actual) in (int, float)
    if op == 'empty_or_eq':
        expected = check['value']
        return (actual in (None, '') or (actual is MISSING and check.get('missing_is_empty') is True) or
                (type(actual) is type(expected) and actual == expected))
    raise ValueError('unknown condition')


def request_json(request, origin, *, fixture_key=None):
    base = urlsplit(origin)
    path = urlsplit(request['path'])
    method = request.get('method', 'GET')
    if (base.scheme not in ('https', 'http') or not base.hostname or base.username is not None or
            base.path not in ('', '/') or base.query or base.fragment or
            (base.scheme == 'http' and base.hostname not in ('localhost', '127.0.0.1', '::1')) or
            not request['path'].startswith('/') or path.netloc or path.fragment or
            path.scheme or request['path'].startswith('//') or '\\' in request['path'] or
            method not in ('GET', 'POST') or
            (request.get('read_only') is not True if fixture_key is None else method != 'POST')):
        raise ValueError('expected a registered request to the configured environment')
    headers = {'Accept': 'application/json'}
    for header, variable in request.get('headers_env', {}).items():
        if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', variable) or header.lower() in ('host', 'content-length'):
            raise ValueError('invalid request header configuration')
        if not os.environ.get(variable):
            return None, 'auth_required'
        headers[header] = os.environ[variable]
    if fixture_key is not None:
        headers['Idempotency-Key'] = fixture_key
    body = None
    if method == 'POST':
        body = json.dumps(request.get('body', {})).encode('utf-8')
        headers['Content-Type'] = 'application/json'
    try:
        url = origin.rstrip('/') + request['path']
        if request.get('query'):
            url += ('&' if path.query else '?') + urlencode(request['query'], doseq=True)
        req = Request(url, data=body, headers=headers, method=method)
        with build_opener(NoRedirect).open(req, timeout=8) as response:
            data = response.read(2_000_001)
        if len(data) > 2_000_000:
            return None, 'response_too_large'
        return json.loads(data), None
    except HTTPError as error:
        return None, 'auth_required' if error.code in (401, 403) else 'query_error'
    except (URLError, OSError, ValueError):
        return None, 'query_error'


def source_rows(source, origin):
    if 'request' in source:
        response, error = request_json(source['request'], origin)
        if error:
            return [], error
    else:
        try:
            response = json.loads(Path(source['file']).read_text())
        except (OSError, ValueError):
            return [], 'evidence_unavailable'
    if 'pagespy_check' in source:
        if not isinstance(response, dict) or response.get('state') != 'finished' or not response.get('matchedRequests'):
            return [], 'evidence_unavailable'
        matched = set(response['matchedRequests'])
        rows = []
        checks = source['pagespy_check']
        if isinstance(checks, str):
            checks = [checks]
        if not checks:
            raise ValueError('PageSpy source requires verified checks')
        for request in response.get('requests', []):
            sequence = request.get('sequence')
            if sequence not in matched:
                continue
            if (not 200 <= request.get('status', 0) < 300 or
                    any(request.get('checks', {}).get(check) != 'match' for check in checks) or
                    not isinstance(request.get('preflightRows'), list)):
                return [], 'query_error'
            rows.extend(request['preflightRows'])
            matched.remove(sequence)
        return (rows, 'ok') if not matched else ([], 'evidence_unavailable')
    if not all(matches(response, check) for check in source.get('success', [])):
        return [], 'query_error'
    rows = field(response, source['records_path'])
    return (rows, 'ok') if isinstance(rows, list) else ([], 'invalid_response')


def project(row, selection):
    candidate = {name: field(row, path) for name, path in selection.items()}
    if candidate and all(type(value) in (str, int, float, bool) and value != '' for value in candidate.values()):
        return candidate
    return None


def candidate_rows(rows, requirement):
    for row in rows:
        if all(matches(row, condition) for condition in requirement['conditions']):
            candidate = project(row, requirement['select'])
            if candidate is not None:
                yield candidate


def substitute(value, inputs):
    if isinstance(value, dict):
        if set(value) == {'$input'}:
            return inputs[value['$input']]
        return {key: substitute(item, inputs) for key, item in value.items()}
    if isinstance(value, list):
        return [substitute(item, inputs) for item in value]
    return value


def option_source(linked, inputs):
    for item in reversed(linked.get('observations', [])):
        observed = item['inputs']
        if observed == inputs and all(type(observed[key]) is type(value) for key, value in inputs.items()):
            return item['source']
    if 'query' not in linked:
        return None
    source = linked['query']
    if 'db' in source:
        return {**source, 'db': substitute(source['db'], inputs)}
    request = dict(source['request'])
    for key in ('body', 'query'):
        if key in request:
            request[key] = substitute(request[key], inputs)
    return {**source, 'request': request}


def evaluate_linked(requirement, origin, read=None):
    read = read or (lambda source: source_rows(source, origin))
    linked = requirement['linked']
    names = linked['inputs']
    limit = linked.get('max_probes', 3)
    if not names or len(set(names)) != len(names) or not set(names) <= set(requirement['select']):
        raise ValueError('expected all linked input keys in select')
    if type(limit) is not int or not 1 <= limit <= 10:
        raise ValueError('invalid linked query limit')
    attempts = []
    tried = set()
    for path, sources in [('reverse', linked.get('reverse_sources', [])), ('forward', requirement['sources'])]:
        for source in sources:
            rows, state = read(source)
            attempts.append({'id': source['id'], 'phase': path, 'state': state, 'rows': len(rows)})
            for record in candidate_rows(rows, requirement):
                inputs = {name: record[name] for name in names}
                identity = json.dumps(inputs, sort_keys=True)
                if identity in tried:
                    continue
                if len(tried) == limit:
                    return {'state': 'lookup_incomplete', 'reason': 'probe_limit', 'attempts': attempts}
                tried.add(identity)
                query = option_source(linked, inputs)
                if query is None:
                    return {'state': 'confirmation_required', 'candidate': record, 'strategy': path,
                            'attempts': attempts}
                options, state = read(query)
                conditions = substitute(linked.get('option_conditions', []), inputs)
                matching = (option for option in options if all(matches(option, check) for check in conditions))
                valid = 0
                selected = None
                for option in matching:
                    if 'option_select' in linked:
                        candidate = project(option, linked['option_select'])
                        if candidate is None:
                            state = 'missing_option_fields'
                            continue
                        if selected is None:
                            selected = candidate
                    valid += 1
                attempts.append({'id': query['id'], 'phase': 'options', 'state': state, 'rows': len(options),
                                 'selectable': valid})
                if valid:
                    result = {'state': 'ready', 'record': record, 'strategy': path, 'option_count': valid,
                              'attempts': attempts}
                    if selected is not None:
                        result['option'] = selected
                    return result
    state = 'not_found' if attempts and all(attempt['state'] == 'ok' for attempt in attempts) else 'lookup_incomplete'
    return {'state': state, 'attempts': attempts}


def evaluate_requirement(requirement, origin, read):
    if 'linked' in requirement:
        return evaluate_linked(requirement, origin, read)
    attempts = []
    for source in requirement['sources']:
        rows, state = read(source)
        attempts.append({'id': source['id'], 'state': state, 'rows': len(rows)})
        selected = next(candidate_rows(rows, requirement), None)
        if selected is not None:
            return {'state': 'ready', 'attempts': attempts, 'record': selected}
    state = 'not_found' if attempts and all(attempt['state'] == 'ok' for attempt in attempts) else 'lookup_incomplete'
    return {'state': state, 'attempts': attempts}


def prepare_fixture(reader, fixture, run_id, requirement_id, eligible_sources):
    from db_provider import bind

    recipe = reader.get_config()['fixtures'][fixture['template']]
    if (not isinstance(run_id, str) or not run_id.strip() or recipe['probe_source'] not in eligible_sources
            or recipe.get('idempotent') is not True):
        return {'state': 'fixture_preconditions_missing'}
    if not recipe['success'] or not recipe['lookup']['success']:
        raise ValueError('fixture and lookup require business checks')
    params = bind(recipe['params'], fixture.get('params', {}))
    identity = json.dumps([reader.environment, str(Path.cwd()), run_id, requirement_id, fixture['template']])
    key = 'auto-smoke-' + hashlib.sha256(identity.encode()).hexdigest()[:32]
    lookup = substitute(recipe['lookup'], dict(params, fixture_key=key))
    if 'request' not in lookup:
        raise ValueError('fixture requires a read-only lookup by idempotency key')

    def find():
        rows, state = source_rows(lookup, recipe['origin'])
        if state != 'ok':
            return 'fixture_lookup_failed'
        matches_key = [row for row in rows if field(row, recipe['lookup_key']) == key]
        if len(matches_key) > 1 or len(matches_key) != len(rows):
            return 'fixture_lookup_ambiguous'
        return 'prepared' if matches_key else 'absent'

    before = find()
    if before != 'absent':
        return {'state': before, 'key': key}
    request = dict(recipe['request'], method='POST', body=substitute(recipe['request']['body'], params))
    response, error = request_json(request, recipe['origin'], fixture_key=key)
    if error == 'auth_required':
        return {'state': error, 'key': key}
    if not error and not all(matches(response, check) for check in recipe['success']):
        return {'state': 'fixture_rejected', 'key': key}
    return {'state': 'prepared' if find() == 'prepared' else 'fixture_outcome_unknown', 'key': key}


def evaluate(spec):
    data = {}
    database_actions = {}
    pending_database_actions = {}
    origin = spec.get('origin', '')
    if 'environment' in spec:
        from db_provider import DatabaseError, Reader
        context = Reader(spec['environment'])
    else:
        context = nullcontext()
    with context as reader:
        def read(source):
            if 'db' not in source:
                return source_rows(source, origin)
            if reader is None:
                return [], 'database_environment_required'
            try:
                rows, more = reader.query(source['db'])
                return rows, 'lookup_truncated' if more else 'ok'
            except DatabaseError as error:
                state = str(error)
                if state in DATABASE_ACTIONS:
                    name = source['db']['connection']
                    if name not in pending_database_actions:
                        pending_database_actions[name] = state
                return [], state
            except (KeyError, TypeError, ValueError, AttributeError):
                return [], 'invalid_database_config'

        for key, requirement in spec['requirements'].items():
            pending_database_actions.clear()
            result = evaluate_requirement(requirement, origin, read)
            if (result['state'] == 'not_found' and requirement.get('fixture') and reader is not None
                    and spec.get('prepare_missing') is True):
                probes = {attempt['id'] for attempt in result['attempts'] if attempt['state'] == 'ok'}
                try:
                    fixture = prepare_fixture(reader, requirement['fixture'], spec.get('run_id'), key, probes)
                except DatabaseError as error:
                    fixture = {'state': str(error)}
                except (KeyError, TypeError, ValueError, AttributeError):
                    fixture = {'state': 'invalid_fixture_config'}
                if fixture['state'] in ('prepared', 'fixture_outcome_unknown'):
                    refreshed = evaluate_requirement(requirement, origin, read)
                    # A fresh candidate alone does not prove that this preparation created it.
                    refreshed['attempts'] = result['attempts'] + refreshed['attempts']
                    result = refreshed
                result['fixture'] = fixture
                if result['state'] == 'not_found' and fixture['state'] == 'fixture_outcome_unknown':
                    result['state'] = 'lookup_incomplete'
            data[key] = result
            if result['state'] != 'ready':
                for name, state in pending_database_actions.items():
                    database_actions.setdefault((name, state), []).append(key)
    cases = {}
    for case, dependencies in spec['cases'].items():
        blocked = [key for key in dependencies if data[key]['state'] != 'ready']
        cases[case] = {'state': 'blocked' if blocked else 'ready', 'missing': blocked}
    result = {'requirements': data, 'cases': cases}
    if database_actions:
        result['database_actions'] = [
            {'environment': spec['environment'], 'connection': name, 'state': state,
             'action': DATABASE_ACTIONS[state], 'requirements': affected}
            for (name, state), affected in database_actions.items()
        ]
    return result


if __name__ == '__main__':
    try:
        spec = json.loads(Path(sys.argv[1]).read_text())
        if "profile" in spec:
            from smoke_memory import prioritize, remember_sources
            prioritize(spec)
        result = evaluate(spec)
        if "profile" in spec:
            remember_sources(spec, result["requirements"])
        print(json.dumps(result, ensure_ascii=False))
        sys.exit(2 if any(case['state'] == 'blocked' for case in result['cases'].values()) else 0)
    except (IndexError, KeyError, TypeError, ValueError, OSError, AttributeError):
        sys.stderr.write('数据预检配置无效，请核对数据来源、条件及用例依赖。\n')
        sys.exit(1)
