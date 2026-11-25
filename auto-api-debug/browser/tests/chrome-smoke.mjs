// Optional real-browser test: node chrome-smoke.mjs /absolute/path/to/playwright-core/index.mjs
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { spawn } from 'node:child_process';
import { createHash } from 'node:crypto';
import { setTimeout as delay } from 'node:timers/promises';
import { demo } from '../example/demo.mjs';
import { install, extensionPath } from '../install.mjs';
import { serve } from '../server.mjs';
const { chromium } = await import(
  process.argv[2] ? pathToFileURL(path.resolve(process.argv[2])) : 'playwright-core'
);
const root = fileURLToPath(new URL('../', import.meta.url));
const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'custom-skills-api-smoke-'));
const read = (name) => JSON.parse(fs.readFileSync(path.join(root, 'example', name), 'utf8'));
const service = path.join(temp, 'orders.mjs');
fs.copyFileSync(path.join(root, 'example/orders.mjs'), service);
const app = demo(service);
let context, broker;
async function run(plan, expected) {
  const file = path.join(temp, 'scenario.json');
  fs.writeFileSync(file, JSON.stringify(plan));
  const child = spawn(process.execPath, [path.join(root, 'cli.mjs'), 'run', file, temp], {
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  let output = '';
  for (const stream of [child.stdout, child.stderr])
    stream.on('data', (c) => {
      output += c;
    });
  const code = await new Promise((resolve) => child.once('close', resolve));
  const filePath = output.match(/　(.+\/report\.md)/)?.[1];
  assert.ok(filePath, output);
  const result = JSON.parse(fs.readFileSync(path.join(path.dirname(filePath), 'evidence.json')));
  assert.equal(result.status, expected, JSON.stringify(result));
  assert.equal(code, expected === '通过' ? 0 : 2);
  console.log(`${plan.scenario}：${result.status}`);
  return result;
}
try {
  await new Promise((resolve, reject) => {
    app.once('error', reject);
    app.listen(0, '127.0.0.1', resolve);
  });
  const origin = `http://127.0.0.1:${app.address().port}`;
  const scope = { ...read('scope.json'), pageOrigin: origin, apiOrigin: origin };
  broker = serve(scope);
  await new Promise((res, rej) => {
    broker.once('listening', res);
    broker.once('error', rej);
  });
  const profile = path.join(temp, 'profile');
  install(profile);
  context = await chromium.launchPersistentContext(profile, {
    channel: 'chrome',
    headless: true,
    chromiumSandbox: true,
    ignoreDefaultArgs: ['--disable-extensions'],
    args: ['--enable-unsafe-extension-debugging'],
  });
  const page = context.pages()[0];
  await page.goto(origin);
  const cdp = await context.browser().newBrowserCDPSession();
  const { id } = await cdp.send('Extensions.loadUnpacked', { path: extensionPath });
  const { targetInfos } = await cdp.send('Target.getTargets', { filter: [{ type: 'tab' }] });
  assert.equal(targetInfos.length, 1);
  const [targetInfo] = targetInfos;
  await cdp.send('Extensions.triggerAction', { id, targetId: targetInfo.targetId });
  // The action popup is a separate Chrome target. Inspect only this test extension's UI.
  let popup;
  for (let i = 0; i < 40 && !popup; i++) {
    popup = (await cdp.send('Target.getTargets')).targetInfos.find(
      (t) => t.url === `chrome-extension://${id}/popup.html`,
    );
    if (!popup) await delay(100);
  }
  assert.ok(popup, '未出现插件确认弹窗');
  const { sessionId } = await cdp.send('Target.attachToTarget', {
    targetId: popup.targetId,
    flatten: false,
  });
  let seq = 0;
  async function popupEval(expression) {
    const id = ++seq;
    const result = new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        cdp.off('Target.receivedMessageFromTarget', listener);
        reject(new Error('弹窗响应超时'));
      }, 3000);
      function listener(event) {
        const msg = JSON.parse(event.message);
        if (event.sessionId !== sessionId || msg.id !== id) return;
        clearTimeout(timer);
        cdp.off('Target.receivedMessageFromTarget', listener);
        resolve(msg.result.result.value);
      }
      cdp.on('Target.receivedMessageFromTarget', listener);
    });
    await cdp.send('Target.sendMessageToTarget', {
      sessionId,
      message: JSON.stringify({
        id,
        method: 'Runtime.evaluate',
        params: { expression, returnByValue: true },
      }),
    });
    return result;
  }
  let bound = false;
  for (let i = 0; i < 30 && !bound; i++) {
    bound = await popupEval(`!!document.querySelector('#action:not([hidden])')`);
    if (!bound) await delay(100);
  }
  assert.ok(bound, await popupEval('document.body.innerText'));
  await popupEval(`document.querySelector('#action').click()`);
  await delay(150);
  const plan = read('query.json');
  const first = await run(plan, '失败');
  assert.equal(first.requests[0].checks.find((c) => c.field === 'storeId').actual, 'missing');
  const fixed = fs.readFileSync(service, 'utf8').replace('shopId: storeId', 'storeId: storeId');
  fs.writeFileSync(service, fixed);
  const build = createHash('sha256').update(fixed).digest('hex').slice(0, 12);
  await run({ ...plan, build }, '证据不足');
  await run({ ...plan, build, reload: true }, '通过');
  await run({ ...read('detail.json'), build }, '通过');
  const twice = await run(
    { ...plan, build, scenario: '同接口两次命中', actions: [...plan.actions, plan.actions.at(-1)] },
    '证据不足',
  );
  assert.equal(twice.requests.length, 2);
  await run({ ...plan, build, scenario: '没有触发查询', actions: [] }, '未触发');
  console.log(`真实 Chrome 验证报告：${temp}`);
} finally {
  await context?.close();
  broker?.close();
  app.close();
}
