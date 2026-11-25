import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { PassThrough } from 'node:stream';
import { validateScope, validatePlan, inspectFields, assess } from '../extension/contract.mjs';
import { send, receive } from '../ipc.mjs';
const verdict = (result) => assess(result)[0];
const example = (name) =>
  JSON.parse(readFileSync(new URL(`../example/${name}.json`, import.meta.url)));
const scope = example('scope'),
  plan = example('query');
const req = { id: '1', status: 200, complete: true, checks: [{ in: 'response', ok: true }] };
const result = (requests = [req]) => ({ requests, buildOK: true, uiOK: true });
test('仅接收当前范围内接口与生产人工动作', () => {
  validatePlan(plan, scope);
  assert.throws(() => validateScope({ ...scope, apiOrigin: 'https://example.org/path' }));
  assert.throws(() => validatePlan({ ...plan, path: '/other' }, scope));
  const prod = { ...scope, env: 'production' };
  assert.throws(() => validatePlan(plan, prod), /人工操作/);
  const observe = { ...plan, actions: [], checks: plan.checks.filter((c) => !c.publicValues) };
  validatePlan(observe, prod);
  assert.throws(() => validatePlan({ ...observe, reload: true }, prod));
  assert.throws(() => validatePlan({ ...plan, actions: [] }, prod), /公开枚举/);
});
test('字段证据排除未声明字段、凭据及未列举值', () => {
  const checks = [
    { in: 'response', field: 'code', type: 'number', equals: 0, publicValues: [0, 4001] },
  ];
  const data = { code: 987654321, password: 'PRIVATE', email: 'PRIVATE' };
  const evidence = inspectFields(checks, 'response', data);
  assert.equal(evidence[0].ok, false);
  assert.doesNotMatch(JSON.stringify(evidence), /PRIVATE|email|password|987654321/);
  assert.equal(inspectFields(checks, 'response', { code: 4001 })[0].value, 4001);
  assert.throws(() =>
    validatePlan(
      { ...plan, checks: [{ in: 'query', field: 'accessToken', type: 'string' }] },
      scope,
    ),
  );
});
test('空数组、缺正文及未触发的场景独立判定', () => {
  const c = [{ in: 'response', field: 'data.0.id', type: 'string' }];
  for (const checks of [
    inspectFields(c, 'response', { data: [] }),
    inspectFields(c, 'response', undefined, false),
  ])
    assert.equal(verdict(result([{ ...req, checks }])), '证据不足');
  assert.equal(verdict(result([])), '未触发');
  assert.equal(verdict({ ...result(), error: '断开' }), '证据不足');
});
test('多个候选按请求断言匹配；重复命中保留歧义', () => {
  const candidate = (ok) => ({ ...req, checks: [...req.checks, { match: true, ok }] });
  assert.equal(verdict(result([candidate(true), candidate(false)])), '通过');
  assert.equal(verdict(result([candidate(true), candidate(true)])), '证据不足');
  assert.equal(verdict(result([candidate(null)])), '证据不足');
});
test('缓存、旧构建、传输失败和渲染失败', () => {
  assert.equal(verdict(result([{ ...req, cached: true }])), '证据不足');
  assert.equal(verdict({ ...result(), buildOK: false }), '证据不足');
  assert.equal(verdict(result([{ ...req, failed: true }])), '失败');
  assert.equal(verdict({ ...result(), uiOK: false }), '失败');
});
test('Native Messaging 支持拆包和连续帧', async () => {
  const sink = new PassThrough();
  const chunks = [];
  sink.on('data', (c) => chunks.push(c));
  send(sink, { v: '中文' });
  send(sink, { v: '再次' });
  const bytes = Buffer.concat(chunks),
    out = [];
  const wire = new PassThrough();
  receive(wire, (msg) => out.push(msg));
  wire.write(bytes.subarray(0, 3));
  wire.end(bytes.subarray(3));
  assert.deepEqual(out, [{ v: '中文' }, { v: '再次' }]);
});
