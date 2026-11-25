# 交付目标、证据与行动

本文件解释 contracts/delivery.json 的语义。模型不能通过换模式、补字段或自报审查通过，把未核实问题变成可实施结论。

## 先固定用户目标

默认完整交付：业务报告，以及有补点事项时的 AI 任务包。开始运行用 run_request.py 保存本次目标与用户要求，之后 actions.requestDigest 绑定 request.json。仅用户明确只要报告时，才可初始化 intent=report-only；不能因找不到代码、取数慢或证据不足自行降级。正式 discover 在尚未初始化时自动固定默认 full。不要手改 request.json 来绕过检查；用户改变交付范围时使用新目录。

完整交付有 data 项就必须有 tracking-tasks.json、AI-补点任务.md 和顶层 AI补点实施包/。没有发现值得补的事项可以不凑包，但需说明 noTrackingReason。缺代码或契约时交 blocked，列最小问题和所需证据，不得捏造 ready、源码位置或已完成审计。

## assessment：观测不等于缺陷

每个行动有 assessment：state=confirmed/unverified；basis=observation/source-code/raw-events/business-records；eventCodes、eventKeys 是本次目标动作及 SQLite 的事件键。unverified 必须有 question，说明最小核实任务。

- 只有页面浏览、查询次数或零目标事件：保持 unverified。不能据此判定入口不好、用户不会操作、需要推广，或客户端缺报。
- 投影里没有字段：先核对 scope.fields、原始上报、归一及投影。字段不在白名单，不能断言客户端未上报。view/leave 没有业务结果通常合理，不能用其覆盖率证明 save/delete 有缺陷。
- source-code：必须定向核实目标实现；codeEvidence 给 root/path/symbol/sha256，root 必须属于 repository-selection 的 confirmed 仓库。它只解释当前源码，不能单独证明窗口线上根因。宿主路由、版本不明的旧新实现都不能直接当目标业务实现。
- raw-events：proof 指向 .work 内的最小脱敏 JSON 与其字节摘要。JSON 包含 format=raw-tracker-events-v1、acquisition=sls-original/sdk-capture、source、records；每个 record 是 event_id/event_code/biz。样本要对应本次实际目标动作，missingFields 是所称缺失字段。没有该动作样本、文件是 SQL 投影、目标字段实际有值时，不能确认缺口。synthetic-fixture 只用于合成验证，不能证明生产结论。
- business-records：proof 指向已实际读取、包含 format=business-records-v1、source/records 的业务记录文件并给字节摘要；接口定义、权限未知或一句“业务确认”不能代替记录。

business 项必须 confirmed，不能只靠浏览观测提出具体改造。只有待查问题就用 verification；数据契约未确认的补点用 data + unverified + blocked。主行动允许优先 verification 或 data，不为凑“业务价值”包装一个未经证实的业务改版。

## 验收与补点能力边界

acceptance.basis 包含 status=proposal/agreed/contract 和 explanation。建议阈值标 proposal，正文自动注明“目标待确认”；agreed/contract 还需 format=acceptance-basis-v1、source/records 的 proof 文件与摘要，不能凭空规定“一半门店”“出现一次保存”就宣布有效。功能验收通过也不等于收益已经发生。

analysisGain 仍写 before/after/decision，同时声明 scope=event-outcome/business-state 与 dependencies。事件补点只能解锁实际事件的关联和结果，不能自动计算库存、应处理全集或超期积压。business-state 需要实际可用的 kind=business-records 来源及其证据；缺失时退回核实任务。

## 写作与检查

正文保留必要事实、真实过程和限制，其余细节放折叠附录。render_decisions.py 从 actions 生成“本期重点”“本期行动”“最值得补的埋点”，固定一个优先动作，未核实项展示核实问题而非开发指令。不要再手写另一套主次、阈值或补点能力承诺。

evidence_gate.py 检查这些前提；最终检查新增 decision-evidence 阶段与 decisionStatus。verification-first 是合格的受限交付，不表示功能有问题，也不表示补点已经可实施。businessValueVerified 始终不由机械检查标真。字段与样本一致性可以检查，自然语言的因果解释仍须按本文件反证阅读，不能把机械通过当成业务价值保证。
