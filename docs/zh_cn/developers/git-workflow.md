# Git 协作规范

过渡期 GitHub 默认分支为旧版 `master`，V2 接管后使用 `main` 作为默认分支。V2 在 `dev` 集成开发，`main` 保存正式版发布历史。先看问题影响的版本，再选 PR 目标。E7M 沿用 MaaEnd 的[约定式提交和日志分组](https://github.com/MaaEnd/MaaEnd/blob/bd22e81/docs/zh_cn/developers/getting-started.md)，用两个长期分支维护当前版本。

## 选择分支和合并方式

| 场景 | 从哪里开始 | PR 目标 | 合并方式 |
| --- | --- | --- | --- |
| 功能、日常修复、重构、文档、CI 等 | 从远端最新 `dev` 建 `feat/*`、`fix/*`、`refactor/*`、`docs/*`、`ci/*` 等 | `dev` | Squash |
| 发布已经验收的开发内容 | `dev` | `main` | Create a merge commit |
| 正式版需立即修复 | 从 `main` 建 `hotfix/*` | `main` | Squash，标题用 `fix` |
| 将正式版修复带回开发分支 | 合入 `main` 修复的 `sync/*` | `dev` | Create a merge commit |

短分支用简短英文描述目的，例如 `fix/adb-timeout`。先核查对应 Tag 与开发分支，避免重复修复。没有正式版时，修复走 `dev`。长期分支互合保留共同祖先，否则后续 PR 会重复列出已经发布的提交。

## 合入 dev

从最新远端 `dev` 创建短分支。提交前检查文件范围和验证结果，按[PR 模板](../../../.github/pull_request_template.md)说明原因、改动和测试方法。

合并前核对目标分支、来源提交、评审意见和[必需检查](#pr-检查)。目标分支前进时，在来源分支同步并重新验证。普通改动使用 Squash，正式版修复回流保留合并提交。合并后核对远端 `dev` 包含预期提交。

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
ai: 补充节点测试指南
```

提交和 PR 标题默认用简体中文，保留模块名和技术术语。描述建议控制在 40 个汉字以内，写明新增的能力、修复的具体行为或受影响的组件。避免只写“优化代码”“同步上游”或复述开发过程。Squash 时沿用同一标准。

正文按需说明改动原因、兼容性影响和验证结果。涉及上游代码或文档时保留署名、许可证和必要的来源说明。需要追踪具体实现时，在正文或对应文档中注明出处和版本。

[标题工作流](../../../.github/workflows/pr-title.yml)调用[检查脚本](../../../.github/scripts/check_pr_title.py)，用 git-cliff 2.14.2 和[发版配置](../../../.github/cliff.toml)验证 PR 标题。已安装该版本时可在仓库根目录预检。

```bash
python .github/scripts/check_pr_title.py --title "fix(adb): 连接超时后停止点击"
```

Squash 时建议以 PR 标题和描述为基础，人工复核最终提交的标题和正文。任一处出现 `[skip changelog]` 都会跳过整条记录。仅在重复记录或明确无需展示的内部改动中使用。不要在 PR 模板、示例说明或自动摘要里无意带入完整标记。

## 拆分与检查

- 一次提交保留一个能独立解释和回退的变化。相关节点、模板、文案和回归用例可以一起提交。无关格式化另拆，避免掩盖逻辑差异。
- 并行开发使用独立 worktree。提交前检查暂存区，避免夹带其他改动。
- 按[开发入门](getting-started.md#按改动验证)运行检查。提交前复核 `git diff --cached` 和 `git diff --cached --check`，另查未跟踪的资源、测试数据和本地配置。
- PR 描述包含变更原因、影响、验证和未覆盖项。确认目标分支、相关 CI 结果和评审意见后合并。公共历史通过新提交修正，禁止强推或改写已发版 Tag。

## PR 检查

以下说明适用于包含 `ci.yml` 的 PR。向 `dev` 或 `main` 提 PR 时，[CI 入口](../../../.github/workflows/ci.yml)用[分流脚本](../../../.github/scripts/ci_scope.py)比较共同祖先与来源提交。混合改动执行各项检查的并集，移动文件同时检查新旧路径。下表列出常见情况。

| 改动 | PR 中的检查 | 合入后 |
| --- | --- | --- |
| 普通文档、说明、AI 指令 | 标题、格式、范围识别与汇总 | 不打包 |
| 根目录的 Markdownlint、Prettier 配置，或仅调整 GitHub 语言统计的 `.gitattributes` | 标题、格式、范围识别与汇总 | 不打包 |
| Pipeline、模板、任务、语言资源 | 资源检查、Linux 节点与流程测试、双端构建 | 核对同树证据，条件不符时重跑 |
| 节点测试用例和截图 | Linux 节点测试 | 不单独触发打包 |
| 公共 Go 或 C++ Agent | 节点测试、双端构建，Go 变更另跑 `go vet` 和单元测试 | 保留对应检查 |
| 宿主补丁、平台专用构建脚本 | 构建对应平台，Python 文件另跑 Ruff 和配置测试 | 保留对应检查 |
| `assets/interface.json`、模型指针 | 资源检查、节点测试、双端构建 | 保留对应检查 |
| 同仓 `dev` 到 `main` 的发版 PR | 全部六项检查，Android 构建未签名的多架构 Release 包 | 按实际变更运行集成检查 |

根目录 `.gitattributes` 的新增行和删除行都要符合语言统计规则、注释或空行的条件。涉及换行符、二进制、过滤器或无法识别的规则时，仍执行全部六项检查。

普通 PR 的 Android 构建生成 arm64-v8a Debug 包。Release 专用验证只在 Release 构建执行。提交 Tag 的[发布流程](release-process.md)独立运行。资源 PR 提前并行构建 Windows 和 Android。PR 的 APK 使用临时签名，分发签名只在受信任分支执行。

`dev` 仅对本仓单次 Squash 核对 6 小时内首次运行成功的 PR。基线、来源提交、合并树、门禁和分片回执都要匹配。节点与流程分片还要核对运行镜像、内核、解释器、CPU 数量、Agent、实际依赖和分片参数。缺少证据或指纹不同就执行测试。

日常 Flow 根据[历史耗时](../../../tests/flow/ci_seconds.tsv)把当前用例分入 12 片，校验清单无重复、无遗漏后并行运行各片，片内串行执行。新增用例沿用默认估时，不依赖历史记录决定是否执行。清单摘要进入每片指纹。完整覆盖的同树对照并行启动 Nodes 和 Flow 核验。每组 8 台 runner 各自在本机核算该组所有分片的指纹，只有单台 runner 的完整结果与对应回执相等才可复用该片。汇总缺失时恢复原矩阵，逐片独立核对或实跑。发布验证不走联合核验。

仅普通 Pipeline、模板和 Agent 源码变更可沿用同一构建的双端候选。按原上传记录和摘要核验，预检失败后完整构建。签名或上传失败会阻止交付。`ci/*` 的手动对照只验证打开的同仓 PR，不生成分发签名。以 `dev` 对应提交的集成结果为准。

合并前按[目标分支的保护规则](#仓库设置)核实 GitHub 必需检查，并查看本次实际触发的 CI。

1. `check-title` 校验标题及子模块声明。只编辑标题会重新检查声明。
2. `format` 检查仓库格式。
3. `ci-gate` 仅在 PR 上运行，合入后的推送会跳过。它核对资源、节点、Go、Python、Windows、Android 六项的计划和结果。范围识别失败，或应执行的检查缺失、取消、跳过、失败，均不得合并。计划外的检查应为跳过。若改动分类有误，先修正分流规则。

CodeQL 按改动语言生成报告。修改分流入口或 CodeQL 工作流、发版 PR 和手动运行 CodeQL 时扫描全部三种语言。CodeQL、clang-tidy 和 golangci-lint 仅提供报告，不参与 `ci-gate` 判定。

## 自动巡检

当 `main` 包含这些工作流并设为默认分支后，GitHub 每天北京时间 07:15（UTC 前一天 23:15）从 `main` 调度以下三项，分别检出 `dev`。定时巡检发现可提交的变更时会自动提出 PR。只有 `sync_maautils` 和 `sync_schema_files` 支持从 `main` 手动运行，默认只检查，取消 `dry_run` 后才会创建或更新 PR。

| 工作流 | 巡检范围 |
| --- | --- |
| [optimize-img](../../../.github/workflows/optimize-img.yml) | 仅按每日计划处理 `assets/resource/image/` 下的 PNG。使用 oxipng 压缩，尺寸与 RGBA 像素一致且文件变小时才保留结果。 |
| [sync_maautils](../../../.github/workflows/sync_maautils.yml) | 核对 Windows 与 Android 构建中锁定的 MaaFramework 版本，按该版本的 `source/MaaUtils` 对齐子模块。模型和 Android 宿主由人工升级。 |
| [sync_schema_files](../../../.github/workflows/sync_schema_files.yml) | 按同一锁定版本检查 interface、interface_config、interface_import 和 pipeline 四份通用 Schema。只更新与[上次上游基线](../../../tools/schema/maafw-revision.txt)一致的文件。有额外改动时停止并提示人工复核，保留自定义 Schema 和组件。 |

仅向本仓库安装 GitHub App，授予 Contents 和 Pull requests 读写权限。仓库 Actions 变量 `E7M_BOT_APP_CLIENT_ID` 填 Client ID，密钥 `E7M_BOT_APP_PRIVATE_KEY` 填 PEM 私钥。巡检有差异且允许写入时才申请令牌。每项复用各自的 `bot/maintain-*` 分支向 `dev` 提 PR，等待 CI 和人工合并。请勿在机器人分支叠加人工提交。

升级 MaaFramework 时，在同一 PR 更新 Windows 和 Android 的版本锁及对应的 MaaUtils 子模块。独立测试要求子模块和锁定版本完全一致，即使子模块超前也会停止。节点测试工具的 `maaVersion` 仍沿用 `latest`。

[标题检查](../../../.github/workflows/pr-title.yml)要求改动 `.gitmodules` 或三个子模块指针的 PR 标题含 `子模块` 或 `submodule`。仓库内 `dev` 到 `main` 的发版 PR 沿用发版标题。[子模块工作流](../../../.github/workflows/check-submodule.yml)在推送到 `dev` 时复核相关提交，手动运行检查 `dev` 最近一次提交。

## 仓库设置

GitHub 同时启用两套分支规则。[共享规则](../../../.github/branch-rules.json)覆盖 `dev` 和 `main`。[附加规则](../../../.github/branch-rules-dev.json)只覆盖 `dev`，要求 `ci-gate` 由 GitHub Actions（应用 ID `15368`）报告。

| PR 目标 | 生效规则集 | GitHub 必需检查 |
| --- | --- | --- |
| `dev` | [E7M dev and main](https://github.com/Kirep-06/E7M/rules/30528315) 和 [E7M dev ci-gate](https://github.com/Kirep-06/E7M/rules/30549355) | `check-title`、`format`、`ci-gate` |
| `main` | E7M dev and main | `check-title`、`format` |

两个分支均须通过 PR 合并，来源分支须包含目标分支最新提交。只允许 Squash 和合并提交，禁止删除和强推，无绕过名单。单人维护期间要求的批准人数为 0。向 `main` 提 PR 时，若未产生 `ci-gate`，无需等待该项。若已运行，仍须按 [PR 检查](#pr-检查)核对结果。发版前的完整验证见[发版流程](release-process.md)。

在 PR 来源分支的工作区运行以下只读命令，分别查看两个分支的生效规则与当前 PR 的必需检查。

```bash
gh api repos/Kirep-06/E7M/rules/branches/dev
gh api repos/Kirep-06/E7M/rules/branches/main
gh pr checks --required
```

两份 JSON 记录各规则集的配置。合并文件不会更改 GitHub 设置。调整线上规则须单独授权，修改后核对两个分支的实际结果，并同步配置、本文和 AI 操作指南。不要重复创建已有规则集，也不要将按路径跳过的子任务逐个设为必需检查。

仓库已关闭合并后自动删除来源分支。Squash 的默认标题取自提交或 PR，默认正文取自提交消息。合并前按[提交与 PR 标题](#提交与-pr-标题)复核。默认分支切换须按[发版流程](release-process.md#失败恢复与默认分支过渡)由维护者执行。

私有仓库若套餐不支持[分支规则集](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/about-rulesets)，由维护者按上述流程把关。公开或升级后，在 Settings → Rules → Rulesets 核对并启用规则，检查实际 PR 是否拦截失败检查。公开前复核历史中的素材授权、日志和个人信息。
