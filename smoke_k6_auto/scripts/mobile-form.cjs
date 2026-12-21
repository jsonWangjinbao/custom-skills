"use strict";

const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const { createHash, randomUUID } = require("node:crypto");
const { execFile, spawn } = require("node:child_process");
const { once } = require("node:events");
const { createInterface } = require("node:readline");
const { promisify } = require("node:util");
const { readSetup } = require("./pagespy-network.cjs");
const { simulatorSearch, search, validateSearch } = require("./ios-search.cjs");
const nativeNetwork = require("./native-network.cjs");

const execute = promisify(execFile);
const relay = path.join(__dirname, "pagespy-network.cjs");
const nonempty = value => typeof value === "string" && value.trim().length > 0;
const elapsed = start => Math.round(performance.now() - start);

function requirePlan(condition, reason = "invalid_plan") {
  if (!condition) throw new Error(reason);
}

function androidField(field) {
  const { resourceId, placeholder, autoFocus } = field.androidSearch;
  requirePlan(!field.input && !field.empty && !field.method && !field.iosSearch && field.option &&
    nonempty(field.text) && nonempty(resourceId) && /^[\w.]+:id\/[\w.]+$/.test(resourceId) &&
    !/["\\\r\n]/.test(field.text) && !/["\\\r\n]/.test(placeholder) &&
    (!autoFocus || nonempty(placeholder)), "invalid_android_search");
  return { ...field, input: 'id="' + resourceId + '"' + (autoFocus ? "" : " editable=true"),
    ...(autoFocus ? { method: "focused", empty: 'label="' + placeholder + '"' } : { method: "fill" }) };
}

function validate(plan, platform) {
  requirePlan(nonempty(plan.page) && nonempty(plan.build) && Array.isArray(plan.fields) && plan.fields.length);
  const names = new Set();
  const controls = new Set();
  for (const field of plan.fields) {
    requirePlan(field && /^[\w.-]{1,64}$/.test(field.id) && nonempty(field.id) && !names.has(field.id));
    names.add(field.id);
    if (field.nativeLog !== undefined) {
      requirePlan(nativeNetwork.validateLog(field.nativeLog), "invalid_native_log");
      const before = field.nativeLog.before;
      requirePlan(before === undefined || (["open", "input", "option"].includes(before) &&
        (field[before] || (before === "input" && field.iosSearch))), "invalid_native_trigger");
    }
    requirePlan(nonempty(field.expect) && field.expect !== plan.page &&
      /(?:^|\s)(?:label|value|text|selected|checked)=/.test(field.expect), "value_assertion_required");
    for (const key of ["open", "input", "empty", "text", "option", "ready"]) {
      if (key in field) requirePlan(nonempty(field[key]));
    }
    if (field.iosSearch) {
      requirePlan(!field.input && !field.empty && nonempty(field.text));
      validateSearch(field, platform);
    } else {
      requirePlan(Boolean(field.input) === Boolean(field.text));
    }
    requirePlan(!field.open || field.option);
    requirePlan(!field.method || (field.input && ["type", "focused", "fill"].includes(field.method)));
    requirePlan(!field.empty || (field.input && /^(?:label|value|text)=/.test(field.empty)));
    requirePlan(!["type", "focused"].includes(field.method) || field.empty, "empty_guard_required");
    if (field.observe) {
      const { config, before } = field.observe;
      requirePlan(["open", "input", "option"].includes(before) &&
        (field[before] || (before === "input" && field.iosSearch)), "invalid_trigger");
      const { spec } = readSetup(config);
      requirePlan(spec.mark_action === true && spec.correlate && spec.control_dir &&
        !controls.has(spec.control_dir), "invalid_observation");
      controls.add(spec.control_dir);
    }
  }
}

function strategyPath(plan, field, platform) {
  const identity = [process.cwd(), platform, plan.build, plan.page, field.id, field.open, field.input, field.empty];
  const key = createHash("sha256").update(JSON.stringify(identity)).digest("hex");
  return path.join(os.homedir(), ".cache", "auto-smoke", "forms", key);
}

function layoutPath(field, device) {
  const { title, placeholder } = field.iosSearch;
  const identity = [process.cwd(), device, title, placeholder];
  const key = createHash("sha256").update(JSON.stringify(identity)).digest("hex");
  return path.join(os.homedir(), ".cache", "auto-smoke", "ios-search-v1", key);
}

function resolveLayout(field, file, record) {
  if (validateSearch(field, "ios")) return field;
  let resolved;
  try {
    const saved = JSON.parse(fs.readFileSync(file, "utf8"));
    resolved = { ...field, iosSearch: { ...saved, ...field.iosSearch } };
    requirePlan(validateSearch(resolved, "ios"));
  } catch {
    throw new Error("ios_search_layout_required");
  }
  record.cached = true;
  return resolved;
}

function saveLayout(file, layout) {
  const { titlePoint, point, resultPoint, alternatePoints, failure } = layout;
  const message = failure && { point: failure.point, label: failure.label };
  return remember(file, JSON.stringify({ titlePoint, point, resultPoint, alternatePoints, failure: message }));
}

function chooseMethod(file, field) {
  if (!field.input || field.method) return { method: field.method };
  let saved;
  try { saved = fs.readFileSync(file, "utf8"); } catch {}
  if (saved === "fill" || (field.empty && ["type", "focused"].includes(saved))) {
    return { method: saved, cached: true };
  }
  return { method: field.empty ? "type" : "fill" };
}

function remember(file, value) {
  const temp = file + "." + randomUUID();
  try {
    fs.mkdirSync(path.dirname(file), { recursive: true, mode: 0o700 });
    fs.writeFileSync(temp, value, { mode: 0o600, flag: "wx" });
    fs.renameSync(temp, file);
    return true;
  } catch {
    try { fs.unlinkSync(temp); } catch {}
    return false;
  }
}

function visible(selector) {
  return { command: "is", input: { predicate: "visible", selector } };
}

function wait(selector, timeoutMs = 5000) {
  return { command: "wait", input: { kind: "selector", selector, timeoutMs } };
}

function stepsFor(field, method) {
  const steps = [];
  function add(stage, step) { steps.push({ stage, step }); }
  if (field.open) add("open", { command: "press", input: { selector: field.open } });
  if (field.iosSearch) add("input");
  if (field.input) {
    if (field.androidSearch && method === "fill") add("inputReady", wait(field.input));
    if (method === "fill") {
      add("input", { command: "fill", input: { selector: field.input, text: field.text } });
    } else {
      if (method === "type") add("focus", { command: "press", input: { selector: field.input } });
      add("focused", wait(field.input + " " + field.empty + " editable=true focused=true", 2500));
      add("input", { command: "type", input: { text: field.text } });
    }
    if (field.androidSearch) add("typed", wait(field.input + ' value="' + field.text + '"', 2500));
  }
  if (field.option) {
    add("results", wait(field.option));
    if (field.iosSearch || field.androidSearch) add("unique", visible(field.option));
    add("option", { command: "press", input: { selector: field.option } });
  }
  add("echo", wait(field.expect));
  add("verify", visible(field.expect));
  return steps;
}

async function deviceBatch(target, steps) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "smoke-form-"));
  const filename = path.join(dir, "steps.json");
  try {
    fs.writeFileSync(filename, JSON.stringify(steps), { mode: 0o600 });
    const args = [...target, "batch", "--steps-file", filename, "--on-error", "stop", "--json"];
    const result = await execute(path.join(__dirname, "mobile-e2e.sh"), args, { maxBuffer: 4194304 })
      .catch(error => error);
    if (!result.stdout) throw new Error("driver_unavailable");
    try { return JSON.parse(result.stdout); } catch { throw new Error("invalid_driver_output"); }
  } finally {
    fs.rmSync(dir, { recursive: true, force: true });
  }
}

async function batch(run, steps, record, probe = false) {
  const reply = await run(steps.map(item => item.step));
  const details = reply.error?.details;
  const results = reply.success ? reply.data?.results : details?.partialResults;
  for (const [index, result] of (results || []).entries()) {
    const { step, stage } = steps[index];
    record.timings.push({ stage, ms: result.durationMs });
    if (!result.ok || result.command !== step.command ||
        (step.command === "is" && result.data?.pass !== true)) {
      record.at = stage;
      throw new Error("condition_unverified");
    }
  }
  if (!reply.success) {
    const failed = steps[details?.step - 1];
    if (probe && failed?.stage === "probe" && details.reason === "selector_not_found" &&
        details.dispatched === "no" &&
        results?.length === steps.length - 1) return false;
    record.at = failed?.stage || "batch";
    record.dispatched = details?.dispatched;
    record.diagnosticId = reply.error?.diagnosticId;
    throw new Error(details?.reason || reply.error?.code || "batch_failed");
  }
  if (results?.length !== steps.length) throw new Error("incomplete_batch");
  return true;
}

function networkSummary(result) {
  const issues = [];
  for (const sequence of result.matchedRequests || []) {
    const request = result.requests.find(row => row.sequence === sequence);
    const checks = Object.entries(request.checks).filter(([, state]) => state !== "match");
    if (checks.length || !(request.status >= 200 && request.status < 300)) {
      issues.push({ sequence, status: request.status, checks: Object.fromEntries(checks) });
    }
  }
  const requests = result.requests.filter(row => result.matchedRequests.includes(row.sequence));
  return { state: result.state, reason: result.reason, elapsedMs: result.elapsedMs, issues,
    durationsMs: requests.map(row => row.durationMs).filter(Number.isFinite) };
}

function timingSummary(fields) {
  const totals = { driverMs: 0, uiWaitMs: 0, fieldMs: 0, nativeLogMs: 0, networkMs: [] };
  const waits = new Set(["ready", "inputReady", "focused", "typed", "filter", "results", "echo"]);
  for (const field of fields) {
    totals.fieldMs += field.ms;
    totals.nativeLogMs += field.nativeLogMs || 0;
    for (const { stage, ms } of field.timings) {
      if (!Number.isFinite(ms)) continue;
      if (waits.has(stage)) totals.uiWaitMs += ms;
      else totals.driverMs += ms;
    }
    if (field.network?.durationsMs.length) totals.networkMs.push(...field.network.durationsMs);
    else if (field.native) {
      for (const item of field.native.requests) {
        if (Number.isFinite(item.networkMs)) totals.networkMs.push(item.networkMs);
      }
    }
  }
  return totals;
}

async function observe(config, action, record) {
  const child = spawn(process.execPath, [relay, config], { stdio: ["pipe", "pipe", "pipe"] });
  const closed = once(child, "close");
  const lines = createInterface({ input: child.stdout })[Symbol.asyncIterator]();
  child.stdin.on("error", () => {});
  child.stderr.resume();
  async function receive() {
    const line = await lines.next();
    if (line.done) throw new Error("collector_closed");
    return JSON.parse(line.value);
  }
  try {
    for (const state of ["ready", "action_marked", "ui_done"]) {
      const message = await receive();
      if (message.state !== state) throw new Error(message.reason || "collector_not_ready");
      if (state === "ready") child.stdin.write("action\n");
      if (state === "action_marked") {
        await action();
        child.stdin.write("ui-done\n");
      }
    }
    const result = await receive();
    record.network = networkSummary(result);
    if (result.state !== "finished") throw new Error(result.reason || "incomplete_evidence");
  } finally {
    if (!record.network && child.exitCode === null) child.kill("SIGINT");
    await closed;
  }
}

async function executeField(run, plan, field, target, record, getSearch, markNative) {
  const probe = [{ stage: "page", step: visible(plan.page) }];
  if (field.ready) probe.push({ stage: "ready", step: wait(field.ready) });
  probe.push({ stage: "probe", step: visible(field.expect) });
  if (await batch(run, probe, record, true)) {
    if (field.observe) throw new Error("trigger_already_satisfied");
    return "already_matched";
  }
  let file, command;
  if (field.iosSearch) {
    record.method = "ios-search";
    file = layoutPath(field, target[1]);
    field = resolveLayout(field, file, record);
    command = await getSearch();
  } else {
    file = strategyPath(plan, field, target[0]);
    Object.assign(record, chooseMethod(file, field));
  }
  const steps = stepsFor(field, record.method);
  async function dispatch(segment) {
    const index = segment.findIndex(item => item.stage === "input" && !item.step);
    if (index < 0) return batch(run, segment, record);
    if (index > 0) await batch(run, segment.slice(0, index), record);
    await search(field, command, record);
    if (index + 1 < segment.length) await batch(run, segment.slice(index + 1), record);
  }
  async function runSteps(segment) {
    const split = segment.findIndex(item => item.stage === field.nativeLog?.before);
    if (split < 0) return dispatch(segment);
    if (split > 0) await dispatch(segment.slice(0, split));
    markNative();
    return dispatch(segment.slice(split));
  }
  try {
    if (field.observe) {
      let split = steps.findIndex(item => item.stage === field.observe.before);
      if (steps[split - 1]?.stage === "focused") split--;
      if (split > 0) await runSteps(steps.slice(0, split));
      await observe(field.observe.config, () => runSteps(steps.slice(split)), record);
    } else {
      await runSteps(steps);
    }
  } catch (error) {
    const stale = field.iosSearch ? record.at === "locate" && error.message === "ios_search_unverified" : record.at;
    if (record.cached && stale) {
      try { fs.unlinkSync(file); } catch {}
    }
    throw error;
  }
  if (field.iosSearch && !record.cached) record.layoutSaved = saveLayout(file, field.iosSearch);
  else if (!field.iosSearch && record.method && !record.cached) remember(file, record.method);
  return field.input || field.option ? "filled" : "linked";
}

async function runForm(plan, target, run = steps => deviceBatch(target, steps), prepareSearch = simulatorSearch) {
  if (plan.fields?.some(field => field?.androidSearch)) {
    requirePlan(target[0] === "android", "invalid_android_search");
    plan = { ...plan, fields: plan.fields.map(field => field.androidSearch ? androidField(field) : field) };
  }
  validate(plan, target[0]);
  let searchSession;
  const getSearch = () => searchSession ??= prepareSearch(target[1]);
  const started = performance.now();
  const fields = [];
  for (const field of plan.fields) {
    const record = { id: field.id, timings: [] };
    const start = performance.now();
    let nativeStart = field.nativeLog?.before ? null : Date.now();
    fields.push(record);
    try {
      record.state = await executeField(run, plan, field, target, record, getSearch, () => {
        nativeStart = Date.now();
      });
    } catch (error) {
      record.state = "stopped";
      record.reason = error.message;
      break;
    } finally {
      record.ms = elapsed(start);
      if (field.nativeLog && record.state !== "already_matched") {
        const logStart = performance.now();
        record.native = nativeStart === null ? { state: "not_triggered", requests: [] } :
          await nativeNetwork.collect(field.nativeLog, target, nativeStart, Date.now());
        record.nativeLogMs = elapsed(logStart);
      }
    }
  }
  const timing = timingSummary(fields);
  const networkReview = fields.filter(field => field.network?.issues.length || (field.native &&
    (field.native.state !== "observed" || field.native.requests.some(row => row.status < 200 || row.status >= 300))))
    .map(field => field.id);
  if (fields.length > 1 && fields.at(-1).state !== "stopped") {
    const checks = plan.fields.map(field => ({ stage: field.id, step: visible(field.expect) }));
    const review = { timings: [] };
    try {
      await batch(run, checks, review);
    } catch (error) {
      return { state: "stopped", fields, timing, networkReview, elapsedMs: elapsed(started),
        recheck: { ...review, reason: error.message }, pending: [] };
    }
  }
  const stopped = fields.at(-1).state === "stopped";
  return { state: stopped ? "stopped" : "ui_verified", fields, timing, networkReview, elapsedMs: elapsed(started),
    pending: plan.fields.slice(fields.length).map(field => field.id) };
}

module.exports = { runForm };

if (require.main === module) {
  const target = process.argv.slice(2, 5);
  Promise.resolve().then(() => {
    const plan = JSON.parse(fs.readFileSync(process.argv[5], "utf8"));
    return runForm(plan, target);
  }).then(result => {
    if (process.env.AUTO_SMOKE_TIMELINE) {
      const end = Date.now();
      try {
        fs.appendFileSync(process.env.AUTO_SMOKE_TIMELINE,
          JSON.stringify({ phase: "form", start: end - result.elapsedMs, end, ...result.timing }) + "\n",
          { mode: 0o600 });
      } catch { result.timingSaved = false; }
    }
    console.log(JSON.stringify(result));
    if (result.state === "stopped") process.exitCode = 2;
  }).catch(error => {
    const reason = error.diagnostic?.reason || (/^[a-z_]+$/.test(error.message) ? error.message : "invalid_plan");
    console.error(JSON.stringify({ state: "invalid", reason }));
    process.exitCode = 1;
  });
}
