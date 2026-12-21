const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const os = require("node:os");
const { runForm } = require("../scripts/mobile-form.cjs");
const { parseLog } = require("../scripts/native-network.cjs");
const { search, validateSearch } = require("../scripts/ios-search.cjs");

const target = ["ios", "simulator", "test"];
const store = { id: "store", open: 'id="store"', input: 'id="query"', empty: 'label="Search"',
  text: "TEST-01", option: 'label="Store A"', expect: 'label="Store, A"' };
const linked = { id: "region", expect: 'label="Region, West"' };
const plan = { page: 'label="Order"', build: "1", fields: [store, linked] };

test("native log correlates only same-window request IDs and strips private details", () => {
  const start = 1700000000000;
  const rows = [
    "1699999999.999 request_start id=old path=/stores",
    "1700000000.010 request_end id=old path=/stores status=503",
    "1700000000.020 request_start id=new path=/stores?token=private",
    "1700000000.030 request_end id=new path=/other status=401",
    "1700000000.100 request_end id=new path=/stores status=200 network_ms=79",
    "1700000000.130 request_start id=late path=/stores",
  ].join("\n");
  const parsed = parseLog(rows, { path: "/stores" }, start, start + 120);
  assert.deepEqual(parsed, { state: "observed", requests: [{ startMs: 20, endMs: 100, status: 200, networkMs: 79 }] });
  assert.equal(parseLog(rows, { path: "/stores" }, start, start + 150).state, "multiple");
  assert.equal(parseLog(rows, { path: "/stores" }, start, start + 40).state, "pending");
});

test("Android autofocus verifies input and unique result in one action batch", async context => {
  workspace(context);
  const field = { id: "shop", open: 'id="choose"', option: 'label="North"', text: "N01",
    androidSearch: { resourceId: "example.app:id/search", placeholder: "Search", autoFocus: true },
    expect: 'label="Shop, North"' };
  const calls = [];
  const result = await runForm({ ...plan, fields: [field] }, ["android"], steps => {
    calls.push(steps);
    return calls.length === 1 ? missing(steps) : success(steps);
  });
  assert.equal(result.state, "ui_verified");
  assert.deepEqual(calls[1].map(step => step.command), ["press","wait","type","wait","wait","is","press","wait","is"]);
  assert.match(calls[1][3].input.selector, /value="N01"/);
  assert.ok(result.timing.driverMs > 0 && result.timing.uiWaitMs > 0);
  await assert.rejects(runForm({ ...plan, fields: [field] }, ["ios"]), /invalid_android_search/);
});

const native = {
  id: "warehouse", open: 'label="Warehouse, Choose"', text: "A01",
  option: 'label="Store A" role=text', expect: 'label="Warehouse, Store A"',
  iosSearch: {
    titlePoint: [120, 60], title: "Select", point: [75, 120], placeholder: "Search", resultPoint: [100, 210],
  },
};

test("native search uses only current points and verifies the typed value and result", async () => {
  const calls = [];
  let typed = "";
  const command = async (verb, ...args) => {
    calls.push(verb);
    if (verb === "type") typed += args.at(-1);
    if (verb !== "describe-ui") return;
    assert.equal(args[0], "--point");
    if (args[1] === "120,60") return { type: "Heading", AXLabel: "Select", pid: 10 };
    if (args[1] === "75,120") return {
      pid: 10, enabled: true, subrole: "AXSearchField", AXLabel: "Search", AXValue: typed || "Search",
    };
    return { type: "Button", pid: 10, enabled: true, AXLabel: "Store A，address" };
  };
  const record = { timings: [] };
  await search(native, command, record);
  assert.equal(typed, "A01");
  assert.deepEqual(calls, ["describe-ui", "describe-ui", "tap", "describe-ui",
    "type", "describe-ui", "type", "describe-ui", "type", "describe-ui", "describe-ui"]);
  assert.deepEqual(record.timings.map(item => item.stage), ["locate", "focus", "input", "filter"]);
});

test("native search distinguishes a load failure from missing results", async () => {
  const failure = { point: [150, 410], label: "Load failed" };
  const field = { ...native, iosSearch: { ...native.iosSearch, failure } };
  validateSearch(field, "ios");
  let typed = "";
  const command = async (verb, ...args) => {
    if (verb === "type") typed += args.at(-1);
    if (verb !== "describe-ui") return;
    if (args[1] === "120,60") return { type: "Heading", AXLabel: "Select", pid: 10 };
    if (args[1] === "150,410") return { pid: 10, AXLabel: "Load failed" };
    if (args[1] === "100,210") return { pid: 10, AXLabel: "Store AB", type: "Button", enabled: true };
    return { pid: 10, enabled: true, subrole: "AXSearchField", AXLabel: "Search", AXValue: typed };
  };
  await assert.rejects(search(field, command, { timings: [] }), /ios_search_load_failed/);
  assert.equal(typed, "A01");
});

test("native search refuses a stale value, a changed process and incompatible targets", async () => {
  assert.throws(() => validateSearch(native, "android"), /invalid_ios_search/);
  assert.throws(() => validateSearch({ ...native, text: "A01\n" }, "ios"), /invalid_ios_search/);
  for (const existing of ["old", ""]) {
    let tapped = false;
    const command = async (verb, ...args) => {
      assert.notEqual(verb, "type");
      if (verb === "tap") tapped = true;
      if (args[1] === "120,60") return { type: "Heading", AXLabel: "Select", pid: 10 };
      return { pid: tapped ? 11 : 10, enabled: true, subrole: "AXSearchField",
        AXLabel: "Search", AXValue: existing };
    };
    await assert.rejects(search(native, command, { timings: [] }), /ios_search_(not_empty|changed)/);
    assert.equal(tapped, !existing);
  }
});

function workspace(context) {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), "smoke-form-test-"));
  context.mock.method(os, "homedir", () => dir);
  context.after(() => fs.rmSync(dir, { recursive: true, force: true }));
  return dir;
}

function success(steps) {
  return { success: true, data: { results: steps.map(({ command }) =>
    ({ command, ok: true, durationMs: 1, data: { pass: true } })) } };
}

function missing(steps) {
  return { success: false, error: { details: { step: steps.length, dispatched: "no",
    reason: "selector_not_found", partialResults: success(steps.slice(0, -1)).data.results } } };
}

test("reuse only validated iOS geometry across runs and resolve the current option", async context => {
  const dir = workspace(context);
  const compact = { ...native, iosSearch: { title: "Select", placeholder: "Search" } };
  const full = { ...native, iosSearch: { ...native.iosSearch, alternatePoints: [[101, 310]] } };
  let typed = "";
  let label = "Store A";
  let opened = 0;
  const prepare = () => async (verb, ...args) => {
    if (verb === "type") typed += args.at(-1);
    if (verb !== "describe-ui") return;
    switch (args[1]) {
      case "120,60": return { type: "Heading", AXLabel: "Select", pid: 10 };
      case "75,120": return { pid: 10, enabled: true, subrole: "AXSearchField", AXLabel: "Search", AXValue: typed };
      case "100,210": return { type: "Button", pid: 10, enabled: true, AXLabel: "Unrelated" };
      case "101,310": return { type: "Button", pid: 10, enabled: true, AXLabel: label };
      default: throw Error("unexpected point");
    }
  };
  function run(steps) {
    if (steps[0].command === "is") return missing(steps);
    if (steps[0].command === "press") opened++;
    return success(steps);
  }
  const fill = (field, device = target) => runForm({ ...plan, fields: [field] }, device, run, prepare);
  assert.equal((await fill(compact)).fields[0].reason, "ios_search_layout_required");
  assert.equal(opened, 0);
  assert.equal((await fill(full)).fields[0].layoutSaved, true);
  const cache = path.join(dir, ".cache", "auto-smoke", "ios-search-v1");
  const saved = fs.readFileSync(path.join(cache, fs.readdirSync(cache)[0]), "utf8");
  assert.doesNotMatch(saved, /Store A|A01|Warehouse|Search/);
  assert.equal((await fill(compact, ["ios", "other"])).fields[0].reason, "ios_search_layout_required");
  typed = "";
  label = "Store B";
  const result = await fill({ ...compact, text: "B02", option: 'label="Store B"', expect: 'label="Warehouse, Store B"' });
  assert.equal(result.state, "ui_verified");
  assert.equal(result.fields[0].cached, true);
  assert.equal(typed, "B02");
  assert.equal(opened, 2);
});

test("one search batch, skip a linked value, verify the whole group", async context => {
  workspace(context);
  const calls = [];
  const result = await runForm(plan, target, steps => {
    calls.push(steps);
    return calls.length === 1 ? missing(steps) : success(steps);
  });
  assert.equal(result.state, "ui_verified");
  assert.deepEqual(result.fields.map(field => field.state), ["filled", "already_matched"]);
  assert.deepEqual(calls[1].map(step => step.command), ["press","press","wait","type","wait","press","wait","is"]);
  assert.match(calls[1][2].input.selector, /label="Search" editable=true focused=true/);
  assert.equal(calls[1][4].input.selector, store.option);
  assert.deepEqual(calls[3].map(step => step.input.selector), [store.expect, linked.expect]);
  assert.equal(JSON.stringify(result).includes(store.text), false);
});

test("only the successful method persists, isolated by build, platform and input", async context => {
  const dir = workspace(context);
  async function search(field, build = "1", platform = "ios", fail = false) {
    const result = await runForm({ ...plan, build, fields: [field] }, [platform], steps => {
      if (steps[0].command === "is") return missing(steps);
      if (fail) return { success: false, error: { details: { step: 2, reason: "timeout" } } };
      return success(steps);
    });
    return result.fields[0];
  }
  await search({ ...store, method: "focused" });
  const cache = path.join(dir, ".cache", "auto-smoke", "forms");
  assert.deepEqual(fs.readdirSync(cache).map(name => fs.readFileSync(path.join(cache, name), "utf8")), ["focused"]);
  assert.equal((await search({ ...store, text: "B" })).cached, true);
  assert.equal((await search(store, "2")).method, "type");
  assert.equal((await search(store, "1", "android")).method, "type");
  assert.equal((await search({ ...store, input: 'id="new"' })).method, "type");
  assert.equal((await search(store, "1", "ios", true)).state, "stopped");
  assert.equal((await search(store)).method, "type");
});

test("ambiguous page or field never triggers input and late invalid plans fail before dispatch", async () => {
  let calls = 0;
  const run = () => {
    calls++;
    return { success: false, error: { code: "AMBIGUOUS_MATCH", details: { step: 2 } } };
  };
  const result = await runForm(plan, target, run);
  assert.equal(result.fields[0].reason, "AMBIGUOUS_MATCH");
  assert.deepEqual(result.pending, ["region"]);
  await assert.rejects(runForm({ ...plan, fields: [store, { ...linked, expect: 'id="region"' }] },
    target, run), /value_assertion_required/);
  await assert.rejects(runForm({ ...plan, fields: [{ ...store, empty: undefined, method: "type" }] },
    target, run));
  assert.equal(calls, 1);
});

test("wait for auto-fill without pressing, catch an earlier field cleared by a later change", async () => {
  let calls = 0;
  const result = await runForm(plan, target, steps => {
    calls++;
    assert.ok(steps.every(step => ["wait", "is"].includes(step.command)));
    if (calls === 2) return missing(steps);
    if (calls === 4) return missing(steps.slice(0, 1));
    return success(steps);
  });
  assert.equal(result.fields[1].state, "linked");
  assert.equal(result.state, "stopped");
  assert.equal(result.recheck.at, "store");
});

test("start PageSpy just before selection, require action acknowledgement and verified UI", async context => {
  const dir = workspace(context);
  const control = path.join(dir, "control");
  const config = path.join(dir, "config.json");
  fs.writeFileSync(config, JSON.stringify({ relay: "https://test.invalid", room: "test", method: "GET",
    path: "/orders", mark_action: true, control_dir: control, correlate: "id", capture_ms: 3000,
    checks: [{ id: "id", source: "query", field: ["id"], equals: "A" }] }));
  const preload = path.join(dir, "relay.cjs");
  fs.writeFileSync(preload, [
    'global.WebSocket = class extends require("node:events").EventEmitter {',
    '  addEventListener(name, handler) { this.on(name, handler) }',
    '  message(frame) { this.emit("message", { data: JSON.stringify(frame) }) }',
    '  close() {}',
    '  constructor() {',
    '    super()',
    '    setImmediate(() => this.message({type:"connect",content:{selfConnection:{address:"self"},roomConnections:[{address:"app",userId:"Client"}]}}))',
    '    process.stdin.on("data", chunk => {',
    '      if (!String(chunk).includes("action")) return',
    '      setImmediate(() => {',
    '        for (const readyState of [1,4]) this.message({type:"broadcast",content:{from:{address:"app"},',
    '          data:{role:"client",type:"network",data:{id:"one",method:"GET",url:"https://test.invalid/orders?id=A",readyState,status:200}}}})',
    '      })',
    '    })',
    '  }',
    '}'
  ].join("\n"));
  const previous = process.env.NODE_OPTIONS;
  process.env.NODE_OPTIONS = '--require="' + preload + '"';
  context.after(() => {
    if (previous === undefined) delete process.env.NODE_OPTIONS;
    else process.env.NODE_OPTIONS = previous;
  });
  const field = { ...store, observe: { before: "option", config } };
  const calls = [];
  const result = await runForm({ ...plan, fields: [field] }, target, steps => {
    calls.push([steps[0].command, fs.existsSync(path.join(control, "action_marked"))]);
    return calls.length === 1 ? missing(steps) : success(steps);
  });
  assert.deepEqual(calls, [["is",false],["press",false],["press",true]]);
  assert.equal(result.fields[0].network.state, "finished");
  assert.deepEqual(result.networkReview, []);
  assert.equal(JSON.parse(fs.readFileSync(path.join(control, "result.json"))).uiDone, true);
  const changed = JSON.parse(fs.readFileSync(config));
  changed.control_dir = path.join(dir, "second");
  changed.checks.push({ id: "expected", source: "query", field: ["id"], equals: "B" });
  fs.writeFileSync(config, JSON.stringify(changed));
  calls.length = 0;
  const mismatch = await runForm({ ...plan, fields: [field] }, target, steps => {
    calls.push(steps);
    return calls.length === 1 ? missing(steps) : success(steps);
  });
  assert.deepEqual(mismatch.networkReview, ["store"]);
  assert.deepEqual(mismatch.fields[0].network.issues, [{ sequence: 1, status: 200, checks: { expected: "mismatch" } }]);
});
