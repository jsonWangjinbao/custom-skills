import { realpathSync } from 'node:fs';
import { createServer } from 'node:net';
import { randomUUID } from 'node:crypto';
import { privateDir, socketPath, send, receive } from './ipc.mjs';
import { validateScope, validatePlan } from './extension/contract.mjs';
export function serve(scope) {
  validateScope(scope);
  privateDir();
  const workspace = realpathSync(process.cwd());
  let browser,
    bound = false,
    current;
  function finish(result) {
    if (!current) return;
    const { client, id, timer } = current;
    clearTimeout(timer);
    current = undefined;
    if (!client.destroyed) {
      send(client, {
        kind: 'result',
        id,
        result: {
          ...result,
          workspace,
          env: scope.env,
          pageOrigin: scope.pageOrigin,
          apiOrigin: scope.apiOrigin,
        },
      });
      client.end();
    }
  }
  function interrupt(reason) {
    finish({ error: reason, requests: [], buildOK: false, uiOK: false });
  }
  const server = createServer((socket) => {
    let role;
    socket.on('error', () => {});
    const reject = (message) => {
      send(socket, { kind: 'error', message });
      socket.end();
    };
    receive(socket, (msg) => {
      if (!role && msg.kind === 'extension') {
        if (browser || msg.version !== 1 || msg.origin !== scope.pageOrigin)
          return reject('已有绑定或页面来源不匹配');
        browser = socket;
        role = 'extension';
        send(socket, { kind: 'offer', scope });
        return;
      }
      if (role === 'extension' && socket === browser) {
        if (msg.kind === 'bound') bound = true;
        if (current && msg.id === current.id) {
          if (msg.kind === 'ready') send(current.client, { kind: 'ready' });
          if (msg.kind === 'result') finish(msg.result);
        }
        return;
      }
      if (role || msg.kind !== 'run') return reject('未知指令');
      role = 'client';
      if (msg.workspace !== workspace) return reject('请在启动会话的业务仓库运行 CLI');
      if (!bound || !browser) return reject('请在目标页面打开插件并绑定本次会话');
      if (current) return reject('已有场景运行中');
      try {
        validatePlan(msg.plan, scope);
      } catch (e) {
        return reject(e.message);
      }
      const id = randomUUID();
      current = {
        client: socket,
        id,
        timer: setTimeout(() => {
          interrupt('浏览器执行超时');
          browser?.destroy();
        }, msg.plan.windowMs + 30000),
      };
      send(browser, { kind: 'run', id, plan: msg.plan });
    });
    socket.on('close', () => {
      if (socket === browser) {
        browser = undefined;
        bound = false;
        interrupt('浏览器连接中断');
      }
      if (current?.client === socket) {
        interrupt('调用方已断开');
        browser?.destroy();
      }
    });
  });
  server.on('error', (e) => {
    console.error(e.code === 'EADDRINUSE' ? '本机已有会话或遗留 socket，详见使用说明' : e.message);
    process.exitCode = 1;
  });
  server.listen(socketPath, () => console.log(`等待插件绑定 ${scope.pageOrigin}（${scope.env}）`));
  const stop = () => {
    interrupt('会话已关闭');
    browser?.destroy();
    server.close();
  };
  process.once('SIGINT', stop);
  process.once('SIGTERM', stop);
  return server;
}
