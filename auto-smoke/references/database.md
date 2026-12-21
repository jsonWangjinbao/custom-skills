# 测试库找数、回查与前置数据准备

从固定的业务仓库根目录执行。默认配置位于 `~/.local/share/auto-smoke/databases/`。文件名使用项目绝对目录、NUL 字符和环境名连接后的 SHA-256，再加 .json。也可用 `AUTO_SMOKE_DB_CONFIG` 指向明确的本机文件。文件权限设为 600，内部的 project 和 environment 必须与本轮一致。

连接配置声明 host、port、user、database 和 keychain_service。也可用 password_env 引用本机授权环境变量。macOS 可用 `security add-generic-password` 的交互输入保存凭据。默认验证 TLS 证书和主机名，私有 CA 通过 ca_file 提供。旧测试端点只能明文连接时，由本机配置明确指定 tls 为 disabled。

仅在需要数据库时安装驱动。执行 `python3 -m pip install --target "$HOME/.local/share/auto-smoke/db-driver" "PyMySQL==1.2.4"`。

## 按需配置与恢复

只有本轮依赖数据库且其他来源无法满足要求时，读取预检中的 database_actions。按本轮项目、环境和连接名合并提示。query、readback 和 doctor 返回同样的数据库状态。

| 状态 | 下一步 |
| --- | --- |
| database_not_configured、database_connection_missing | 提醒提供当前测试库的主机、端口、库名和用户名，以及钥匙串交互输入或密钥环境变量。已有本机配置或已提供信息时直接复用。 |
| database_auth_required | 检查钥匙串或环境变量。凭据缺失、登录被拒时只补该连接的凭据，保留已验证的连接信息。 |
| database_unreachable | 优先核对 VPN、白名单、端口和端点，恢复后重试。只有确认地址已经变更时再按新地址配置。 |
| database_schema_missing、database_tls_invalid | 核对库名与 TLS 配置，按已确认的信息更新。 |
| database_permission_denied、database_template_missing | 分别核对表权限和查询模板。连接可继续用于其他已授权查询。 |

AI 将连接信息整理成以下临时 JSON，执行 `python3 "$SKILL_DIR/scripts/db_provider.py" configure connection.json`。只更新该别名，保留同一环境内的其他连接和模板。首期需要项目提供已登记查询模板，连接验证本身只核实登录和只读事务。

```json
{
  "environment": "test",
  "connection": "test-reader",
  "settings": {"host":"db.test.example","port":3306,"database":"orders_test","user":"smoke_reader"}
}
```

macOS 使用交互终端运行 configure，由钥匙串接收密码。受管环境可在 settings 中用 password_env 传环境变量名。共享配置、临时 JSON、命令参数及报告都只记录密钥引用。已有连接只更新密码时省略 settings，使用现有地址和库名。TLS 默认校验，明确需要使用旧明文测试端点时配置 tls 为 disabled。

验证成功后本机原子保存连接并返回 configured，立即沿用原用例重新预检。验证失败保留上一份有效配置。用户暂不提供信息时记录数据库依赖缺口，继续处理其余用例。后续需要数据库时从同一业务目录和环境直接复用。

## 找数与回查

本机配置的 queries 用稳定 ID 注册 SQL。模板包含 connection、sql、columns、params 和 limit。SQL 是带命名参数的单条 SELECT，结尾使用 LIMIT %(row_limit)s。columns 按查询顺序列出预期投影。params 声明 integer、string 或 datetime，日期格式为 YYYY-MM-DD HH:mm:ss。固定环境的组织范围用 allowed 约束。

```json
{
  "connection": "test-reader",
  "sql": "SELECT order_no, state FROM test_orders WHERE org_id = %(org_id)s AND state = %(state)s ORDER BY order_no LIMIT %(row_limit)s",
  "columns": ["order_no", "state"],
  "limit": 10,
  "params": {"org_id":{"type":"integer","allowed":[123]},"state":{"type":"string"}}
}
```

在预检的 sources 或 linked.reverse_sources 中添加 db 来源，由 select 提取页面定位字段。优先限定当前组织和日期，选中候选后通过只读业务接口或实际页面核对权限、状态和下游选项。

```json
{"id":"pending","db":{"connection":"test-reader","template":"orders.pending.v1","params":{"org_id":123,"state":"pending"},"limit":5}}
```

- 用 `python3 "$SKILL_DIR/scripts/db_provider.py" doctor spec.json` 验证登录与只读事务。spec 顶层提供 environment 和 connection。
- 用同一脚本的 query 命令读取候选。spec 顶层提供 environment 和 db。
- 写入后用 readback 核对持久化。spec 顶层再提供 equals，由单号与权限范围限定唯一行。返回 matched 才计数据库回查成功。回查条件、响应与页面必须属于同次操作。异步同步按项目时限只读重查。

读查询复用本批连接，每次执行独立的只读事务。数据库超时、无权限及候选到达上限都记录在 attempts。拿到满足条件的候选可继续，结果截断且无合适候选时记查询未完成。报告引用本轮脱敏回查，可沿用现有 readback 证据类型。

## 自动准备接口

当用户授权补齐正向前置数据，预检顶层填 prepare_missing 为 true 和本轮 run_id。依赖项用 fixture 指定 template 和 params。该依赖既有查询均已完成且找不到合适数据时，才调用本机配置中 fixtures 下登记的模板。需求本身要验证新增、空态或权限时，为每项断言单独定义前置条件。

每个接口模板提供以下字段。

- origin 与 request 指向测试专用创建接口。request 包含 path、headers_env 与 body。body 可用 {"$input":"参数名"} 引用已校验类型和范围的 params。
- probe_source 是预检中用于确认缺数据的来源 ID。idempotent 为 true，要求服务端对 Idempotency-Key 做原子去重。该键由项目、环境、run_id、依赖和模板 ID 生成。
- success 核对创建响应业务码。lookup 是只读来源，包含 request、success 与 records_path。lookup 请求通过 {"$input":"fixture_key"} 查同一键。lookup_key 指定返回行的键字段路径。查询结果必须精确对应且最多一条。

准备前查同一幂等键，已登记记录直接复用。找不到时发送一次创建请求，响应成功或未知时回查，再重新执行可用性预检。回查结论不明时把键写入脱敏记录，保留同一运行编号核对远端状态。

此版数据库适配器负责找数与回查。业务准备接口可按配置启用。FSMS 写入模板、幂等查询和清理契约有待项目确认。
