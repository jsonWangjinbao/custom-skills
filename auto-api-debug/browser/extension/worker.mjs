import { capture } from './capture.mjs';
import { validateScope } from './contract.mjs';
let session;
function stop() {
  const old = session;
  session = undefined;
  old?.controller.abort();
  old?.port.disconnect();
}
chrome.tabs.onRemoved.addListener((id) => {
  if (session?.tabId === id) stop();
});
chrome.tabs.onUpdated.addListener((id, change) => {
  if (id === session?.tabId && change.url && new URL(change.url).origin !== session.origin) stop();
});
async function offer() {
  if (session?.bound) return { bound: true, scope: session.scope };
  stop();
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  const origin = new URL(tab.url).origin;
  const port = chrome.runtime.connectNative('org.customskills.api_debug');
  const s = { port, origin, tabId: tab.id, controller: new AbortController(), busy: false };
  session = s;
  return new Promise((resolve, reject) => {
    const timer = setTimeout(() => {
      if (s === session && !s.scope) stop();
      reject(new Error('本机会话未响应'));
    }, 5000);
    port.onDisconnect.addListener(() => {
      clearTimeout(timer);
      s.controller.abort();
      if (session === s) session = undefined;
      reject(new Error(chrome.runtime.lastError?.message || '本机会话已关闭'));
    });
    port.onMessage.addListener(async (msg) => {
      if (s !== session) return;
      if (msg.kind === 'error') {
        clearTimeout(timer);
        reject(new Error(msg.message));
        stop();
        return;
      }
      if (msg.kind === 'offer') {
        clearTimeout(timer);
        try {
          validateScope(msg.scope);
          if (msg.scope.pageOrigin !== origin) throw new Error('当前页面与会话来源不同');
          s.scope = msg.scope;
          resolve({ scope: s.scope });
        } catch (e) {
          reject(e);
          stop();
        }
      } else if (msg.kind === 'run' && s.bound && !s.busy) {
        s.busy = true;
        let result;
        try {
          result = await capture(s.tabId, s.scope, msg.plan, s.controller.signal, () =>
            port.postMessage({ kind: 'ready', id: msg.id }),
          );
        } catch {
          result = { error: '场景配置无效', requests: [], buildOK: false, uiOK: false };
        } finally {
          s.busy = false;
        }
        if (s === session) port.postMessage({ kind: 'result', id: msg.id, result });
      }
    });
    port.postMessage({ kind: 'extension', version: 1, origin });
  });
}
chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  if (sender.url !== chrome.runtime.getURL('popup.html')) return;
  (async () => {
    if (msg.kind === 'offer') return offer();
    if (msg.kind === 'stop') {
      stop();
      return { closed: true };
    }
    if (msg.kind === 'bind' && session?.scope) {
      const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
      if (tab.id !== session.tabId || new URL(tab.url).origin !== session.origin)
        throw new Error('标签页已切换');
      session.bound = true;
      session.port.postMessage({ kind: 'bound' });
      return { bound: true, scope: session.scope };
    }
    throw new Error('请重新打开插件');
  })().then(reply, (e) => reply({ error: e.message }));
  return true;
});
