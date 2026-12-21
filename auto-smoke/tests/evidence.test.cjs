const test = require("node:test");
const assert = require("node:assert/strict");
const { observation } = require("../scripts/pagespy-network.cjs");
const { waitValue, withMiniProgram } = require("../scripts/wechat.cjs");

const checks = [
  { id: "order", source: "query", field: ["order"], equals: "A" },
  { id: "code", source: "response", field: ["code"], equals: 0 },
];
function capture(spec = {}) {
  return observation({ method: "GET", path: "/orders", mark_action: true, correlate: "order", ...spec }, checks);
}
function send(c, id, opts = {}) {
  c.observe({ id, method: "GET", url: "https://test.invalid/orders?order=A",
    startTime: Date.now() - 10000, readyState: 1, ...opts });
}
function done(c, id, code = 0) {
  send(c, id, { readyState: 4, status: 200, response: { code } });
}
test("host action boundary excludes seen IDs, accepts a slow device clock, reports mismatches", () => {
  const c = capture();
  send(c, "before"); c.mark(); done(c, "before");
  assert.equal(c.summary().reason, "no_request");
  send(c, "current"); done(c, "current", 400);
  const summary = c.summary();
  assert.equal(summary.reason, undefined);
  assert.equal(summary.requests[0].checks.code, "mismatch");
  assert.equal(summary.candidate, 2);
});
test("distinguishes matching requests from incomplete or late-only evidence", () => {
  const c = capture();
  assert.equal(c.summary().reason, "action_unmarked");
  c.mark(); assert.equal(c.summary().reason, "no_request");
  send(c,"one"); assert.equal(c.summary().reason, "fields_pending");
  done(c,"one"); done(c,"two");
  assert.equal(c.summary().reason, "association_unverified");
  const late = capture(); late.mark(); done(late,"only completion");
  assert.equal(late.summary().reason, "association_unverified");
});

test("groups XHR lifecycle frames and reports multiple matching requests without guessing", () => {
  const c = capture();
  c.mark();
  send(c, "one", { requestType: "xhr" });
  done(c, "one");
  done(c, "one");
  assert.equal(c.summary().candidate, 1);
  assert.equal(c.summary().requests[0].frames, 3);
  assert.equal(c.summary().requests[0].transport, "xhr");
  send(c, "two", { requestType: "xhr" });
  done(c, "two");
  assert.equal(c.summary().reason, undefined);
  assert.deepEqual(c.summary().matchedRequests, [1, 2]);
  assert.equal(c.summary().candidate, null);
});

test("projects only approved scalar fields from matched read responses", () => {
  const c = capture({ preflight: { rows: ["data"], fields: { id: ["id"], count: ["count"] } } });
  c.mark();
  send(c, "other", { url: "https://test.invalid/orders?order=B" });
  send(c, "other", { url: "https://test.invalid/orders?order=B", readyState: 4, status: 200,
    response: { code: 0, data: [{ id: "unrelated" }] } });
  send(c, "selected");
  send(c, "selected", { readyState: 4, status: 200,
    response: { code: 0, data: [{ id: "A", count: 0, other: "omitted" }] } });
  const summary = c.summary();
  assert.equal(summary.reason, undefined);
  assert.equal(summary.requests[0].preflightRows, undefined);
  assert.deepEqual(summary.requests[1].preflightRows, [{ id: "A", count: 0 }]);
});

test("applies a declared request count and preserves every matched response", () => {
  for (const [expected, reason] of [[1, "unexpected_request_count"], [2, undefined]]) {
    const c = capture({ expected_request_count: expected });
    c.mark();
    send(c, "one"); done(c, "one");
    if (expected === 2) assert.equal(c.summary().reason, "unexpected_request_count");
    send(c, "two"); done(c, "two", 404);
    send(c, "unrelated", { url: "https://test.invalid/orders?order=B" });
    assert.equal(c.summary().reason, reason);
    assert.deepEqual(c.summary().matchedRequests, [1, 2]);
    assert.equal(c.summary().expectedRequestCount, expected);
    assert.equal(c.summary().requests[1].checks.code, "mismatch");
  }
});
test("最终不可读响应不能沿用中间帧的匹配结果", () => {
  for (const response of ['{"code":0}x', null, ""]) {
    const c = capture(); c.mark(); send(c, "one");
    send(c, "one", { readyState: 3, response: { code: 0 } });
    send(c, "one", { readyState: 4, status: 200, response });
    assert.equal(c.summary().requests[0].checks.code, "unobserved");
    assert.equal(c.summary().reason, "fields_pending");
    assert.equal(c.summary().candidate, null);
  }
});
test("未携带响应的增量帧保留观测，后续明确失败必须覆盖成功", () => {
  const c = capture(); c.mark(); send(c, "one"); done(c, "one");
  send(c, "one", { readyState: 4, status: 200 });
  assert.equal(c.summary().requests[0].checks.code, "match");
  done(c, "one", 400);
  assert.equal(c.summary().requests[0].checks.code, "mismatch");
});
test("41st failure retained and capacity loss explicitly invalidates evidence", () => {
  const c = capture(); c.mark();
  for (let i=1;i<=41;i++) {send(c,i);done(c,i,i===41?1:0);}
  assert.equal(c.summary().requests[40].checks.code, "mismatch");
  for (let i=42;i<=260;i++) send(c,i);
  assert.equal(c.summary().droppedEvents, 4);
  assert.equal(c.summary().reason,"capture_truncated");
});
test("WeChat waits for eventual data, fails a stable incorrect or stalled field", async () => {
  let value = "";
  setTimeout(()=>{value="A";},50);
  assert.equal(await waitValue(()=>value,"A"),"A");
  await assert.rejects(waitValue(()=>"B","A",{timeoutMs:150}),/未在时限/);
  await assert.rejects(waitValue(()=>new Promise(()=>{}),"A",{timeoutMs:50}),/未在时限/);
});
async function setupFixture(t) {
  const fs = require("node:fs"), os = require("node:os"), path = require("node:path");
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "smoke-setup-"));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const filename = path.join(dir, "spec.json"), control = path.join(dir, "control");
  const spec = { relay: "https://test.invalid", room: "verified.local", method: "GET", path: "/orders",
    checks, mark_action: true, correlate: "order", expected_request_count: 1, control_dir: control };
  const execFile = require("node:util").promisify(require("node:child_process").execFile);
  const run = async (config = spec, validate = true) => {
    fs.writeFileSync(filename, typeof config === "string" ? config : JSON.stringify(config));
    try {
      const result = await execFile(process.execPath,
        [path.join(__dirname, "../scripts/pagespy-network.cjs"), ...(validate ? ["validate"] : []), filename],
        { timeout: 3000, env: { ...process.env, AUTO_SMOKE_PAGESPY_ROOM_SECRET: "private-fixture-secret" } });
      return { ...result, code: 0 };
    } catch (error) { return error; }
  };
  return { fs, dir, spec, control, filename, run };
}

test("PageSpy validate 只校验配置，不创建控制目录或启动连接", async t => {
  const { fs, spec, control, run } = await setupFixture(t);
  const result = await run();
  assert.equal(result.code, 0);
  assert.deepEqual(JSON.parse(result.stdout), { state: "validated", stage: "configuration" });
  assert.equal(fs.existsSync(control), false);
  assert.equal(result.stderr, "");
  assert.equal((await run({ ...spec, checks: [{ id: "value", source: "response", field: ["code"], equals: null }],
    correlate: undefined, expected_request_count: undefined })).code, 0);
});

test("配置校验不依赖 WebSocket，实际采集缺能力时报告 startup 阶段", async t => {
  const { fs, spec, control, filename } = await setupFixture(t);
  fs.writeFileSync(filename, JSON.stringify(spec));
  const source = fs.readFileSync(require("node:path").join(__dirname, "../scripts/pagespy-network.cjs"), "utf8");
  for (const validate of [true, false]) {
    const module = { exports: {} }, output = [], errors = [];
    const localRequire = Object.assign(name => require(name), { main: module });
    const proc = { argv: ["node", "capture.cjs", ...(validate ? ["validate"] : []), filename], env: {}, exitCode: 0,
      stdout: { write: line => output.push(JSON.parse(line)) }, stderr: { write: line => errors.push(JSON.parse(line)) } };
    require("node:vm").runInNewContext(source, { require: localRequire, module, process: proc, URL });
    assert.equal(proc.exitCode, validate ? 0 : 2);
    assert.equal(fs.existsSync(control), false);
    if (validate) {
      assert.equal(output[0].state, "validated");
      assert.equal(errors.length, 0);
    } else {
      assert.equal(output.length, 0);
      assert.equal(errors[0].reason, "node_websocket_unavailable");
      assert.equal(errors[0].stage, "startup");
    }
  }
});

test("PageSpy 启动前逐项指出配置错误，不输出原始值或凭据", async t => {
  const { fs, dir, spec, control, run } = await setupFixture(t);
  const invalid = [
    ["config_invalid_json", '{"private-fixture-secret":'],
    ["config_invalid", null],
    ["relay_invalid", { ...spec, relay: "not-a-url-private-fixture-secret" }],
    ["relay_invalid", { ...spec, relay: "https://user:private-fixture-secret@test.invalid" }],
    ["room_invalid", { ...spec, room: "invalid/room" }],
    ["request_invalid", { ...spec, method: "get" }],
    ["origin_invalid", { ...spec, origin: "not-a-url-private-fixture-secret" }],
    ["checks_invalid", { ...spec, checks: {} }],
    ["check_invalid", { ...spec, checks: [null] }],
    ["check_missing_equals", { ...spec, checks: [{ id: "order", source: "query", field: ["order"] }] }],
    ["check_duplicate_id", { ...spec, checks: [checks[0], checks[0]] }],
    ["capture_ms_invalid", { ...spec, capture_ms: 0 }],
    ["correlate_invalid", { ...spec, correlate: "code" }],
    ["request_count_invalid", { ...spec, expected_request_count: 0 }],
    ["preflight_invalid", { ...spec, preflight: { rows: [], fields: {} } }],
    ["control_invalid", { ...spec, control_dir: "relative" }],
    ["control_parent_unavailable", { ...spec, control_dir: require("node:path").join(dir, "missing", "control") }],
  ];
  for (const [reason, config] of invalid) {
    const result = await run(config);
    assert.equal(result.code, 2, reason);
    const diagnostic = JSON.parse(result.stderr);
    assert.equal(diagnostic.state, "incomplete", reason);
    assert.equal(diagnostic.stage, "configuration", reason);
    assert.equal(diagnostic.reason, reason);
    assert.ok(diagnostic.hint);
    if (reason === "check_missing_equals") assert.equal(diagnostic.checkIndex, 0);
    assert.equal(result.stdout, "");
    assert.doesNotMatch(result.stderr, /private-fixture-secret|https:\/\/|SyntaxError|stack/);
    assert.equal(fs.existsSync(control), false);
  }
  fs.mkdirSync(control);
  const result = await run();
  assert.equal(result.code, 2);
  assert.equal(JSON.parse(result.stderr).reason, "control_exists");
  assert.deepEqual(fs.readdirSync(control), []);
});

test("正常启动入口复用相同配置诊断，不进入采集窗口", async t => {
  const { spec, run } = await setupFixture(t);
  const result = await run({ ...spec, checks: [{ id: "code", source: "response", field: ["code"] }] }, false);
  assert.equal(result.code, 2);
  assert.equal(JSON.parse(result.stderr).reason, "check_missing_equals");
  assert.equal(result.stdout, "");
});

async function relayFixture(t, controlled = true, extraPeers = []) {
  const fs = require("node:fs"), os = require("node:os"), path = require("node:path");
  const { EventEmitter } = require("node:events"), { PassThrough } = require("node:stream");
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "smoke-relay-"));
  t.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  const output = [];
  const proc = Object.assign(new EventEmitter(), { env: {}, exitCode: 0, stdin: new PassThrough(),
    stdout: { write: line => output.push(JSON.parse(line)) }, stderr: { write() {} } });
  let socket;
  class Socket extends EventEmitter {
    static OPEN = 1;
    constructor() { super(); socket = this; this.readyState = 1; }
    addEventListener(name, handler) { this.on(name, handler); }
    send() {}
    close() { this.readyState = 3; this.emit("close"); }
    message(data) { this.emit("message", { data: JSON.stringify(data) }); }
  }
  const context = { require, module: { exports: {} }, process: proc, WebSocket: Socket,
    performance, URL, setTimeout, clearTimeout, setInterval, clearInterval };
  const source = fs.readFileSync(path.join(__dirname, "../scripts/pagespy-network.cjs"), "utf8");
  require("node:vm").runInNewContext(source + "\nthis.start = capture; this.signal = typeof sendSignal === 'function' ? sendSignal : undefined;", context);
  const control = path.join(dir, "control");
  context.start({ spec: { method: "GET", path: "/orders", mark_action: true, correlate: "order",
    ...(controlled ? { control_dir: control } : {}) }, checks, captureMs: 3000, join: "wss://test.invalid" });
  t.after(() => proc.emit("SIGINT"));
  socket.message({ type: "connect", content: { selfConnection: { address: "debugger" },
    roomConnections: [{ address: "client", userId: "Client" }, ...extraPeers] } });
  const request = data => socket.message({ type: "broadcast", content: { from: { address: "client" },
    data: { role: "client", type: "network", data: { id: "one", method: "GET",
      url: "https://test.invalid/orders?order=A", ...data } } } });
  return { context, control, proc, socket, output, request };
}

test("同房间已有调试连接时拒绝第二个采集，不发送 ready 或业务信号", async t => {
  const { context, control, proc, socket, output } = await relayFixture(t, true,
    [{ address: "other-debugger", userId: "Debugger" }]);
  assert.equal(output.length, 1);
  assert.equal(output[0].state, "incomplete");
  assert.equal(output[0].reason, "debugger_already_connected");
  assert.equal(output[0].candidate, null);
  assert.equal(proc.exitCode, 2);
  assert.equal(socket.readyState, 3);
  assert.equal(proc.listenerCount("SIGINT"), 0);
  assert.equal(require("node:fs").existsSync(require("node:path").join(control, "ready")), false);
  await assert.rejects(context.signal(control, "action"), /结束/);
});

test("采集可在无交互式 stdin 时完成握手、动作确认、尾窗和收尾", async t => {
  const { context, control, proc, output, request } = await relayFixture(t);
  proc.stdin.end();
  assert.equal(output[0].state, "ready");
  await assert.rejects(context.signal(control, "ui-done"), /action/);
  const execFile = require("node:util").promisify(require("node:child_process").execFile);
  const signal = async value => JSON.parse((await execFile(process.execPath,
    [require("node:path").join(__dirname, "../scripts/pagespy-network.cjs"), "signal", control, value],
    { timeout: 5000 })).stdout);
  assert.equal((await signal("action")).state, "action_marked");
  request({ readyState: 1 });
  request({ readyState: 4, status: 200, response: { code: 0 } });
  assert.equal((await signal("ui-done")).state, "ui_done");
  await waitValue(() => output.at(-1).state, "finished", { timeoutMs: 2000 });
  assert.equal(output.at(-1).candidate, 1);
  assert.equal(proc.exitCode, 0);
  const result = JSON.parse(require("node:fs").readFileSync(require("node:path").join(control, "result.json")));
  assert.equal(result.state, "finished");
  await assert.rejects(context.signal(control, "action"), /结束/);
  assert.throws(() => context.start({ spec: { control_dir: control }, checks, captureMs: 1000 }), /EEXIST/);
});

for (const failure of ["disconnect", "unreadable", "invalid-final"]) {
  test(`采集生命周期 ${failure} 不得返回完整证据`, async t => {
    const { context, control, proc, socket, output, request } = await relayFixture(t);
    await context.signal(control, "action");
    request({ readyState: 1 });
    request({ readyState: 3, response: { code: 0 } });
    if (failure === "disconnect") socket.close();
    else if (failure === "unreadable") socket.emit("message", { data: "invalid-json" });
    else {
      request({ readyState: 4, status: 200, response: '{"code":0}x' });
      await context.signal(control, "ui-done");
      proc.emit("SIGINT");
    }
    assert.equal(output.at(-1).state, "incomplete");
    assert.equal(output.at(-1).candidate, null);
    assert.equal(output.at(-1).reason, { disconnect: "connection_closed", unreadable: "frame_unreadable", "invalid-final": "fields_pending" }[failure]);
    assert.equal(proc.exitCode, 2);
    assert.equal(proc.listenerCount("SIGINT"), 0);
  });
}

test("首次动作重新计时，重复信号不会延长观察或重置已采集请求", async t => {
  const { context, proc, output, request } = await relayFixture(t, false);
  const reset = t.mock.method(context, "setTimeout");
  const clear = t.mock.method(context, "clearTimeout");
  proc.stdin.write("action\n");
  request({ readyState: 1 });
  proc.stdin.write("action\n");
  assert.equal(clear.mock.calls.filter(call => call.arguments[0]).length, 1);
  assert.equal(reset.mock.callCount(), 1);
  assert.equal(reset.mock.calls[0].arguments[1], 3000);
  request({ readyState: 4, status: 200, response: { code: 0 } });
  proc.stdin.write("ui-done\n");
  await waitValue(() => output.at(-1).state, "finished", { timeoutMs: 2000 });
  assert.equal(output.at(-1).candidate, 1);
});

test("原有 stdin 采集控制仍可用", async t => {
  const { proc, request, output } = await relayFixture(t, false);
  proc.stdin.write("action\n");
  assert.equal(output.at(-1).state, "action_marked");
  request({ readyState: 1 }); request({ readyState: 4, status: 200, response: { code: 0 } });
  proc.stdin.write("ui-done\n");
  await waitValue(() => output.at(-1).state, "finished", { timeoutMs: 2000 });
  assert.equal(output.at(-1).candidate, 1);
});

async function miniFixture(t) {
  const fs = require("node:fs/promises"), os = require("node:os"), path = require("node:path");
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), "smoke-mini-"));
  t.after(() => fs.rm(dir, { recursive: true, force: true }));
  const dep = path.join(dir, "node_modules/miniprogram-automator");
  await fs.mkdir(dep, { recursive: true });
  await fs.writeFile(path.join(dir, "project.config.json"), '{"appid":"fixture-a"}');
  await fs.writeFile(path.join(dep, "index.js"), "exports.connect = async () => exports.mini;");
  const driver = require(dep);
  driver.mini = { evaluate: async () => "fixture-a", disconnect: async () => { driver.closed = true; } };
  return { driver, options: { projectPath: dir, wsEndpoint: "ws://localhost:1234", timeoutMs: 25, disconnectTimeoutMs: 25 } };
}

async function watchdog(promise) {
  let timer;
  try {
    return await Promise.race([promise, new Promise((_, reject) => {
      timer = setTimeout(() => reject(Error("测试看门狗触发")), 400);
    })]);
  } finally { clearTimeout(timer); }
}

for (const stage of ["连接", "身份校验", "构建校验", "业务检查", "释放连接"]) {
  test(`小程序${stage}挂起时有期限并报告阶段`, async t => {
    const { driver, options } = await miniFixture(t);
    const stalled = () => new Promise(() => {});
    let acted = false;
    if (stage === "连接") driver.connect = stalled;
    if (stage === "身份校验") driver.mini.evaluate = stalled;
    if (stage === "构建校验") options.verifyBuild = stalled;
    if (stage === "释放连接") driver.mini.disconnect = stalled;
    const action = async () => { acted = true; return stage === "业务检查" ? stalled() : "done"; };
    await assert.rejects(watchdog(withMiniProgram(options, action)), new RegExp(`${stage}超时`));
    assert.equal(acted, ["业务检查", "释放连接"].includes(stage));
    if (!["连接", "释放连接"].includes(stage)) assert.equal(driver.closed, true);
  });
}

test("小程序连接超时后迟到的连接仍须释放，不执行业务", async t => {
  const { driver, options } = await miniFixture(t);
  let resolve, acted = false;
  driver.connect = () => new Promise(done => { resolve = done; });
  await assert.rejects(watchdog(withMiniProgram(options, () => { acted = true; })), /连接超时/);
  resolve(driver.mini);
  await new Promise(done => setImmediate(done));
  assert.equal(driver.closed, true);
  assert.equal(acted, false);
});

test("小程序同时报告业务失败和连接释放失败", async t => {
  const { driver, options } = await miniFixture(t);
  driver.mini.disconnect = () => new Promise(() => {});
  await assert.rejects(watchdog(withMiniProgram(options, () => { throw Error("业务断言失败"); })),
    error => /业务断言失败/.test(error.message) && /释放连接超时/.test(error.message));
});

test("WeChat refuses a different app on the same route and releases connection", async t => {
  const fs=require("node:fs/promises"), os=require("node:os"), path=require("node:path");
  const dir=await fs.mkdtemp(path.join(os.tmpdir(),"smoke-mini-"));
  t.after(()=>fs.rm(dir,{recursive:true,force:true}));
  const dep=path.join(dir,"node_modules/miniprogram-automator");
  await fs.mkdir(dep,{recursive:true});
  await fs.writeFile(path.join(dir,"project.config.json"),'{"appid":"fixture-a"}');
  await fs.writeFile(path.join(dep,"index.js"),'exports.connect=async()=>({evaluate:async()=>"fixture-b",disconnect:()=>{exports.closed=true}})');
  let acted=false;
  await assert.rejects(withMiniProgram({projectPath:dir,wsEndpoint:"ws://localhost:1234"},async()=>{acted=true;}),/appId/);
  assert.equal(acted,false);
  assert.equal(require(dep).closed,true);
});
