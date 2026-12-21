# 唯一执行流程

模式、版本、字段和文件清单以 contracts/delivery.json 为准；generated-contract.md、templates/report.md 由 sync_contract.py 生成。其他 reference 只解释业务分析语义，不再另立字段标准。

## 路径与前提

Python 3.9+（仅标准库）、Node 22.13+（本机 SQLite）。无需看板仓库、npm install、Prisma、数据库、服务器任务或 SLS SDK。业务源码仓库另行按需发现，不把它作为取数前提。

运行时固定加载 skill 自带 runtime/，忽略旧 CHAIN_BOARD_PROJECT。capabilities 离线验证文件指纹及实际去重行为；包不完整需重新安装完整 skill，不临时 monkeypatch，也不另写统计脚本。共享算法的来源、源码 SHA256 和构建时版本见 runtime/upstream.json；scripts/build_runtime.cjs 仅供维护者从上游源码构建，使用者不执行。

AI 执行环境使用统一引导入口，不要求用户电脑安装依赖或保存密钥：

```bash
python3 "$SKILL_DIR/scripts/run.py" --script preflight.py -- --business "$WORKSPACE" --out "$RUN_DIR/runtime.json"
python3 "$SKILL_DIR/scripts/run.py" discover --out "$RUN_DIR/dictionary.json"
```

引导入口需要 AI 执行环境提供 Python 3.9+、联网与可写工作目录。它优先复用已有 Node 22.13+，缺失时按随包 toolchains.json 从 Node 官方下载并校验 SHA256，仅解出运行所需二进制；Python 侧只用标准库，直接复用 AI 宿主解释器，既不写用户系统包，也不需要 npm install 或 venv。资源受限的纯对话环境不能运行工具，应明确报执行环境不足，不能宣称任意平台无条件可执行。

正式运行统一使用 run.py。它默认转发 point_report.py 子命令，其他脚本用 `--script 文件名 -- 参数`。需要下载 Node 时，缓存位于 `$XDG_CACHE_HOME/auto-generate-point-report/runtime`，未设置时使用 `~/.cache/auto-generate-point-report/runtime`。可用 `--cache` 指定其他仓库外目录。preflight.complete 与 productionReady 表示运行包有效。

**生产明细代查**：取数经看板 POST /api/report/rows，只提交节点、环境、事件窗口、日志分片、字段白名单、单号与 IP 开关；SQL、project、logstore 由看板服务端决定，单次最多 1 万行。本机不持有 SLS 凭据，使用者零配置；默认使用随包公开令牌，配置 TRACKING_REPORT_TOKEN 时改用机器密钥。看板对代查单独限并发与按令牌限流，繁忙时返回 429/503，取数程序按临时错误退避重试，3 次仍失败则中止，重跑从断点继续。看板不可用时无法取数；多人同时运行会排队变慢。公开令牌可取得含用户名、门店、公司、单号（开启 IP 时含 IP）的生产明细，skill 包仅限组织内部分发。不要把明细原文写进报告或公开发布。

线上配置只 GET /api/report/ping 与 /config，取数只 POST /api/report/rows；不可用时保留运行材料并报具体错误，不自动找本地仓库导出，不调用线上 apps/计算接口。计算、证据都在 AI 执行环境中完成，不需要新增线上计算服务。

SKILL_DIR 为 skill 实际目录，RUN_DIR 为交付根目录，WORK_DIR=$RUN_DIR/.work 为唯一过程目录。RUN_DIR 为用户可写的本次固定窗口目录（优先业务项目 .ai-point-report/节点-日期-环境）。业务仓库未知时可先在当前可写目录落盘；代码不是 report 模式所有结论的前提。源码、历史部署、权威结果分别声明是否取得。

## 执行与责任

|步骤|脚本职责|模型职责|产物/退出条件|
|-|-|-|-|
|范围|discover/subapps/nodes/scope|按 collect.md 补齐缺失的业务范围，回显实际日期和环境|dictionary.json、scope.json；不得替用户默认 prod|
|取数|顺序 compute/fetch/analyze/check|失败时据错误恢复，不改事实文件|scope.snapshot、kpi/摘要、明细/SQLite、quality；无 blocker|
|依据|必要时 discover_repositories|写轻量业务模型；发现补点事项或定向读代码时补仓库选择和审计|默认 business-model.md；代码相关文件由任务和声明决定|
|判断|prepare_outputs --mode 生成空骨架和 draft-templates|按 actions/focus/artifacts 填目标、主次、案例、决定和限制|actions.json；无证据不凑行动，空骨架不能交付|
|实施包|tracking_tasks 渲染交接提示词|implementation 模式核实任务并拆分 ready/blocked；无事项时填写 noTrackingReason|默认保留 tracking-tasks.json、AI-补点任务.md|
|报告|delivery_index 发布副本|只编辑 .work/report.md 和 validation.json|默认顶层业务报告.md 和 AI补点实施包/；内部索引留在 .work|
|最终检查与清理|final_check 汇总产物、生产数据与共享文本检查，`--finish` 通过后清理本次工作目录|修正底稿或回对应数据阶段重算，人工反证审读后再收尾|成功交业务报告及可选实施包，失败保留底稿和检查结果|

## 命令顺序

新任务先用 start 创建只含配置的独立会话，按 collect.md 的三轮顺序补齐范围。禁止先修复旧报告再问是否重跑；默认不列旧任务时间窗口选项：

```bash
# 无参数调用/新节点：先创建新会话，不查看旧报告或替用户沿用旧节点。
python3 "$SKILL_DIR/scripts/run.py" start --workspace "$WORKSPACE" --request "$USER_REQUEST"
# SESSION 是上一步返回值；从 choices 选择子应用，再列出该分组节点。
python3 "$SKILL_DIR/scripts/run.py" start --session "$SESSION" --app "$APP"
# 四项明确后才创建 RUN_DIR。用户只要报告时，在首次 start 加 --intent report-only。
python3 "$SKILL_DIR/scripts/run.py" start --session "$SESSION" --app "$APP" --node "$NODE_KEY" --range "$RANGE" --env "$ENV" --create-run "$RUN_DIR"
# 交付目标、字典和范围已固定在新目录 .work，原配置会话已消费。
python3 "$SKILL_DIR/scripts/run.py" compute --scope "$RUN_DIR/scope.json" --out "$RUN_DIR"
python3 "$SKILL_DIR/scripts/run.py" fetch --scope "$RUN_DIR/scope.json" --out "$RUN_DIR"
python3 "$SKILL_DIR/scripts/run.py" analyze --out "$RUN_DIR"
python3 "$SKILL_DIR/scripts/run.py" check --out "$RUN_DIR"
python3 "$SKILL_DIR/scripts/run.py" --script prepare_outputs.py -- --out "$RUN_DIR"
# 模型按相应参考填写业务判断和任务，再执行渲染、发布与最终检查。
# 默认 implementation 模式始终生成任务包。
python3 "$SKILL_DIR/scripts/run.py" --script tracking_tasks.py -- --out "$RUN_DIR"
python3 "$SKILL_DIR/scripts/run.py" --script render_decisions.py -- --out "$RUN_DIR"
python3 "$SKILL_DIR/scripts/run.py" --script delivery_index.py -- --out "$RUN_DIR"
python3 "$SKILL_DIR/scripts/run.py" --script final_check.py -- --out "$RUN_DIR" --finish
```

start 的 new/resume/rewrite/repair 分流由本轮用户意图决定，new 是默认值。resume/rewrite/repair 必须用 --run 指定目标目录；此入口只回显目标，不自动修复。新会话的 --dictionary 仅供用户明确离线输入或测试，正常新任务从线上获取配置。

preflight 诊断依赖与取数协议，不证明权限。scope 由入口自动选择 node-key-v2，直接按节点标识产生范围；compute/fetch 开始前再次验证，禁止旧 topic 范围混入。旧看板依赖版本的取数分片缺少共享归一所需字段，作为归档保留；切换 standalone-v1 须新运行目录。新版本内仅调整资源预算可原目录续跑，不改变业务范围或删除旧片。时间切片策略升级为 partition-log-global-event-v1 后，旧策略可能已漏数，必须新目录重新取数；不能复用旧 KPI 或只改 manifest 标记。该规则优先于一般的同窗续跑说明。骨架生成不会覆盖模型已有文件，不能为重跑删底稿；同窗重写保留旧版另存。生成骨架前如已写 business-model.md，它会保留。

无问卷工具时用相同配置候选的编号文本逐轮问，只问缺失项；预选环境不算用户确认。默认近7天；只说日报默认昨天；具体日期优先。网络、权限或完整性失败时保留断点并报阻断；数据完整但语义受限时给受限报告。

## 统一检查与兼容

默认交付报告和 AI 补点实施包。没有 data 项时，包内说明本期无补点任务的原因。request.json 与行动单摘要必须一致。证据约束见 evidence-rules.md。final_check.py 从 validation.dataMode 判断合成或生产，生产自动调用共享 data check 再检查数字、报文、隐私和精度。检查问题按环境、数据、产物和文本分类。

新任务通过 `--finish` 完成交付。需要复核、同窗重写或排障时加 `--keep-work`，或仅运行不带 `--finish` 的检查。历史报告复核使用只检查的命令。point_report.py check 用于中间数据检查，report-check 是 final_check 的兼容别名，delivery_check.py 用于调试本地产物协议。

validation.json 的固定结构见生成的参考与离线示例：checks 只记录实际执行的检查，editorialReview 具体写主次、案例、补点、可读性审查；未执行就写 not-run，不能以字段齐全证明业务价值。

## 本机资源与续跑

compute 先分片取数，再调用随包分析核心。fetch 复用同一批完整分片，不会再扫一次 SLS；analyze/check 全部离线。SQLite 承担逐事件归一、去重、冲突检查与证据中间存储；检查点先落盘再推进，失败仍保留。

默认预算：2 GiB 投影数据、100 万行、单轮 1,000 请求/30 分钟。预算是本机运行策略，不是 SLS 或服务器限制。显式参数可调整并保存到 .work/resource-policy.json，不改变 scope 指纹：

```bash
python3 "$SKILL_DIR/scripts/point_report.py" compute --scope "$RUN_DIR/scope.json" --out "$RUN_DIR" --budget-bytes 8589934592 --budget-rows 2000000 --budget-seconds 3600 --memory-mb 8192
```

不要未经用户选择就缩短日期、删平台/事件或重建全部任务。已下载分片校验后复用；真实冲突仍阻断。内存预算默认结合本机内存确定，显式 memory-mb 控制分析进程；核心聚合仍需加载去重后的整窗事件，并非任意数据量都能恒定内存完成。内存压力先调整合理预算或优化数据处理，不宣称重复重试必定跑完。

## 离线验证

```bash
python3 "$SKILL_DIR/scripts/sync_contract.py" --check
python3 "$SKILL_DIR/scripts/self_check.py"
python3 "$SKILL_DIR/scripts/offline_example.py" --out "$EXAMPLE_REPORT" --mode report
python3 "$SKILL_DIR/scripts/final_check.py" --out "$EXAMPLE_REPORT"
python3 "$SKILL_DIR/scripts/offline_example.py" --out "$EXAMPLE_IMPLEMENTATION" --mode implementation
python3 "$SKILL_DIR/scripts/final_check.py" --out "$EXAMPLE_IMPLEMENTATION"
```

离线不需看板/网络/凭据，明确不验证生产统计。实施示例的测试应先因缺口失败，修复合成候选后通过；不代表真实项目已经实施。当前协议与老归档可能不同，按证据迁移，不能只改版本号骗过检查。

## 已有平铺产物的整理

确认取数进程已停止，且尚未在旧目录创建 .work 时：

```bash
python3 "$SKILL_DIR/scripts/organize_outputs.py" --run "$RUN_DIR"
python3 "$SKILL_DIR/scripts/final_check.py" --out "$RUN_DIR"
```

整理脚本只搬动已识别的运行产物，遇活动进程、符号链接、未知文件或已有 .work 拒绝合并；不删除原始材料。不能整理后就把旧来源策略当新版，生产最终检查仍核验原统计范围与来源协议。顶层最终仅业务报告.md、可选 AI补点实施包/、.work/。

已有旧协议的归档不可只改版本号。重新核对用户目标和 assessment，未核实项降为验证或 blocked；旧数据若范围/来源仍兼容可离线复用，无需为写作重扫SLS。
