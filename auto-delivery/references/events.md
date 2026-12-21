# 执行方回写协议

在目标项目里运行 `python3 <脚本> --session <服务的名称> event --job <领取的编号> --file <单个 JSON 文件>`，也可从标准输入传 JSON。用文件传递原始业务文本。用 `state --item <需求编号>` 复查单张卡。每个项目同时执行一个 job，服务检查编号和会话。每个请求事务保存，过期任务不能改写另一张需求。

以下每行示例是一次独立回写。按当前 job.kind 使用相应事件。

```jsonl
{"op":"progress","note":"正在检查订单筛选组件"}
{"op":"material","slot":"prototype","status":"已读取"}
{"op":"cases","cases":[{"title":"按单号查询","priority":"核心","precondition":"有已知测试单","steps":["输入单号并查询"],"expected":"仅展示匹配的订单","ui":"按项目筛选栏组件规范，桌面输入框和按钮高 40px；窄屏无横向溢出","sources":"用户描述、项目筛选栏组件"}]}
{"op":"done","status":"已完成","target":"http://localhost:3000/orders","build":"提交号或工作区差异摘要","note":"改动文件、实际检查及预览结果"}
{"op":"done","status":"不适用","note":"纯前端本地筛选，本次需求无服务端调用"}
{"op":"result","case":"SM-01","status":"running"}
{"op":"result","case":"SM-01","status":"fail","actual":"订单筛选正确，输入框高度偏小","checks":{"functional":{"status":"pass","evidence":"仅返回并展示订单 A"},"ui":{"status":"fail","evidence":"1280px 视口实测 36px，项目规范 40px"}},"issues":[{"side":"前端","reason":"输入框覆盖了项目组件高度"}]}
{"op":"repair","case":"SM-01","note":"恢复组件高度，已构建新版本"}
{"op":"result","case":"SM-01","status":"pass","build":"新构建标识","actual":"复测两项通过","checks":{"functional":{"status":"pass","evidence":"相同单号仍匹配 1 行"},"ui":{"status":"pass","evidence":"输入框与按钮实测均为 40px"}}}
{"op":"done","note":"本轮功能及 UI 验收完成"}
{"op":"error","note":"等待业务测试账号登录"}
```

仅对实际传入的 materials 发送 material，slot 可以是 requirement、prototype、api；需求链接也要读取。cases 结束解析任务。develop/integrate 用 done 的 status 表示已完成、失败或阻塞，只有 integrate 可选不适用。手动执行单步结束即返回等待，「开始交付」自动推进成功阶段。result 的最终状态由服务从两项检查汇总。每项接受 pass、fail 或 blocked；失败需 issues，side 支持前端、后端、待定位。证据图片可在 result 加入 `"screenshots":[{"label":"桌面筛选栏实测","path":"/本地路径/脱敏截图.png"}]`，服务持久保存，详情内可展开。验收项及历史按需求隔离，修改测试目标或规则后要重新执行受影响用例。

需求 JSON、上传资料、验收截图和 Markdown 报告保存在目标仓库的 `.auto-delivery/`。截图事件仍传本机文件路径，CLI 会复制并生成可随仓库迁移的引用。
