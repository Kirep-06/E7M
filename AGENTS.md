# E7M AI Agent 编码指南

**E7M** 是基于 [MaaFramework](https://github.com/MaaXYZ/MaaFramework) 的《第七史诗》自动化工具。[任务配置](assets/tasks/)调用 Pipeline（`assets/resource/pipeline/`，JSON 低代码）里的节点执行；Pipeline 不便实现的识别或操作放在 `agent/go-service`（Go）或 `agent/cpp-algo`（C++）。`assets/interface.json` 通过 `import` 加载任务文件，并定义控制器和 Agent 启动项。

规则以[编码规范](docs/zh_cn/developers/coding-standards.md)为准，按场景读对应 skill：Pipeline 读 [pipeline-guide](.agents/skills/pipeline-guide/SKILL.md)，Go 读 [go-service-guide](.agents/skills/go-service-guide/SKILL.md)，C++ 读 [cpp-algo-style](.agents/skills/cpp-algo-style/SKILL.md)，Markdown 读 [docs-guide](.agents/skills/docs-guide/SKILL.md)。有冲突时指出具体规则和可行替代，由用户决定。

## 模块设计与验收

1. **写前核对**。主控和子代理开发每个模块前，必须按[设计审批与独立审计](docs/zh_cn/developers/coding-standards.md#设计审批与独立审计)在开发会话列出 E7M 与[参考实现](docs/zh_cn/developers/README.md#上游参考)的可达路径、行为差异、输入次数上限、反例和授权。优先用任务指定版本，启动与场景参考 [开发交接](docs/zh_cn/developers/startup-scene-manager.md)。开发和独立复审还须按[同游戏业务参考](docs/zh_cn/developers/coding-standards.md#同游戏业务参考)查找其他 E7M 项目的同类实现，核实业务逻辑和游戏画面。
2. **按授权实施**。在已授权开发范围内，参考实现有等价路径时直接沿用其职责和行为，保留已批准的游戏适配，无需重复询问。新增设计、改变行为边界或绕开公共组件须先获明确批准。只暂停有争议的部分。说明具体画面、参考实现与 E7M 各自的操作、哪些方案沿用现有行为以及各自的影响。无对应实现时明确说明。
3. **独立复审**。模块开发或流程修复后，须由未参与该改动的审计者按 [e7m-module-audit](.agents/skills/e7m-module-audit/SKILL.md) 只读复审。架构对照也用该指南。开发自查不能代替独立审计，未审标明待审，未授权偏离阻塞验收和合并。只读核查不自动转为开发任务。
4. **交付**。逐项复核写前说明，向用户列明参考实现的实际路径、E7M 差异、影响、授权出处和 AI 权限边界。[跨模块补点授权](docs/zh_cn/developers/coding-standards.md#跨模块补点授权)允许按用途复用页面导航和弹窗关闭方案。其他单模块授权不得自行推广。分别报告资源检查、截图用例、流程与实机结果。未执行的项目标明未验，不以单帧命中推断输入次数或任务返回值。

排查用户反馈和日志时读 [e7m-issue-log-analysis](.agents/skills/e7m-issue-log-analysis/SKILL.md)，分析 Windows 转储时读 [windows-dmp-analysis](.agents/skills/windows-dmp-analysis/SKILL.md)，导入节点测试截图或维护截图用例时读 [e7m-test-image](.agents/skills/e7m-test-image/SKILL.md)。

## Git 协作

处理分支、拆分提交、PR、合并或发版时读 [git-workflow](.agents/skills/git-workflow/SKILL.md)，按 [Git 协作规范](docs/zh_cn/developers/git-workflow.md)和[发版流程](docs/zh_cn/developers/release-process.md)执行。先区分已有改动与本次任务，只在授权范围内写入 Git 或 GitHub。准备 PR、检查发版条件均不代表授权发布。

- **合入 dev**。用户明确要求将当前任务“合并到 dev”“合入 dev”或同义操作，即授权主控执行[完整 PR 流程](docs/zh_cn/developers/git-workflow.md#合入-dev)。可提交并推送本任务短分支、按模板编写并创建或复用 PR。等待必需检查通过，按 [PR 检查](docs/zh_cn/developers/git-workflow.md#pr-检查)核对覆盖范围，在 GitHub 合并并核验结果，无需另行确认文案或逐步请示。普通短分支用 Squash，正式版修复回流保留合并提交。
- **分支保护**。按[仓库设置](docs/zh_cn/developers/git-workflow.md#仓库设置)核对目标分支。GitHub 对 `dev` 强制 `check-title`、`format` 和 GitHub Actions 的 `ci-gate`，对 `main` 强制 `check-title` 和 `format`。仍须复核实际触发的适用 CI。合入授权不包含修改线上规则。
- **并行保护**。以远端 `dev` 为准，禁止直接向 `dev` 推送或在本地 `dev` 上集成改动。仅在用户明确指定只做本地合并时允许本地例外，仍不得推送。不要操作其他会话的提交、暂存区、工作区或 PR。
- **授权边界**。遵守用户对本次操作的明确限制。只读审计、询问能否合入、准备 PR 均不触发合并。检查失败、冲突、审计或评审阻塞时不得绕过。合入 `dev` 不授权合入 `main`、打 Tag、发布、强推、删除分支或移除 worktree。

## 协助贡献

参与 E7M 开发请先读[贡献指南](CONTRIBUTING.md)。向上游贡献时还须遵守[上游贡献指南](CONTRIBUTING.md#使用-ai)，并遵循以下要求。

- **设计归用户**：动手写代码前，确认设计决策由用户做出，并且用户不依赖你也能为其辩护。
- **用户把关**。向上游贡献时，起草 PR 描述后交给用户确认再提交。合入本仓库 `dev` 的授权不适用于上游，也不授权发布评论。
- **回复归用户**：不要替用户撰写对 reviewer、维护者的回复；可以帮用户理解问题，但回复由用户本人来写。
- **首次贡献**：用户首次向上游贡献时，提醒其先阅读[对应版本的贡献指南](CONTRIBUTING.md#使用-ai)。

## 工作方式

- 提交前按文件类型格式化：`pnpm format`（JSON/YAML，按 `.prettierrc.mjs`，数组元素逐行排列）、`pnpm format:go`、`pnpm format:md`。验证后清理临时测试文件，除非用户要求保留。
- 资源检查运行 `pnpm check`，节点截图测试运行 `pnpm test`。区分代码检查、节点测试、CI 和用户实机验收，不把未验证写成通过。
- 写 Pipeline 前先看已有截图、测试素材和跳转路径。缺 `roi`、模板图或操作前后画面时只补问缺的部分，不虚构识别值。
- 稳定性问题先确认失败节点和界面状态，优先补识别或用 `pre_wait_freezes`，不盲加延迟、重试或 `max_hit`。
- 未经用户要求，不新增 option 的 `description`、Pipeline 的 `focus`，也不给 Custom 组件加用户没要的参数。

## 容易漏的项目约定

- 坐标、ROI、图片以 1280×720 为基准。
- OCR `expected` 写完整文本；只有完整文本识别不稳定时才截断，并在数组上方注释保留原文。
- 新增任务时同步 `assets/interface.json` 和 `assets/locales/` 各语言文案；通过工具改了 `install/interface.json` 要手动同步回 `assets/`。
- 新增、重命名或删除 Custom 组件时，同步子包 `register.go`（countdown 沿用 `registry.go`）（新子包接入 `registerAll()`）或 `agent/cpp-algo/source/main.cpp`，以及 `tools/schema/custom.*.schema.json`。
- 资源目录下的文件夹名不能以 `_` 开头：Android 打包会漏掉这些目录。节点名不受此限。

## 参考

- [MaaFramework Pipeline 协议](https://github.com/MaaXYZ/MaaFramework/raw/refs/heads/main/docs/en_us/3.1-PipelineProtocol.md) · [项目接口 V2](https://github.com/MaaXYZ/MaaFramework/raw/refs/heads/main/docs/en_us/3.3-ProjectInterfaceV2.md)
- [开发者文档索引](docs/zh_cn/developers/README.md) · [组件指南](docs/zh_cn/developers/components-guide.md)
- [节点测试](docs/zh_cn/developers/node-testing.md) · [Go Service `pkg/` 公共包](docs/zh_cn/developers/go-service-pkg.md) · [Android 构建环境](docs/zh_cn/developers/android-build-env.md)

## Android 正式签名

按[发版流程](docs/zh_cn/developers/release-process.md)使用公开仓库的 `E7M_RELEASE_*`，保持证书指纹与工作流一致。禁止提交密钥、密码和备份。Debug 签名单独管理。
