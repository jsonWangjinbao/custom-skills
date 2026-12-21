# App 冒烟的 PageSpy 接口证据

1. 从当前项目 SDK 配置确认中继、项目组、环境及实际发请求的子应用引擎。从本轮模拟器信息或项目日志获得设备标识，进入子应用后执行[自动发现](#自动发现房间)。确认唯一在线房间后才启动采集。已有调试客户端时，可直接用它的 Network 面板观察。
2. **先准备观察，再操作。** 从需求和调用点确认方法、路径、关键入参及预期响应。以一次操作为单位，从已确认的房间采集该接口的实时事件。用下方脚本时等到 `ready`，通过 `signal` 命令发送 `action`，确认 `action_marked` 后立即操作。页面断言完成后发送 `ui-done` 并确认 `ui_done`；与模拟器并行观察。支持交互式 stdin 的宿主也可发送同名文本行。达到[收尾条件](#多请求判定)后，采集器保留 350ms 安静尾窗。点击提交等写入时，沿用已授权的测试数据及流程。
3. **用同次实测做判断。** 按方法、路径、操作时间和测试数据对应请求。先核对客户端是否传入正确值，再核对 HTTP／业务结果，最后核对界面是否正确渲染。若同一路径出现多条候选请求，用测试数据或时间消歧。无法确定是哪一条时标明「接口未验证」。HTTP 成功但业务码失败、响应正确但界面错误都要单独说明实测差异。
4. **保留实际覆盖。** 已连接的 RN SDK 能观察该引擎经 SDK 采集的请求。原生网络库、其他引擎或 WebView 的覆盖取决于各自接入。没有事件、字段不可读、网络面板受限或房间断开时，继续可独立验证的页面检查。报告接口证据不足的具体原因。若有项目自带的网络日志，可用同一次操作的脱敏日志补证。

## 自动发现房间

运行 `node "$SKILL_DIR/scripts/pagespy-discovery.cjs" <本轮临时发现配置.json>`。取值来自实际运行环境和项目配置，配置只为本轮生成。

```json
{
  "relay": "https://pagespy.test.example.com",
  "project": "example-app",
  "environment": "test",
  "engine": "example-child",
  "device": "从本轮设备或 SDK 格式核实的精确标识",
  "switch_state": "unknown"
}
```

`relay` 使用当前环境对应的中继。共用中继时设 `shared_relay: true`，要求房间标签 `environment` 或 `env` 匹配。`device` 优先使用上报的设备 ID 或唯一设备名称。项目把 `引擎 | 可选账号 | 设备` 放在标题时，按项目 SDK 实际格式获得设备段。若同名设备并存，优先用唯一设备 ID，也可在本地临时配置传 `account` 以匹配已核实的房间账号。确认整个项目仅一个引擎且 SDK 无引擎字段时才可设置 `single_engine: true` 并省略 `engine`。

脚本只读查询房间列表并在本地按身份匹配。忽略已断开的残留房间。`ready` 时把返回的 `room` 传给采集脚本，WebSocket 握手仍须收到 `ready`。其他状态先处理对应前置条件：

| 状态 | 处理 |
| --- | --- |
| `switch_unknown` | 从项目自己的调试 UI、当前设备日志或有效构建默认值与覆盖状态确认开关。只有确认后才填 `on` 或 `off` 并重跑。 |
| `disabled` | 已核实开关关闭。使用项目的测试调试入口开启，确认开启状态，再进入目标子应用并重新发现。切换型入口根据提示判断新状态。 |
| `room_not_connected` | 当前没有匹配的在线客户端。核对子应用已加载、SDK 已装配、中继与设备网络是否一致；旧房间无客户端不能复用。开关状态未知时继续核对，不能根据空列表认定关了。 |
| `ambiguous`、`switch_conflict`、`room_connection_unverified` | 核对设备、引擎、环境和已授权调试页面，避免误用他人或残留连接。 |
| `relay_unreachable`、`list_auth_required`、`list_http_error`、`invalid_room_list` | 分别检查中继可达性、列表授权或服务响应。列表授权可用项目已授权的本机 `AUTO_SMOKE_PAGESPY_LIST_TOKEN`。 |
| `debugger_in_use`、`room_secret_required` | 复用已经授权的 Network 面板，或用已有的房间授权配置完成采集。 |

项目存在明确且已授权的设备调试入口时，AI 可自行操作恢复。开关或连接状态仍不明确时照实记录。报告只保留诊断状态和必要匹配证据。

## 结构化采集

提前发现房间并校验配置，完成无关的导航、数据准备和搜索后，在实际触发目标请求之前启动采集。启用 `mark_action` 时，从 `ready` 到首次 `action` 最多等待 `capture_ms`，首次动作标记后重新计算完整的 `capture_ms`，默认 45 秒。重复信号不会延长时限。使用 [form 执行器](app.md#连续填表) 的 `observe` 时由脚本管理采集和信号，避免重复连接。

数据预检可在已核实属于只读查询的采集配置里增加 `preflight`，见[移动端预检取数](data-preflight.md#移动端预检取数)。常规冒烟采集保持按字段做断言。

使用 Node.js 22+ 执行 `node <skill 绝对路径>/scripts/pagespy-network.cjs <本次临时配置 JSON>`。配置由执行冒烟的 AI 根据已确认的测试设备、房间和用例准备。接口方法和路径精确匹配，`origin` 可在同路径跨网关时缩小范围。每次只采集一个接口签名。同一房间只运行一个采集器：上一个采集须输出结果并确认进程退出，再开始下一次；不要为了另一个接口或请求计数启动第二个调试连接。并行仅指设备准备／操作与当前采集并行。已有授权的 Network 面板时复用它，不抢占其他调试客户端。

```json
{
  "relay": "https://pagespy.test.example.com",
  "room": "verified-room.local",
  "origin": "https://api.test.example.com",
  "method": "POST",
  "path": "/order/search",
  "capture_ms": 45000,
  "mark_action": true,
  "correlate": "order-number",
  "checks": [
    {"id": "order-number", "source": "request", "field": ["orderNo"], "equals": "SMOKE-01"},
    {"id": "business-code", "source": "response", "field": ["code"], "equals": 0},
    {"id": "matched-order", "source": "response", "field": ["data", "items", 0, "orderNo"], "equals": "SMOKE-01"}
  ],
  "control_dir": "/本轮临时父目录/pagespy-本轮ID-本次操作"
}
```

启动前先执行 `node "$SKILL_DIR/scripts/pagespy-network.cjs" validate <本次临时配置.json>`。`validated` 只表示配置和控制目录前置检查通过，不建立 WebSocket、不创建控制目录，也不代表房间在线。校验失败会在 stderr 返回 `state: incomplete`、`stage`、`reason` 与安全的 `hint`；检查错误另有从 0 开始的 `checkIndex`。正常采集入口使用同样校验。配置保留为本轮独立文件，不用重跑时会覆盖它的脚本反复重建。

| 诊断 | 处理 |
| --- | --- |
| `config_required`、`config_unreadable`、`config_invalid_json`、`config_invalid` | 核对配置文件、权限与 JSON 对象格式，不启动业务动作。 |
| `check_missing_equals`、`check_invalid`、`checks_invalid`、`check_duplicate_id` | 按索引核对检查定义；`equals` 必填，`null` 仅比较实际是否为 null，不能用来证明字段存在或当作任意值匹配。仅计数时保留有效的入参关联检查和业务码检查。 |
| `relay_invalid`、`room_invalid`、`request_invalid`、`origin_invalid` | 核对本轮中继、房间与接口签名，不复用过期房间。 |
| `capture_ms_invalid`、`correlate_invalid`、`request_count_invalid`、`preflight_invalid` | 修正时间、关联检查、预期次数或标量投影定义。 |
| `control_invalid`、`control_parent_unavailable`、`control_exists` | 使用已存在父目录下的新绝对路径，不清掉旧证据或复用旧目录。 |
| `node_websocket_unavailable`、`startup_failed` | 分别核对 Node.js 能力，或启动阶段的权限与连接前置条件；不输出原始异常、带凭据地址或报文。 |
| 运行时 `debugger_already_connected`／发现时 `debugger_in_use` | 复用已有授权面板；若是本轮自己的采集，等待它收尾并确认退出，不关闭别人的连接。 |
| 运行时 `room_unavailable`、`app_disconnected`、`connection_failed`、`connect_timeout` | 分别核对房间、子引擎连接和中继网络。重新进入子应用后重新发现；保留原轮缺口，新采集不能冒充旧动作证据。 |

`control_dir` 指向本轮本次操作尚不存在的绝对路径，父目录须存在；采集器创建仅当前用户可访问的目录，拒绝复用旧目录。后台启动采集，等日志或目录中的 `ready` 确认后，在其他终端调用中执行：

```sh
node "$SKILL_DIR/scripts/pagespy-network.cjs" signal "$CONTROL_DIR" action
# 收到 action_marked 后才触发模拟器业务动作；完成页面断言后执行下一行。
node "$SKILL_DIR/scripts/pagespy-network.cjs" signal "$CONTROL_DIR" ui-done
```

`signal` 最多等待 3 秒确认；未确认不得触发下一动作。重复发送只是读回同次确认，不允许重复点击业务按钮。结果同时输出到终端和控制目录的 `result.json`；进程退出码 2 或 `incomplete` 都必须保留缺口。不支持 stdin 的宿主无需额外交互工具。若使用 stdin，可省略 `control_dir`，两条命令均以换行结束。

`checks` 也支持 `source: "query"`，查询参数按字符串比较。输出包含匹配请求的 HTTP 状态、完成状态和可用耗时。逐项对照结果用 `match` 表示一致、`mismatch` 表示值有差异、`missing` 表示可解析的数据中没有该字段、`unobserved` 表示无法读取需要比较的值。请求值与响应值在进程内比较，日志仅输出比较结果。阶段性事件按请求 ID 合并；未携带某来源数据的帧保留旧观测，但显式不可解析的请求或响应必须改为 `unobserved`，不能沿用旧 `match`。以本机接收时间标记动作，操作前已经出现的请求 ID 排除。correlate 指向可唯一标记本次输入的请求／query 检查，轮询也可能发送同一数据时保留归属缺口。输出候选序号、相对接收耗时、匹配事件数和容量丢弃事件数；超过容量、空窗、多候选、断线、字段不可见均不得判全通过。旧配置仍可采集摘要但未标记动作仅供诊断。incomplete 表示证据不充分，finished 只表示已采集完整，仍须核对 HTTP、业务比较结果与 UI。失败或无数据时无需等满整个窗口才汇报已知页面结果。

要验客户端传参错误时，优先用独立的查询条件或测试标记作为 `correlate`，把待验证的参数单独比较。只看到请求的完成帧或无法与后台刷新消歧时，保留接口覆盖缺口。

## 多请求判定

- 同一 PageSpy 请求 ID 的生命周期帧合并为一条请求。每条摘要给出 `frames`、可用的 `transport` 和本轮序号，`matchedRequests` 给出匹配本次动作的序号。方法、路径、入参、响应相同的不同 ID 仍分别保留。真正缺少开始帧或关联条件的候选记 `association_unverified`。
- 多条独立记录都匹配且各自有完整请求与响应时，可以完成取证。逐条报告请求次数、字段比较和响应。多条匹配时 `candidate` 为空，按 `matchedRequests` 核对每条响应。要判定是 App 重发还是采集重复，补同次动作的 App 拦截日志、原生网络或服务端标识。单个 trace 可能覆盖多条真实请求。
- 仅在需求、项目约定或本轮明确的诊断假设指定次数时设置 `expected_request_count`（1 至 256，须有 `correlate`），直接在当前采集配置中声明，不另起采集进程。次数只代表本轮动作关联的采集窗口；350ms 安静尾窗不证明整个会话没有迟到请求，需要更长观察范围时用项目现有观测工具按约定窗口取证。零请求不能通过关闭 SDK、断网或采集空窗证明。配置后逐条核对全部匹配请求。次数不符返回 `unexpected_request_count`，同时保留所有实测结果。`finished` 只表明采集条件满足，仍需核对每条请求的 HTTP 和业务结果。页面断言与全部候选完成后，已观察到多条匹配或超出预期次数的情况可在安静尾窗后结束，少于预期则保留到采集期限。

受密码保护的房间可由已授权的本机环境提供 `AUTO_SMOKE_PAGESPY_ROOM_SECRET`。若需网页登录或房间正在被其他调试器使用，复用已授权的 PageSpy Network 面板核对接口，不抢占调试连接。仅取本轮断言需要的脱敏信息，凭据、完整请求头和原始报文留在调试工具内。
