# FSMS 测试登录恢复

**FSMS 独立本地页**：先核对本仓库的 standaloneSso、getEnv、envMap 及代理配置。已知版本在开发模式会跳过 recoverStandaloneAuth，且 bootstrapStandalone 即使无有效会话也可能继续加载。业务响应的 401、1005 可表示会话失效。已有 test SSO 会话时走以下步骤：

1. 保留业务页和当前只读检查点，在本地原路由设置查询参数 `__login_scene=force_update` 再进入，触发应用自己的 profile 换取流程。用同一个只读查询观察业务结果及账号／租户。profile 与响应正文可能含凭据，仅保留必要的成功码、条数或匹配判断。
2. 若仍明确过期，使用已从项目配置核实的测试 LOGIN_WEB，以项目支持的 redirect_url 回到本地路由并强制更新。回跳必须受登录服务支持。需要手动登录或回调受限时报告阻塞；保持原账号边界。避免自动重放写入操作。
3. 本 skill 附带 `scripts/fsms-session.cjs`。在可使用 Node Playwright Page 的现有测试脚本里调用 `ensureFsmsSession(page, {localOrigin, testLogin, probe})`。localOrigin 为实际本地开发 origin，testLogin 填该项目确认的测试登录入口。probe 在同一页执行只读操作，成功且身份与预期一致返回 'ok'，确定过期返回 'expired'，其余返回 'blocked'。它须等待应用与业务响应就绪；探测不得调用返回凭据并打印正文的调试逻辑。返回 ok 后继续原冒烟；blocked 保留现场。使用仅能执行浏览器工具的 MCP 时，依次通过同等的导航、等待、只读查询完成这三步，不在网页注入 Node 模块。

FSMS 适配仅在确认当前独立页实现了这一协议后启用。每次冒烟尝试一次恢复链。测试 SSO 仍需要验证码时，在该页完成登录后继续原只读断言。
