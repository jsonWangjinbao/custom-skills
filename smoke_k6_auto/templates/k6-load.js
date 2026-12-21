import http from 'k6/http';
import exec from 'k6/execution';
import { Counter, Rate, Trend } from 'k6/metrics';

const c = JSON.parse(__ENV.SMOKE_CASE);
const plan = JSON.parse(__ENV.SMOKE_LOAD);
const authHeaders = JSON.parse(__ENV.SMOKE_HEADERS);
const requests = new Counter('target_requests');
const errors = new Counter('target_errors');
const errorRate = new Rate('target_error_rate');
const expired = new Counter('target_auth_expired');
const latency = new Trend('target_duration', true);

const scenarios = {};
const thresholds = {};
for (const p of plan.phases) {
  scenarios[p.name] = { executor: 'constant-arrival-rate', rate: p.rate, timeUnit: '1s',
    duration: p.seconds + 's', startTime: p.start + 's', preAllocatedVUs: p.pre_vus,
    maxVUs: p.max_vus, gracefulStop: '10s' };
  const tag = `{scenario:${p.name}}`;
  const delay = p.start + p.warm + 's';
  for (const name of ['target_requests', 'target_errors', 'target_auth_expired', 'dropped_iterations'])
    thresholds[name + tag] = ['count>=0'];
  thresholds['target_error_rate' + tag] = p.stop_error_rate === null ? ['rate>=0'] :
    [{ threshold: `rate<=${p.stop_error_rate}`, abortOnFail: true, delayAbortEval: delay }];
  thresholds['target_duration' + tag] = p.stop_p95_ms === null ? ['max>=0'] :
    [{ threshold: `p(95)<${p.stop_p95_ms}`, abortOnFail: true, delayAbortEval: delay }];
}

export const options = { scenarios, thresholds, discardResponseBodies: false,
  summaryTrendStats: ['avg', 'min', 'max', 'p(95)', 'p(99)'] };

export default function () {
  const headers = { Accept: 'application/json', ...authHeaders };
  if (c.body) headers['Content-Type'] = 'application/json';
  const r = http.request(c.method, c.url, c.body ? JSON.stringify(c.body) : null,
    { headers, redirects: 0, timeout: '8s' });
  if (r.status === 401) {
    expired.add(1);
    exec.test.abort('AUTH_EXPIRED');
    return;
  }
  requests.add(1);
  latency.add(r.timings.duration);
  let ok = r.status === c.status;
  if (ok) {
    try {
      const data = r.json();
      ok = Object.entries(c.expect).every(([path, value]) =>
        path.split('.').reduce((obj, key) => obj[key], data) === value);
    } catch (_) { ok = false; }
  }
  if (!ok) errors.add(1);
  errorRate.add(!ok);
}

export function handleSummary(data) {
  const m = data.metrics;
  const values = key => m[key]?.values;
  const crossed = key => Object.values(m[key]?.thresholds || {}).some(t => t.ok === false);
  const phases = plan.phases.map(p => {
    const tag = `{scenario:${p.name}}`;
    return { name: p.name, requests: values('target_requests' + tag)?.count || 0,
      errors: values('target_errors' + tag)?.count || 0,
      auth_expired: values('target_auth_expired' + tag)?.count || 0,
      dropped: values('dropped_iterations' + tag)?.count || 0,
      duration_ms: (values('target_requests' + tag)?.count ? values('target_duration' + tag) : null) || null,
      threshold_crossed: crossed('target_error_rate' + tag) || crossed('target_duration' + tag) };
  });
  return { stdout: JSON.stringify({ elapsed_ms: data.state.testRunDurationMs, phases,
    auth_expired: values('target_auth_expired')?.count || 0 }) };
}
