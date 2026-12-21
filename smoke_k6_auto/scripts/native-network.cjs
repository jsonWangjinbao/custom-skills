"use strict";

const { execFile } = require("node:child_process");
const { promisify } = require("node:util");
const execute = promisify(execFile);

function validateLog(spec) {
  return [spec?.process, spec?.tag].every(value => typeof value === "string" && /^[\w.-]{1,128}$/.test(value)) &&
    typeof spec.path === "string" && /^\/[\w./-]+$/.test(spec.path);
}

function parseLog(output, spec, start, end) {
  const records = new Map();
  for (const line of output.split("\n")) {
    const timestamp = line.match(/^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d{3}|\d{10}\.\d{3})/);
    if (!timestamp) continue;
    const time = timestamp[1].includes(" ") ? Date.parse(timestamp[1].replace(" ", "T")) :
      Math.round(Number(timestamp[1]) * 1000);
    if (!(time >= start && time <= end)) continue;
    const event = line.match(/\brequest_(start|end)\b/);
    const fields = Object.fromEntries([...line.matchAll(/\b(id|path|status|elapsed_ms|network_ms)=([^\s]+)/g)]
      .map(match => [match[1], match[2]]));
    if (!event || !fields.id || fields.path?.split("?")[0] !== spec.path) continue;
    if (event[1] === "start") {
      if (records.has(fields.id)) return { state: "ambiguous", requests: [] };
      records.set(fields.id, { startMs: time - start });
    } else {
      const entry = records.get(fields.id);
      if (!entry || !/^-?\d{1,3}$/.test(fields.status)) continue;
      if (entry.status !== undefined) return { state: "ambiguous", requests: [] };
      entry.status = Number(fields.status);
      entry.endMs = time - start;
      if (/^\d+$/.test(fields.network_ms)) entry.networkMs = Number(fields.network_ms);
      if (/^\d+$/.test(fields.elapsed_ms)) entry.elapsedMs = Number(fields.elapsed_ms);
    }
  }
  const requests = [...records.values()];
  let state = "observed";
  if (!requests.length) state = "unobserved";
  else if (requests.length > 1) state = "multiple";
  else if (requests[0].status === undefined) state = "pending";
  return { state, requests };
}

async function collect(spec, [platform, device], start, end) {
  const options = { timeout: 8000, maxBuffer: 2_000_000 };
  try {
    if (!validateLog(spec)) throw Error("invalid_log");
    if (platform === "ios") {
      const predicate = 'process == "' + spec.process + '" AND eventMessage CONTAINS "[' + spec.tag + ']"';
      const seconds = Math.ceil((Date.now() - start) / 1000) + 2;
      const log = await execute("xcrun", ["simctl", "spawn", device, "log", "show", "--last", seconds + "s",
        "--style", "compact", "--predicate", predicate], options);
      return parseLog(log.stdout, spec, start, end);
    }
    if (platform !== "android" || !/^emulator-\d+$/.test(device)) throw Error("invalid_device");
    const adb = args => execute("adb", ["-s", device, ...args], options);
    const pid = (await adb(["shell", "pidof", spec.process])).stdout.trim();
    if (!/^\d+$/.test(pid)) throw Error("unknown_process");
    const before = Date.now();
    const clock = Number((await adb(["shell", "date", "+%s%3N"])).stdout.trim());
    if (!Number.isSafeInteger(clock) || clock < 1e12) throw Error("unknown_clock");
    const offset = clock - Math.round((before + Date.now()) / 2);
    const log = await adb(["logcat", "-d", "-v", "epoch", "--pid=" + pid, "-T", "1000", spec.tag + ":V", "*:S"]);
    return parseLog(log.stdout, spec, start + offset, end + offset);
  } catch {
    return { state: "unavailable", requests: [] };
  }
}

module.exports = { collect, parseLog, validateLog };
