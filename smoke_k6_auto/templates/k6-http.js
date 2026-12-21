import http from 'k6/http';
import { check, sleep } from 'k6';

const c = JSON.parse(__ENV.SMOKE_CASE);
const authHeaders = JSON.parse(__ENV.SMOKE_HEADERS);
const thresholds = { checks: ['rate==1'], http_req_failed: ['rate==0'] };
if (c.p95_ms) thresholds.http_req_duration = ['p(95)<' + c.p95_ms];

export const options = {
  scenarios: { query: { executor: 'per-vu-iterations', vus: c.vus,
    iterations: c.iterations, maxDuration: '5m', gracefulStop: '10s' } },
  thresholds, summaryTrendStats: ['avg', 'min', 'max', 'p(95)', 'p(99)'],
  discardResponseBodies: false,
};

export default function () {
  const headers = { Accept: 'application/json', ...authHeaders };
  if (c.body) headers['Content-Type'] = 'application/json';
  const r = http.request(c.method, c.url, c.body ? JSON.stringify(c.body) : null,
    { headers, redirects: 0, timeout: '8s' });
  check(r, {
    'expected status': res => res.status === c.status,
    'business result': res => {
      try {
        const data = res.json();
        return Object.entries(c.expect).every(([path, value]) =>
          path.split('.').reduce((obj, key) => obj[key], data) === value);
      } catch (_) { return false; }
    },
  });
  sleep(1);
}

export function handleSummary(data) {
  const m = data.metrics;
  const requests = m.http_reqs?.values.count || 0;
  const complete = requests === c.vus * c.iterations &&
    m.iterations?.values.count === requests;
  const passed = complete && m.checks?.values.rate === 1 &&
    m.http_req_failed?.values.rate === 0 &&
    (!c.p95_ms || m.http_req_duration.values['p(95)'] < c.p95_ms);
  return { stdout: JSON.stringify({ passed, complete, requests, vus: c.vus,
    requests_per_second: m.http_reqs?.values.rate, failed_rate: m.http_req_failed?.values.rate, check_rate: m.checks?.values.rate,
    duration_ms: m.http_req_duration?.values, p95_limit_ms: c.p95_ms || null }) };
}
