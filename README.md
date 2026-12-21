# custom-skills

Claude Code 自定义技能集合。

## 技能列表

### auto-smoke

在业务仓库输入 `$auto-smoke 冒烟一下刚改的页面`，直接操作 Web、RN 模拟器或微信小程序并在聊天报告实测结果。[Skill 入口](auto-smoke/SKILL.md)

### auto-delivery

在目标项目中输入 `$auto-delivery 启动全流程交付`，从迭代首页新建或打开需求，保存需求输入、开发、联调和功能／UI 验收记录。[Skill 入口](auto-delivery/SKILL.md)

### auto-browser

[浏览器自动化与页面冒烟自测](auto-browser/SKILL.md)：默认操作用户正在使用的页签，不另开浏览器。需配置可连接原页的 MCP；在此前提下，网页操作和冒烟优先 Playwright，Chrome 故障与性能诊断优先 Chrome DevTools。

### auto-api-debug

按接口文档实现前端调用，通过 Chrome 扩展操作指定页面，检查请求、响应与渲染结果并回归。扩展、本机 CLI 和示例随 skill 一起分发。[安装与运行](auto-api-debug/reference/browser-integration.md)

### auto-debug

自动调试技能，基于知识库辅助定位和修复 Bug。

### design-to-code

设计稿转代码技能，将 Figma 设计稿截图转换为 React Native / UmiJS 前端代码。

## 安装方法

```bash
# 1. 克隆仓库
git clone <repo-url> custom-skills

# 2. 创建 symlink 到 Claude Code skills 目录
ln -s "$(pwd)/custom-skills/auto-debug" ~/.claude/skills/auto-debug
ln -s "$(pwd)/custom-skills/design-to-code" ~/.claude/skills/design-to-code

# 3. 在 Claude Code 中使用
# /auto-debug
# /design-to-code
```

## 目录结构

```
custom-skills/
├── auto-debug/
│   ├── SKILL.md        # 技能定义
│   ├── knowledge/      # Bug 知识库
│   ├── scripts/        # 辅助脚本
│   └── templates/      # 调试模板
├── design-to-code/
│   ├── SKILL.md        # 技能定义
│   └── references/     # 参考规范
└── README.md
```

## 更新技能

直接在本仓库修改文件，Claude Code 通过 symlink 自动使用最新版本。

```bash
cd custom-skills
git add .
git commit -m "feat: update xxx"
git push
```
