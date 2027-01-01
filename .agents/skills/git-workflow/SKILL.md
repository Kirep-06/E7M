---
name: git-workflow
description: 在 E7M 检查 Git 改动、拆分或执行提交、选择分支、准备或合并 PR、同步正式版修复、检查发版条件或发布版本时使用。普通代码编辑无需加载。
---

# E7M Git 维护

从仓库根目录执行命令。按 [Git 协作规范](../../../docs/zh_cn/developers/git-workflow.md)核对目标、提交范围和必需检查。仅执行明确请求的 Git 操作。

## 检查和拆分

1. 合并读取 `git status --short --branch`、`git diff --stat` 和 `git diff --cached --stat`。对照任务开始时的状态，定向读取差异和未跟踪文件。遇到冲突、变基中或分支意外改变时先核实状态。
2. 按能否独立验证和回退拆分。识别节点和依赖资源保持完整，区分 `docs` 文档、`ai` 指令、`ci` 工作流。检查请求只给拟用标题、路径、依赖顺序与风险。按[提交与 PR 标题](../../../docs/zh_cn/developers/git-workflow.md#提交与-pr-标题)描述具体改动，保留必要的来源信息。整理历史不默认执行 rebase。
3. 依[改动范围](../../../docs/zh_cn/developers/getting-started.md#按改动验证)做必要检查。避免全库格式化改到其他任务。检查标题可复用 `python .github/scripts/check_pr_title.py --title "拟用标题"`，缺 git-cliff 时说明未机验。
4. 获准提交后逐组精确暂存。已有无关暂存时，独占文件可用 `git commit --only -m "标题" -- 路径`，先核对这些文件相对 HEAD 的全部差异。混合文件只选择能确定归属的补丁，不可整文件提交。无法隔离时保留现场并指出具体冲突。
5. 提交前检查实际待提交内容和空白错误。每组提交后用 `git show --stat -1`、`git status --short --branch` 核对提交与剩余改动。不得擅自还原、清空暂存区、强推或覆盖他人分支。

## 分支、PR 和同步

- 确认远端地址、基准和跟踪状态。需要远端最新状态时核对远端引用。维护团队默认从本机 `dev-local` 建任务短分支与独立工作区。按[本地集成与批量 PR](../../../docs/zh_cn/developers/git-workflow.md#本地集成与批量-pr)逐项核验，由主控本地合入。禁止推送 `dev-local`。不把本地旧引用当作远端现状。
- 合入 `dev` 前检查并行 PR、提交范围和三点差异，完成本任务适用的检查与独立审计。获准后仅推送从最新 `origin/dev` 提取冻结增量的 `batch/*` 或明确单独交付的任务短分支。批次必须同步最新目标并按影响并集复验。按 [PR 模板](../../../.github/pull_request_template.md)编写并创建 PR，已有同源同目标的本任务 PR 则复用。记录来源提交号。
- 按[仓库设置](../../../docs/zh_cn/developers/git-workflow.md#仓库设置)用 `gh pr checks <编号> --required` 核对目标分支的必需检查。`dev` 要求 `check-title`、`format` 和 GitHub Actions 的 `ci-gate`。`main` 要求前两项，若运行了 `ci-gate` 也要核对结果。修改线上规则须单独授权。
- 按 [PR 检查](../../../docs/zh_cn/developers/git-workflow.md#pr-检查)核对分流范围和实际结果，缺失或误跳过应执行的检查时停止合并。三个非阻塞质量报告单独查看。重新核对评审、目标分支、最新来源提交和可合并状态。目标前进时按[合并前同步](../../../docs/zh_cn/developers/git-workflow.md#合并前同步)判断。仅已核实独立、无冲突、无依赖且留存审计证据的非批次单模块 `dev` PR 可免同步。其余在来源分支同步、复核并重等检查。合入后核对对应 `dev` 推送的检查范围、复用证据和汇总结果，异常暂停队列。按批量流程将最新远端基线合回 `dev-local`，保留后续增量。冲突、检查、审计或评审有阻塞时不得合并或绕过保护。
- 普通短分支在 GitHub 用 `gh pr merge <编号> --squash --match-head-commit <已核验的完整提交号>` 合并，正式版修复回流的 `sync/*` 改用 `--merge`。核实 PR 已合并且远端 `dev` 包含该提交。不得使用 `--admin` 或自动删除分支。
- 禁止向 `dev` 直接推送或在本地 `dev` 上集成改动。仅在用户明确要求只做本地合并时允许本地例外，不推送。同步本地 `dev` 仅限干净、无人占用且能快进的工作区，使用 `git merge --ff-only`。其他情况保留现场并报告，不改动其他会话的工作区或 PR。
- 合入 `dev` 不授权合入 `main`、打 Tag、发布、强推、删除分支或移除 worktree。
- 处理热修复、Tag 或 Release 时读[发版流程](../../../docs/zh_cn/developers/release-process.md)。核实正式版是否受影响、开发分支是否已修复、同步分支是否已生成。保护规则不可用时仍按项目流程复核。
- 汇报实际执行结果，给出提交号、分支或 PR 链接、验证结果、剩余改动与阻塞。远端写入后回读确认，失败时保留本地成果并报告具体错误。
