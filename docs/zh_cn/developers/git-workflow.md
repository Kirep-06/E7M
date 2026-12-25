# Git 协作规范

GitHub 默认分支 `master` 用于展示旧版。V2 在 `dev` 集成开发，`main` 保存 V2 正式版的发布历史。先看问题影响的版本，再选 PR 目标。E7M 沿用 MaaEnd 的[约定式提交和日志分组](https://github.com/MaaEnd/MaaEnd/blob/bd22e81/docs/zh_cn/developers/getting-started.md)，用两个长期分支维护当前版本。

## 选择分支和合并方式

| 场景 | 从哪里开始 | PR 目标 | 合并方式 |
| --- | --- | --- | --- |
| 功能、日常修复、重构、文档 | 从 `dev` 建 `feat/*`、`fix/*`、`refactor/*`、`docs/*` 等 | `dev` | Squash |
| 发布已经验收的开发内容 | `dev` | `main` | Create a merge commit |
| 正式版需立即修复 | 从 `main` 建 `hotfix/*` | `main` | Squash，标题用 `fix` |
| 将正式版修复带回开发分支 | 合入 `main` 修复的 `sync/*` | `dev` | Create a merge commit |

短分支用简短英文描述目的，例如 `fix/adb-timeout`。先核查对应 Tag 与开发分支，避免重复修复。没有正式版时，修复走 `dev`。长期分支互合保留共同祖先，否则后续 PR 会重复列出已经发布的提交。合并后只清理已完成的短分支。

## 提交与 PR 标题

使用 `类型(范围): 描述`，可省略范围。类型用小写，冒号后留一个半角空格。范围优先沿用已有任务、组件或目录名，跨模块时可省略。描述写清做了什么，修复应点明原来的错误行为。

| 类型 | 适用改动 |
| --- | --- |
| `feat`、`fix`、`perf` | 新功能、缺陷修复、性能或识别效果优化 |
| `refactor`、`style` | 保持行为的结构调整、纯格式调整 |
| `docs`、`test`、`ai` | 文档、测试、Skill 或 Agent 指令 |
| `build`、`ci` | 构建打包、持续集成 |
| `chore`、`chore(deps)`、`revert` | 日常维护、依赖更新、撤销改动 |

```text
fix(adb): 连接超时后停止点击
test(Common): 补充状态识别截图用例
docs: 说明 Windows 构建依赖
ai: 补充多会话提交检查
```

提交和 PR 标题默认用简体中文，保留模块名和技术术语。描述建议控制在 40 个汉字以内，写明新增的能力、修复的具体行为或受影响的组件。避免只写“优化代码”“同步上游”或复述开发过程。Squash 时沿用同一标准。

正文按需说明改动原因、兼容性影响和验证结果。涉及上游代码或文档时保留署名、许可证和必要的来源说明。需要追踪具体实现时，在正文或对应文档中注明出处和版本。

[标题工作流](../../../.github/workflows/pr-title.yml)调用[检查脚本](../../../.github/scripts/check_pr_title.py)，用 git-cliff 2.14.2 和[发版配置](../../../.github/cliff.toml)验证 PR 标题。已安装该版本时可在仓库根目录预检。

```bash
python .github/scripts/check_pr_title.py --title "fix(adb): 连接超时后停止点击"
```

Squash 时复核最终标题和正文。默认取 PR 标题和描述，任一处出现 `[skip changelog]` 都会跳过整条记录。仅在重复记录或明确无需展示的内部改动中使用。不要在 PR 模板、示例说明或自动摘要里无意带入完整标记。

## 拆分与检查

- 一次提交保留一个能独立解释和回退的变化。相关节点、模板、文案和回归用例可以一起提交。无关格式化另拆，避免掩盖逻辑差异。
- 多个 Codex 会话优先使用独立 worktree。共享目录时记录初始分支、暂存区和工作区差异，按文件或补丁选择本任务改动。不要覆盖其他会话的暂存内容，也不要为清空工作区擅自 stash、reset 或切换分支。
- 按[开发入门](getting-started.md#按改动验证)运行检查。提交前复核 `git diff --cached` 和 `git diff --cached --check`，另查未跟踪的资源、测试数据和本地配置。
- PR 描述包含变更原因、影响、验证和未覆盖项。确认目标分支、相关 CI 结果和评审意见后合并。公共历史通过新提交修正，禁止强推或改写已发版 Tag。

## 仓库设置

保留 `master` 作为 GitHub 默认分支。允许 Squash 和合并提交，关闭 Rebase 合并和自动删除来源分支。Squash 消息选择 PR 标题与正文。V2 的 `dev` 和 `main` 均要求 PR、禁止删除和强推，必需检查为 `check-title` 和 `format`。单人维护期间不要求他人批准。按路径触发的检查单独看结果，避免无关 PR 等待永远不会启动的任务。

私有仓库若套餐不支持[分支规则集](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/about-rulesets)，由维护者按上述流程把关。公开或升级后，在 Settings → Rules → Rulesets 核对并启用规则，检查实际 PR 是否拦截失败检查。公开前复核历史中的素材授权、日志和个人信息。

管理员可在仓库根目录用 GitHub CLI 查看已有规则。确认无同名或重叠规则后，第二条命令会创建并立即启用[分支保护配置](../../../.github/branch-rules.json)，请勿重复创建。

```bash
gh api repos/Kirep-06/E7M/rulesets
gh api --method POST repos/Kirep-06/E7M/rulesets --input .github/branch-rules.json
```
