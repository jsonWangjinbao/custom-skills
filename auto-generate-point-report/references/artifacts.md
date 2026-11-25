# 面向使用者的产物协议与改造验收

默认交付入口.md，链接业务报告、AI 实施任务和必要证据。不增加强制打包/上传步骤，不将原始日志、数据库、凭据和完整源码混入便于转发的材料。入口是本地索引，不等于已脱敏、可公开分享的包。

## 决策与结果语义（版本/结构以 generated-contract.md 为准）

- decision：actionId 与 focus.primaryActionId 相同，无业务行动时均为 null；request（建议作出的决定）、rationale（理由）、cannotConclude（目前不能判断什么）、ownerRole。首页用业务话呈现，不另造优先级。
- story.outcome：status 为 success-after-failure / not-observed / unknown，explanation 必填。有可靠案例且 status=success-after-failure 时附 successEventKey，必须指向同单据、同动作最后一次失败之后的成功；该事件应列入案例 eventKeys。not-observed 仅是固定观察窗内未见对应成功，不等于永久失败。无法串联就用 unknown，不为完整叙事编造结局。这里验证的是同动作恢复，不是最终业务办理完成；后者需权威状态。
- 每个 data 项增加 analysisGain：before（现在只能知道）、after（补齐后能判断）、decision（会改变什么行动）。下期是否真正可回答还需补点验收，不能只加记录便声称业务改善。
- previousActions 保留 status=none/pending/reviewed 与 evidence，增加 items 列表。每项 id、summary、state；state 为 not-started / implemented-awaiting-data / supported / not-supported / insufficient-evidence。无上期记录时 items=[]，不凭没有用户反馈认定未实施。
- 声称实施必须给 implementationVersion 和 implementationEvidence=[{source, finding}]，来源是确实已读取的发布/变更证据。supported/not-supported 还需 resultEvidence（已有证据 JSON Pointer 列表）；无实施证据只能待执行或证据不足，无结果只能已实施待观察。没有可比窗口时不自动生成收益结论，字段齐全不证明因果。

验收：决定与主行动不一致、案例没有真实成功却标恢复、没有证据却声称已上线/有效，应失败；没有业务行动或案例不可用仍能诚实交付。

## 实施任务载荷与验收（仅 implementation 模式）

implementation 的每个 ready 任务的 verification 增加：

```json
{
  "payloadExamples": [{
    "name": "新增成功的脱敏或合成示例",
    "before": {"event_code": "save", "action_result": "success"},
    "after": {"event_code": "save", "action_result": "success", "order_fid": "SYNTHETIC-ORDER"},
    "expectedEventCount": 1,
    "assertions": ["复用原事件不重复发", "标识来自本次响应", "不改变业务返回与异常"]
  }],
  "automation": {
    "status": "provided",
    "files": [{"path": "acceptance/verify_save.py", "sha256": "脚本字节摘要"}],
    "command": "在交付目录中对实际候选代码运行的隔离命令",
    "expectedBefore": "原缺口会导致对应断言失败",
    "expectedAfter": "修复候选代码后对真实载荷的断言通过"
  }
}
```

无法提供可执行测试时，automation={status:"manual-required",reason,procedure,expected}，不要放空脚本或伪称自动通过。blocked 任务不需要假造载荷和验收能力。

用正常/失败/异常/重复/并发等与本任务实际相关的场景覆盖结果和数量。payloadExamples 不能记录真实手机号或大载荷，不能以虚构样例证明生产契约。脚本必须调用候选代码或实际采集封装并断言出口；只检查手写 after JSON 或存在 track 字符串不算实现验证。脚本存在不等于执行过，实际执行结果记入 validation.json。

验收：脚本缺失/改动后摘要不匹配、缺事件数量断言、自动/人工边界不明，应失败。离线示例提供一个先失败后可通过的合成候选验证，不等于真实项目已修复。

## 输出与顺序

模型写决策；implementation 模式才写实施规格并由 tracking_tasks.py 渲染 AI 提示词 → 写业务报告及 validation.json → delivery_index.py 发布核心交付副本 → final_check.py 统一检查。发生改动需重新生成提示词和入口；它们不是可自由手改的第二份事实源。

## 版本迁移

以 contracts/delivery.json 的当前版本和生成物为准，按实际证据补齐变更字段、选择交付模式。旧归档可以原样保留，新产物不只改版本号。report 不携带旧实施包；已有实施包则显式选 implementation。没有证据用受限状态，不复制合成例子作生产结论。
