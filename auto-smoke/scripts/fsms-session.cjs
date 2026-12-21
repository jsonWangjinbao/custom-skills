"use strict";

// probe performs the project's read-only, account-aware business check.
async function ensureFsmsSession(page, { localOrigin, testLogin, probe }) {
  const original = new URL(page.url());
  const loopback = ["localhost", "127.0.0.1", "[::1]"];
  if (original.username || original.password || !loopback.includes(original.hostname) || original.origin !== localOrigin ||
      !["http:", "https:"].includes(original.protocol)) {
    throw new Error("FSMS 恢复仅适用于已确认的本地开发页");
  }

  const check = async () => {
    if (new URL(page.url()).origin !== localOrigin) return "blocked";
    const result = await probe(page);
    return ["ok", "expired"].includes(result) ? result : "blocked";
  };

  let result = await check();
  if (result !== "expired") return result;
  const local = new URL(original.href);
  local.searchParams.set("__login_scene", "force_update");
  await page.goto(local.href, { waitUntil: "domcontentloaded" });
  result = await check();
  if (result !== "expired") return result;

  // Pass only the local route to SSO. Original business parameters stay local.
  if (!testLogin) return "blocked";
  const login = new URL(testLogin);
  if (login.protocol !== "https:" || login.username || login.password ||
      login.hostname !== "login-web.idaas.ali-test.xlbsoft.com") {
    throw new Error("请核对 FSMS 测试 SSO 入口");
  }
  const callback = new URL(localOrigin);
  callback.pathname = original.pathname;
  callback.searchParams.set("__login_scene", "force_update");
  login.searchParams.set("redirect_url", callback.href);
  await page.goto(login.href, { waitUntil: "domcontentloaded" });
  try {
    await page.waitForURL(url => url.origin === localOrigin && url.pathname === original.pathname,
      { timeout: 30000, waitUntil: "domcontentloaded" });
  } catch (error) {
    if (error.name === "TimeoutError") return "blocked";
    throw error;
  }
  if (page.url() !== local.href) await page.goto(local.href, { waitUntil: "domcontentloaded" });
  return (await check()) === "ok" ? "ok" : "blocked";
}

module.exports = { ensureFsmsSession };
