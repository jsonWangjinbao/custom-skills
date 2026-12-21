"use strict";

const { execFile } = require("node:child_process");
const { access, constants } = require("node:fs/promises");
const os = require("node:os");
const path = require("node:path");
const { setTimeout: delay } = require("node:timers/promises");
const { promisify } = require("node:util");

const execute = promisify(execFile);
const axe = process.env.AUTO_SMOKE_AXE || path.join(os.homedir(), ".local/share/auto-smoke/ios-search/axe");

function validateSearch(field, platform) {
  const { point, resultPoint, placeholder, title, titlePoint, failure, alternatePoints } = field.iosSearch;
  const validPoint = value => Array.isArray(value) && value.length === 2 &&
    value.every(number => Number.isInteger(number) && number >= 0);
  const points = [point, titlePoint, resultPoint];
  const full = points.every(validPoint);
  if (platform !== "ios" || !field.open || field.method || !field.option ||
      (!full && points.some(value => value !== undefined)) ||
      (alternatePoints !== undefined && (!Array.isArray(alternatePoints) || alternatePoints.length > 2 ||
        !alternatePoints.every(validPoint))) ||
      (failure !== undefined && (!validPoint(failure?.point) || typeof failure.label !== "string" || !failure.label.trim())) ||
      typeof placeholder !== "string" || !placeholder.trim() ||
      typeof title !== "string" || !title.trim() ||
      !/^[a-zA-Z0-9][a-zA-Z0-9_-]{0,31}$/.test(field.text) ||
      !/^label="[^"]+"( role=text)?$/.test(field.option)) {
    throw new Error("invalid_ios_search");
  }
  return full;
}

async function simulatorSearch(udid) {
  const devices = await execute("xcrun", ["simctl", "list", "devices", "booted", "-j"], { timeout: 5000 });
  const booted = Object.entries(JSON.parse(devices.stdout).devices).some(([runtime, list]) =>
    runtime.includes(".iOS-") && list.some(device => device.udid === udid && device.state === "Booted"));
  if (!booted) throw new Error("ios_simulator_required");
  try {
    await access(axe, constants.X_OK);
  } catch {
    if (process.env.AUTO_SMOKE_AXE) throw new Error("ios_search_tool_missing");
    try {
      await execute("sh", [path.join(__dirname, "install-ios-search.sh")], { timeout: 120000 });
      await access(axe, constants.X_OK);
    } catch {
      throw new Error("ios_search_install_failed");
    }
  }
  return async function command(...args) {
    try {
      const { stdout } = await execute(axe, [...args, "--udid", udid], { timeout: 5000 });
      if (args[0] === "describe-ui") return JSON.parse(stdout);
    } catch {
      throw new Error("ios_search_command_failed");
    }
  };
}

async function search(field, command, record) {
  const { point, resultPoint, placeholder, title, titlePoint, failure, alternatePoints = [] } = field.iosSearch;
  const option = field.option.split('"')[1];
  const read = location => command("describe-ui", "--point", location.join(","));
  const isSearch = node => node?.subrole === "AXSearchField" && node.enabled === true &&
    node.AXLabel === placeholder && Number.isInteger(node.pid);
  async function poll(location, matches, timeout, checkFailure, alternatives = []) {
    const end = performance.now() + timeout;
    let interval = 100;
    do {
      for (const current of [location, ...alternatives]) {
        const node = await read(current);
        if (matches(node)) return node;
        if (performance.now() >= end) break;
      }
      if (checkFailure) await checkFailure();
      await delay(interval);
      interval = Math.min(500, interval * 2);
    } while (performance.now() < end);
    throw new Error("ios_search_unverified");
  }
  async function measure(stage, task) {
    record.at = stage;
    const start = performance.now();
    try {
      return await task();
    } finally {
      record.timings.push({ stage, ms: Math.round(performance.now() - start) });
    }
  }
  const pid = await measure("locate", async () => {
    const header = await poll(titlePoint, node => node?.AXLabel === title && node.type === "Heading", 3000);
    const input = await poll(point, node => isSearch(node) && node.pid === header.pid, 2000);
    if (input.AXValue !== placeholder && input.AXValue !== "") throw new Error("ios_search_not_empty");
    return input.pid;
  });
  await measure("focus", async () => {
    const start = performance.now();
    await command("tap", "-x", String(point[0]), "-y", String(point[1]));
    const remaining = 650 - (performance.now() - start);
    if (remaining > 0) await delay(remaining);
    const input = await read(point);
    if (!isSearch(input) || input.pid !== pid || ![placeholder, ""].includes(input.AXValue)) {
      throw new Error("ios_search_changed");
    }
  });
  await measure("input", async () => {
    let prefix = "";
    for (const key of field.text) {
      await command("type", "--layout", "us", key);
      prefix += key;
      await poll(point, node => isSearch(node) && node.pid === pid && node.AXValue === prefix, 1500);
    }
  });
  async function checkFailure() {
    const message = await read(failure.point);
    if (message?.pid === pid && message.AXLabel === failure.label) {
      throw new Error("ios_search_load_failed");
    }
  }
  await measure("filter", () => poll(resultPoint, node =>
    node?.pid === pid && node.enabled && node.type !== "TextField" &&
      (node.AXLabel === option || node.AXLabel?.startsWith(option + "，") ||
        node.AXLabel?.startsWith(option + ", ")), 12000, failure && checkFailure, alternatePoints));
  delete record.at;
}

module.exports = { simulatorSearch, search, validateSearch };
