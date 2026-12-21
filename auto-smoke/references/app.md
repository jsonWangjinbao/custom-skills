# 在 iOS / Android 模拟器执行 E2E

**入口选择。** 先找本次需求对应的现成设备用例和项目执行说明（如 .ad、Maestro、Detox 或 XCTest），确认覆盖的是本次需求和当前构建，合适时直接复用。对于新功能、缺少回归脚本或需要现场探索的路径，用 skill 自带的 `scripts/mobile-e2e.sh` 驱动 agent-device。一次性检查直接在设备执行，用户无需编写 flow。

## 确定设备和应用

- iOS 通过 `xcrun simctl list devices booted` 找启动的 iOS 模拟器 UDID。Android 通过 `adb devices -l` 找状态为 device 的 emulator 序列号。没有启动实例时，使用项目指定的模拟器。多个候选时结合项目配置或用户指明的设备，不猜选第一台。
- 从项目 target、scheme、Android variant、已有 E2E 配置或 Expo 启动方式确认 bundle ID / 包名。按项目命令准备与当前工作区匹配的构建和 Metro，确认测试环境。沿用该设备内的登录态。需登录时标记阻塞，保留现场，不清应用数据，不搬运 Web token。
- 设备已启动、目标 App 已前台且确认使用当前构建时，复用当前页面。新驱动会话需要绑定 App 时，只在选定设备上绑定一次。需要启动、重编译或重装时按项目命令执行，并单列准备耗时。
- 在运行命令前绑定平台、设备、应用和本次唯一会话名，全程从同一业务工作目录操作。脚本优先使用 AUTO_SMOKE_AGENT_DEVICE 指定的可执行文件，其次是 PATH，最后是用户独立工具目录下的驱动。[首次安装与定向修复](setup.md)

联网场景在目标子应用启动后，按 [PageSpy 取证流程](pagespy.md) 自动发现本轮模拟器、环境和引擎的房间。等待采集就绪再触发业务动作。没有匹配房间时，先核对项目开关与 SDK 连接状态。若项目未接入 PageSpy，使用已有的 App 网络日志或测试观测入口。

业务路径涉及附件或拍照时，按 [自动上传与拍照](upload.md) 准备同一台模拟器的文件或摄像头输入。用设备驱动操作实际入口，回到业务页核对预览、附件与接口结果。

## 能力与场景预检

工具初始化的 `ready` 只证明工具链可用，不证明某个控件、原生网络或相机可以测。用下方同一设备／会话的 `smoke_device capabilities --json` 查询已声明的命令；再按需读 `help gesture`、`help settings`、`help orientation` 和 `help open`，核对实际平台限制。只探测本轮需要的能力，不为每条用例重复初始化。控件树可读、命令受支持仍须通过实际动作及结果确认。

为受影响用例在 `preconditions` 记录所需能力、输入源和原始设置，在结果中逐断言区分：明确不支持、准备未完成、驱动／采集故障、已证实的产品失败；没有因果证据时写「待定位」。沿用既有结果状态，不新增笼统的「工具边界」通过项。

| 场景 | 准备、确认与恢复 |
| --- | --- |
| 上传、拍照、水印 | 按 [媒体准备](upload.md) 先导入文件或确认相机输入。iOS 相册与 Debug fixture 只覆盖其实际入口，不代表真摄像头已验。 |
| 断网、恢复联网 | 使用已授权的专用测试设备或隔离方案；先验证真实业务网络失败，再验证恢复。iOS 模拟器的 `settings wifi/airplane` 只改状态栏，不能证明断网；Android 也须核对仍可用的网络通道。不得断开整台开发机网络。PageSpy 随网络断开时，用同次设备／服务端证据补足，不能把采集空窗当成零请求。 |
| 大字号 | 先读取并保存原始字号及平台数值；核实支持后用 `settings text-size` 设置用例要求的级别，按平台要求重新启动，再截图检查遮挡、截断和操作。结束准确恢复原值；Android 原始缩放值不能只按最接近的级别恢复。 |
| 旋转 | 记录原方向和自动旋转／锁定状态，核实 `orientation` 支持后执行目标方向，检查实际画面与交互，结束恢复。App 按独立需求锁定方向时以该需求判定，不把拒绝旋转默认当缺陷。 |
| 进程冷启动 | 先完成输入备料和账号／构建核对，再用 `open <app_id> --relaunch --foreground` 终止并重新拉起进程，从真实入口重进业务页。记录启动耗时及状态恢复；宿主子引擎重新连接后重新发现 PageSpy 房间。不清数据、不重装、不预热后冒充冷启动。 |

设置无法准确回读／恢复时，使用项目已有的专用测试实例；没有该条件只阻塞相关用例。恢复失败必须在结果中指出设备和残留状态。真机或其他平台补测单独记设备、构建与入口，不能替代原平台结论。

## 在设备上执行

探索新路径时，按下列方式定位和操作。`SKILL_DIR` 与 `AUTO_SMOKE_RUN_ID` 使用本轮初始化返回值；设备、应用、选择器和测试值取本次已核实的信息。

```sh
MOBILE="$SKILL_DIR/scripts/mobile-e2e.sh"
session="$AUTO_SMOKE_RUN_ID"
smoke_device() { "$MOBILE" "$platform" "$device_id" "$session" "$@"; }

# 仅在本次会话还需要绑定目标 App 时调用 open。
smoke_device open "$app_id" --foreground
smoke_device snapshot -i
smoke_device press 'id="order-search"'
smoke_device fill 'id="order-query" editable=true' "$test_order"
smoke_device press 'id="submit-search"'
smoke_device wait 'id="order-results"' 8000
smoke_device wait "$expected_result_selector" 8000
```

**稳定路径优先用批次。** 对已核实的只读导航或查询，使用 `smoke_device batch --steps-file "$steps_file" --on-error stop`。用稳定选择器，把动作和结果 `wait` 放在同一批次。需要证据时在对应断言后截图。初次定位、未知界面、歧义或失败时读取局部控件树。登录、未知弹层、不可逆提交前拆段。批次失败后先核对已执行步骤和当前页面。

## 连续填表

用[联动预检](data-preflight.md#表单联动找数)确认整组值。核实页面、字段和选项定位后，AI 按依赖顺序写临时 JSON，执行一次 `smoke_device form "$plan_file"`。只组合当前同屏、可逆的搜索与选择。跨屏、日期滚轮、首次遇到的弹窗、需独立留证的状态以及保存提交前拆段。示例中所有值与定位均按本次页面替换。

```json
{
  "page": "label=\"新增订单\"",
  "build": "orders-test-123",
  "fields": [
    {
      "id": "store", "open": "label=\"门店, 请选择\"",
      "input": "id=\"store-search\"", "empty": "label=\"请输入门店名称\"",
      "text": "A01", "option": "label=\"示例门店A01\"",
      "expect": "label=\"门店, 示例门店A01\""
    },
    {"id": "region", "expect": "label=\"配送区, 东区\""}
  ]
}
```

- `page` 唯一定位表单，`expect` 须同时识别字段和目标值。已匹配的字段自动跳过。只给 `expect` 时等待联动回填。若联动完成后仍需手选，加 `ready` 指定本次上游更新完成的标志，再给 `open` 和 `option`。整组结束复核所有值。专门验收切换联动时，准备不同的初始值和同次请求证据。
- 大列表优先短关键词或编码。`empty` 是聚焦后仍可唯一证明输入为空的附加条件，须现场核实。提供该条件时默认点击、核实空值和焦点后 `type`；确认自动聚焦时可指定 `method: "focused"` 省去点击。普通输入省略 `empty` 使用 `fill`。已有文本、空态或焦点不可读时先核实现场。需要手动提交搜索的入口单独处理。
- 缓存按工作目录、平台、构建、页面和控件特征隔离，仅保存成功的输入方式。显式 `method` 优先，后续省略以复用。缓存命中的动作失败时清除该策略。构建或页面结构变化时更新 `build`。
- 需要[接口取证](pagespy.md)时，给触发请求的字段加 `"observe":{"before":"option","config":"/本轮目录/查询.json"}`。按实际触发点选 `open`、`input` 或 `option`。配置须有 `mark_action: true`、`correlate` 和独立的 `control_dir`。执行器自动启动采集、等待确认并收尾，逐项核对该目录的 `result.json`。若值已匹配，`trigger_already_satisfied` 表示本轮缺操作证据。
- `ui_verified` 仅表示字段回显已核实。`networkReview` 列出已采集到 HTTP 非 2xx 或检查项不匹配的字段 ID，`fields[].network.issues` 给出请求序号、状态码及差异项。按原用例逐项核实，预期内的异常响应也要核对。缺失证据按原断言保留缺口。`stopped` 时查看字段、阶段、耗时、`recheck` 与 `pending`，先核对现场再从未完成项继续。批次失败不重放。独立用例继续执行。

## iOS 原生大列表

先在 `form` 字段中传入本轮的 `open`、`text`、`option`、`expect` 和选择器的实际标题、提示语。比如标题和提示语已核实为以下内容时，用 `"iosSearch":{"title":"选择门店","placeholder":"请输入门店名称/代码"}`。跨会话从同一业务目录执行。脚本按目录、模拟器、标题及提示语查找已成功的布局，命中时返回 `cached: true`。仍要核实当前标题、空框和选中结果。缓存只保存点位与可选的固定错误提示，关键词、目标行和回显值取自本轮计划。

遇到 `ios_search_layout_required` 时从当前截图核实逻辑点位。首次探索可用 `xcrun simctl io "$device_id" screenshot "$file"` 及 `"${AUTO_SMOKE_AXE:-$HOME/.local/share/auto-smoke/ios-search/axe}" describe-ui --udid "$device_id" --point x,y`。按当前设备逻辑尺寸换算，回到原表单再执行完整配置。回显核实后返回 `layoutSaved: true`。标题或搜索框定位失效时重新测点，显式配置优先。大列表展开时，优先局部定位和短编码搜索，避免在全量数据上反复调用 XCTest 全树快照、普通坐标 press 或 type。

仅在已启动的本机 iOS 模拟器使用。第一次需要局部搜索且缺工具时执行器自动运行 `scripts/install-ios-search.sh`，校验 [AXe 2.3.0](https://github.com/cameroncooke/AXe/releases/tag/v2.3.0) 后安装到 `~/.local/share/auto-smoke/ios-search/axe`。在首次测点前也可直接运行该脚本。已有兼容工具可设 `AUTO_SMOKE_AXE`。遇到 `ios_search_install_failed` 时核对下载、签名和权限，遇到 `ios_search_tool_missing` 时核对指定路径。

以下为单个字段的示例。所有点位、文字按现场替换，`point` 位于空的原生搜索框，`titlePoint` 处为导航标题，`resultPoint` 位于预期结果行。若排序可能变化，可加 `alternatePoints` 提供至多两个额外的可见行点位。优先选择范围小的短编码。用 1–32 位字母数字短词，可含非首位的下划线或连字符。只用于公开的测试关键词和输入即查询的选择器。

```json
{
  "id": "store", "open": "label=\"门店, 请选择\"", "text": "A01",
  "iosSearch": {
    "title": "选择门店", "titlePoint": [195, 78],
    "placeholder": "请输入门店名称", "point": [120, 150], "resultPoint": [160, 302],
    "failure": {"point": [195, 525], "label": "门店加载失败"}
  },
  "option": "label=\"示例门店A01\" role=text",
  "expect": "label=\"门店, 示例门店A01\""
}
```

AXe 按点检查标题、搜索框及进程，点按后复核空值，逐字符核对搜索词以发现输入法乱序。结果点仅用于判断目标行已出现，最终由 agent-device 按完整标签选中并核对回显。结果区等待上限 12 秒。若 `stopped`，根据 `at` 和当前截图核对页面、已输入值、结果排序或遮挡。已输入时从实际结果继续，超时动作可能延迟到达，禁止直接重放。保留原有 PageSpy 观察与逐状态截图要求。

已核实错误提示时带上可选的 `failure`。匹配同进程提示会返回 `ios_search_load_failed`，保留截图并检查原生网络日志。以同次响应判断接口状态，不凭页面文字猜测状态码。

排查慢操作时同时看驱动计时和同次原生网络记录。若已出现 `main thread execution timed out`，先用模拟器截图查验实际回显，并确认上一动作已结束。曾出现 XCTest 超时后继续派发点击。计时分别记录 `locate`、`focus`、`input`、`filter` 和整段 `elapsedMs`。筛选阶段包含页面刷新、请求与探测开销。

## Android 列表搜索

先用一次 `snapshot --json` 核实输入框原始 identifier、结果控件的独立文本和回显。交互快照可能合并多行文字。大列表优先用 `form` 的 `androidSearch`，由同一个批次打开、输入短词、核对真实输入、唯一结果和最终回显。只使用当前模拟器的资源 ID。搜索随输入刷新且会自动聚焦空框时配 `autoFocus` 和 `placeholder`，否则省略两项，等待输入框就绪后直接 fill。

```json
{
  "id":"shop","open":"id=\"example.app:id/open_store\"",
  "androidSearch":{"resourceId":"example.app:id/search","autoFocus":true,"placeholder":"搜索门店"},
  "text":"A01","option":"id=\"example.app:id/title\" label=\"示例门店A01\"",
  "expect":"label=\"门店, 示例门店A01\""
}
```

## 原生网络取证

优先用 PageSpy 观察已接入引擎。App 原生网络已有成对请求日志时，对触发查询的字段增加以下可选配置。用本机实际进程、日志标记及精确路径替换。Android 的 process 填包进程名，tag 为 logcat 标签。iOS 由 simctl 在同一模拟器查询指定进程的方括号标记。

```json
{"nativeLog":{"process":"ExampleApp","tag":"SearchPerf","path":"/stores/search","before":"input"}}
```

支持 `request_start id=... path=...` 和 `request_end id=... path=... status=200 elapsed_ms=... network_ms=...`。按操作窗口、请求 ID 和路径配对。查询参数、报文与原始日志不进入表单结果。可选 before 对应 open、input、option，省略时覆盖整段字段操作。分清首屏和搜索触发的同名请求；重复或缺事件保留 `multiple`、`pending`、`ambiguous` 或 `unobserved`，不可访问标 `unavailable`。仅有网络状态和耗时无法验证请求字段、响应内容或业务成功，仍按原始证据要求判定。

## 选择器与异常恢复

**等待条件不要盲用交互快照的角色。** 本机 iOS 表单曾在 `snapshot -i` 中显示为 `cell`，全量树中为 `other`，将 `role=cell` 复制给 `wait`／`is` 会误报超时。优先用稳定 `id` 或唯一、完整的 `label`／`value`；确需角色时先核对实际等待使用的控件树。等待内容绑定到结果区或表单字段，不能仅等搜索框内刚输入的文字。角色不一致时只移除已证实错误的限制，仍核对原字段和值，不降低业务断言。

**可搜索的选择列表先搜索再选。** 门店、商品等大列表打开后，先点击搜索框并确认获得焦点（控件树出现 `[focused]` 或截图可见光标），再用该入口接受的短关键词、编码或条码缩小列表。普通输入沿用 `fill`；原生搜索输入超时且已确认焦点时，可改用 `type`，但须先核对已有文本，避免追加两遍。结果随输入刷新时不发送 Return；要求手动提交的入口按实际交互执行。等结果列表收窄后按可见结果精确选择，再核对 ID 或表单回显。输入超时或结果不明时，先用 `xcrun simctl io <UDID> screenshot <路径>` 或目标 Android 的截图核对焦点和实际输入，再决定下一步；不连续重发输入或坐标点击。

**日期滚轮按值闭环。** 先读取当前选中值、允许范围及滚轮区域。驱动或项目现成运行器明确支持 picker 调值时复用；否则核实 `gesture pan` 支持后，在该列内小步移动，等待吸附并回读中心选中值，最多调整 4 次。不能把邻行可见文字当作选中值；确定后再核对表单日期和同次查询入参。跨年／跨月同时核对全部列。不直接改表单内部状态绕过选择器；仍不能精确选值时保留未验断言，交由项目已有原生运行器或授权真机补测。

**弹层点击按结果闭环。** 确认动画结束、键盘及遮挡后，刷新定位；优先稳定标识或唯一语义，组合节点无法定位时使用当前节点 rect 的逻辑坐标。只有截图时先核对截图与设备逻辑尺寸的换算，不沿用旧图坐标。点击后检查全选数量、上一条／下一条内容、状态选中态等对应变化；命令成功只表示派发。失败后一次读树／截图、一次有证据的替代定位仍不响应时，保留现场及同次请求证据，记录「待定位」，不猜定为命中问题；结果不明的写操作禁止重放。

手工批次按 [PageSpy 取证流程](pagespy.md) 在触发请求前标记动作，核实界面后立即确认。用 `batch --help` 核对当前驱动的步骤参数。对比耗时时见[分段计时](timing.md)。

1. 先记录独立验收依据和预期，准备能区分对错的测试数据。先核对入口，再操作，再验证结果区的实际记录、详情字段或业务状态。搜索框里的回显不足以证明结果正确。
2. 优先使用项目稳定 testID / accessibilityIdentifier 和唯一的可见语义。Android 原生资源 ID 通常要带包名前缀。若组合标签不匹配，重新读 `snapshot -i`，按当前节点的语义确认后用其最新引用（如 `press @e8 --settle`）。切页、滚动或更新后要求重新定位。超出视口可用 `scroll down --until 'id="order-results"' --max-passes 4`。使用 `wait absent <selector> 5000` 前先验证结果区已加载且该反例本来可见。
3. 根据需求检查跨页与返回。Android 可用 `back`，iOS 优先点击当前导航栏的返回按钮，然后等待起始页独有的控件。需要证据时用 `screenshot <临时 PNG 路径>`。输入框、截图、树及驱动日志可能含敏感信息，使用非敏感测试数据，仅报告脱敏观测。
4. 点击成功仅证明操作已发出。断言超时时，复核当前页、控件树和数据，区分产品差异、错误选择器和设备阻塞。没有明确确认的写入不重放。完成后用 `close` 关闭本次自动化会话；遇到需人工登录的阻塞可保留当前页面供接手。仅清理本次创建的临时模拟器实例。
5. 回报平台／设备、测试构建、依据、执行路径、预期及实测，分别给通过、失败或阻塞。跨端需求分别验证对应设备。模拟器结果只代表该端该构建。项目自定义 .ad 命令或视觉扩展须用该项目匹配的 runner。
