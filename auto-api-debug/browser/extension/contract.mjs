const record = (value) => value !== null && typeof value === 'object' && !Array.isArray(value);
const text = (value, max = 200) =>
  typeof value === 'string' && value.length > 0 && value.length <= max;
function requireValue(condition, message) {
  if (!condition) throw new Error(message);
}
function origin(value) {
  const url = new URL(value);
  requireValue(
    ['http:', 'https:'].includes(url.protocol) && url.origin === value,
    '需要精确的 HTTP(S) origin',
  );
}
const pathRule = /^\/(?:[A-Za-z0-9_.~-]+\/?)*$/;
export function validateScope(scope) {
  requireValue(
    record(scope) && ['development', 'test', 'production'].includes(scope.env),
    '环境无效',
  );
  origin(scope.pageOrigin);
  origin(scope.apiOrigin);
  requireValue(
    Array.isArray(scope.endpoints) && scope.endpoints.length > 0 && scope.endpoints.length <= 50,
    '需要 1–50 个接口',
  );
  for (const api of scope.endpoints) {
    requireValue(
      ['GET', 'POST', 'PUT', 'PATCH', 'DELETE'].includes(api.method) &&
        pathRule.test(api.path) &&
        new URL(api.path, scope.apiOrigin).pathname === api.path,
      '需要确切的方法和接口路径',
    );
  }
  return scope;
}
const field = /^[A-Za-z_][A-Za-z0-9_-]*(?:\.(?:[A-Za-z_][A-Za-z0-9_-]*|0))*$/;
const sensitive =
  /password|passwd|secret|token|cookie|authorization|credential|sessionid|privatekey/i;
export function validatePlan(plan, scope) {
  validateScope(scope);
  requireValue(
    record(plan) && text(plan.scenario) && text(plan.source) && text(plan.build),
    '缺少 scenario、source 或 build',
  );
  requireValue(
    plan.buildKind === undefined || ['meta', 'script'].includes(plan.buildKind),
    '构建证据类型无效',
  );
  if (plan.buildKind === 'script')
    requireValue(
      /^https?:\/\//.test(plan.build) && new URL(plan.build).href === plan.build,
      '需要构建产物的完整 URL',
    );
  requireValue(
    scope.endpoints.some((api) => api.path === plan.path && api.method === plan.method),
    '接口超出会话范围',
  );
  requireValue(
    Number.isInteger(plan.windowMs) && plan.windowMs >= 500 && plan.windowMs <= 60000,
    'windowMs 应为 500–60000',
  );
  requireValue(Array.isArray(plan.actions) && plan.actions.length <= 12, 'actions 无效');
  requireValue(scope.env !== 'production' || plan.actions.length === 0, '生产会话仅支持人工操作');
  requireValue(
    plan.reload === undefined ||
      (typeof plan.reload === 'boolean' && !(plan.reload && scope.env === 'production')),
    '生产会话禁止自动刷新',
  );
  for (const action of plan.actions) {
    requireValue(
      record(action) && ['fill', 'click'].includes(action.kind) && text(action.selector, 300),
      '动作无效',
    );
    if (action.kind === 'fill') requireValue(text(action.value, 200), 'fill 需要测试值');
  }
  requireValue(
    record(plan.ui) && text(plan.ui.selector, 300) && text(plan.ui.text),
    '需要 UI 断言 selector 和 text',
  );
  requireValue(
    Array.isArray(plan.checks) && plan.checks.length > 0 && plan.checks.length <= 40,
    '需要 1–40 个字段断言',
  );
  for (const c of plan.checks) {
    requireValue(
      record(c) &&
        ['query', 'request', 'response'].includes(c.in) &&
        text(c.field) &&
        field.test(c.field) &&
        !sensitive.test(c.field),
      '字段路径或来源无效',
    );
    requireValue(
      ['string', 'number', 'boolean', 'object', 'array', 'null'].includes(c.type),
      '字段类型无效',
    );
    if (Object.hasOwn(c, 'equals'))
      requireValue(
        ['string', 'number', 'boolean'].includes(typeof c.equals) || c.equals === null,
        'equals 仅支持标量',
      );
    if (c.publicValues !== undefined)
      requireValue(
        scope.env !== 'production' &&
          Array.isArray(c.publicValues) &&
          c.publicValues.length <= 16 &&
          c.publicValues.every(
            (v) =>
              (typeof v === 'string' && v.length <= 64) || ['number', 'boolean'].includes(typeof v),
          ),
        'publicValues 仅限测试用的公开枚举',
      );
    if (c.match)
      requireValue(
        c.in !== 'response' && Object.hasOwn(c, 'equals'),
        '动作关联条件必须使用请求侧 equals',
      );
  }
  return plan;
}
export function inspectFields(checks, source, data, available = true) {
  return checks
    .filter((c) => c.in === source)
    .map((c) => {
      let value = data;
      let observable = available;
      for (const key of c.field.split('.')) {
        if (Array.isArray(value) && key === '0' && value.length === 0) observable = false;
        value = value != null && Object.hasOwn(Object(value), key) ? value[key] : undefined;
      }
      const actual = !observable
        ? 'unknown'
        : value === undefined
          ? 'missing'
          : value === null
            ? 'null'
            : Array.isArray(value)
              ? 'array'
              : typeof value;
      const equal = !Object.hasOwn(c, 'equals') || value === c.equals;
      return {
        in: source,
        field: c.field,
        expected: c.type,
        actual,
        ok: observable ? actual === c.type && equal : null,
        match: !!c.match,
        ...(available && c.publicValues?.includes(value) ? { value } : {}),
      };
    });
}
export function assess(result) {
  if (result.error) return ['证据不足', result.error];
  const candidates = result.requests.filter((r) =>
    r.checks.filter((c) => c.match).every((c) => c.ok !== false),
  );
  if (!result.requests.length) return ['未触发', '观察窗口内未看到目标接口'];
  if (candidates.length !== 1) return ['证据不足', `可关联的请求数为 ${candidates.length}，期望 1`];
  if (!result.buildOK) return ['证据不足', '当前页面构建没有得到验证'];
  const r = candidates[0];
  if (r.checks.some((c) => c.match && c.ok !== true)) return ['证据不足', '关联字段不可读取'];
  if (r.cached || r.redirected) return ['证据不足', '响应经过缓存、Service Worker 或重定向'];
  if (r.failed) return ['失败', '浏览器报告传输失败'];
  if (r.status && (r.status < 200 || r.status >= 300)) return ['失败', `HTTP ${r.status}`];
  if (r.checks.some((c) => c.ok === false)) return ['失败', '请求或响应与契约断言不符'];
  if (!r.complete || !r.status || r.checks.some((c) => c.ok === null))
    return ['证据不足', '请求未完成或断言数据不可读取'];
  if (!r.checks.some((c) => c.in === 'response')) return ['证据不足', '缺少响应契约断言'];
  return result.uiOK
    ? ['通过', '请求、响应、构建和页面断言均已验证']
    : ['失败', '接口契约匹配，页面断言未通过'];
}
