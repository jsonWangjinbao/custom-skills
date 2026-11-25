# 范围与取数（进入阶段 1–2 时读取）

## 连接与运行位置

线上看板提供 /api/report/ping 与 /config 的只读节点字典，以及 POST /api/report/rows 的明细代查。discover 使用已有机器令牌配置或公开令牌，不要求 Cookie；失败即报连接或认证原因，不尝试本地导出，不请求线上应用发现、计算或任务接口。

skill 自带 runtime/ 中的取数程序、共享分析核心与校验器；使用者无需看板仓库、node_modules 或服务器。生产明细经看板 POST /api/report/rows 代查，本机不持有 SLS 凭据、不拼 SQL，使用者零配置。令牌默认为随包公开令牌；若环境变量或 0600 的 ~/.config/xlb/chain-board.env 提供 TRACKING_REPORT_TOKEN，则改用机器密钥。不能让用户在聊天里粘贴密钥，不要读取项目 .env 原文。

配置来源保存在 dictionary.json 的 configSource。域名 ali-dev 不推断数据环境，仍由用户明确选择 test/stage/prod。

## 1. 收集与解析

无参数调用和“新节点”先执行 start 新会话，只使用本次会话的配置候选与用户明确给定的字段。旧报告、旧 scope、当前编辑器页面都不是本次节点选择；不得跳过子应用和节点，只问旧节点的新日期。只有明确继续、改写或修复已指定旧任务时，才复用其范围。

时间未指定默认近 7 天；用户只说“日报”则默认昨天完整自然日。明确指定范围优先。入口分三轮提问，有工具时每轮用选项卡；无工具按 workflow.md 用编号文本逐轮收集（工具上限单次 4 张卡、每张 2–4 个选项，「其他」输入框由工具自动附带）；后一轮的候选依赖前一轮答案，不得合并或提前：

| 轮次 | 卡片 | question（标题带提示） | 选项 | 「其他」用途 |
| --- | --- | --- | --- | --- |
| 1 | 目标子应用 | 要分析哪个子应用？（配置里共 N 个，其余可在输入框填写） | `subapps` 枚举结果按可用节点数降序取前 4 个，label 原样写分组值 | 输入其余分组值 |
| 2 | 节点模块 | 分析哪个节点？（上方清单已列全部可选节点，可填编号、节点名或附 FID） | `nodes --app` 结果按事件数降序取前 4 个，label 为 `中文节点名（子应用 · nodeKey）` | 输入编号/节点名/nodeKey，或节点名-配置环节名 |
| 3 | 时间段 / 日期范围 | 分析哪段时间？（默认近 7 天，可改选；自定义填 YYYY-MM-DD 至 YYYY-MM-DD） | 近 7 天（默认） / 今天 / 昨天 / 近三天 | 自定义日期范围 |
| 3 | 日志环境 | 查哪个日志环境？ | test / stage / prod | 不接受其他值，输入则重问 |

已明确的时间不重复询问；时间卡为可改选项，用户未改选按默认范围解析，环境仍须明确。展示 label 不直接作为 --range：近 7 天（默认）映射为近7天；昨天用 Asia/Shanghai 的运行时日期减一天，转成 YYYY-MM-DD 至 YYYY-MM-DD；不要把“昨天”“日报”“周报”原样传给脚本。

工具强制每张卡至少 2 个选项，无法做成只有输入框的卡；提示写在标题里，引导用户直接填输入框。
子应用清单来自配置字典的节点 `category` 分组（`subapps` 命令输出），不写死 SCM/FSMS、不翻译成中文全称、不加解释后缀；配置中心 `global.apps` 常为空，不拿它当子应用清单。
节点候选来自 `nodes --app <子应用>`，仅包含 tracked=true 且页面事件字典非空的节点；候选数常超 4 个，必须先在卡片上方把全部候选按编号列出（`中文节点名（nodeKey）· 平台 · 页面名 · 事件数`），再把前 4 个做成快捷项。名称必须取配置的 name 并放在 label 首位，不能凭 nodeKey 猜译。
节点下的全部页面与 PC、RN 聚合进同一范围：页面清单只用于让用户确认该节点含哪些页面，不做页面级过滤（这些页面 pageId 多为空，且核心分析器只支持整节点口径）。
生成选项时保留 label → 原始 nodeKey 映射；用户选中后把 nodeKey 传给 `scope --node`，中文标签只用于展示，不影响聚合条件。未能读取配置先处理连接，不编造节点兜底。
不合法或歧义的答案（日期格式错、子应用或节点多命中、所选子应用没有可用节点）只对该项再出一张选项卡，不用纯文本追问，不静默换目标。

子应用是配置侧分组，不等于 app.name。节点 nodeKey 与日志 order_type 是业务归属依据；appNames、平台与 topic 仅作为可选说明或分组，不要求另行维护绑定，不根据日志采样猜查询全集。
节点模块由 `scope` 命令匹配节点 name/nodeKey；只填节点名=整节点，填「节点名-环节名」或 --step 则匹配 stepNames/事件 step 并推出事件码。未知节点/环节、未接入或无事件时暂停，不自动扩大范围。

时间段换算（Asia/Shanghai，用运行时日期代码计算，不靠口算时间戳）：
- 今天：今日 00:00 至查询开始时刻（当日日报，标截至时刻）。
- 昨天：昨日 00:00 至今日 00:00（完整日报）。先用运行时日期计算，再作为自定义范围传给 scope。
- 近三天 / 近 7 天：含今天在内的 3 / 7 个自然日，即（今天−N+1）00:00 至查询开始时刻。
- 自定义（「其他」输入）：起日 00:00 至末日次日 00:00；末日为今天则截至查询开始时刻；末日晚于今天、起日晚于末日或跨度超过 31 天时重出时间范围卡。

日期全部转换为带时区 ISO 8601；脚本接收的 to 是**排他端点**。
包含当日时，to 固定为查询开始时刻，报告写「截至…」，续跑时不改变该端点。
回显实际起止日期与半开区间；报告标题用「日报｜实际日期」「近 7 天周度报告｜起止日期」或「自定义报告｜起止日期」；含当天的日报/周度报告标截至时刻，不将近 7 天冒充完整自然周。

## 2. 字典事实来源

`discover --out <字典路径>` 只读取线上 `/api/report/ping` 与 `/config`：
- 响应是 `reportConfig` 白名单：common（sls/apps/bizFields/chainSteps/defaultProfile）与完整节点列表；配置定义以线上看板为准。
- 节点包含 nodeKey/name/category/tracked/pageId/pageRoute、stepOrder/stepNames/stateNames、regressiveCodes/fulfillCodes/closeCodes/intentSteps。清洗字典必须保留 `platforms.pc/rn` 的 appNames 与页面事件，另外展平 pages 供展示；不能清洗掉绑定后再声称使用了节点配置。stateNames 必须保留。
- scope 使用 `node-key-v2`，直接以配置节点的 nodeKey 查询 order_type；不调用元数据发现来决定来源，不要求节点或全局 appNames 非空。配置有明确应用绑定时也不能据此裁剪默认整节点业务范围。
- client_platform 为可选分析字段；缺失或未知时平台标为未知，不因此排除有明确 order_type 的业务事件。
- 线上成功响应真实形态为 `{success:true,data:...}`；非成功、401/403、登录重定向不可当空配置。
- 事件 code 聚合、name 展示、step 关联环节；nodeKey 是单据类型，pageId 用于页面访问范围；回退/终态口径优先节点配置，null 才回退全局，空数组不是未配置。
- 仅保存上述分析白名单，严禁把整个 common（可能含 llm 密文等）原样持久化。
- 线上 `/api/report/*` 两级授权：机器密钥（可选，提供 ownerId 隔离）优先，缺失时接受内置公开只读令牌；公开 sync 令牌仍不适用。接口不开放数据删除、任意SQL或跨用户查询，也不再提供查询/聚合能力。
- 已有清洗字典可显式复用为 scope 输入，仍绑定其指纹与来源；不会自动从源码仓库导出。

回显节点、日期边界、环境和配置日志库；sourcePolicy 固定为 node-key-v2。topic 不参与业务过滤。整节点不限制事件码，有明确节点归属的未登记事件保留核查。

缺少 order_type 不默认归为 delivery_note，不能计入节点业务分母。未知应用或平台不影响明确的节点归属；报告说明只覆盖携带节点标识的日志，不声称无漏报。页面 PV 若无节点标识，仅在另有可验证页面归属时单独取证，不能混为业务动作。
单张单据用 `scope --fid <FID>`（可重复），本地计算转为 `nodeKey:FID` 联合键；只有单号无法直接限定范围，先解析出 FID，不能用整节点 KPI 冒充单张单据 KPI。

## 3. 本机依赖

运行 run.py --script preflight.py -- --business "$WORKSPACE" --out "$RUN_DIR/runtime.json"，自动准备依赖。诊断 Python、Node 与随包文件完整性，不输出秘密，也不要求看板路径。NODE 需 22.13+；Python 仅用标准库，不创建 venv、不修改系统 Python。运行路径可任意、可以没有业务代码仓库。网络取数单进程顺序执行，同目录运行锁防止重入。

## 4. scope 契约

使用 examples/scope.json 的结构（主 SKILL.md 直接链接）。
通过 `scope --dictionary ... --app SCM --node 发货单 --range 近7天 --env prod --out ...` 自动生成：
- nodeKeys 对应所选节点；默认 eventCodes=[] 拉取整节点；--step 指定配置环节时推出该环节事件码，不能 Agent 手填猜测。
- pageIds、events、fields、nodeConfig 从配置取得；fields 仅启用 bizFields 去掉敏感/大载荷，必要字段被禁用就报错，不偷偷追加写死字段。
- boardUrl/configFingerprint 绑定配置与范围；nodeConfig 保留环节、事件和终态等规则。node-key-v2 不生成 appName/appNames/nodeApps 查询限制，compute/fetch 使用同一节点边界，禁止混入旧应用绑定策略的断点。
- `includeIp` 默认 false，确需账号来源分析时用 --include-ip 新建运行范围；精确 IP 只留本地。
- orderFids 限定单据；单据过滤不拉无单据关联 PV。
- raw scope.json 是输入形态，scope.snapshot.json 是规范化快照（本地计算只读快照并自行重算指纹校验）；机器协议版不复用旧Cookie版运行目录。
- 核心 KPI 不支持只算某个环节；compute 总览始终为整节点/所选 FID，SLS 事件集合可能更窄，必须分别标注。
- budget：默认 1,000 次请求、100 万行、2 GiB 投影结果、30 分钟；不是不可提高的硬上限。通过 --budget-bytes/rows/requests/seconds 和 --memory-mb 调整本机策略，保存 resource-policy.json，固定 scope 与已有完整分片不变。单片最长 120 秒。

取数前必须通过 preflight 的来源协议行为检查，包含“节点与全局应用绑定均为空仍可查询”的反例。BOARD_SOURCE_CONTRACT_INCOMPATIBLE 时更新配套源码；不能只更新声明或另写取数脚本绕过。

达到请求/时间预算或出现异常高扫描量时，保留断点并说明实际过滤条件、覆盖进度与阻断；先核实范围，不无限重复命令。不要直接把“只算 PC”“只查今天”当成优化完成；改变覆盖面或窗口需用户明确选择，并作为新的受限任务。

默认从小时窗口开始，SQL `limit 10000`，不套 offset 翻页。
Complete 且返回 10000 行或响应超字节片预算 → 二分；Incomplete 最长等待后 → 二分。
网络/限流最多重试 3 次，Incomplete 10 秒间隔；单秒仍超限 → 非零退出，缩小事件范围或由人工安排流式拉取。
SLS 查询的日志时间（__time__）按小时及二分子片切分（请求中的 logFrom/logTo）；业务 time 始终过滤整份报告的固定 [scope.start, scope.end)（eventFrom/eventTo，由看板写入 SQL），不得跟着子片缩小。两种时间可以不同，不能用同一子片边界同时裁剪。默认日志扫描仍为原固定窗口，不自动延长到次日；日志时间落在窗口外的迟到/回补数据不在覆盖承诺内，须另建补查版本。manifest 与 KPI 的 timeCoverage 会分别记录日志范围、业务时间范围及此限制。

## 5. 一次取数，本机计算与证据复用

1. compute 固定字典与 scope.snapshot，按严格节点标识分片查询 SLS。查询同时保留白名单 biz 字段的 JSON 类型与应用/用户归一所需快照，不按 topic 裁剪；选定环节只影响后续专项证据，核心取数仍覆盖节点。
2. Complete 且未满页的分片私有落盘，附范围与 SHA256；Incomplete/满页二分。超预算和中断保留片，调整资源策略后原目录续跑。旧版本分片不能伪装成新投影。修复前按子片裁剪业务时间的结果即使 complete=true 也可能漏数；时间策略为 partition-log-global-event-v1，旧 manifest、孤立分片和旧 KPI 一律报 COLLECTION_TIME_POLICY_CHANGED_NEW_RUN_REQUIRED，保留原产物并在新目录重新取数，不得手改策略标记骗过检查。
3. 随包 Node 核心逐条归一、以同一 identityOf/canonicalEqual 检查冲突，写 canonical.sqlite；事务提交完成片便于重放。共享 analyzeWindow/summarizeAnalysis/summaryFacts 在本机计算 KPI，写 kpi.json 与 kpi.sha256；保留分析器及配置指纹。
4. fetch 验证并复用同一份完整分片，无第二次生产扫描。analyze 从同一批归一后的事件构建 evidence.sqlite、evidence.json 和质量报告；check 复核原分片、SQLite 摘要、数据与口径，均不联网。
5. 不能把任务链 unknown 当单据未完成；环节筛选的专项证据与整节点指标分母分别标注。仅查询本窗，不自动做环比；零数据/不完整不解释成业务正常。

### 重复投递与冲突

同一节点的日志可来自多个 topic；按共享分析器的环境、应用名与事件标识去重，不按 topic 切掉重复来源。依赖握手必须通过 `semantic-app-v1` 的实际判等验证：仅 `app.edition` 有无不同可合并，业务载荷和平台差异仍触发 `EVENT_ID_CONFLICT`。原始 app 字段保留，不能忽略整个 app 或只凭 event_id 无条件合并。运行包需更新随包共享实现，不能让模型在 skill 中另写去重规则。

出现 `EVENT_ID_CONFLICT` 时，保留断点，定向核对双方实际差异；同 SDK 也可能经不同 topic 投递，不能仅凭快照不同认定版本升级。真实业务冲突继续阻断，不通过换节点、缩窗或删 topic 宣称修好。仅修复 edition 判等且范围、映射与分片校验仍兼容时，可复用原断点，经回放及续扫验证后再交付；不保证未扫描部分没有其他问题。

## 6. 产物与证据

WORK_DIR（RUN_DIR/.work）下包含 canonical.sqlite（去重、归一证据与完成片记录）、resource-policy.json、compute.log；主要文件还有 dictionary.json、scope.json、scope.snapshot.json、kpi.json、kpi.sha256、fetch.checkpoints/、evidence.sqlite、evidence.json、quality.json、business-model.md、tracking-audit.md、actions.json、report.md。不再另存一份 compute.checkpoints 作为第二套扫描数据。
检查点中只有确认 Complete 的结果，空片也落盘；片文件附 SHA256 摘要，坏片不默默续跑。
完整性 = 固定查询范围各片完成，不等于采集端无漏报。报告必写未验证实时上报完整性。
产物可能含账号、单号和精确 IP：目录私有、加入目标项目忽略规则需用户同意，不自动上传原始片或数据库。检查点和本地 SQLite 体量与事件数成正比；需要复核或续跑时保留，不由模型自动删除。
