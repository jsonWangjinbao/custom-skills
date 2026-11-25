---
name: auto-generate-point-report
description: 为业务节点生成有证据的周报或日报，突出本期决定、单据过程和可验收行动；按需审计埋点、发现代码仓库并生成可交给 AI 的补点实施包。默认近7天，支持日报和自定义时间；基于随包分发的共享分析器本地计算及 SLS 明细，不自动修改业务代码或发布配置。
---

# auto-generate-point-report

目标：让业务知道本期先做什么、为什么、如何判断有效。不能把事件计数、前端问题或数据缺口堆成业务价值。

## 启动分流（先于读取旧产物）

- 用户无参数调用 skill、说“跑新的节点”“再分析一个节点”，默认 **new**。从线上配置开始选择子应用→节点→时间/环境；不得从旧目录、当前打开的报告、最近一次节点或 Git 未跟踪文件推断本次节点。
- 新任务第一条业务命令是 `python3 "$SKILL_DIR/scripts/run.py" start --workspace "$WORKSPACE"`。它创建独立配置会话并输出下一步及真实候选；未知子应用时只问子应用，未知节点时列该分组全部节点。不得先问“新窗口/近7天/改旧报告”，这些选项跳过了节点选择。
- 用户本轮已明确的字段直接使用，不重复问；“新的节点”不意味着沿用旧节点只换日期。只有明确说“继续/重写/修复”并指定已有任务，才使用 resume/rewrite/repair；缺目标目录只补问目录，不自动挑最近任务。
- new 阶段不扫描、校验、整理、发布或修复历史报告，不因发现旧报告副本过期而抢先修复。旧平铺目录迁移规则只在用户明确选择旧任务后适用。
- 选定四项后，使用同一 `start --session ... --app ... --node ... --range ... --env ... --create-run "$NEW_RUN_DIR"` 创建新任务。已存在的目录会拒绝复用，不覆盖旧成果。具体流程见 workflow.md。

## 先选择交付范围

- **implementation（默认完整交付）**：报告及有补点事项时的 AI 交接包。ready 必须核实代码、契约和验收；缺依据交 blocked，不能省掉包或编造代码审计。生成任务包不等于修改业务代码。
- **report**：仅用户明确只要报告时使用。开始用 run_request.py 固定 intent=report-only 和实际要求；模型不能因缺代码自行选择此模式。
- report 中遇到需要解释行为、确认缺口或给出具体代码建议时，定向读代码并声明 `codeReview=true`，补仓库与审计记录；不要求每期通读全部项目。
- 当前会话已要求 AI 可实施补点时沿用 implementation，不因默认值悄悄降为 report。范围已明确不重复问；新一轮取数按运行日期固定窗口，同窗改写明确复用旧数据。

首次执行读 [workflow.md](references/workflow.md) 与 [evidence-rules.md](references/evidence-rules.md)。先完成启动分流与节点选择，再创建新 RUN_DIR 并固定 request.json，actions.requestDigest 绑定用户目标；不能手改目标绕过交付。字段、版本、状态、必需文件的唯一来源是 [contracts/delivery.json](contracts/delivery.json)，可读参考为自动生成的 [generated-contract.md](references/generated-contract.md)。不要凭历史聊天或旧试跑目录补规则。

## 主流程

1. **固定范围与取数**：读 [collect.md](references/collect.md)。discover→subapps→nodes→scope，补齐应用、节点、时间与环境。默认近7天；日报未指日期默认昨天，均按 Asia/Shanghai。环境须明确，不静默 prod。优先选择工具，无工具用编号文本。原始 nodeKey 入参，不用展示标签。
2. **建立必要业务依据**：读 [business-model.md](references/business-model.md)。用配置、已有业务资料和实际数据说明主流程、成功条件与未知项；接口成功不能等于最终办理完成。需要代码或 implementation 模式时，再按 [repository-discovery.md](references/repository-discovery.md) 与 [tracking-audit.md](references/tracking-audit.md) 核实。不能凭相似仓库或当前源码证明历史线上根因。
3. **形成业务判断**：compute→fetch→analyze→check；读 kpi/evidence/quality，按 [analyze.md](references/analyze.md)、[actions.md](references/actions.md)、[focus.md](references/focus.md) 填写行动和主判断。每项声明 assessment 与验收依据；未发生目标操作、投影没取字段和客户端缺报分别判断。主行动可以是先核实问题，不凑业务改造。案例只读 evidence.sqlite 核实。
4. **按需交接补点**：只有 implementation 模式按 [tracking-tasks.md](references/tracking-tasks.md) 生成任务包。ready 要代码/字段/结果/验收齐备，缺依据拆 blocked；不将局部补点说成全链条完成。
5. **写作与交付**：按 [report.md](references/report.md)、[artifacts.md](references/artifacts.md) 写事实与案例，技术细节折叠；render_decisions.py 从同一行动单生成重点、行动及补点段。delivery_index.py 发布副本，final_check.py 检查交付目标、证据前提、生产数据及文本。任一失败不称完成。回执给核心链接、主行动与 ready/blocked 状态，不把机械通过称为业务价值已验证。

## 交付目录（强制）

RUN_DIR 顶层只允许：`业务报告.md`、按需生成的 `AI补点实施包/` 和 `.work/`。所有 JSON、数据库、日志、检查点、底稿及内部索引都在 `.work/`；禁止把过程文件平铺顶层，禁止再增加首页/交付入口等阅读门槛。模型读取和编辑 `.work/report.md` 等底稿，交付副本由脚本发布，不手改两份。

正式 CLI 会自动路由过程路径到 `.work`（传 RUN_DIR 或 RUN_DIR/.work 均可）；模型自行写底稿也必须落在 `.work`。最终检查会拒绝顶层散落文件、过期报告副本及实施包中混入的底稿。旧平铺目录须先用 organize_outputs.py 显式整理，不能把旧目录当新任务直接续写；整理不重新取数或宣称旧统计有效。

## 脚本负责确定性工作

模型不要手算核心 KPI，不手写摘要或第二份模板。先解析 SKILL_DIR 与 RUN_DIR；运行不依赖看板源码、node_modules 或项目 .env。统一用 scripts/run.py 自动准备 AI 执行环境的 Node 与隔离 Python 依赖（AI 宿主需 Python 3.9+、联网、可写目录）。默认转发 point_report.py；其他脚本用 --script 文件名 -- 参数。命令顺序见 workflow.md：

```bash
# 首次运行先固定目标。只有用户明确只要报告时才加 --intent report-only。
python3 "$SKILL_DIR/scripts/run_request.py" --out "$RUN_DIR" --request "$USER_REQUEST"
# scope/取数后生成骨架；默认完整交付，不会覆盖已有产物。
python3 "$SKILL_DIR/scripts/prepare_outputs.py" --out "$RUN_DIR"
# implementation 且有 data 项时：
python3 "$SKILL_DIR/scripts/tracking_tasks.py" --out "$RUN_DIR"
python3 "$SKILL_DIR/scripts/render_decisions.py" --out "$RUN_DIR"
python3 "$SKILL_DIR/scripts/delivery_index.py" --out "$RUN_DIR"
python3 "$SKILL_DIR/scripts/final_check.py" --out "$RUN_DIR"
```

`draft-templates.json` 提供各类行动与任务骨架，只是写作辅助，不能替代事实。协议变更只改 contracts/delivery.json，再运行 sync_contract.py；--check 检查模板与说明是否同步。

## 不变的证据与执行边界

- 线上看板提供节点配置（ping/config）与生产明细代查（POST /api/report/rows），不得调用线上聚合、应用发现或任务接口。代查只提交结构化范围（节点、环境、时间窗、字段白名单、单号），SQL 与日志通道由看板决定；去重、计算、证据与检查均由随包 runtime 在本机执行；共享分析器从看板源码按版本构建并附来源指纹，不由模型重写。使用者零配置：默认使用随包公开令牌，本机不持有也不读取 SLS 凭据，不读取看板 .env。公开令牌可取得含用户名、门店、公司、单号的生产明细，skill 包仅限组织内部分发。详见 workflow.md、collect.md。
- 取数必须使用 `node-key-v2`：在配置指定日志库中按环境、固定时间窗及精确 `order_type=nodeKey` 查询节点业务事件。应用绑定、平台字段和 topic 不作额外前提或默认裁剪；缺失类型不能默认发货单。保留按端配置用于解释与审计，不要求用户额外登记 appNames。旧策略与旧断点需在新目录重新生成范围。
- 日志时间可分片，业务 time 只按整份报告全局范围过滤。timePolicy 必须为 partition-log-global-event-v1；修复前的旧片与旧 KPI 不能作为完整数据复用。报告明确不覆盖日志扫描范围之外的迟到事件。
- 当前默认不查询前窗或自动计算环比；无独立可比窗口不声称改善。生产数据不可用时保留断点、报阻断，不拿合成例子冒充业务结果。
- success + fail + validate_fail 才是完成提交数，cancel/unknown 独列；动作与单据分母不能互换，批量不能按单据反加动作。关联偏置时不推广单据异常率或恢复率。
- 闭环/返工/卡单/漏斗引用原分析器，先核实实际定义；窗口内未见成功不等于永久失败，unknown 不等于卡死。配置缺字段、投影丢失与客户端漏报分开判断。
- 事件去重不能直接用顶层平台登记常量。字典、范围、摘要和窗口固定；条件变化另建运行目录，单进程顺序扫 SLS，不并行重复取数。
- 受影响量不等于预计收益；当前源码可改不等于历史线上根因。人员以账号 ID 和组织隔离，IP 脱敏，不公开手机号、大载荷或原始数据库。
- 正文先说本期决定，用少量必要数字支持；百分数保留分子分母，汇总保留算式，原始报文和精确值放附录。不能为过检查删关键数字或改变口径。
- 不自动改业务代码、写数据库、发布配置、飞书或 Git。用户后续要求实施时，执行方按当前会话授权和项目规则推进。

## 验证与成熟度边界

`self_check.py` 无看板/网络/SLS 凭据也可跑（需要 Node 22.13+），覆盖两种模式、代码定位、案例、实施包和反例；`offline_example.py --mode report|implementation` 生成完整合成示例。生产仍须 final_check。独立示例通过不等于业务判断正确或跨模型同效。
