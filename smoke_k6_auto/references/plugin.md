# 子应用本地联调 1.3

Chrome 原生消息仅供用户在弹窗绑定的一个测试标签页。没有 HTTP 端口，不接收页面指令。首次加载或重新加载含 nativeMessaging 的插件后，打开插件，在「auto-smoke 连接」中选择一个已打开的 HTTPS 测试标签页，点击「连接所选页面」。切换目标后点击「切换并连接」，复用本机通道并清除旧页鉴权，不刷新页面；「断开连接」独立断开当前绑定，不受下拉选择影响。列表缺页时点击「刷新页面」。只有收到宿主就绪确认才显示已连接；其他插件实例占用时明确提示，不自动结束进程或抢占。如果 ID 不匹配，用弹窗实际 ID 运行 python3 "$SKILL_DIR/scripts/micro-local.py" install 扩展ID，再连接。当前部署为 macOS Chrome，宿主使用 /opt/homebrew/bin/python3。关闭标签页、浏览器或主动断开后需要重新绑定。

每次先运行 getEnvironment 核对基座和映射，再执行用户要求。以下是可独立执行的命令示例。不要按顺序自动执行整段。只使用当前用户明确要求的配置变更。插件不能代替 Playwright 验收。

```sh
tool="$SKILL_DIR/scripts/micro-local.py"
python3 "$tool" getEnvironment
python3 "$tool" getMicroApps
python3 "$tool" getPerformance
python3 "$tool" getErrors
python3 "$tool" getNetworkSummary
python3 "$tool" setLocalMapping '{"expectedOrigin":"https://admin-web--react-web.ali-test.xlbsoft.com","apps":[{"name":"WMS","remoteOrigin":"https://wms-web.wms.ali-test.xlbsoft.com","localOrigin":"http://127.0.0.1:8010"}]}'
python3 "$tool" setLocalMapping '{"expectedOrigin":"https://admin-web--react-web.ali-test.xlbsoft.com","enabled":false}'
python3 "$tool" switchEnvironment '{"expectedOrigin":"https://admin-web--react-web.ali-test.xlbsoft.com","origin":"https://other.ali-test.xlbsoft.com"}'
```

- getMicroApps 读取测试目录，非当前已加载列表。setLocalMapping 替换整组并刷新，保留其他已有映射，先核对本地端口。switchEnvironment 清空该页映射并进入新基座首页，不迁移登录态。只允许 HTTPS 的 *.ali-test.xlbsoft.com。执行后重新核对环境，再用 Playwright 检查实际资源、菜单和页面。
- getPerformance 是顶层文档导航、FCP 计时。getErrors 是注入之后可观测的顶层异常、资源错误和未处理拒绝计数，可能缺失跨域、注入前、沙箱及控制台错误。getNetworkSummary 仅统计当前顶层 Performance 缓冲区内 fetch/XHR，跨域状态可能未知。无 URL、报文、请求头或堆栈；不能用作 k6 并发或同次业务证据。
- 原生通信失败时先检查弹窗状态，禁止重放结果未知的写入。普通环境和诊断命令不返回凭据。用户要求接口基准时按 performance.md 使用插件鉴权：重新加载新版并允许 webRequest 权限，业务冒烟前先核验连接，再由 Playwright 自动执行原用例采集鉴权；AUTH_MISSING 时自动复用已确认的查询一次，不要求用户手动点击，不为补鉴权重放写入。k6 只通过原生通道读取近期、同 API origin/方法/路径的白名单鉴权及租户头；采集方法支持 GET/POST/PUT/PATCH/DELETE，需重新加载已更新插件。读写接口的重复执行由冒烟用例和用户确认决定，插件只提供鉴权，不重放请求或决定压测范围。仅内存保存，60 分钟过期，导航、切环境、断开即清除，不读取页面存储或导出浏览器登录态。getRequestAuth CLI 仅显示头名称；禁止把原生响应值写入命令、临时文件、聊天或报告。
