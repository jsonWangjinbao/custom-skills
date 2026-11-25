# 交付协议（自动生成，请修改 contracts/delivery.json）

actions v5；tracking-tasks v3；validation v2。

## report

用户明确只要报告时使用；不能由模型自行降级

必需文件：report.md、actions.json、business-model.md、validation.json、交付入口.md。

## implementation

默认完整交付；有补点事项就交 ready/blocked 任务包，证据不足不伪造实施规格

必需文件：report.md、actions.json、business-model.md、validation.json、交付入口.md。

## 目录分层

顶层仅允许 业务报告.md、可选 AI补点实施包/ 和 .work/。协议必需文件均位于工作目录中，发布副本由脚本生成；最终检查拒绝平铺过程文件。

默认 intent=full；request.json 固定用户交付目标，actions.requestDigest 绑定它。有 data 项时，完整交付须包含 AI 实施包及代码定位/审计记录；未核实可 blocked，不能伪造 codeReview。主行动可以是 business、verification 或 data。证据规则见 evidence-rules.md。

根对象必需字段：schemaVersion, deliveryMode, codeReview, fingerprint, goals, resultSources, previousActions, focus, decision, story, items, requestDigest。

## 字段与枚举

这些是机器可检查的结构约束；业务语义和反证要求见 actions/focus/artifacts/tracking-tasks。

- action 必填文本：id, title, goal, decisionBasis, action, ownerRole, status
- acceptance 必填文本：metric, denominator, window, successCriterion
- focus 必填文本：headline, judgment, scope, priorityReason
- decision 必填文本：request, rationale, cannotConclude, ownerRole
- gain 必填文本：before, after, decision
- trackingSpec 必填文本：question, gap, changeType, trigger, fields, linkage, proof
- trackingTask 必填文本：id, actionId, status, goal
- target 必填文本：repoName, rootHint
- sourceFile 必填文本：path, symbol, sha256
- eventContract 必填文本：mode, nodeKey, platform, eventCode, eventVersion, wrapper, trigger, relation
- fieldMapping 必填文本：name, type, source, when, missing
- blocker 必填文本：question, evidenceNeeded
- case 必填文本：given, when, then
- automated 必填文本：command, expectedBefore, expectedAfter
- manual 必填文本：reason, procedure, expected
- verificationTask 必填文本：question, source, passDecision, failDecision
- dataTask 必填文本：unlocksDecision
- validationReview 必填文本：priority, case, tracking, readability
- story 必填文本：documentKey, actionCode, representativeness, limits
- previousRecord 必填文本：id, summary
- deploymentEvidence 必填文本：source, finding
- assessment 必填文本：state, basis
- acceptanceBasis 必填文本：status, explanation

- deliveryMode：report, implementation
- actionKind：business, verification, data
- resultSource：available, unavailable, definition-only
- previousSummary：none, pending, reviewed
- previousState：not-started, implemented-awaiting-data, supported, not-supported, insufficient-evidence
- storyOutcome：success-after-failure, not-observed, unknown
- focus：actionable, no-action
- taskStatus：ready, blocked
- eventMode：reuse, add
- validationMode：production, synthetic
- checkStatus：passed, failed, not-run
- assessmentState：confirmed, unverified
- assessmentBasis：observation, source-code, raw-events, business-records
- acceptanceBasis：proposal, agreed, contract
- requestIntent：full, report-only

报告章节：本期重点 → 真实单据经过 → 本期行动 → 最值得补的埋点 → 上期进展与待查事项 → 证据与口径。
