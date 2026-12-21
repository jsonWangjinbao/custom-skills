# 微信小程序 · 开发者工具模拟器

从 project.config.json、miniprogramRoot、app.json 和构建脚本确认目标项目、编译目录及路由。对于 Taro/uni-app，先确认本次变更已经编译到开发者工具实际打开的目录。复用微信开发者工具内的测试登录态，遇登录失效时报告阻塞。

优先跑项目现有小程序自动化。否则使用项目或本机已安装的 miniprogram-automator。已有项目自动化 WS 地址时用 connect；未开启自动化时，用 automator.launch 指向该项目和本机开发者工具 CLI（macOS 常见路径 /Applications/wechatwebdevtools.app/Contents/MacOS/cli）。核对服务端口设置和开发者工具登录状态，区分 IDE HTTP 服务端口与自动化 WS 端口。只使用为当前项目核实的本机端点。缺依赖时指出缺的是 IDE、授权、编译产物还是驱动。

从目标项目或用户工具目录解析 automator 包。工具初始化见 [首次安装与定向修复](setup.md)。使用 skill 自带的 scripts/wechat.cjs 管理连接，以下代码放入临时脚本的 async main() 中执行。projectPath 指向含 project.config.json 的实际项目。wsEndpoint 和 cliPath 按选用的连接方式提供。

```js
const assert = require('node:assert/strict');
const { withMiniProgram, waitValue } = require(wechatHelperPath); // skill 中 scripts/wechat.cjs 的绝对路径
await withMiniProgram({ projectPath, wsEndpoint, cliPath }, async mini => {
  const page = await mini.currentPage();
  assert.equal(page.path, expectedListRoute);
  await page.waitFor(orderSelector);
  await (await page.$(orderSelector)).tap();
  await waitValue(async () => (await mini.currentPage())?.path, expectedDetailRoute);
  await waitValue(async () => {
    const detail = await mini.currentPage();
    if (detail?.path !== expectedDetailRoute) return undefined;
    return (await detail.$(numberSelector))?.text();
  }, expectedNumber);

});
```

选择器、路由和测试单号取自本次用例。报告注明「微信开发者工具模拟器」和实测结果。已有 IDE 会话通过 disconnect 释放自动化连接。

连接器按项目 appId 与运行时 wx.getAccountInfoSync 核对身份。相同 appId 的不同工作树另用 verifyBuild 回调核对可读的构建标识；无法核实时报告构建待核实。整个旅程放在同一个回调中，包括按需返回列表后确认原筛选。waitValue 仅轮询只读字段，允许 describe 回传脱敏的最后一次观测。

连接、身份校验、构建校验及整个业务回调分别有 30 秒时限，可用 `timeoutMs` 设置；连接释放默认 2 秒，可用 `disconnectTimeoutMs` 设置，两者均须大于 0 且最多 180000 毫秒。超时报出具体阶段并尝试有期限的断开，迟到的连接也会释放。业务失败与清理失败同时发生时一并报告。超时不保证 IDE 里的动作已停止；先核实执行与写入状态，不自动重放。
