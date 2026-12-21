---
name: auto-smoke
description: 在业务仓库直接做轻量冒烟、自测当前改动或复测指定页面。在 Web/H5、iOS 和 Android 模拟器或微信开发者工具执行主路径。支持模拟器 E2E 的控件定位、点击输入、跨页及业务断言，在聊天回报结果。登录失效时，按项目既有登录流程恢复会话；需要人工认证时提示用户。
---

# 直接执行冒烟

直接在业务仓库、当前聊天内执行。用户只说「冒烟一下」时回看本次需求、用户纠正与原型，按需求号、分支、模块找项目需求卡（如 `.auto-delivery/requirements/*.json`）或需求单。飞书资料优先本机 lark-cli。多条需求指向不同模块且无法消歧时才询问。

**Web / H5 浏览器操作只用 Playwright。** 复用已有 Chrome 和已授权页签。用户指定 MCP 时沿用 MCP。断连按[故障恢复](references/web.md#playwright-故障处理)找回原页签，仍失败标记阻塞。禁止用 AppleScript、桌面工具、裸 CDP、地址栏注入或直接调接口代跑页面。新开窗口或页签须用户明确要求。

## 1. 固定预期，复用已验证经验

- 遇到 `nut.xlbsoft.com` 的坚果链接，优先用本机 `nut-cli` 读取。比如 `/case/story/detail?id=…&source=story&plan=…`，用 `nut-cli case story-detail --story-id <id>` 查需求套件，有 `plan` 时用 `nut-cli case plan-cases --plan-id <plan>` 取指定计划的用例，无 `plan` 时用 `nut-cli case story-cases --story-id <id>`。从列表取得用例 ID 后，再用 `nut-cli case detail --case-id <用例ID>` 读步骤和预期。解析链接时保留需求和计划 ID，去除句末标点。CLI 不可用时说明具体原因，再用已授权的备选方式读取。用户明确要求回写时才执行坚果写入。
- 从用户目标、需求原文、契约、独立规则或已核实的历史行为确定输入和可观察预期。代码与同改动的测试用于定位影响面，不能单独证明业务正确。关键规则准备能区分对错的正反例。缺依据时先测可达性、操作和数据一致性，业务口径记待确认。
- 从同一业务目录执行。已知项目、平台、环境、角色和流程时按[路径记忆](references/reporting.md#路径记忆)复用入口、字段顺序、查询来源与回查方法。按本次需求复核。每次重新找数据，禁止自动重放历史写入。
- 先读[输出契约](references/reporting.md)，AI 维护本轮临时文件。执行 `python3 "$SKILL_DIR/scripts/report.py" plan plan.json`，保留摘要，在聊天展示编号、依据、前置条件、数据、操作、断言和取证点。已授权项直接继续。复测先用 [retry](references/reporting.md#增量复测) 生成范围，保留原计划、编号、轮次和历史证据。

## 2. 准备本轮环境与数据

- 用本 skill 实际目录运行 `python3 <skill>/scripts/setup.py <web-cli|web-mcp|ios|android|wechat>`。MCP 带 `--host`，确有工具时加 `--mcp-available`。微信从项目目录执行或传 `--project-path`。将返回的 `skill_dir`、`run_id` 显式用于每次调用的 `SKILL_DIR`、`AUTO_SMOKE_RUN_ID`。就绪直接继续，缺项按[首次安装](references/setup.md)自动修复并说明必须手动处理的步骤。实际工具缺失或不兼容才用 `--recheck` 定向检查。
- 涉及现有单据、状态或表单联动时运行[数据预检](references/data-preflight.md)。优先通过只读接口反查整组上游值，反查无果再限量试探。用项目登记的[数据库能力](references/database.md)查询候选，并用业务接口确认。只有数据库依赖仍未解决且预检返回 database_actions 时，按提示处理连接，已提供的连接验证后保存并原地重试。同一轮同一连接只提示一次，其他用例继续。正向用例确实缺数据时可用登记的测试接口准备前置数据。
- 每轮使用独立临时目录。设置 `AUTO_SMOKE_TIMELINE` 指向本轮新的 JSONL 文件，按[分段计时](references/timing.md)统计。临时计划、报告、截图由 AI 维护，用户要求时再固化到项目。

## 3. 按端执行

- [PC / H5](references/web.md) 优先用户指定环境，否则用 `scripts/web-target.py` 核对目标。测试基座加载本地子应用时，核实映射与构建，在基座全局菜单搜索、匹配应用层级、点击唯一结果并确认业务控件。禁止拼路由、直达 localhost 或跳过菜单，明确验深链时除外。稳定路径优先 `sequence` 或同页 MCP 回调。登录过期按项目授权流程恢复。
- [App](references/app.md) 先做本轮能力预检，复用当前构建、登录态和适用的项目运行器，探索用 agent-device。已核实路径用短批次，联动表单用 `form`。iOS 门店等原生大列表优先[局部搜索](references/app.md#ios-原生大列表)，Android 用[资源 ID 搜索](references/app.md#android-列表搜索)。提前发现 [PageSpy](references/pagespy.md) 房间，同房间串行采集，在目标动作前确认就绪。原生请求读[同次网络日志](references/app.md#原生网络取证)，检查 `networkReview`。
- [微信小程序](references/wechat.md) 复用开发者工具，核对应用和构建，同一回调中操作与断言。各端需要[附件上传或拍照](references/upload.md)时提前准备测试素材、真实入口和采集窗口。
- 写入前核对授权与目标状态。只要求新增时，先判断保存能否创建可回查记录。写入一次后按新单号或唯一组合回查。提交、催办等结果未知时先只读核实，禁止重放。真实失败给最短复现，用户要求时再修复。

## 4. 取证与交付

逐条对齐本轮操作、请求、响应、页面和回查。每个独立可视状态在恢复或跳转前截图，失败、空态和阻塞同样保留现场。同图确实覆盖多项时双向标注，展示一次。核对脱敏与可读性。截图或接口缺失保留缺口，HTTP 200 仍需核实业务码和字段。按[问题归因](references/triage.md)区分前端展示、客户端请求、后端接口或数据、鉴权或环境，证据不足标疑似或待定位。

执行 `python3 "$SKILL_DIR/scripts/report.py" result plan.json result.json`，复测带 `--previous`，有计时文件带 `--timeline`。沿用报告的结论摘要、用例结果、问题明细、未验证项与下一步、实测证据，保留全部独立截图和断言。图片用 `![证据编号](/绝对路径.png)`，空格编码为 `%20`，宿主限制时用 `--image-mode link`。退出码 2 如实交付发现和缺口，1 修正记录。
