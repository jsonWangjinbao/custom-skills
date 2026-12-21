import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


script = Path(__file__).resolve().parents[1] / 'scripts/data-preflight.py'
sys.path.insert(0, str(script.parent))
import db_provider
spec = importlib.util.spec_from_file_location('data_preflight', script)
preflight = importlib.util.module_from_spec(spec)
spec.loader.exec_module(preflight)


class PreflightTests(unittest.TestCase):
    def test_missing_database_prompts_only_if_no_fallback_supplies_data(self):
        database = {'id': 'db', 'db': {'connection': 'reader'}}
        file_source = {'id': 'api', 'file': 'results.json'}
        requirement = {'sources': [database, file_source], 'conditions': [], 'select': {'id': ['id']}}
        plan = {'environment': 'test', 'requirements': {'one': requirement, 'two': requirement},
                'cases': {'dependent': ['one', 'two'], 'independent': []}}
        with patch.object(db_provider.Reader, 'query', side_effect=db_provider.DatabaseError('database_not_configured')):
            with patch.object(preflight, 'source_rows', return_value=([{'id': 'current'}], 'ok')):
                self.assertNotIn('database_actions', preflight.evaluate(plan))
            with patch.object(preflight, 'source_rows', return_value=([], 'ok')):
                result = preflight.evaluate(plan)
        self.assertEqual(result['database_actions'], [{
            'environment': 'test', 'connection': 'reader', 'state': 'database_not_configured',
            'action': 'provide_connection', 'requirements': ['one', 'two'],
        }])
        self.assertEqual(result['cases']['independent']['state'], 'ready')
        with patch.object(db_provider.Reader, 'query', side_effect=db_provider.DatabaseError('database_unreachable')), \
                patch.object(preflight, 'source_rows', return_value=([], 'ok')):
            self.assertEqual(preflight.evaluate(plan)['database_actions'][0]['action'], 'verify_network_or_endpoint')
        with patch.object(db_provider.Reader, 'query', side_effect=db_provider.DatabaseError('database_template_missing')), \
                patch.object(preflight, 'source_rows', return_value=([], 'ok')):
            self.assertNotIn('database_actions', preflight.evaluate(plan))

    def test_configure_checks_before_atomic_save_and_preserves_registered_queries(self):
        with tempfile.TemporaryDirectory() as temp:
            file = Path(temp) / 'db.json'
            spec = {'environment': 'test', 'connection': 'reader', 'settings': {
                'host': 'test.invalid', 'user': 'qa', 'database': 'orders', 'password_env': 'SMOKE_TEST_PASSWORD',
            }}
            with patch.dict(preflight.os.environ, {'AUTO_SMOKE_DB_CONFIG': str(file),
                                                 'SMOKE_TEST_PASSWORD': 'value-not-for-config'}), \
                    patch.object(db_provider, 'driver'), patch.object(db_provider, 'probe') as probe:
                probe.side_effect = db_provider.DatabaseError('database_auth_required')
                with self.assertRaisesRegex(db_provider.DatabaseError, 'database_auth_required'):
                    db_provider.configure(spec)
                self.assertFalse(file.exists())
                probe.side_effect = None
                self.assertEqual(db_provider.configure(spec)['state'], 'configured')
                self.assertEqual(file.stat().st_mode & 0o777, 0o600)
                config = db_provider.load_config('test')
                self.assertEqual(db_provider.secret(config['connections']['reader']), 'value-not-for-config')
                self.assertNotIn('value-not-for-config', file.read_text())
                config['queries']['orders.v1'] = {'connection': 'reader'}
                file.write_text(json.dumps(config))
                original = file.read_bytes()
                spec['settings']['host'] = 'new.invalid'
                probe.side_effect = db_provider.DatabaseError('database_auth_required')
                with self.assertRaisesRegex(db_provider.DatabaseError, 'database_auth_required'):
                    db_provider.configure(spec)
                self.assertEqual(file.read_bytes(), original)
                probe.side_effect = None
                db_provider.configure(spec)
                current = db_provider.load_config('test')
                self.assertEqual(current['connections']['reader']['host'], 'new.invalid')
                self.assertEqual(current['queries'], config['queries'])

    def test_interactive_password_validation_cleans_only_new_keychain_entry(self):
        with tempfile.TemporaryDirectory() as temp:
            file = Path(temp) / 'db.json'
            spec = {'environment': 'test', 'connection': 'reader', 'settings': {
                'host': 'test.invalid', 'user': 'qa', 'database': 'orders',
            }}
            with patch.dict(preflight.os.environ, {'AUTO_SMOKE_DB_CONFIG': str(file)}), \
                    patch.object(db_provider.sys, 'platform', 'darwin'), \
                    patch.object(db_provider.sys.stdin, 'isatty', return_value=True), \
                    patch.object(db_provider, 'driver'), patch.object(db_provider.subprocess, 'run') as security, \
                    patch.object(db_provider, 'probe', side_effect=db_provider.DatabaseError('database_auth_required')):
                with self.assertRaisesRegex(db_provider.DatabaseError, 'database_auth_required'):
                    db_provider.configure(spec)
            added, removed = [call.args[0] for call in security.call_args_list]
            self.assertEqual(added[:2], ['security', 'add-generic-password'])
            self.assertEqual(removed[:2], ['security', 'delete-generic-password'])
            self.assertEqual(added[2:-1], removed[2:])
            self.assertEqual(added[-1], '-w')
            self.assertFalse(file.exists())

    def test_database_truncation_or_failure_blocks_only_dependent_cases(self):
        source = {'id': 'recent', 'db': {'connection': 'test', 'template': 'orders'}}
        requirement = {'sources': [source], 'conditions': [{'path': ['ready'], 'op': 'eq', 'value': True}],
                       'select': {'id': ['id']}}
        plan = {'environment': 'test', 'requirements': {'orders': requirement},
                'cases': {'dependent': ['orders'], 'independent': []}}
        with patch.object(db_provider.Reader, 'query', return_value=([{'id': '123', 'ready': False}], True)):
            result = preflight.evaluate(plan)
        self.assertEqual(result['requirements']['orders']['attempts'][0]['state'], 'lookup_truncated')
        self.assertEqual(result['requirements']['orders']['state'], 'lookup_incomplete')
        self.assertEqual(result['cases']['dependent']['state'], 'blocked')
        self.assertEqual(result['cases']['independent']['state'], 'ready')
        with patch.object(db_provider.Reader, 'query', side_effect=db_provider.DatabaseError('database_unreachable')):
            self.assertEqual(preflight.evaluate(plan)['requirements']['orders']['state'], 'lookup_incomplete')

    def test_database_rejects_other_project_or_out_of_scope_params_before_connection(self):
        with tempfile.TemporaryDirectory() as temp:
            file = Path(temp) / 'db.json'
            file.write_text(json.dumps({'environment': 'test', 'project': str(Path(temp))}))
            file.chmod(0o600)
            with patch.dict(preflight.os.environ, {'AUTO_SMOKE_DB_CONFIG': str(file)}):
                with self.assertRaisesRegex(db_provider.DatabaseError, 'environment_mismatch'):
                    db_provider.load_config('test')
        with self.assertRaisesRegex(db_provider.DatabaseError, 'database_scope_mismatch'):
            db_provider.bind({'company': {'type': 'integer', 'allowed': [1]}}, {'company': 2})

    def test_fixture_lookup_recovers_unknown_outcome_without_recreating(self):
        recipe = {
            'probe_source': 'orders', 'idempotent': True, 'params': {},
            'origin': 'https://test.example', 'lookup_key': ['run_key'],
            'request': {'path': '/fixtures/create', 'body': {}},
            'success': [{'path': ['code'], 'op': 'eq', 'value': 0}],
            'lookup': {'request': {'path': '/fixtures/query', 'query': {'key': {'$input': 'fixture_key'}},
                                    'read_only': True},
                       'success': [{'path': ['code'], 'op': 'eq', 'value': 0}], 'records_path': ['items']},
        }
        created = []

        def lookup(source, origin):
            key = source['request']['query']['key']
            return ([{'run_key': key}] if key in created else [], 'ok')

        def create(request, origin, *, fixture_key):
            created.append(fixture_key)
            return None, 'query_error'

        reader = db_provider.Reader('test')
        reader.config = {'fixtures': {'order.v1': recipe}}
        fixture = {'template': 'order.v1'}
        with patch.object(preflight, 'source_rows', side_effect=lookup), \
                patch.object(preflight, 'request_json', side_effect=create):
            self.assertEqual(preflight.prepare_fixture(reader, fixture, 'run1', 'order', {'wrong'})['state'],
                             'fixture_preconditions_missing')
            first = preflight.prepare_fixture(reader, fixture, 'run1', 'order', {'orders'})
            self.assertEqual(first['state'], 'prepared')
            self.assertEqual(preflight.prepare_fixture(reader, fixture, 'run1', 'order', {'orders'}), first)
        self.assertEqual(len(created), 1)

    def test_only_blocks_cases_dependent_on_missing_data(self):
        requirement = {
            'sources': [{'id': 'search', 'records_path': ['items'], 'file': ''}],
            'conditions': [{'path': ['state'], 'op': 'eq', 'value': 'ready'}],
            'select': {'id': ['id']},
        }
        plan = {'requirements': {'item': requirement}, 'cases': {'dependent': ['item'], 'independent': []}}
        with tempfile.TemporaryDirectory() as temp:
            response = Path(temp) / 'list.json'
            requirement['sources'][0]['file'] = str(response)
            response.write_text(json.dumps({'items': [{'id': 'one', 'state': 'other'}]}))
            result = preflight.evaluate(plan)
            self.assertEqual(result['requirements']['item']['state'], 'not_found')
            self.assertEqual(result['cases']['dependent']['state'], 'blocked')
            self.assertEqual(result['cases']['independent']['state'], 'ready')
            response.write_text(json.dumps({'items': [{'id': 'two', 'state': 'ready', 'extra': 'ignored'}]}))
            result = preflight.evaluate(plan)
            self.assertEqual(result['requirements']['item']['record'], {'id': 'two'})
            self.assertEqual(result['cases']['dependent']['state'], 'ready')

    def test_pagespy_excludes_unmatched_and_unverified_responses(self):
        with tempfile.TemporaryDirectory() as temp:
            response = Path(temp) / 'network.json'
            source = {'file': str(response), 'pagespy_check': 'success-code'}
            payload = {'state': 'finished', 'matchedRequests': [2], 'requests': [
                {'sequence': 1, 'preflightRows': [{'id': 'unrelated'}]},
                {'sequence': 2, 'preflightRows': [{'id': 'current'}],
                 'status': 200, 'checks': {'success-code': 'match'}},
            ]}
            response.write_text(json.dumps(payload))
            self.assertEqual(preflight.source_rows(source, ''), ([{'id': 'current'}], 'ok'))
            payload['state'] = 'incomplete'
            response.write_text(json.dumps(payload))
            self.assertEqual(preflight.source_rows(source, ''), ([], 'evidence_unavailable'))

    def test_requires_read_only_origin_and_available_credentials(self):
        request = {'path': '/orders/query', 'method': 'POST', 'read_only': True,
                   'headers_env': {'Authorization': 'SMOKE_PREFLIGHT_TEST_AUTH'}}
        with patch.dict(preflight.os.environ, {'SMOKE_PREFLIGHT_TEST_AUTH': ''}):
            self.assertEqual(preflight.request_json(request, 'https://test.example'), (None, 'auth_required'))
        with self.assertRaises(ValueError):
            preflight.request_json(dict(request, path='//another.example'), 'https://test.example')
        with self.assertRaises(ValueError):
            preflight.request_json(dict(request, read_only=False), 'https://test.example')

    def test_linked_prefers_reverse_and_checks_the_whole_tuple(self):
        reverse = {'id': 'reverse'}
        forward = {'id': 'forward'}
        options = {'id': 'options', 'request': {'body': {'warehouse': {'$input': 'warehouse'},
                                                       'dates': [{'$input': 'date'}]}}}
        req = {'conditions': [], 'select': {'warehouse': ['warehouse'], 'date': ['date']}, 'sources': [forward],
               'linked': {'inputs': ['warehouse', 'date'], 'reverse_sources': [reverse], 'query': options,
                          'option_conditions': [{'path': ['id'], 'op': 'nonempty'}]}}
        with patch.object(preflight, 'source_rows', side_effect=[
                ([{'warehouse': 'incomplete'}, {'warehouse': 'A', 'date': '2026-12-10'}], 'ok'),
                ([{'id': 'B'}], 'ok')]) as fetch:
            result = preflight.evaluate_linked(req, 'https://test.example')
            self.assertEqual((result['state'], result['strategy'], result['option_count']), ('ready', 'reverse', 1))
            self.assertEqual(fetch.call_args.args[0]['request']['body'], {'warehouse': 'A', 'dates': ['2026-12-10']})
            self.assertEqual(fetch.call_count, 2)

    def test_linked_empty_options_fall_back_and_missing_proof_is_local(self):
        req = {'conditions': [], 'select': {'id': ['id']}, 'sources': [{'id': 'forward'}],
               'linked': {'inputs': ['id'], 'reverse_sources': [{'id': 'reverse'}], 'max_probes': 2,
                          'observations': [{'inputs': {'id': 'a'}, 'source': {'id': 'verified-empty'}}]}}
        spec = {'requirements': {'link': req}, 'cases': {'dependent': ['link'], 'independent': []}}
        with patch.object(preflight, 'source_rows', side_effect=[
                ([{'id': 'a'}], 'ok'), ([], 'ok'), ([{'id': 'a'}, {'id': 'b'}], 'ok')]):
            result = preflight.evaluate(spec)
        self.assertEqual(result['requirements']['link']['state'], 'confirmation_required')
        self.assertEqual(result['requirements']['link']['candidate'], {'id': 'b'})
        self.assertEqual(result['cases']['dependent']['state'], 'blocked')
        self.assertEqual(result['cases']['independent']['state'], 'ready')

    def test_linked_stops_at_cap_and_keeps_empty_distinct_from_errors(self):
        req = {'conditions': [], 'select': {'id': ['id']}, 'sources': [{'id': 'forward'}],
               'linked': {'inputs': ['id'], 'max_probes': 1, 'query': {'id': 'options', 'request': {}}}}
        with patch.object(preflight, 'source_rows', side_effect=[([{'id': 'a'}, {'id': 'b'}], 'ok'), ([], 'ok')]):
            self.assertEqual(preflight.evaluate_linked(req, '')['reason'], 'probe_limit')
        with patch.object(preflight, 'source_rows', side_effect=[([{'id': 'a'}], 'ok'), ([], 'auth_required')]):
            self.assertEqual(preflight.evaluate_linked(req, '')['state'], 'lookup_incomplete')

    def test_linked_uses_latest_typed_inputs_and_only_current_option_fields(self):
        linked = {'inputs': ['warehouse'], 'observations': [
            {'inputs': {'warehouse': 1}, 'source': {'id': 'old'}},
            {'inputs': {'warehouse': 1}, 'source': {'id': 'current'}},
            {'inputs': {'warehouse': True}, 'source': {'id': 'different-type'}},
        ], 'option_conditions': [{'path': ['owner'], 'op': 'eq', 'value': {'$input': 'warehouse'}}],
            'option_select': {'number': ['number']}}
        req = {'sources': [{'id': 'orders'}], 'conditions': [], 'select': {'warehouse': ['warehouse']},
               'linked': linked}
        sources = [([{'warehouse': 1}], 'ok'), ([
            {'owner': 2, 'number': 'wrong'}, {'owner': 1, 'number': 'new', 'other': 'omit'}
        ], 'ok')]
        with patch.object(preflight, 'source_rows', side_effect=sources):
            result = preflight.evaluate_linked(req, '')
        self.assertEqual(result['attempts'][-1]['id'], 'current')
        self.assertEqual(result['option'], {'number': 'new'})
        self.assertEqual(result['option_count'], 1)
        with patch.object(preflight, 'source_rows', side_effect=[sources[0], ([{'owner': 1}], 'ok')]):
            self.assertEqual(preflight.evaluate_linked(req, '')['state'], 'lookup_incomplete')
