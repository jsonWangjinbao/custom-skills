# 业务仓库发现（节点选定后、业务建模前）

只有需要代码核实或 implementation 模式才进入本阶段；纯业务报告可以基于已有业务资料与证据明确受限，不强制仓库扫描。用户不在业务仓库运行时，不立即要求切目录。范围配置与仓库位置分开解析；当前目录是候选，不自动等于 BUSINESS_PROJECT。

## 查找顺序与边界
1. 用户明确路径 → 本轮已核实的映射（--map）→ 当前工作区/已知代码根目录。显式路径和缓存仍要核实，不能直接认定正确。
2. 仅在会话已知或用户提供的代码目录内搜索；当前目录无项目时可检查已知工作区的项目列表，不凭固定用户名硬编码路径。没有任何根目录线索才询问一次代码根目录；不扫描整个 HOME 或磁盘，不自动 clone 仓库。
3. 将选定字典与原始 nodeKey 交给脚本。它使用节点、页面路由/标识/名称枚举候选，不使用 save/view 等泛化事件码匹配全盘；跳过依赖、构建、测试、示例、日志产物、凭据和符号链接外部目录。优先 rg 枚举，未安装时标准库降级。
4. 有根目录内嵌套 monorepo 时脚本识别仓库根，再检索内部实现；未列为独立 git 项目的包保留相对位置。扫描默认深度3、仓库200、每仓12000源码文件、单文件1MiB、命中60文件，触顶会标 limited；有限检索无命中不能宣称代码不存在。显式 --repo 可越过根目录层级定位指定项目，仍不越界读取。

```bash
python3 "$SKILL_DIR/scripts/discover_repositories.py" --dictionary "$RUN_DIR/dictionary.json" --node "$NODE" --root "$CODE_ROOT" --out "$RUN_DIR/repository-discovery.json"
```

--root/--repo 可重复；有历史映射时加 --map "$MAP_FILE"。映射格式为 schemaVersion=1、nodes={原始nodeKey:[仓库绝对路径,...]}。仅复用本机存在且重新核实的路径。未传路径则只检查当前目录范围，不默默扫描父目录或用户目录。

## 必须人工核实的部分
逐一读取候选的项目标识、路由/页面实现、业务接口调用、埋点注册/公共封装。至少两类独立代码线索才能 confirmed，不按目录名或关键词数量打分决定。脚本 platformHint 只是线索；RN/H5 的实际归属及日志来源不能只靠 package 名判断。看板/宿主的转发路由不自动证明业务实现就在该仓库。

同一平台多个新旧实现无法确定时，列候选路径、版本、关键差异让用户选择，不静默选最新或命中最多者。PC/RN 均有配置时必须逐端检查；可以每端选多个确有关系的仓库，不能合并为一个虚假的代码版本。确认源码不等于确认历史线上部署。

## 固定产物
脚本生成 repository-discovery.json：schemaVersion、nodeKey、dictionaryDigest、expectedPlatforms、searchedRoots、candidates、errors、limited、status。候选含 id/path/origin/packageName/platformHint/commit/evidence；evidence 记录文件/行号、命中线索与 sha256，不输出完整源码或凭据。

模型生成 repository-selection.json：

```json
{
  "schemaVersion": 1,
  "nodeKey": "配置原始节点键",
  "discoveryDigest": "repository-discovery.json 文件字节的 SHA256",
  "platforms": [{
    "platform": "pc",
    "status": "confirmed",
    "reason": "路由定位到实际页面，页面调用对应业务接口；部署版本尚未核实",
    "repositories": [{
      "candidateId": "repo-1",
      "evidence": [
        {"file": "src/router.ts", "kind": "route", "symbol": "真实路由字符串", "sha256": "该文件字节摘要"},
        {"file": "src/page.ts", "kind": "api", "symbol": "实际接口字符串", "sha256": "该文件字节摘要"}
      ]
    }]
  }]
}
```

platforms 必须逐项覆盖 expectedPlatforms；status 为 confirmed/ambiguous/unavailable，后两者 repositories=[] 并说明原因。证据 kind 为 route/api/tracking/business，至少两种，必须是实际文件中的字面字符串和当前摘要。找不到源码仍输出发现记录和 unavailable 选择，继续明确受限的业务分析；不能宣称已做全端审计，不能把未定位实现的补点标 ready。

确认后可在 RUN_DIR 写 repository-map.json（上述映射格式，只收 confirmed 仓库）供下一次显式复用；不自动写用户全局配置、其他项目或覆盖旧映射。代码根目录定位是用户/工作区上下文，不随共享 skill 固定到作者机器。

业务底稿引用两个定位文件，并记录已覆盖平台、选中仓库/commit/工作区修改及未覆盖范围。final_check 校验节点、字典摘要、选择摘要、多端覆盖和文件依据；校验不代替模型核实业务匹配。
