import fs from 'node:fs';
import path from 'node:path';
import { serve } from './server.mjs';
import { connect, send, receive } from './ipc.mjs';
import { install } from './install.mjs';
import { assess } from './extension/contract.mjs';
const read = (file) => JSON.parse(fs.readFileSync(file, 'utf8'));
export function saveReport(directory, plan, id, result) {
  const [status, reason] = assess(result);
  const evidence = {
    id,
    scenario: plan.scenario,
    source: plan.source,
    method: plan.method,
    path: plan.path,
    expectedBuild: plan.build,
    buildKind: plan.buildKind || 'meta',
    actions: plan.actions.map(({ kind, selector }) => ({ kind, selector })),
    uiSelector: plan.ui.selector,
    checkedAt: new Date().toISOString(),
    status,
    reason,
    ...result,
  };
  const dest = path.join(directory, id);
  fs.mkdirSync(dest, { recursive: true, mode: 0o700 });
  fs.writeFileSync(path.join(dest, 'evidence.json'), JSON.stringify(evidence, null, 2) + '\n', {
    mode: 0o600,
    flag: 'wx',
  });
  const lines = [
    `# ${plan.scenario}`,
    `结论：${status}。${reason}`,
    `契约：${plan.source}`,
    `环境：${result.env}　页面：${result.pageOrigin}　服务：${result.apiOrigin}`,
    `接口：${plan.method} ${plan.path}`,
    `目标构建：${plan.build}（${result.buildOK ? '已验证' : '未验证'}）`,
    `页面断言：${result.uiOK ? '匹配' : '未确认'}　候选请求：${result.requests.length}`,
  ];
  for (const r of result.requests) {
    lines.push(
      `## 请求 ${r.id}`,
      `HTTP ${r.status ?? '无响应'}${r.cached ? '，缓存或 Service Worker' : ''}${r.failed ? '，传输失败' : ''}`,
    );
    for (const c of r.checks)
      lines.push(
        `- ${c.in}.${c.field}：期望 ${c.expected}，实测 ${c.actual}${Object.hasOwn(c, 'value') ? ` (${JSON.stringify(c.value)})` : ''}，${c.ok == null ? '证据不足' : c.ok ? '匹配' : '不匹配'}`,
      );
  }
  if (result.error) lines.push(`采集说明：${result.error}`);
  fs.writeFileSync(path.join(dest, 'report.md'), lines.join('\n\n') + '\n', {
    mode: 0o600,
    flag: 'wx',
  });
  console.log(`${status}　${path.resolve(dest, 'report.md')}`);
  return status;
}
const [cmd, arg, out] = process.argv.slice(2);
try {
  if (cmd === 'install-host') install(arg);
  else if (cmd === 'serve') serve(read(arg));
  else if (cmd === 'run') {
    const plan = read(arg);
    const socket = connect();
    let done = false;
    socket.on('connect', () =>
      send(socket, { kind: 'run', plan, workspace: fs.realpathSync(process.cwd()) }),
    );
    socket.on('error', (e) => {
      console.error(e.message);
      process.exitCode = 1;
    });
    socket.on('close', () => {
      if (!done) {
        console.error('会话中断或尚未启动');
        process.exitCode = 1;
      }
    });
    receive(socket, (msg) => {
      if (msg.kind === 'ready') console.log('采集已就绪');
      if (msg.kind === 'error') {
        done = true;
        console.error(msg.message);
        process.exitCode = 1;
      }
      if (msg.kind === 'result') {
        try {
          process.exitCode =
            saveReport(out || '.claude/auto-api-debug/browser', plan, msg.id, msg.result) === '通过'
              ? 0
              : 2;
          done = true;
        } catch (e) {
          console.error(e.message);
          process.exitCode = 1;
        }
      }
    });
  } else {
    console.log(
      'node cli.mjs install-host [Chrome 用户数据目录] | serve <scope.json> | run <scenario.json> [报告目录]',
    );
    if (cmd !== '--help') process.exitCode = 1;
  }
} catch (e) {
  console.error(e.message);
  process.exitCode = 1;
}
