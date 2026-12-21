"use strict";

const { readFileSync, mkdirSync, writeFileSync, existsSync, renameSync, statSync } = require("node:fs");
const path = require("node:path");
const { randomUUID } = require("node:crypto");
const missing = Symbol("missing");

function parseObject(value) {
  if (typeof value !== "string") return value;
  try { return JSON.parse(value); } catch { return undefined; }
}

function field(value, keys) {
  for (const key of keys) {
    if (value == null || typeof value !== "object" || !Object.hasOwn(value, key)) return missing;
    value = value[key];
  }
  return value;
}

function setupError(reason, hint, checkIndex, stage = "configuration") {
  return Object.assign(new Error(hint), { diagnostic: {
    state: "incomplete", stage, reason, hint,
    ...(checkIndex === undefined ? {} : { checkIndex }),
  } });
}

function readSetup(filename) {
  if (typeof filename !== "string" || !filename) {
    throw setupError("config_required", "请提供本轮采集配置 JSON 文件。");
  }
  let contents, spec, relay;
  try { contents = readFileSync(filename, "utf8"); }
  catch { throw setupError("config_unreadable", "配置文件不存在或不可读，请核对路径与权限。"); }
  try { spec = JSON.parse(contents); }
  catch { throw setupError("config_invalid_json", "配置不是合法 JSON，请修正后重新校验。"); }
  if (!spec || typeof spec !== "object" || Array.isArray(spec)) {
    throw setupError("config_invalid", "配置顶层必须是对象。");
  }
  try { relay = new URL(spec.relay); }
  catch { throw setupError("relay_invalid", "relay 必须是项目 HTTPS 中继或本机回环 HTTP 地址。"); }
  const loopback = ["localhost", "127.0.0.1", "[::1]"].includes(relay.hostname);
  if ((relay.protocol !== "https:" && !(loopback && relay.protocol === "http:")) ||
      relay.username || relay.password || relay.pathname !== "/" || relay.search || relay.hash) {
    throw setupError("relay_invalid", "relay 只填中继源地址，不含凭据、路径、查询参数或片段。");
  }
  if (!/^[\w.-]{1,200}$/.test(spec.room) || typeof spec.room !== "string") {
    throw setupError("room_invalid", "room 必须是本轮发现并确认的房间地址。");
  }
  if (typeof spec.path !== "string" || !spec.path.startsWith("/") || /[?#]/.test(spec.path) ||
      typeof spec.method !== "string" || !/^[A-Z]+$/.test(spec.method)) {
    throw setupError("request_invalid", "method 使用大写 HTTP 方法，path 使用不含查询参数的精确路径。");
  }
  if (spec.origin) {
    let origin;
    try { origin = new URL(spec.origin).origin; } catch {}
    if (origin !== spec.origin) throw setupError("origin_invalid", "origin 只填接口的协议、主机和可选端口。");
  }
  if (spec.checks !== undefined && !Array.isArray(spec.checks)) {
    throw setupError("checks_invalid", "checks 必须是数组。");
  }
  const checks = (spec.checks || []).map((check, index) => {
    if (check && typeof check === "object" && !Object.hasOwn(check, "equals")) {
      throw setupError("check_missing_equals", "该检查缺少 equals；请填独立预期值，null 仅表示预期为空值。", index);
    }
    if (!check || typeof check !== "object" || !/^[\w.-]{1,64}$/.test(check.id) ||
        !["query", "request", "response"].includes(check.source) ||
        !Array.isArray(check.field) || !check.field.length ||
        !check.field.every(key => typeof key === "string" || Number.isInteger(key)) ||
        !Object.hasOwn(check, "equals") ||
        !(check.equals === null || ["string", "number", "boolean"].includes(typeof check.equals))) {
      throw setupError("check_invalid", "检查需要有效 id、source、非空 field 路径和标量 equals。", index);
    }
    return check;
  });
  if (new Set(checks.map(check => check.id)).size !== checks.length) {
    throw setupError("check_duplicate_id", "checks 的 id 必须唯一。");
  }
  const captureMs = spec.capture_ms ?? 45000;
  if (!Number.isInteger(captureMs) || captureMs < 1000 || captureMs > 180000) {
    throw setupError("capture_ms_invalid", "capture_ms 必须是 1000 至 180000 的整数。");
  }

  if (spec.correlate && !checks.some(c => c.id === spec.correlate && c.source !== "response")) {
    throw setupError("correlate_invalid", "correlate 必须引用一个 request 或 query 检查的 id。");
  }
  if (spec.expected_request_count !== undefined &&
      (!spec.correlate || !Number.isInteger(spec.expected_request_count) ||
       spec.expected_request_count < 1 || spec.expected_request_count > 256)) {
    throw setupError("request_count_invalid", "expected_request_count 需要 correlate，且必须是 1 至 256 的整数。");
  }
  if (spec.preflight) {
    const { rows, fields, limit = 20 } = spec.preflight;
    const isPath = value => Array.isArray(value) && value.every(key =>
      typeof key === "string" || (Number.isInteger(key) && key >= 0));
    if (!isPath(rows) || !fields || !Object.keys(fields).length ||
        !Object.values(fields).every(isPath) || !Number.isInteger(limit) || limit < 1 || limit > 100) {
      throw setupError("preflight_invalid", "preflight 需要有效 rows、非空 fields 及 1 至 100 的 limit。");
    }
  }
  if (spec.control_dir !== undefined) {
    if (typeof spec.control_dir !== "string" || !path.isAbsolute(spec.control_dir)) {
      throw setupError("control_invalid", "control_dir 必须是本轮本次操作的唯一绝对路径。");
    }
    if (existsSync(spec.control_dir)) {
      throw setupError("control_exists", "控制目录已存在，禁止复用；请为本次操作分配新目录。");
    }
    let parent;
    try { parent = statSync(path.dirname(spec.control_dir)); } catch {}
    if (!parent?.isDirectory()) {
      throw setupError("control_parent_unavailable", "控制目录的父目录必须已存在且可读。");
    }
  }
  const join = new URL("/api/v1/ws/room/join", relay);
  join.protocol = relay.protocol === "https:" ? "wss:" : "ws:";
  join.searchParams.set("address", spec.room);
  join.searchParams.set("name", "auto-smoke");
  join.searchParams.set("userId", "Debugger");
  const secret = process.env.AUTO_SMOKE_PAGESPY_ROOM_SECRET;
  if (secret) join.searchParams.set("secret", secret);
  return { spec, checks, captureMs, join };
}

function compare(check, request, url) {
  let actual;
  if (check.source === "query") {
    const [key] = check.field;
    const values = url.searchParams.getAll(key);
    if (check.field.length === 1 && values.length < 2) actual = values[0] ?? missing;
  } else if (check.source === "request" && Array.isArray(request.requestPayload)) {
    const entries = request.requestPayload.filter(pair => Array.isArray(pair) && pair[0] === check.field[0]);
    if (check.field.length === 1 && entries.length < 2) actual = entries[0]?.[1] ?? missing;
  } else {
    const source = check.source === "request" ? request.requestPayload : request.response;
    const parsed = parseObject(source);
    if (parsed != null && typeof parsed === "object") actual = field(parsed, check.field);
  }
  if (actual === missing) return "missing";
  if (actual === undefined) return "unobserved";
  return actual === check.equals ? "match" : "mismatch";
}

function preflightRows(response, projection) {
  const value = field(parseObject(response), projection.rows);
  const rows = Array.isArray(value) ? value : value && typeof value === "object" ? [value] : null;
  if (!rows) return undefined;
  return rows.slice(0, projection.limit ?? 20).map(row => Object.fromEntries(
    Object.entries(projection.fields).map(([key, path]) => [key, field(row, path)])
      .filter(([, value]) => value === null || ["string", "number", "boolean"].includes(typeof value))
  ));
}

// Device wall clocks may differ from the host. Only use local monotonic receipt times.
function observation(spec, checks, started = performance.now()) {
  const seen = new Map();
  let actionAt = spec.mark_action ? null : started;
  let received = 0;
  let dropped = 0;

  function observe(req) {
    if (!req || req.method !== spec.method || !req.id) return false;
    let url;
    try { url = new URL(req.url); } catch { return false; }
    if (url.pathname !== spec.path || (spec.origin && url.origin !== spec.origin)) return false;
    received++;
    let row = seen.get(req.id);
    if (!row) {
      if (seen.size >= 256) { dropped++; return true; }
      row = { sequence: seen.size + 1, method: spec.method, path: spec.path,
        firstSeenMs: Math.round(performance.now() - started), startedInWindow: actionAt !== null,
        sawStart: req.readyState === 0 || req.readyState === 1, complete: false, frames: 0, checks: {} };
      seen.set(req.id, row);
    }
    row.frames++;
    if (req.requestType === "xhr" || req.requestType === "fetch") row.transport = req.requestType;
    row.complete ||= req.readyState === 4;
    if (spec.preflight && row.complete && Object.hasOwn(req, "response")) {
      row.preflightRows = preflightRows(req.response, spec.preflight);
    }
    for (const check of checks) {
      const supplied = check.source === "query" ||
        Object.hasOwn(req, check.source === "request" ? "requestPayload" : "response");
      if (supplied || !Object.hasOwn(row.checks, check.id)) row.checks[check.id] = compare(check, req, url);
    }
    if (Number.isInteger(req.status) && req.status >= 100 && req.status <= 599) row.status = req.status;
    if (req.costTime >= 0 && req.startTime > 0 && req.endTime > 0) row.durationMs = req.costTime;
    return true;
  }

  function summary() {
    const requests = [...seen.values()].filter(row => row.startedInWindow);
    const candidates = requests.filter(row => !spec.correlate || row.checks[spec.correlate] !== "mismatch");
    const matches = spec.correlate ? candidates.filter(row => row.sawStart && row.checks[spec.correlate] === "match") : [];
    const expectedRequestCount = spec.expected_request_count ?? null;
    let reason;
    if (dropped) reason = "capture_truncated";
    else if (!spec.mark_action || actionAt === null) reason = "action_unmarked";
    else if (!requests.length) reason = "no_request";
    else if (!matches.length || matches.length !== candidates.length) reason = "association_unverified";
    else if (matches.some(row => !row.complete || !row.status || Object.values(row.checks).includes("unobserved"))) {
      reason = "fields_pending";
    } else if (expectedRequestCount !== null && expectedRequestCount !== matches.length) reason = "unexpected_request_count";
    const matchedRequests = matches.map(row => row.sequence);
    const output = spec.preflight ? requests.map(({ preflightRows, ...row }) =>
      !reason && matchedRequests.includes(row.sequence) ? { ...row, preflightRows } : row) : requests;
    return { reason, receivedEvents: received, droppedEvents: dropped, requests: output,
      actionMs: spec.mark_action && actionAt !== null ? Math.round(actionAt - started) : null,
      matchedRequests, expectedRequestCount,
      candidate: !reason && matches.length === 1 ? matches[0].sequence : null,
      elapsedMs: Math.round(performance.now() - started) };
  }
  return { observe, summary, mark() { if (actionAt === null) actionAt = performance.now(); } };
}

async function sendSignal(directory, signal) {
  if (typeof directory !== "string" || !path.isAbsolute(directory) || !["action", "ui-done"].includes(signal)) {
    throw Error("用法：signal <本轮控制目录绝对路径> <action|ui-done>");
  }
  if (existsSync(path.join(directory, "result.json"))) throw Error("本轮采集已结束，禁止复用控制目录");
  if (!existsSync(path.join(directory, "ready"))) throw Error("采集尚未 ready，不得触发业务动作");
  if (signal === "ui-done" && !existsSync(path.join(directory, "action_marked"))) {
    throw Error("尚未确认 action，不得发送 ui-done");
  }
  try { writeFileSync(path.join(directory, signal), "", { flag: "wx", mode: 0o600 }); }
  catch (error) { if (error.code !== "EEXIST") throw error; }
  const state = signal === "action" ? "action_marked" : "ui_done";
  const deadline = performance.now() + 3000;
  while (performance.now() < deadline) {
    if (existsSync(path.join(directory, "result.json"))) throw Error("采集已结束，请读取 result.json");
    if (existsSync(path.join(directory, state))) return { state };
    await new Promise(resolve => setTimeout(resolve, 50));
  }
  throw Error("信号确认超时，不得触发下一动作；请核实采集进程");
}

function capture({ spec, checks, captureMs, join }) {
  const control = spec.control_dir;
  if (control !== undefined) {
    if (typeof control !== "string" || !path.isAbsolute(control)) throw Error("control_dir 必须为本轮唯一的绝对路径");
    mkdirSync(control, { mode: 0o700 });
  }
  const started = performance.now();
  const evidence = observation(spec, checks, started);
  const timing = process.env.AUTO_SMOKE_TIMING === "1";
  let readyMs = null;
  let uiDoneMs = null;
  let firstEvidenceMs = null;
  const socket = new WebSocket(join);
  let clientAddress, pulse, tail, controlPoll;
  let uiDone = false;
  let marked = false;
  let finished = false;
  let timer = setTimeout(() => finish("connect_timeout"), 12000);
  const input = require("node:readline").createInterface({ input: process.stdin, terminal: false });
  function command(line) {
    if (!clientAddress || finished) return;
    if (line.trim() === "action" && !marked) {
      marked = true;
      evidence.mark();
      if (spec.mark_action) {
        clearTimeout(timer);
        timer = setTimeout(() => finish(), captureMs);
      }
      emit({ state: "action_marked" });
    }
    if (line.trim() === "ui-done") {
      if (spec.mark_action && evidence.summary().actionMs === null) return finish("action_unmarked");
      uiDone = true;
      uiDoneMs ??= Math.round(performance.now() - started);
      emit({state:"ui_done"});
      settle();
    }
  }
  input.on("line", command);
  if (control) {
    const consumed = new Set();
    controlPoll = setInterval(() => {
      if (!clientAddress || finished) return;
      for (const signal of ["action", "ui-done"]) {
        if (!consumed.has(signal) && existsSync(path.join(control, signal))) {
          consumed.add(signal);
          command(signal);
        }
      }
    }, 50);
  }

  function settle() {
    if (finished) return;
    clearTimeout(tail);
    if (!uiDone && (!timing || firstEvidenceMs !== null)) return;
    const summary = evidence.summary();
    if (!summary.reason) firstEvidenceMs ??= Math.round(performance.now() - started);
    const overCount = summary.reason === "unexpected_request_count" &&
      summary.matchedRequests.length > summary.expectedRequestCount;
    if (uiDone && (!summary.reason || overCount)) {
      tail = setTimeout(() => finish(), 350);
    }
  }
  function emit(result) {
    if (control) {
      try {
        const name = ["ready", "action_marked", "ui_done"].includes(result.state) ? result.state : "result.json";
        const target = path.join(control, name);
        writeFileSync(target + ".tmp", JSON.stringify(result), { mode: 0o600 });
        renameSync(target + ".tmp", target);
      } catch {
        if (!finished) return finish("control_unavailable");
        result = { ...result, state: "incomplete", reason: "control_unavailable", candidate: null };
        process.exitCode = 2;
      }
    }
    process.stdout.write(JSON.stringify(result) + "\n");
  }

  function finish(reason) {
    if (finished) return;
    finished = true;
    clearTimeout(timer);
    clearTimeout(tail);
    clearInterval(pulse);
    clearInterval(controlPoll);
    process.removeListener("SIGINT", stop);
    input.close();
    process.stdin.pause();
    socket.close();
    const summary = evidence.summary();
    reason ||= summary.reason;
    if (!reason && !uiDone) reason = "ui_not_confirmed";
    if (reason) summary.candidate = null;
    emit({ ...summary, uiDone, state: reason ? "incomplete" : "finished", reason });
    if (timing) {
      process.stderr.write(`auto-smoke pagespy ${JSON.stringify({
        readyMs, actionMs: summary.actionMs, uiDoneMs, firstEvidenceMs, elapsedMs: summary.elapsedMs,
      })}\n`);
    }
    if (reason) process.exitCode = 2;
  }

  socket.addEventListener("message", ({ data }) => {
    if (finished) return;
    if (typeof data !== "string" || data.length > 5_000_000) return finish("frame_unreadable");
    const message = parseObject(data);
    if (!message || typeof message !== "object") return finish("frame_unreadable");
    if (message?.type === "error" || message?.type === "close") return finish("room_unavailable");
    if (message?.type === "connect" && !clientAddress) {
      if (!Array.isArray(message.content?.roomConnections)) return finish("invalid_handshake");
      const peers = message.content.roomConnections
        .filter(peer => peer.address !== message.content?.selfConnection?.address);
      if (peers.some(peer => peer.userId === "Debugger")) return finish("debugger_already_connected");
      const clients = peers.filter(peer => peer.userId === "Client" && peer.address);
      if (clients.length !== 1) return finish("expected_one_app_client");
      clientAddress = clients[0].address;
      readyMs = Math.round(performance.now() - started);
      clearTimeout(timer);

      timer = setTimeout(() => finish(), captureMs);
      pulse = setInterval(() => {
        if (socket.readyState === WebSocket.OPEN) {
          socket.send(JSON.stringify({ type: "ping", createdAt: Date.now(), requestId: randomUUID(), content: null }));
        }
      }, 5000);
      emit({ state: "ready", captureMs });
      return;
    }
    if (message?.type === "leave" && message.content?.connection?.address === clientAddress) {
      return finish("app_disconnected");
    }
    if (message?.type !== "broadcast" || !clientAddress ||
        message.content?.from?.address !== clientAddress) return;
    const event = message.content.data;
    const req = event?.data;
    if (event?.role === "client" && event.type === "network" && evidence.observe(req)) settle();
  });
  socket.addEventListener("close", () => finish("connection_closed"));
  socket.addEventListener("error", () => finish("connection_failed"));
  function stop() { finish(clientAddress ? undefined : "stopped_before_connect"); }
  process.once("SIGINT", stop);
}

module.exports = { observation, readSetup };

if (require.main === module) {
  if (process.argv[2] === "signal") {
    sendSignal(process.argv[3], process.argv[4]).then(result => console.log(JSON.stringify(result))).catch(error => {
      process.stderr.write(error.message + "\n");
      process.exitCode = 2;
    });
  } else try {
    const validate = process.argv[2] === "validate";
    const setup = readSetup(process.argv[validate ? 3 : 2]);
    if (validate) {
      process.stdout.write(JSON.stringify({ state: "validated", stage: "configuration" }) + "\n");
    } else {
      if (typeof WebSocket === "undefined") {
        throw setupError("node_websocket_unavailable", "采集需要支持 WebSocket 的 Node.js 22+。", undefined, "startup");
      }
      capture(setup);
    }
  } catch (error) {
    const reason = error.code === "EEXIST" ? "control_exists" : "startup_failed";
    const diagnostic = error.diagnostic || { state: "incomplete", stage: "startup", reason,
      hint: reason === "control_exists" ? "控制目录已被占用，请分配新目录后重新校验。" :
        "启动失败，请核对 Node.js、控制目录权限及中继连接；不要触发业务动作。" };
    process.stderr.write(JSON.stringify(diagnostic) + "\n");
    process.exitCode = 2;
  }
}
