# Web 性能测试

## K6 压测能力

本 skill 使用本机 k6（Grafana k6，开源负载/性能测试工具，命令行运行、单二进制、脚本用 JavaScript 编写）对已确认的接口执行独立基准与压测：

- 支持模式：接口性能验证（默认基线 1 用户×5 次）、负载测试（固定并发用户数×每人次数）、压力测试 stress（阶梯升压找容量拐点）、峰值测试 spike（基线→突增→回落观察恢复）、浸泡测试 soak（恒定速率长稳运行）。
- 鉴权方式：运行器从子应用本地联调插件读取指定接口的白名单鉴权头与租户头（access-token、authorization、cookie、company-id、store-id、user-id），仅在本机内存与 k6 子进程环境传递，不落盘、不输出；请求返回 401 时自动续期并从中断位置继续。
- 目标边界：仅允许 HTTPS 的 `*.ali-test.xlbsoft.com` 或本机回环地址，不压生产或共享环境；写入/导出类接口须先确认重复执行授权与数据隔离、清理策略。
- 指标输出：逐接口输出请求数、实测吞吐（rps）、平均/P95/P99 耗时、HTTP 失败率、业务检查通过率与丢弃迭代（dropped）；压力/峰值/浸泡另附各档或各窗口指标。
- 证据口径：k6 请求为独立接口基准请求，不作为页面同次请求证据；默认不执行 k6 压测，仅在用户明确提出压测需求并确认接口与参数后运行。

## 选择范围

- 默认只做功能冒烟，不运行接口基准、页面计时或任何 k6 压测；冒烟报告结尾用一句话提醒可按需压测。仅当用户明确提出性能/压测需求时，才收集本轮新增与改造接口，并在功能用例完成后独立做接口基准，用户可选择本轮全部接口或聊天弹窗手工多选。页面性能仍使用 Playwright，不能用 k6 代跑页面。
- 读写类型不统一排除，以冒烟用例的操作、输入、独立业务断言和重复执行要求为准。一次写入成功不等于授权重复执行。缺要求、来源不明或数据策略不明时先把接口抛给用户选择、确认；用例明确禁止重复的项保留阻塞，不能因选中就覆盖禁令。
- 仅在明确授权的测试环境执行。各接口串行运行，默认每接口 1 用户 × 5 次，间隔约 1 秒。并发或扩大样本前确认目标、人数和每人次数。不得推断生产环境或共享环境可压测；默认范围不是自动扩大环境或写入权限。

## 模块接口压测引导

仅在用户明确提出接口压测/性能测试需求时触发本流程；默认功能冒烟不触发，也不主动弹窗询问是否压测，仅在报告结尾提醒。用户指定某个模块并提出「接口压测 / 性能压测」，或直接点名模块页面的具体接口时，按以下两步引导确认后再执行；顺序固定为先接口、后测试类型。

### 第一步：梳理并确认压测接口

- **梳理清单**：以页面代码（页面目录内 server.ts、services、组件调用）、接口契约与本轮实际请求证据为准，按 origin/方法/路径去重，整理该模块涉及的接口。每项标注：用途、读写类型（查询/写入/导出/任务）、变更类型（added/modified/existing/unknown）、关联冒烟用例、是否可重复执行与数据策略状态。
- **用户直接点名接口**：以用户清单为准，只核对 origin/方法/路径、鉴权与 requirements，不再重复询问接口范围。
- **一次性弹窗多选**：在聊天先完整展示接口清单表，再用一次 AskUserQuestion 完成全部接口选择；全部接口选项按编号在同一道多选题中一次性列出，让用户直接一次性勾选多个，不拆成多题分批选择，可提供「全部只读接口」快捷项。仅当宿主确实限制单题选项数量、全部接口放不下时，才把超出部分合并为快捷项并说明其余接口可在 Other 中填编号。取消或未选择时不运行任何基准。
- **数据策略同次确认**：同一次 AskUserQuestion 中附带一道写入/导出类数据策略题（测后清理 / 保留并登记数量 / 跳过写入与导出类），避免后续再问。
- **写入类限制**：写入、导出、任务类接口单独标注；未获得明确的重复执行授权与数据隔离/清理策略前不执行，不能因选中就视为可重复。

### 第二步：一次性选择测试类型与参数

接口范围确认后，再用一次 AskUserQuestion 完成剩余全部选择，参数默认预置、用户只需勾选类型：

| 类型 | 含义 | 参数与授权 |
| --- | --- | --- |
| 负载测试 | 固定并发用户数与每人次数下验证吞吐与响应 | `--authorized-load --vus N --iterations M`；默认 5 VU×10 次 |
| 接口性能验证 | 默认基线或按验收阈值校验 | 默认 1 用户 × 5 次；有明确验收依据时可加 `p95_ms` 阈值（严格小于判定） |
| 压力测试 stress | 阶梯升压找容量拐点 | 默认禁用；默认预设 2→10 次/秒、每档 30 秒、最长 300 秒 |
| 峰值测试 spike | 基线→突增→回落观察恢复 | 默认禁用；默认预设基线 2→突增 10 次/秒、30 秒 |
| 浸泡测试 soak | 恒定速率长稳运行 | 默认禁用；默认预设 10 次/秒、统计窗口 300 秒 |

- 测试类型分两题多选覆盖全部五类；参数提供「默认预设 / 自定义」单选，选自定义时在 Other 中按「负载 VU×次数；压力 起始→最大 次/秒、时长；峰值 突增 次/秒、时长；浸泡 速率、窗口、时长」填写，缺项回退默认或标阻塞。
- 只读接口默认按「接口性能验证」基线执行；压力/峰值/浸泡默认禁用，选中即视为对所选接口的授权，默认预设就是授权参数。
- 同一接口可同时被多个类型选中，但各类型分别执行、分别记录指标，不合并结果。

### 输出要求

- 固定冒烟报告（report.py）保留页面计时、用例结果、问题明细、结论证据与实测截图。
- 仅压测轮次另附接口基准表：每个 origin/方法/路径一行，包含变更类型、关联用例、选择范围、执行状态、样本/用户数、平均值/P95/P99、失败率、检查通过率与脱敏错误；默认冒烟报告不附接口基准表。
- 按测试类型分列指标（负载/性能验证/压力/峰值/浸泡），未选、待确认、阻塞、未运行项如实保留；不合并跨接口指标，不把基准请求当作页面同次请求。

## 页面计时

仅在用户明确要求性能测试时执行页面计时；默认功能冒烟不采集计时，也不运行 k6。

沿用 Web 初始化和同一 run_id。若 CLI 遇到 Node 18 不兼容，优先使用本机已安装的 Node 22 或更高兼容版，仅为本轮 setup 和 web-browser.sh 临时设置 PATH，不改全局默认。

复制 templates/web-timing.js 的回调到本轮临时动作文件，按实测替换定位器、请求谓词和结果条件，通过 web-browser.sh sequence 或 Playwright MCP 执行。仅适用于同一文档内查询。匹配实际来源、方法、路径、查询参数或请求体，排除轮询。用之前不存在且能唯一证明新结果的可见行，必要时同步等待加载结束。保留业务断言、同次响应业务检查和截图。不得记录原始请求头、用户数据、完整 URL 或响应体。

actionToVisibleMs 为点击调用前至观察到目标可见的时间，包含自动化等待。requestMs 来自 Playwright request.timing().responseEnd，相对请求开始，缺失时标待确认。两者之差不能直接归因为渲染耗时。跨文档导航不能相减两次 performance.now()。

## 本轮接口清单与选择

在普通冒烟实际请求证据中登记接口，不扫描全站、不从插件鉴权缓存推断本轮覆盖范围。用需求、代码差异与实际调用证据标记 added/modified/existing，无法确认记 unknown；新增指新增接口，不等于业务“新增”写入接口。按 origin/方法/路径去重并合并 case_ids，保留所有关联用例。只有参数与断言一致时复用同一合成场景；多个不兼容场景须先让用户指定，不能任取最后一次请求。

构造 stdin 清单 `{"interfaces":[...]}`，每项包括唯一 id、origin、change、case_ids、case 和可选 requirements。case 沿用单接口方法/路径/合成 JSON/业务断言格式。requirements 包括 repeatable、basis、data_strategy：依据必须来自用例明确要求或用户确认，数据策略说明查询数据、隔离可幂等写入及回查方式。写入需确认每次执行的数据与副作用；模板只能重复固定合成输入，需每次生成独立单据或复杂前后置时标阻塞，不能伪造隔离或删参。缺任一项记待确认，不按方法自动批准。

先执行 `k6-runner.py --suite --list-interfaces`，输出全部接口的脱敏元数据，不读鉴权、不发送请求。范围用 `--scope changed`（默认新增/改造）、`--scope all` 或 `--scope manual --select API1 --select API2`。全量和手选只改变范围，不覆盖用例要求或安全校验。无新增/改造或存在 unknown 时列出全部接口让用户决定，不自动切到全量。

需要用户选择或补充要求时，在聊天先展示接口编号、方法、源/路径、变更类型、关联用例、已知要求和阻塞原因，再调用 AskUserQuestion：用一道 multiSelect 题一次性列出全部接口选项，标签使用唯一编号，不按题分批拆分；宿主限制单题选项数量时，超出部分合并为范围快捷项并支持在 Other 中填编号。提供“新增/改造、全部、手选”范围选择；缺要求的选中项另确认是否按 1 用户 × 5 次重复执行及数据策略。取消或无选择不运行。弹窗在聊天中，不改 Chrome 插件 UI。不能让用户重新提供已有的本轮接口信息。

## 自动采集与缺鉴权恢复

在业务冒烟前核验插件已连接同一 Playwright 页，再运行用例采集鉴权；导航、刷新、重连会清空记录，应在稳定的目标业务页执行查询。若业务页尚未准备好，沿本轮已核实菜单/控件恢复，不拼路由。只缺采集的接口先用 --check-auth 得到 query_required：此预检仍为零请求，不在预检内部点击页面。AI 接着自动查询并重做预检或使用下述自动恢复执行，不把 query_required 当成需用户手动点击的提示。

CLI 套件每项可附 query_recovery：case_id 必须关联 case_ids，read_only=true 且 basis 引用本轮无副作用查询依据，tab_index 是已核实 Playwright 序号，page_url 是当前已核实的基座业务 URL（不含 query，保留必要 hash），script_path 是 AI 在本轮临时目录生成的查询用例 JS 绝对路径。该文件是已核实的 async(page, fillIfChanged) 函数表达式，只做原用例的查询及可见结果/业务断言，不得夹带写入、直接调用接口、登录凭据或未授权菜单动作；来源不明的脚本不能执行。AI 提供这些信息，不让用户填写。

以 --suite --auth-source plugin --expected-origin 已核对基座 --recover-queries --run-id 本轮ID 执行。只有插件返回 AUTH_MISSING 才触发恢复，每项最多一次；原生 getEnvironment 写入一次性页面核对标记，sequence 在点击前核对标记以防同源不同页，预挂 origin/方法/path/状态精确响应等待，执行原查询回调，清除标记，再核对绑定并重新从插件读取同接口鉴权。GET/POST 的语义须是已确认的查询，不能仅根据 HTTP 方法认定；写入接口仍受 requirements 限制，缺写入鉴权不偷用查询鉴权或重放写入。脚本成功不等于鉴权成功，重新读取仍失败就阻塞，不循环重试。错误页、绑定不符、登录失效或人工认证需要单列，不能要求用户代点业务查询。

用户指定 Playwright MCP 时不通过 CLI 切驱动；AI 在原 MCP 回调自动执行同一已确认查询，并复查插件鉴权与绑定，CLI仅做预检和基准。无查询步骤、协议不支持或数据要求不明时记录阻塞/待确认，不伪造请求。恢复查询属于页面动作，单列 query_recovered/query_requests（未知时为 null）；requests/metrics 属于 k6，不合并计数，预检请求为零不代表恢复页面没有请求。

## 压力、峰值与浸泡测试

三种模式都直接请求接口，不操作页面，默认禁用。每次执行前必须由用户在当前对话中明确授权**目标接口、速率上限（次/秒）和总时长**；历史授权、普通冒烟、基准授权或“继续”都不能推断为负载授权。缺任一项时先用 AskUserQuestion 询问，不自行选择数值。只允许 HTTPS `*.ali-test.xlbsoft.com` 或本机回环地址，目标必须在本轮接口清单中且 requirements 已确认可重复执行；写入接口还需确认大量数据的隔离与清理方式。

| 模式 | 执行方式 | 默认停止条件 | 输出 |
|---|---|---|---|
| stress 压力 | 从 start_rps 按 step_rps 阶梯升到 max_rps，每档 step_seconds（默认 60） | 任一档错误率 > stop_error_rate（默认 5%）或 P95 ≥ stop_p95_ms（可选）后立即停止 | last_stable_rps、first_degraded_rps、各档指标 |
| spike 峰值 | 基线 base_rps → 突增到 max_rps（spike_seconds，默认 30） → 回到基线恢复 | 错误率超限停止；P95 仅记录 | recovered（恢复段是否正常）与各段指标 |
| soak 浸泡 | 以 max_rps 恒定速率运行全程，每 window_seconds（默认 300）一个统计窗口 | 错误率或可选 P95 超限停止 | 各窗口趋势和 p95_growth（末窗/首窗） |

时长上限：stress 和 spike 各 1 小时，soak 8 小时；速率 1–1000 次/秒，并发 VU 上限默认 200（--max-vus）。阈值在每段前 10 秒预热后才判定，阶梯和窗口合计不得超过授权时长。

```sh
python3 "$SKILL_DIR/scripts/k6-runner.py" --load-mode stress --authorize-load-test --target API1 \
  --max-rps 50 --duration 600 --start-rps 5 --step-rps 5 --step-seconds 60 \
  --auth-source plugin --expected-origin 已核对基座 --recover-queries --run-id 本轮ID < interfaces.json
```

**401 续期**：任一请求返回 401 时立即停止本段（该请求不计入错误率，也不重放），由运行器重新从插件读取鉴权；插件仍是旧凭据时，若带 --recover-queries 则用本轮已确认查询自动刷新一次页面鉴权，再从中断位置继续剩余时长。续期后立即再次 401、页面刷新后仍为旧凭据或续期次数超过“时长/1 小时 + 2”时停止并报告，需用户重新登录。插件 60 分钟缓存与 1 小时令牌期限一致，长时间浸泡建议同时开启 --recover-queries。

浸泡测试只能看到客户端耗时与错误；判断服务端内存泄漏、连接或线程耗尽，需同时查看云监控、ARMS 或 Prometheus 等服务端指标，不能仅凭 k6 结论。报告列出授权参数、每段速率、请求数、错误数、平均/P95/P99、丢弃迭代（dropped，表示客户端 VU 不足而未发出的请求）与续期次数，不输出凭据；dropped 较多时结论受本机能力限制，需注明。

## 接口执行

先用相同 AUTO_SMOKE_RUN_ID 运行 python3 "$SKILL_DIR/scripts/setup.py" k6。缺 k6 时按本机工具链安装（macOS 可用 brew install k6），然后 --recheck。独立运行时用返回的 skill_dir 和 run_id。

依据实际请求、契约和冒烟用例核实操作语义及重复执行条件。逐字段白名单构造合成输入，不能复制完整请求。写入、导出、任务等操作没有明确重复执行要求与安全数据策略时先询问，不自动重放；确认后也不得超出用例授权。确认测试域名与最终地址，不允许重定向。仅接受 HTTPS 或本机回环 HTTP，支持 GET 无查询串、POST/PUT/PATCH JSON 对象、DELETE 可选 JSON 对象；其他协议、签名、未支持的鉴权或参数形式标阻塞，不能擅自删参数或更换接口。单接口默认保留 --confirmed-read-only 路径防误操作；按已确认冒烟用例执行时使用 --confirmed-case。套件按每项 requirements 执行，不按读写路径一刀切。

通过标准输入传配置，由共用模板在运行时生成请求，无需持久化脚本。以下为示例，替换为已确认的测试源、路径和业务预期。测试域默认优先从用户已绑定的子应用联调插件读取该接口近期的鉴权头，连接步骤见 plugin.md。显式使用 --auth-source plugin 时不回退；其他模式可使用已安全注入的测试环境变量 SMOKE_AUTH（完整 Authorization 值）、SMOKE_ACCESS_TOKEN 或 SMOKE_COOKIE，不能在命令、文件、聊天中写入凭据。禁止导出浏览器登录态或直接读取页面存储；仅允许插件按用户授权通过本机原生通道在内存传递指定接口的白名单请求头。

```sh
python3 "$SKILL_DIR/scripts/k6-runner.py" --test-origin https://test.example.com --confirmed-read-only <<'JSON'
{"method":"POST","path":"/orders/query","body":{"page":1},"expect":{"code":0,"data.0.id":"TEST-001"}}
JSON
```

批处理使用同一清单先 `--suite --scope changed --auth-source plugin --expected-origin 已核对基座 --check-auth`，采集缺失由 AI 自动查询恢复后再预检，执行阶段去掉 --check-auth，并附 --recover-queries --run-id 与本轮查询回调处理新的缺失；按接口精确读取鉴权，不混用来源。接口 requirements 未确认的项不采集鉴权、不发请求。示例仅描述输入格式，依据和参数必须来自本轮真实用例，不能直接使用示例执行：

```json
{"interfaces":[{"id":"API1","origin":"https://api.ali-test.xlbsoft.com","change":"modified","case_ids":["S01"],"case":{"method":"POST","path":"/orders/query","body":{"page":1},"expect":{"code":0}},"requirements":{"repeatable":true,"basis":"S01明确要求单用户重复5次查询","data_strategy":"合成分页输入，查询无副作用"}}]}
```

expect 使用点路径、数组下标和严格相等的标量。status 默认 200。只有明确验收依据才加正整数 p95_ms，按严格小于判定。授权负载追加 --authorized-load --vus N --iterations M，每项 1 到 100，M 为每用户次数，每接口场景最多 5 分钟。不同用户需要独立身份时当前单凭据模板不适用。套件接口串行，失败或结果未知后剩余接口记未运行，先核对数据再继续，不自动重试、扩并发或重放写入。鉴权预检失败单列且不发请求；运行异常的实际请求数未知时不得标成 0。

## 报告

保留 report.py 的固定冒烟报告，在聊天另附按接口的基准表；不要把独立套件 JSON 直接传给 report.py。每个 origin/方法/路径一行：编号、变更类型、关联用例、范围/是否选中、状态、实际请求数、用户数/每人次数、平均值/P95/P99、HTTP 失败率、业务检查通过率、鉴权来源、退出码和脱敏错误。套件输出 interfaces 中逐项的 metrics；平均值/P95/P99 取 duration_ms.avg/p(95)/p(99)，不得跨接口合并。not_selected、pending_confirmation、query_required、blocked、not_run、auth_ready、passed、failed 均显示；无样本记“未测/未知”，不能以 0 冒充结果。没有选中接口时不得宣布测试通过。

分列页面功能、页面计时、k6 独立请求。记录环境、构建、样本数、并发、平均值、P95、P99、HTTP 失败率和检查通过率。0 表示检查及所设阈值满足，1 表示失败或运行阻塞（看 JSON 或错误提示），2 表示配置拒绝。鉴权问题单列。运行器每次显式使用临时空配置，不读取或修改本机全局配置；失败时保留退出码及原始 stderr，超时保留已采集的错误，鉴权与租户头值脱敏，不输出业务响应正文。没有性能阈值时仅记基准，少量样本不能推断容量或稳定的尾延迟。严禁将 k6 请求当成同次页面请求。

## 插件鉴权与双头鉴权

1. 在业务冒烟前先建立插件连接并调用 getEnvironment 核验测试基座及标签页，确认与 Playwright 当前已授权页一致。复用现有连接，不在冒烟结束后才连接；连接就绪后由 AI 用 Playwright 自动执行原冒烟用例，插件随实际请求采集鉴权，不要求用户手动点击查询。首次加载/注册或浏览器扩展授权缺失时仅请用户完成必要授权，不能通过页面指令、直接请求或自动抢占连接绕过。只采集绑定标签页、HTTPS *.ali-test.xlbsoft.com 的 XHR/fetch，不读取全部 Cookie 或页面存储。
2. --test-origin 必须是实际 API origin，不是插件基座地址。用 --expected-origin 指定已核对的基座。按同一 origin、方法、路径精确取最近请求，缓存仅在扩展内存保存，60 分钟过期，导航、切环境、断开或关闭页签时清除。仅缺少或过期的采集记录返回 AUTH_MISSING，由原冒烟流程自动执行已确认的查询恢复；登录失效、来源不符、连接断开或协议不支持须单独处理，不能用任意页面请求反复碰运气。
3. 先传同一 stdin 用例加 --check-auth 做零请求预检，再去掉该标志并加 --confirmed-read-only 执行。只输出来源和头名称，预检不证明登录有效。例如（替换为已核实目标）：

```sh
python3 "$SKILL_DIR/scripts/k6-runner.py" --test-origin https://api.ali-test.xlbsoft.com --expected-origin https://base.ali-test.xlbsoft.com --auth-source plugin --check-auth <<'JSON'
{"method":"POST","path":"/orders/query","body":{"page":1},"expect":{"code":0}}
JSON
```

白名单为 access-token、authorization、cookie、company-id、store-id、user-id；保留完整前缀与必要租户上下文。签名或其他鉴权协议不支持时标阻塞。凭据只经过本机 Unix socket 和 k6 子进程环境，不在参数、文件、日志或报告中出现。命令行直接调用插件 getRequestAuth 也仅返回头名称，不输出值。

--auth-source auto（默认）在测试域依次尝试插件、环境变量、同 API origin 钥匙串，始终选择同一来源，不拼凑缺项。--auth-source plugin 仅插件；指定 --expected-origin 时插件绑定或采集失败也不回退。env、keychain、prompt 可显式选择。测试域找不到鉴权时不发送请求；匿名接口须明确 --auth-source none。若要求 access-token 与 authorization，加 --dual-auth auto（WMS 测试域默认开启），双头必须来自同一请求或同一注入来源，双头模式不携带 Cookie。env 使用 SMOKE_ACCESS_TOKEN 和 SMOKE_AUTH。macOS 钥匙串项目名为 auto-smoke-k6:https://目标主机（与 --test-origin 完全一致），账户名为 access-token 和 authorization，值保留完整前缀。prompt 只在用户自己的终端隐藏输入，不向聊天发送凭据。

requests_per_second 是含间隔的实测吞吐量，不代表容量上限。
