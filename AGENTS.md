# E7M AI Agent 编码指南

**E7M** 是基于 [MaaFramework](https://github.com/MaaXYZ/MaaFramework) 的《第七史诗》自动化工具。Task（规划目录 `assets/tasks/`）调用 Pipeline（`assets/resource/pipeline/`，JSON 低代码）里的节点执行；Pipeline 不便实现的识别或操作放在 `agent/go-service`（Go）或 `agent/cpp-algo`（C++）。`assets/interface.json` 定义任务列表、控制器和 Agent 启动项。

规则以[编码规范](docs/zh_cn/developers/coding-standards.md)为准，按场景读对应 skill：Pipeline 读 [pipeline-guide](.agents/skills/pipeline-guide/SKILL.md)，Go 读 [go-service-guide](.agents/skills/go-service-guide/SKILL.md)，C++ 读 [cpp-algo-style](.agents/skills/cpp-algo-style/SKILL.md)，Markdown 读 [docs-guide](.agents/skills/docs-guide/SKILL.md)。有冲突时指出具体规则和可行替代，由用户决定。

## MaaEnd 对齐与设计权限

1. **写前核对**。主控和子代理开发每个模块前，必须按[设计审批与独立审计](docs/zh_cn/developers/coding-standards.md#设计审批与独立审计)在开发会话列出两边可达路径、行为差异、次数上限、反例和授权。优先用任务指定版本，启动与场景参考 [开发交接](docs/zh_cn/developers/startup-scene-manager.md)。
2. **按授权实施**。在已授权开发范围内，有等价实现直接对齐 MaaEnd，保留已批准的游戏适配，无需重复询问。新增设计、改变行为边界或绕开公共组件须先获明确批准。只暂停有争议的部分。用白话说明原版在什么画面做什么、E7M 现状、各方案的影响和哪项沿用原版。无对应实现时明确说明。
3. **独立复审**。模块开发或流程修复后，须由未参与该改动的审计者按 [e7m-module-audit](.agents/skills/e7m-module-audit/SKILL.md) 只读复审。架构对照也用该指南。开发自查不能代替独立审计，未审标明待审，未授权偏离阻塞验收和合并。只读核查不自动转为开发任务。
4. **交付**。逐项复核写前说明，向用户列明 MaaEnd 实际路径、E7M 差异、影响、授权出处和 AI 权限边界。[跨模块补点授权](docs/zh_cn/developers/coding-standards.md#跨模块补点授权)允许按用途复用页面导航和弹窗关闭方案。其他单模块授权不得自行推广。分别报告资源检查、截图用例、流程与实机结果。未执行的项目标明未验，不以单帧命中推断输入次数或任务返回值。

排查用户反馈和日志时读 [e7m-issue-log-analysis](.agents/skills/e7m-issue-log-analysis/SKILL.md)，分析 Windows 转储时读 [windows-dmp-analysis](.agents/skills/windows-dmp-analysis/SKILL.md)，导入节点测试截图或维护截图用例时读 [e7m-test-image](.agents/skills/e7m-test-image/SKILL.md)。

## Git 协作

处理分支、拆分提交、PR、合并或发版时读 [git-workflow](.agents/skills/git-workflow/SKILL.md)，按 [Git 协作规范](docs/zh_cn/developers/git-workflow.md)和[发版流程](docs/zh_cn/developers/release-process.md)执行。先区分已有改动与本次任务，只在授权范围内写入 Git 或 GitHub。准备 PR、检查发版条件均不代表授权发布。

## 协助用户贡献

向 MaaEnd 上游贡献时遵守其[贡献指南](https://github.com/MaaEnd/MaaEnd/blob/261af40c2ae70b96550f8def86d6a6da6d6c28cd/CONTRIBUTING.md)。AI 协助时：

- **设计归用户**：动手写代码前，确认设计决策由用户做出，并且用户不依赖你也能为其辩护。
- **用户把关**：可以起草 PR 描述，内容要简洁、准确，交给用户确认后再提交；不要在用户不知情时自主提交 PR、发布评论。
- **回复归用户**：不要替用户撰写对 reviewer、维护者的回复；可以帮用户理解问题，但回复由用户本人来写。
- **首次贡献**：用户首次向上游贡献时，提醒其先阅读上游贡献指南。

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
- [开发者文档索引](docs/zh_cn/developers/README.md) · [MaaEnd 英文文档](https://github.com/MaaEnd/MaaEnd/blob/261af40c2ae70b96550f8def86d6a6da6d6c28cd/docs/en_us/developers/README.md)
- [节点测试](docs/zh_cn/developers/node-testing.md) · [Go Service `pkg/` 公共包](docs/zh_cn/developers/go-service-pkg.md) · [Android 构建环境](docs/zh_cn/developers/android-build-env.md)
