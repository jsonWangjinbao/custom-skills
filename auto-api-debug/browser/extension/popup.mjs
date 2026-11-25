const info = document.getElementById('scope');
const button = document.getElementById('action');
async function send(kind) {
  button.hidden = true;
  try {
    const result = await chrome.runtime.sendMessage({ kind });
    if (result.error) throw new Error(result.error);
    if (result.closed) {
      info.textContent = '已解除绑定';
      return;
    }
    const s = result.scope;
    info.textContent = [
      result.bound ? '已绑定' : '请核对本次范围',
      s.env,
      s.pageOrigin,
      s.apiOrigin,
      ...s.endpoints.map((e) => `${e.method} ${e.path}`),
    ].join('\n');
    button.textContent = result.bound
      ? '结束绑定'
      : s.env === 'production'
        ? '绑定并只读观察'
        : '绑定并允许测试操作';
    button.onclick = () => send(result.bound ? 'stop' : 'bind');
    button.hidden = false;
  } catch (e) {
    info.textContent = e.message;
  }
}
send('offer');
