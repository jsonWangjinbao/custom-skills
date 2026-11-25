# 先选重点，再组织正文

## 本轮必须作出的判断
以“单据能否顺利办成”为线索，区分办理受阻、等待、失败后恢复、成功回退及无效操作。先核对指标含义和关联覆盖，不能以事件数自动排名，也不能将无效删除解释成履约阻断。
主判断用一句业务话回答本轮最值得关注什么；解释为什么先做，与其他候选相比依据是什么。不强制给业务打健康分，不用虚构权重评分。若仅能确认当前源码缺口，就明确主结论限于可执行改造，不能升级为历史线上最大损失。证据不足可明确无可行动发现，不凑主问题。

先在底稿填写：可观察影响、恢复情况、范围/人群、决定性证据、措施与投入依据、优先或暂缓理由。单据数不可靠就标不可靠；来源无工时数据不估算投入收益。对本窗可按已有平台/角色等维度分层，样本不足不解释差异。对比历史变化需要独立可比窗口，不借用外部平台能力冒充已支持。

## 代表单据
从去重明细选择与主问题一致的单据，还原观测起点→目标操作→返回结果→后续观测。没有事件证明的意图、页面提示、真实状态、最终恢复或自然人操作不能补写。
不要默认挑 TOP 重试。优先取异常次数接近该动作异常单据中位数的样本；极端样本明确标极端。观察到后来未成功仅说明本窗未见对应成功，不能断言永久失败。中位数只证明该计数维度的代表性，不证明组织、人员、结局也有代表性。

## 主判断与案例字段语义（结构以 generated-contract.md 为准）
保留 actions.md 中的目标、来源、行动与验收字段，并新增：

- `focus`：`status`=actionable/no-action；`headline` 一句话主标题；`judgment` 主判断；`scope` 确认范围和限制；`primaryActionId` 指向一个实际行动，可为 business、verification 或 data（无行动时为 null）；`priorityReason` 解释为什么优先；`alternatives` 列其余全部 business 项的 actionId/reason；`trackingPriorityId` 指向一个 data 项，没有则提供 noTrackingReason。
- `story`：可用时 `status`=available、`actionId`=主行动、`actionCode`=明细事件码、`documentKey`=evidence.sqlite links.doc 的完整联合键、`eventKeys`=时间顺序的完整事件 key、`selection`=typical/extreme、`representativeness` 和 `limits`。typical 另提供 `populationMedian`（evidence.json 相应动作 docRetry/p50 的证据引用）；门禁核对该单据该动作异常次数等于所引中位数。extreme 必须解释选择理由。无可靠案例时 status=unavailable 并写 reason，不编故事。

机械检查可定位性与顺序，不能证明主次判断合理或案例涵盖整个群体；还需人工反证审查。

## 发布前效果调试
1. 核事实：主标题是否超出影响单位/版本范围；案例逐事件核对，不把字段快照当服务端完整状态历史。
2. 作反证：若主要成功事件无法关联，不能发布总体失败单据率或恢复判断；若仅点击多，不能说业务更差。
3. 查取舍：为什么先做这项？其他问题为什么次之？首要补点是否能回答目前最重要的未知问题？
4. 读正文：只读开头能否说出重点，案例能否解释重点，行动能否执行，补点能否验证效果？避免多项平铺、全篇重复局限和长术语。
5. 保存 validation.json：实际执行的检查、失败与修正、残留限制；不要自报“业务效果已验证”。

## 方法参考（本项目的适配，不宣称为原文标准）
- [Google HEART](https://research.google/pubs/measuring-the-user-experience-on-a-large-scale-user-centered-metrics-for-web-applications/)：从目标映射指标。
- [Amplitude Dashboard Agent](https://www.amplitude.com/docs/amplitude-ai/dashboard-agent)：洞察优先级及周期发现的进展。当前 skill 不自动实现其跨窗能力。
- [Segment 埋点规划](https://www.twilio.com/docs/segment/getting-started/03-planning-full-install)：业务目标推导采集计划。
- [NN/g 倒金字塔](https://www.nngroup.com/articles/inverted-pyramid/)：主判断先于支持材料。

主次与验收展示由 render_decisions.py 生成，不允许正文另排一套优先级。没有可靠目标操作样本时优先核实观测链路，不以“要有业务价值”为由提出入口、推广或流程改版。
