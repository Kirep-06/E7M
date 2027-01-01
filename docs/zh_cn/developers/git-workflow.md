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

## 本地集成与批量 PR

维护团队默认在本机使用 `dev-local` 汇总一批任务。首次从最新 `origin/dev` 创建，不设置上游，不推送。已有分支先核实本地提交和占用，禁止覆盖。上表中的普通短分支流程仍适用于单独投稿。

1. 每项任务从当前 `dev-local` 建短分支和独立工作区，单独提交、验证和独审。记录依赖与提交号。主控逐项核对范围，在干净、独占的 `dev-local` 上按依赖顺序合入已通过的任务。仅本地集成不触发推送或 PR。
2. 到交付阶段，主控列出本批提交与验证结果，核实全部差异均在授权范围内。同步最新 `origin/dev`，复核冲突和受影响路径，按整批影响范围测试。冻结提交号，从最新 `origin/dev` 建 `batch/<短名>`，用 `git merge --squash <冻结提交>` 引入本批差异并提交，核实文件树与冻结版本一致，获准后只推送该短分支并向 `dev` 提一个 PR。逐项说明影响、独审、测试与未验项。批次必须同步最新目标，执行各项检查的并集。
3. PR 期间的修正只在批次分支提交。合并后核实远端提交、最终文件和推送 CI。若批次有修正，先将批次最终头合回 `dev-local`，核验修正与后续改动。本地 `dev` 只快进。确认没有后续改动且内容一致时，主控在 `dev-local` 合并最新 `origin/dev`，核对合并结果与远端文件树一致，让下一批从共同基线开始。若已有后续提交，逐项核对并保留增量，冲突未解不得继续。禁止硬重置或重复提交已交付内容。
4. 清理前分别核实任务和批次的提交、工作区、忽略文件与交接占用。保留未交付内容、在用工作区和 `dev-local`。正式发布和紧急修复仍按上表执行。

## 合入 dev

单独投稿从最新远端 `dev` 创建短分支。批量交付按[本地集成与批量 PR](#本地集成与批量-pr)准备来源分支。提交前检查文件范围和验证结果，按[PR 模板](../../../.github/pull_request_template.md)说明原因、改动和测试方法。

合并前核对目标分支、来源提交、评审意见和[必需检查](#pr-检查)。目标分支前进时，按[合并前同步](#合并前同步)复核。普通改动使用 Squash，正式版修复回流保留合并提交。合并后核对远端 `dev` 包含预期提交。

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

提交、PR 和 Squash 标题默认用简体中文，保留模块名和技术术语。描述用一句话写清主要变化，建议 15～25 个汉字，能用更少的字说清就不用凑字数。批量 PR 的标题只写最重要的变化，其余改动在正文分条说明。

用开发者日常交流的说法，直接写出哪里出了错或新增了什么能力。例如用 `fix(竞技场): 晋级后不再卡在奖励弹窗`，避免“修复……的问题”“统一……并优化……”“完善……机制”等套话，也不要只写“优化代码”或“同步上游”。

正文简要说明改动原因、兼容性影响和验证结果，省去开发流水账和重复总结。涉及上游代码或文档时保留署名、许可证和必要的来源说明。需要追踪具体实现时，在正文或对应文档中注明出处和版本。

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

## 合并前同步

`main` 始终要求来源分支包含最新目标提交。`dev` 默认也在本任务来源分支同步最新目标、复核差异、补做受影响的独审和测试，重新等待必需检查。公共组件、跨模块、共享资源或契约、构建、依赖、CI 和正式版回流均执行此流程。

仅当线上 `dev` 规则已允许、以下条件全部成立时，非批次的单模块 PR 可以免同步。主控与独审者在 PR 中记录结论。GitHub 的宽松检查不会自动判定业务独立性。

1. 用 `git fetch origin dev` 更新基线，核对 `HEAD` 与 GitHub 来源 SHA。用 `git merge-base origin/dev HEAD` 取得分叉点，分别执行 `git diff --name-status --no-renames <分叉点> HEAD` 和 `git diff --name-status --no-renames <分叉点> origin/dev`，核对增删和移动两端。
2. PR 仅改一个业务模块及其专属测试和资源。两侧无文件交集，逐项核实目标新增改动未影响该模块的入口、调用、公共行为、配置、生成物及测试依赖。路径不同本身不足以证明独立。
3. 记录分叉点、目标和来源 SHA、独立依据、审计与验证结果。合并前再次核实两个远端 SHA、GitHub 可合并状态为 `MERGEABLE`、评审及全部必需检查通过。任一提交变化重新判定。证据不足须同步，冲突或检查异常先解决。

按队列逐个合并。核实每个合并提交对应的 `dev` 推送 CI，缺跑、取消或失败时暂停后续合入，定位并修复或通过 PR 回退，验证恢复后继续。切换规则前须先在旧保护下完成首次全量回归。

## PR 检查

以下说明适用于包含 `ci.yml` 的 PR。向 `dev` 或 `main` 提 PR 时，[CI 入口](../../../.github/workflows/ci.yml)用[分流脚本](../../../.github/scripts/ci_scope.py)比较共同祖先与来源提交。混合改动执行各项检查的并集，移动文件同时检查新旧路径。下表列出常见情况。

| 改动 | PR 中的检查 | 合入 main 后 |
| --- | --- | --- |
| 普通文档、说明、AI 指令 | 标题、格式、范围识别与汇总 | 不打包 |
| 根目录的 Markdownlint、Prettier 配置，或仅调整 GitHub 语言统计的 `.gitattributes` | 标题、格式、范围识别与汇总 | 不打包 |
| Pipeline、模板、任务、语言资源 | 资源检查、Linux 节点与流程测试、双端构建 | 按实际变更运行集成检查 |
| 节点测试用例和截图 | Linux 节点测试 | 不单独触发打包 |
| 公共 Go 或 C++ Agent | 节点测试、双端构建，Go 变更另跑 `go vet` 和单元测试 | 保留对应检查 |
| 宿主补丁、平台专用构建脚本 | 构建对应平台，Python 文件另跑 Ruff 和配置测试 | 保留对应检查 |
| `assets/interface.json`、模型指针 | 资源检查、节点测试、双端构建 | 保留对应检查 |
| 同仓 `dev` 到 `main` 的发版 PR | 全部六项检查，Android 构建未签名的多架构 Release 包 | 按实际变更运行集成检查 |

根目录 `.gitattributes` 的新增行和删除行都要符合语言统计规则、注释或空行的条件。涉及换行符、二进制、过滤器或无法识别的规则时，仍执行全部六项检查。

普通 PR 的 Android 构建生成 arm64-v8a Debug 包。Release 专用验证只在 Release 构建执行。提交 Tag 的[发布流程](release-process.md)独立运行。资源 PR 提前并行构建 Windows 和 Android。PR 的 APK 使用临时签名，分发签名只在受信任分支执行。

推送到 `dev` 时按推送前后的实际差异选择检查。普通文档只做范围识别与汇总，平台改动只检查受影响的平台。工作流、CI 分流脚本、公共 Agent 组件、公共场景和测试框架等高影响改动按 [分流脚本](../../../.github/scripts/ci_scope.py) 的 `requires_regression` 规则覆盖全部六项。连续推送的六项检查互不取消。

`dev` 推送首次运行时，可复用同仓单次 Squash 对应的 [PR 回执](../../../.github/scripts/ci_evidence.py)，包括高影响改动。要求 PR 首次运行成功且距启动不超过六小时，测试合并提交的两个父提交分别匹配原基线和 PR 头，文件树与 `dev` 合并结果一致。缺少可信证据时执行原检查。

- 格式检查单独核验。资源、Go 和 Python 检查逐项核实 PR 作业及关键步骤。节点和流程测试仍要求完整分片回执，运行环境指纹不匹配的分片重新执行。
- Windows 和 Android 分别核实原构建记录、产物编号、摘要及包结构。Android 在受信任的 `dev` 上重签并验证 Debug 证书。候选包缺失或校验未通过时重新构建该平台。签名或上传失败会阻止通过。`ci/*` 手动对照不生成分发签名。
- 排查复用问题时可重新运行全部作业，重新执行的范围识别不会复用 PR 回执。

[凌晨回归](../../../.github/workflows/nightly.yml) 随工作流进入默认分支 `main` 后生效。每天北京时间 03:17（前一天 UTC 19:17）从 `main` 调度 `dev` 上的 `ci.yml`，也可在 `dev` 手动选择 `full` 并留空 `compare_pr`。调度成功只说明已发起，回归结果看对应的 `ci` 运行及 `ci-gate`。凌晨、发版 PR 和[正式版 Tag 发布前](release-process.md)均独立跑资源、节点与流程、Go、Python、Windows、Android 六项，不复用 PR 回执。流程按[历史耗时](../../../tests/flow/ci_seconds.tsv)分为 12 片，节点分为 3 片。

合并前按[目标分支的保护规则](#仓库设置)核实 GitHub 必需检查，并查看本次实际触发的 CI。

1. `check-title` 校验标题及子模块声明。只编辑标题会重新检查声明。
2. `format` 检查仓库格式。
3. `ci-gate` 在 PR、`dev` 推送和 `dev` 全量调度时运行。它核对资源、节点、Go、Python、Windows、Android 六项的计划和结果。仅 `dev` 首次推送允许用已验证的 PR 检查或成功上传的候选包替代对应作业。范围识别失败，或应执行的检查缺失、取消、跳过、失败，均不得通过。计划外的检查应为跳过。若改动分类有误，先修正分流规则。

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

[主分支规则](../../../.github/branch-rules.json)和[开发分支规则](../../../.github/branch-rules-dev.json)分别生效。`dev` 的 `ci-gate` 须由 GitHub Actions（应用 ID `15368`）报告。

| PR 目标 | 生效规则集 | GitHub 必需检查 |
| --- | --- | --- |
| `dev` | [E7M dev](https://github.com/Kirep-06/E7M/rules/30549355) | `check-title`、`format`、`ci-gate` |
| `main` | [E7M main](https://github.com/Kirep-06/E7M/rules/30528315) | `check-title`、`format` |

两个分支均须通过 PR 合并，同步条件见[合并前同步](#合并前同步)。只允许 Squash 和合并提交，禁止删除和强推，无绕过名单。单人维护期间要求的批准人数为 0。向 `main` 提 PR 时，若未产生 `ci-gate`，无需等待该项。若已运行，仍须按 [PR 检查](#pr-检查)核对结果。发版前的完整验证见[发版流程](release-process.md)。

在 PR 来源分支的工作区运行以下只读命令，分别查看两个分支的生效规则与当前 PR 的必需检查。

```bash
gh api repos/Kirep-06/E7M/rules/branches/dev
gh api repos/Kirep-06/E7M/rules/branches/main
gh pr checks --required
```

两份 JSON 记录各规则集的配置。合并文件不会更改 GitHub 设置。调整线上规则须单独授权，修改后核对两个分支的实际结果，并同步配置、本文和 AI 操作指南。不要重复创建已有规则集，也不要将按路径跳过的子任务逐个设为必需检查。

仓库已关闭合并后自动删除来源分支。Squash 的默认标题取自提交或 PR，默认正文取自提交消息。合并前按[提交与 PR 标题](#提交与-pr-标题)复核。默认分支切换须按[发版流程](release-process.md#失败恢复与默认分支过渡)由维护者执行。

私有仓库若套餐不支持[分支规则集](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-rulesets/about-rulesets)，由维护者按上述流程把关。公开或升级后，在 Settings → Rules → Rulesets 核对并启用规则，检查实际 PR 是否拦截失败检查。公开前复核历史中的素材授权、日志和个人信息。
