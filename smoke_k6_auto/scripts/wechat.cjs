"use strict";

const { readFile } = require("node:fs/promises");
const { homedir } = require("node:os");
const { performance } = require("node:perf_hooks");
const path = require("node:path");

// Run the supplied business checks in an already open or explicitly selected project.
async function withMiniProgram({ projectPath, wsEndpoint, cliPath, appId, verifyBuild,
  timeoutMs = 30000, disconnectTimeoutMs = 2000 }, check) {
  if (![timeoutMs, disconnectTimeoutMs].every(ms => Number.isFinite(ms) && ms > 0 && ms <= 180000)) {
    throw Error("阶段时限必须在 0 到 180000 毫秒之间");
  }
  async function within(stage, task, ms = timeoutMs) {
    let timer;
    try {
      return await Promise.race([Promise.resolve().then(task), new Promise((_, reject) => {
        timer = setTimeout(() => reject(Error(`${stage}超时；不得自动重放，先核实执行状态`)), ms);
      })]);
    } finally { clearTimeout(timer); }
  }
  const root = path.resolve(projectPath);
  const project = JSON.parse((await readFile(path.join(root, "project.config.json"), "utf8")).replace(/^\uFEFF/, ""));
  const expectedId = appId || project.appid;
  const driver = path.join(homedir(), ".local/share/auto-smoke/wechat-driver");
  const automator = require(require.resolve("miniprogram-automator", { paths: [root, driver] }));
  let mini, ended = false, failure;
  if (wsEndpoint) {
    const url = new URL(wsEndpoint);
    if (!["ws:", "wss:"].includes(url.protocol) ||
        !["localhost", "127.0.0.1", "[::1]"].includes(url.hostname)) {
      throw new Error("请选择当前项目的本机自动化 WS 端点");
    }
  }
  const connection = Promise.resolve().then(() => wsEndpoint
    ? automator.connect({ wsEndpoint }) : automator.launch({ projectPath: root, cliPath }))
    .then(async connected => {
      if (ended) {
        try { await within("释放迟到连接", () => connected.disconnect(), disconnectTimeoutMs); }
        catch { process.stderr.write("迟到的小程序连接未能释放，请人工核实开发者工具状态\n"); }
      } else mini = connected;
    });
  try {
    await within("连接", () => connection);
    let identity = "unverified";
    if (expectedId && expectedId !== "touristappid") {
      const actual = await within("身份校验", () => mini.evaluate(() => wx.getAccountInfoSync().miniProgram.appId));
      if (!actual || actual !== expectedId) throw Error("开发者工具运行的 appId 与项目不匹配");
      identity = "verified";
    }
    const build = verifyBuild ? await within("构建校验", () => verifyBuild(mini, project)) : undefined;
    if (build === false) throw Error("开发者工具构建标识与预期不匹配");
    if (wsEndpoint && identity !== "verified" && build !== true) {
      throw Error("现有连接的项目身份待核实；请提供实际 appId 或构建校验");
    }
    return await within("业务检查", () => check(mini, { identity, build: build === true ? "verified" : "unverified" }));
  } catch (error) {
    failure = error;
    throw error;
  } finally {
    ended = true;
    if (mini) {
      try { await within("释放连接", () => mini.disconnect(), disconnectTimeoutMs); }
      catch (error) {
        if (failure) throw new AggregateError([failure, error], `${failure.message}；${error.message}`);
        throw error;
      }
    }
  }
}

// Poll a read-only observation; one slow IDE request also consumes the deadline.
async function waitValue(read, expected, { timeoutMs = 8000, describe = () => "已脱敏" } = {}) {
  const deadline = performance.now() + timeoutMs;
  let last, timer;
  const expired = () => Error("业务字段未在时限内匹配，最后观测：" + describe(last));
  try {
    const timeout = new Promise((_, reject) => { timer = setTimeout(() => reject(expired()), timeoutMs); });
    while (performance.now() < deadline) {
      last = await Promise.race([Promise.resolve().then(read), timeout]);
      if (Object.is(last, expected)) return last;
      await Promise.race([new Promise(resolve => setTimeout(resolve, 120)), timeout]);
    }
    throw expired();
  } finally { clearTimeout(timer); }
}

module.exports = { withMiniProgram, waitValue };
