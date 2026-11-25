import { inspectFields, validatePlan } from './contract.mjs';
import { pageStep } from './page.mjs';
const delay = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const limit = 256 * 1024;
function json(text) {
  if (typeof text !== 'string' || text.length > limit) return undefined;
  try {
    return JSON.parse(text);
  } catch {
    return undefined;
  }
}
export async function capture(tabId, scope, plan, signal, ready) {
  validatePlan(plan, scope);
  const target = { tabId };
  const command = (method, params = {}) => chrome.debugger.sendCommand(target, method, params);
  const page = async (op, spec) => {
    const [entry] = await chrome.scripting.executeScript({
      target,
      func: pageStep,
      args: [scope.pageOrigin, op, spec],
    });
    return entry?.result === true;
  };
  const marker = { kind: plan.buildKind || 'meta', expected: plan.build };
  const requests = [];
  const pending = new Map();
  const jobs = new Set();
  let actionIndex = 0;
  let frame,
    listening = false,
    attached = false,
    issue;
  let uiOK = false,
    buildOK = false;
  function onDetach(source) {
    if (source.tabId === tabId) issue = '调试连接中断';
  }
  function guard() {
    if (signal.aborted || issue) throw new Error(issue || '会话已结束');
  }
  async function finish(id, row, event) {
    if (event.encodedDataLength <= limit && row.jsonBody) {
      try {
        const body = await command('Network.getResponseBody', { requestId: id });
        const value = !body.base64Encoded ? json(body.body) : undefined;
        row.checks.push(...inspectFields(plan.checks, 'response', value, value !== undefined));
      } catch {
        row.checks.push(...inspectFields(plan.checks, 'response', undefined, false));
      }
    } else row.checks.push(...inspectFields(plan.checks, 'response', undefined, false));
    row.complete = true;
  }
  function onEvent(source, method, p) {
    if (source.tabId !== tabId || source.sessionId || !listening) return;
    if (method === 'Page.frameNavigated' && !p.frame.parentId) {
      issue = '操作期间主页面重新导航，需重新采集';
      return;
    }
    const id = p.requestId;
    if (method === 'Network.requestWillBeSent') {
      const previous = pending.get(id);
      if (previous) {
        previous.redirected = true;
        pending.delete(id);
      }
      if (p.frameId !== frame || !['Fetch', 'XHR'].includes(p.type)) return;
      const url = new URL(p.request.url);
      if (
        url.origin !== scope.apiOrigin ||
        url.pathname !== plan.path ||
        p.request.method !== plan.method
      )
        return;
      if (requests.length >= 50) {
        issue = '候选请求过多';
        return;
      }
      const query = Object.create(null);
      for (const c of plan.checks.filter((c) => c.in === 'query')) {
        const values = url.searchParams.getAll(c.field);
        if (values.length) query[c.field] = values.length === 1 ? values[0] : values;
      }
      const data = json(p.request.postData);
      const checks = [
        ...inspectFields(plan.checks, 'query', query),
        ...inspectFields(
          plan.checks,
          'request',
          data,
          !p.request.hasPostData || data !== undefined,
        ),
      ];
      const row = { id, actionIndex, checks, status: null, cached: false, complete: false };
      requests.push(row);
      pending.set(id, row);
      return;
    }
    const row = pending.get(id);
    if (!row) return;
    if (method === 'Network.requestServedFromCache') row.cached = true;
    if (method === 'Network.responseReceived') {
      row.status = p.response.status;
      row.cached ||= !!(
        p.response.fromDiskCache ||
        p.response.fromServiceWorker ||
        p.response.fromPrefetchCache
      );
      row.jsonBody = /(?:\/|\+)json\b/i.test(p.response.mimeType);
    }
    if (method === 'Network.loadingFailed') {
      row.failed = true;
      pending.delete(id);
    }
    if (method === 'Network.loadingFinished') {
      pending.delete(id);
      const job = finish(id, row, p);
      jobs.add(job);
      job.finally(() => jobs.delete(job));
    }
  }
  try {
    guard();
    await chrome.debugger.attach(target, '1.3');
    attached = true;
    chrome.debugger.onEvent.addListener(onEvent);
    chrome.debugger.onDetach.addListener(onDetach);
    await command('Page.enable');
    if (plan.reload) {
      // Reload only the paired origin. Wait for the new document, even when its build ID is unchanged.
      if (new URL((await chrome.tabs.get(tabId)).url).origin !== scope.pageOrigin)
        throw new Error('页面来源已变更');
      let navigated = false;
      const loaded = (source, method) => {
        if (source.tabId === tabId && method === 'Page.loadEventFired') navigated = true;
      };
      chrome.debugger.onEvent.addListener(loaded);
      try {
        await chrome.tabs.reload(tabId);
        const deadline = Date.now() + 10000;
        while (!navigated && Date.now() < deadline) {
          guard();
          await delay(50);
        }
        if (!navigated) throw new Error('页面刷新超时');
      } finally {
        chrome.debugger.onEvent.removeListener(loaded);
      }
    }
    frame = (await command('Page.getFrameTree')).frameTree.frame.id;
    await command('Network.enable', {
      maxPostDataSize: limit,
      maxResourceBufferSize: limit,
      maxTotalBufferSize: limit * 4,
    });
    buildOK = await page('build', marker);
    if (!buildOK && scope.env !== 'production') throw new Error('页面构建标识不符或缺失');
    guard();
    listening = true;
    ready();
    for (const action of plan.actions) {
      actionIndex++;
      guard();
      if (!(await page(action.kind, action))) throw new Error('页面动作未完成');
    }
    // Keep the full observation window to detect delayed retries and polling.
    const end = Date.now() + plan.windowMs;
    while (Date.now() < end) {
      guard();
      await delay(Math.min(100, end - Date.now()));
    }
    guard();
    listening = false;
    await Promise.all(jobs);
    uiOK = await page('assert', plan.ui);
    buildOK = (await page('build', marker)) && buildOK;
    guard();
  } catch (error) {
    issue ||= signal.aborted
      ? '会话已结束'
      : String(error.message).includes('构建标识')
        ? '页面构建标识不符或缺失'
        : '采集中断，请检查连接、页面元素与当前标签页';
  } finally {
    listening = false;
    chrome.debugger.onEvent.removeListener(onEvent);
    chrome.debugger.onDetach.removeListener(onDetach);
    if (attached) await chrome.debugger.detach(target).catch(() => {});
  }
  return { requests, buildOK, uiOK, ...(issue ? { error: issue } : {}) };
}
