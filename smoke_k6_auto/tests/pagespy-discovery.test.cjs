const test = require("node:test");
const assert = require("node:assert/strict");
const { discover, selectRoom } = require("../scripts/pagespy-discovery.cjs");

const target = {
  relay: "https://relay.test.invalid",
  project: "test-project",
  environment: "test",
  engine: "inventory-child",
  device: "Example Simulator A",
};
const client = { userId: "Client" };

function room(address, tags = {}, connections = [client]) {
  return {
    address, group: target.project, connections,
    tags: { title: "inventory-child | test-account | Example Simulator A", ...tags },
  };
}

test("selects the online room for this project, environment, engine and exact device", () => {
  const result = selectRoom([
    { ...room("wrong-project.local"), group: "another" },
    room("prod.local", { env: "prod" }),
    room("wrong-engine.local", { title: "other-child | Example Simulator A" }),
    room("similar-device.local", { title: "inventory-child | Example Simulator AB" }),
    room("stale.local", {}, []),
    room("target.local"),
  ], target);
  assert.equal(result.state, "ready");
  assert.equal(result.room, "target.local");
  assert.equal(result.matchedRooms, 2);
  assert.equal(selectRoom([room("target.local")], { ...target, shared_relay: true }).state, "switch_unknown");
});

test("keeps off, unknown, and disconnected states distinct", () => {
  assert.equal(selectRoom([], target).state, "switch_unknown");
  assert.equal(selectRoom([], { ...target, switch_state: "on" }).state, "room_not_connected");
  assert.equal(selectRoom([], { ...target, switch_state: "off" }).state, "disabled");
  assert.equal(selectRoom([room("stale.local", {}, [])], target).state, "room_not_connected");
  assert.equal(selectRoom([room("active.local")], { ...target, switch_state: "off" }).state, "switch_conflict");
});

test("does not attach to competing or unverified clients", () => {
  assert.equal(selectRoom([room("one.local"), room("two.local")], target).state, "ambiguous");
  assert.equal(selectRoom([room("one.local", {}, [client, client])], target).state, "ambiguous");
  assert.equal(selectRoom([room("one.local", {}, null)], target).state, "room_connection_unverified");
  assert.equal(selectRoom([room("one.local", {}, [client, { userId: "Debugger" }])], target).state,
    "debugger_in_use");
});

test("distinguishes list authorization and bad response from missing rooms", async t => {
  const fetch = t.mock.method(globalThis, "fetch", async () => new Response(null, { status: 401 }));
  assert.equal((await discover(target)).state, "list_auth_required");
  assert.equal(fetch.mock.calls[0].arguments[0].pathname, "/api/v1/room/list");
  fetch.mock.mockImplementation(async () => Response.json({ success: true, data: {} }));
  assert.equal((await discover(target)).state, "invalid_room_list");
  fetch.mock.mockImplementation(async () => Response.json({ success: true, data: [] }));
  assert.equal((await discover(target)).state, "switch_unknown");
});
