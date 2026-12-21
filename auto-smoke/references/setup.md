# 首次安装与定向修复

先用本次选择的端和驱动运行 `scripts/setup.py`。它先查本机的 `~/.local/share/auto-smoke/ready-v1/` 就绪标记。已有标记直接继续。首次才核对依赖，发现缺少命令行工具时安装到用户目录。配置与工具安装成功后重新运行一次，保存就绪标记。出现工具被移除、版本不兼容、换 Chrome 配置目录等情况时，只对受影响的目标复查。排查用 `--check-only` 可只检查而跳过 npm 安装。

每次初始化都返回当前实际 `skill_dir` 和本轮 `run_id`。ID 优先沿用传入的 `AUTO_SMOKE_RUN_ID`，其次为 `CODEX_THREAD_ID`，均没有时生成 UUID。AI 在本轮后续命令中显式传回该 ID；不要每次操作都重新初始化。缓存命中只跳过工具探测，不复用其他聊天的运行身份。

Web 按实际路径检查。Playwright MCP 路径需要当前宿主提供 MCP 工具和所选 Chrome 配置中的官方扩展。沿用现有 Playwright CLI 常驻连接时，检查 CLI 和扩展。使用项目已有的自动化时沿用项目约定。iOS 与 Android 分开记就绪，微信按项目与连接方式记就绪。标记管理的是已装工具。页面授权、登录、设备是否在线和构建是否匹配，按本次目标的实际状态处理。

| 缺项 | 处理方式 |
| --- | --- |
| `@playwright/cli`、`agent-device` 或 `miniprogram-automator` | 脚本优先复用已可用的工具，缺少时用 npm 安装到用户工具目录。若自动安装失败，核对本机 npm 仓库、网络与权限后重试。业务依赖里已有的小程序驱动优先使用。 |
| `playwright-mcp` | 看当前宿主的工具列表与已登记服务器。已登记但当前聊天未加载时，使用宿主的重载入口。确实缺少时，AI 用宿主可用的 MCP 配置入口注册一次。若宿主要求用户操作，使用下方命令或在宿主的 MCP 设置中添加同样的 stdio 配置。重载后看到 Playwright 工具时，用 `--mcp-available` 完成登记。 |
| `playwright-chrome-extension` 或 `google-chrome` | 提示用户安装 [Chrome](https://www.google.com/chrome/) 和 [Playwright Extension](https://chromewebstore.google.com/detail/playwright-extension/mmlmfjhmonkocbjadbfplnigmagldckm)。扩展安装在要复用登录态的 Chrome 配置中。首次连接时按扩展提示选择已有业务页签。非默认配置用 `--profile` 指定目录名，驱动也须连接到该配置。 |
| `node-20.0` 或 `node-22.12` | AI 优先通过本机已有的版本管理器选择或安装符合要求的 Node。无法在当前宿主安装时，提示用户从 [Node.js 下载](https://nodejs.org/en/download) 安装对应版本，再验证 `node --version`。 |
| `xcode-simctl` | 提示用户安装 [Xcode](https://developer.apple.com/xcode/)，首次打开完成初始化，并在 Xcode 的 Settings → Components 安装目标 iOS Simulator runtime。命令行工具选完整 Xcode，再执行 `xcrun simctl list devices`。 |
| `android-adb` | 已有 SDK 时将 `platform-tools` 放到当前命令的 PATH。如果本机有 `sdkmanager` 且 SDK 许可已接受，AI 可用 `sdkmanager platform-tools` 补装。需人工安装时，在 [Android Studio](https://developer.android.com/studio) 的 SDK Manager 安装 Android SDK Platform-Tools，并在 Device Manager 创建或启动项目所需的模拟器。用 `adb devices -l` 核对设备。 |
| `wechat-devtools` | 提示用户安装 [微信开发者工具](https://developers.weixin.qq.com/miniprogram/dev/devtools/download.html)，登录，在设置里按需开启服务端口。CLI 非默认路径用 `--wechat-cli <路径>` 指定。已有目标项目的自动化会话时用 `--existing-ide` 检查接入所需工具。 |
| `driver-override` | 修正当前指定的 `AUTO_SMOKE_PLAYWRIGHT_CLI` 或 `AUTO_SMOKE_AGENT_DEVICE`。以实际使用的命令为准。 |

官方 Playwright MCP 的一次性注册方式如下。只执行当前宿主所需的命令，并先核实服务器名称尚未配置。

```sh
codex mcp add playwright -- npx -y @playwright/mcp@latest --extension
qoder mcp add -s user playwright -- npx -y @playwright/mcp@latest --extension
```

Qoder CLI 可用 `/mcp reload` 重载。桌面宿主按实际 MCP 面板或新聊天加载工具。保留已有的命令和用户授权设置。[Codex 配置](https://learn.chatgpt.com/docs/extend/mcp?surface=cli) · [Qoder 配置](https://docs.qoder.com/cli/mcp-servers) · [Playwright 扩展](https://github.com/microsoft/playwright/blob/main/packages/extension/README.md)
