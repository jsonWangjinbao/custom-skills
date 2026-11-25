# 用 Chrome 扩展完成接口联调

## 第一次接入

从本 skill 的目录运行下列命令。运行时使用 Node.js 22，host 安装器支持 macOS 与 Linux 的桌面 Chrome。可在仓库内直接使用，也可以把整个 `auto-api-debug/` 放入技能目录。

```sh
node browser/cli.mjs install-host
```

在 Chrome 打开 `chrome://extensions`，启用开发者模式，选择“加载已解压的扩展程序”，选择命令输出的 `extension` 目录。安装器注册当前用户的 Native Messaging host。它的启动器使用当前 Node 和 skill 的绝对路径，两者迁移后重新运行安装命令。切换 Chrome 用户数据目录时可给 `install-host` 传入该目录。源码权限或版本变化后在扩展管理页重新加载。

## Agent 执行步骤

1. 从用户指定的业务仓库和页面入口开始。读取接口文档，使用 [盘点规则](inventory-rules.md) 确认方法、路径、参数位置、错误码、业务成功码、页面消费位置与场景。飞书文档按项目约定优先通过本机 lark-cli 读取。缺失的业务规则记为待确认。仅有示例时，记录哪些假设来自实现或样例。
2. 对“实现并联调”，沿用项目的请求客户端、鉴权、分页和错误处理，修改 service、类型和页面绑定，运行相关静态检查和测试。对“定位问题”，先记录原始症状和基线。生成 scope 和逐场景 plan，示例见 [scope.json](../browser/example/scope.json) 与 [query.json](../browser/example/query.json)。实际 plan 与报告放在目标业务仓库的 `.claude/auto-api-debug/browser/` 或用户指定位置。
3. 在**业务仓库目录**启动 CLI，以下 `CLI` 指向 skill 中的文件。将 `serve` 保持在后台或独立终端，在同一个业务仓库目录发起 `run`。本机每个系统用户同时支持一个会话。启动前确认页面、API 环境及测试数据归属。会话环境由操作者根据部署情况指定，页面和 API 可以是不同来源。

   ```sh
   CLI=/absolute/path/to/auto-api-debug/browser/cli.mjs
   node "$CLI" serve .claude/auto-api-debug/browser/scope.json
   # 另一终端，同一业务仓库
   node "$CLI" run .claude/auto-api-debug/browser/query.json
   ```

4. 在已经登录的业务标签页点扩展图标，核对环境、页面、API 与方法路径，点击绑定。每次启动会话仅需绑定一次，可以连续跑多个场景和修复轮次。开发与测试用限定的点击、填值动作驱动业务页面。生产配置 `env: production`、`actions: []`，运行后等 CLI 输出“采集已就绪”再手动操作。仅观察授权的业务接口。诊断时保留报告中的实际环境和证据缺口。
5. 每次运行前从本地构建产物或已部署发布记录取得预期构建标识。页面有 `meta[name="app-build"]` 时在 `build` 填入该轮预期值。若构建产物有带内容哈希的脚本 URL，可使用 `buildKind: "script"` 和完整的 `build` URL。在远程站点等待相应版本部署。修复后可设置 `reload: true` 让扩展先刷新并验证构建，再触发步骤。构建值不能从出错页面反抄为修复版本。缺少可验证标识时，生产允许保留脱敏观察，结论标注证据不足。
6. 读取该轮 JSON 与报告。请求映射或页面消费有误且属于当前授权范围时，修改仓库，再运行相关检查与相同业务断言。保留所有运行 ID。默认每场景最多两轮修复，相同失败连续出现时总结已有证据。若写操作响应丢失，先查业务状态。产出模块总报告，按原始场景清单统计通过、失败、未触发及证据不足，列出修复的 `file:line`、前后 run ID、版本、未覆盖接口和外部依赖。把生产观察与测试回归分别标明。
7. 完成后结束 `serve`（Ctrl+C），或点击插件“结束绑定”。单个场景会在读取完证据后解除 debugger 附着。再次绑定前先结束旧绑定。

## 场景字段与判定

| 字段 | 填写方式 |
| --- | --- |
| `scenario` / `source` | 业务场景名、接口文档位置与版本；只写可留存的信息 |
| `method` / `path` | 与 scope 中一项完全一致。动态 ID 用测试夹具的实际路径。仅处理主文档发起的 Fetch/XHR |
| `actions` | 依次执行 `fill` 或 `click`。从当前仓库 DOM 或测试 ID 选取唯一可见 CSS 选择器；填值仅支持普通文本、搜索和数字输入框。需要定位页面内部入口时先用项目已有页面导航能力到达起始页 |
| `windowMs` | 500–60000 毫秒，观察窗口在执行动作前打开，最后一个动作后继续观察指定时间以涵盖防抖、重试与渲染。生产可取 15000 毫秒以便人工操作 |
| `checks` | `in` 取 `query`、`request` 或 `response`；后两者支持 JSON，按 `data.0.id` 等路径提取字段。`type` 校验必填与类型，`equals` 可比对测试常量。query 值为字符串，重复键为数组。业务成功码须显式声明 |
| `match` | 请求侧判别条件。在确实有并行查询时使用稳定测试值，例如订单号。有多个匹配候选、判别字段未知或仅靠时间无法建立关联时，保留候选证据。调查映射错误时，优先选用独立的稳定字段作为关联条件 |
| `publicValues` | 开发/测试可为指定断言列出可公开的标量，如 `code` 的 `[0,4001]`。实测命中才把该值写入证据。其他字段只保留存在性、实测类型和比较结果。生产禁用公开枚举回传 |
| `ui` | 用唯一可见元素的 `selector` 与精确的 `text` 验证结果。采用本场景专用测试数据，避免旧结果也满足断言 |

报告保存在 `输出目录/<runId>/report.md` 和 `evidence.json`，CLI 退出码 0 表示该场景通过，2 表示场景有其他结论，1 表示调用失败。断言时响应正文上限为 256 KiB，缓存、Service Worker、响应正文缺失、并发歧义、旧构建均会反映在判定中。网络侧通过证明浏览器观察到了配置接口的报文；区分后端真实实例与网关 mock 还需核实环境路由。未覆盖跨 iframe、WebSocket、流式正文、文件上传和原生 RN 网络。

## 本机演示与验证

复制 [example](../browser/example) 到临时业务目录，用 `node demo.mjs` 启动订单样例，在 Chrome 打开 `http://127.0.0.1:4178`。从该示例目录执行 `serve scope.json`、绑定、`run query.json`。基线会观测到缺少 `storeId` 和业务码 4001。

将示例副本 `orders.mjs` 中的 `shopId: storeId` 改为 `storeId: storeId`。以 `shasum -a 256 orders.mjs` 的前 12 位更新 `query.json` 与 `detail.json` 的 `build`，给查询场景加 `"reload": true`。重跑查询，再运行详情场景，应看到两份通过报告。真实业务采用自身的构建标识。

```sh
node --test browser/tests/contract.test.mjs
# 可选的真实 Chrome 验收，参数指向本机已安装的 playwright-core
node browser/tests/chrome-smoke.mjs /absolute/path/to/playwright-core/index.mjs
```

真实浏览器测试用临时 Chrome 配置、临时订单 service 和本地样例服务验证扩展、配对、CLI 与报告。测试输出路径含每轮证据。出现 host 未找到时检查用户数据目录和扩展 ID；出现已占用时结束已有会话。如果 CLI 被强杀后遗留 socket，确认相同用户无活动会话后再移除报错对应的 socket。
