"use strict";

const { readFileSync } = require("node:fs");

function normalize(value) {
  return typeof value === "string" ? value.trim().replace(/\s+/g, " ").toLowerCase() : "";
}

function readTarget(filename) {
  const target = JSON.parse(readFileSync(filename, "utf8"));
  const relay = new URL(target.relay);
  const loopback = ["localhost", "127.0.0.1", "[::1]"].includes(relay.hostname);
  if ((relay.protocol !== "https:" && !(relay.protocol === "http:" && loopback)) ||
      relay.username || relay.password || relay.pathname !== "/" || relay.search || relay.hash) {
    throw Error("relay 必须是已核实的中继源地址");
  }
  if (![target.project, target.device, target.environment].every(normalize) ||
      !["on", "off", "unknown"].includes(target.switch_state ?? "unknown") ||
      (!normalize(target.engine) && target.single_engine !== true)) {
    throw Error("需要项目组、环境、设备及目标引擎；单引擎项目须显式说明");
  }
  return { ...target, relay };
}

function selectRoom(rooms, target) {
  const matches = [];
  let projectRooms = 0;
  let deviceRooms = 0;
  for (const room of rooms) {
    if (normalize(room?.group) !== normalize(target.project)) continue;
    const tags = room.tags ?? {};
    const environment = normalize(tags.environment || tags.env);
    if (environment ? environment !== normalize(target.environment) : target.shared_relay === true) continue;
    projectRooms++;

    // Some SDKs put engine, optional account, and device in the title.
    const title = String(tags.title ?? room.title ?? "").split("|").map(normalize);
    const hasEngineTitle = title.length >= 2;
    const deviceNames = [tags.deviceId, tags.deviceName, tags.device, room.device,
      hasEngineTitle ? title.at(-1) : title[0]].map(normalize);
    if (!deviceNames.includes(normalize(target.device))) continue;
    const account = normalize(tags.account || (title.length === 3 ? title[1] : ""));
    if (normalize(target.account) && account !== normalize(target.account)) continue;
    deviceRooms++;
    const engine = normalize(tags.engine || room.engine || (hasEngineTitle ? title[0] : ""));
    if (normalize(target.engine) && engine !== normalize(target.engine)) continue;
    if (typeof room.address === "string" && /^[\w.-]{1,200}$/.test(room.address)) matches.push(room);
  }

  const countClients = room => room.connections.filter(peer => peer?.userId === "Client").length;
  const online = matches.filter(room => Array.isArray(room.connections) && countClients(room) > 0);
  const unknownPeers = matches.filter(room => !Array.isArray(room.connections)).length;
  const details = { projectRooms, deviceRooms, matchedRooms: matches.length, onlineRooms: online.length };
  const switchState = target.switch_state ?? "unknown";
  if (online.length > 1 || (online.length === 1 && countClients(online[0]) > 1)) {
    return { state: "ambiguous", ...details };
  }
  if (online.length === 1 && switchState === "off") return { state: "switch_conflict", ...details };
  if (unknownPeers) return { state: "room_connection_unverified", ...details };
  if (online.length === 1) {
    const room = online[0];
    if (room.connections.some(peer => peer?.userId === "Debugger")) {
      return { state: "debugger_in_use", room: room.address, ...details };
    }
    if (room.useSecret && !process.env.AUTO_SMOKE_PAGESPY_ROOM_SECRET) {
      return { state: "room_secret_required", ...details };
    }
    return { state: "ready", room: room.address, ...details };
  }
  if (switchState === "off") return { state: "disabled", ...details };
  if (switchState === "on" || matches.length > 0) {
    return { state: "room_not_connected", switchState, ...details };
  }
  return { state: "switch_unknown", ...details };
}

async function discover(target) {
  const endpoint = new URL("/api/v1/room/list", target.relay);
  const token = process.env.AUTO_SMOKE_PAGESPY_LIST_TOKEN;
  let response;
  try {
    response = await fetch(endpoint, {
      signal: AbortSignal.timeout(5000), redirect: "error",
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
  } catch {
    return { state: "relay_unreachable" };
  }
  if (response.status === 401 || response.status === 403) return { state: "list_auth_required" };
  if (!response.ok) return { state: "list_http_error", httpStatus: response.status };
  const list = await response.json().catch(() => null);
  if (list?.success !== true || !Array.isArray(list.data)) return { state: "invalid_room_list" };
  return selectRoom(list.data, target);
}

module.exports = { discover, selectRoom };

if (require.main === module) {
  Promise.resolve().then(() => discover(readTarget(process.argv[2]))).then(result => {
    console.log(JSON.stringify(result));
    if (result.state !== "ready") process.exitCode = 2;
  }).catch(() => {
    process.stderr.write("无法发现 PageSpy 房间，请检查本轮发现配置。\n");
    process.exitCode = 1;
  });
}
