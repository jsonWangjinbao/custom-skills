# 冒烟数据预检

用例计划固定后，为依赖现有数据的用例列出所需状态、账号和组织权限、关联记录、锁定及其他业务前置条件。用例 ID 沿用计划。不同用例可共用一条读依赖，独立用例的依赖填空数组。数据查询与随后真实页面验收分别留证。

1. 优先使用项目已配置并授权的只读列表、详情或上游关联查询。请求与页面使用相同环境、组织和数据权限。先用明确筛选和分页，再按用例允许的日期或状态范围查询。详情或关联查询按候选 ID 继续校验。记录实际查询范围和候选数量。
2. 已有授权的 API 客户端时直接查询。否则通过真实页面触发只读查询并从对应端网络记录提取必要标量。移动端可用下方 PageSpy 投影。使用当前测试账号和项目已有登录方式，凭据从已授权的运行环境传入。
3. 运行 `python3 "$SKILL_DIR/scripts/data-preflight.py" <本轮临时配置.json>`，按结果分配。`ready` 的用例使用命中的记录回到页面执行。`blocked` 只影响列出的用例，保留原因并继续运行其他用例。临时锁、状态和可见性可能变化，实际进入前再次核实；页面会拿操作锁时通过项目正常返回流程释放。需要改变状态时沿用冒烟原有的写入授权和测试数据约定。

## 配置与结果

需要数据库筛选或自动准备数据时，按 [项目数据库配置](database.md) 增加顶层 environment 和来源中的 db。db 也可用于 linked.query 的只读核对，动态参数从同一组上游值绑定。用数据库筛选出的候选继续到接口或页面验证当前账号的可用性。

同一流程沿用计划的 [profile](reporting.md#路径记忆)。命中后脚本只记录成功来源 ID、查询阶段、静态查询路径与字段名。下次在当前配置内优先尝试同阶段已成功来源，反查仍先于前向试探。只有本次提供的只读来源允许执行，历史单号、筛选值、请求头和响应均不复用。来源 ID 用稳定功能名。查询路径含业务标识时使用文件来源或省略 profile。

每项依赖的 `sources` 按优先级排列。可以是分页响应、按时间范围查询的结果，或候选详情。`conditions` 支持 `eq`、`nonempty`（字符串、数组或对象）、`number` 和 `empty_or_eq`（显式空值或匹配值）。字段路径用数组表达，数组元素使用数字下标。`select` 仅保留供页面定位或状态核对的标量。以下是示例配置：

```json
{
  "origin": "https://test-api.example.com",
  "requirements": {
    "editable-order": {
      "sources": [{
        "id": "recent-orders",
        "request": {"path":"/orders/query", "method":"POST", "read_only":true,
          "headers_env":{"Authorization":"MY_TEST_API_AUTHORIZATION"},
          "body":{"status":"pending", "page":1, "size":20}},
        "success":[{"path":["code"],"op":"eq","value":0}],
        "records_path":["data","items"]
      }],
      "conditions":[{"path":["status"],"op":"eq","value":"pending"},
                    {"path":["deliveryCount"],"op":"number"}],
      "select":{"order_no":["orderNo"]}
    }
  },
  "cases":{"SM-01":["editable-order"],"SM-02":[]}
}
```

直接请求按项目契约确认只读语义，业务查询使用 POST 时也一样。配置文件只填凭据环境变量名。也可将 `request` 替换为 `file`，指向本轮合法查询或脱敏工具记录生成的 JSON，并在 `records_path` 指定候选数组。多阶段查询时先找候选标识，再用详情或关联接口结果复核，把最终符合完整条件的依赖结果交给用例。

`not_found` 表示已正常查询的范围内没有符合条件的候选。`lookup_incomplete` 留下具体来源失败或授权原因。退出码 `2` 表示有依赖被阻塞，继续读取 `cases` 执行所有 `ready` 项。退出码 `1` 表示预检定义无效，修正定义或按用例依赖写明缺口。无合格样本且项目有已授权测试造数入口时，可准备测试专用记录并重新预检。

## 表单联动找数

从契约、调用点和实际网络事件确认下游选择器的全部入参、触发时机及可选条件。对门店、日期等有共同约束的输入，从同一条关联记录取得整组值。填写时以当前可选项或真实回显核对 ID，按依赖顺序操作，并等待对应请求完成。 历史记录只提供候选。先核对当次环境、账号、日期口径、列表旧搜索词与筛选条件。能验证当前默认值时先查默认值，避免无依据地反复切换门店和日期。

在依赖项内增加 `linked`。`select` 同时包含全部 `linked.inputs` 和界面定位字段。`linked.reverse_sources` 放从下游可用记录取得完整组合的来源，原有 `sources` 放前向查询的候选组合。脚本先检查反查来源，找不到合格组合才进入前向来源。相同输入组合只试一次，默认最多试 3 组。

```json
{
  "linked": {
    "inputs": ["warehouse", "date"],
    "reverse_sources": [{"id":"available-bins", "file":"/本轮目录/related.json", "records_path":["items"]}],
    "max_probes": 3,
    "query": {"id":"bins-for-input", "request":{"path":"/bins/query", "method":"POST", "read_only":true,
      "body":{"warehouseId":{"$input":"warehouse"}, "activeDate":{"$input":"date"}}},
      "success":[{"path":["code"],"op":"eq","value":0}], "records_path":["data","items"]},
    "option_conditions": [{"path":["id"],"op":"nonempty"}],
    "option_select": {"binId":["id"]}
  }
}
```

`$input` 可引用本组上游输入，替换请求正文、`request.query` 或 `option_conditions` 的条件值。直接接口客户端不可用时，省略 `query`。脚本返回 `confirmation_required` 和候选 `candidate`。执行对应端的真实联动查询后，将当次观察写入 `linked.observations`，其中每项为 `{"inputs":{"warehouse":"...","date":"..."},"source":{...}}`。仅记录已与整组输入核对的响应。PageSpy 来源的 `pagespy_check` 可传检查 ID 数组，要求业务码和全部上游入参均匹配。本轮同一配置继续运行，成功且有符合 `option_conditions` 的选项时才返回 `ready`。接口空返回后尝试下一组，授权、网络或采集失败记录为查询缺口。待确认和耗尽试探范围只影响关联用例。

同一组输入多次观测取最后一次，按输入值和类型精确匹配。需要选择具体下游记录时提供 `option_select`，声明要回传的最少字段。用 `option` 中本次实际可选的记录定位下游控件，`record` 用于填写上游。若符合条件的行缺少指定字段，检查 `missing_option_fields` 并修正取数路径。

完成找数后，以页面显示并可选的下游选项验收。若测试切换上游项的联动行为，另选具备可区分下游数据的第二组输入。

## 移动端预检取数

用 PageSpy [采集配置](pagespy.md#结构化采集) 绑定本轮设备和引擎，使用 `correlate` 确认候选来自本次只读操作，在 `checks` 中核对业务成功码。另加配置 `"preflight":{"rows":["data","items"],"fields":{"id":["orderNo"],"status":["state"]},"limit":20}`。`rows` 支持列表或一条详情对象，`fields` 只列候选需要的标量。终端和结果文件不会输出整个响应。查询结束后，预检来源填 `{"id":"list","file":"/本轮目录/result.json","pagespy_check":"business-code"}`，脚本只使用已绑定的成功响应。
