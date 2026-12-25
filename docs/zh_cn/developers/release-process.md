# 发版流程

E7M 使用 `dev` 集成开发，`main` 承接正式发布。参考 [MaaEnd 发版流程](https://github.com/MaaEnd/MaaEnd/blob/bd22e81/docs/zh_cn/developers/release-process.md)，当前只维护一个正式版本系列。首次发布前，先把包含发版工作流的 `dev` 合入 `main`。仓库初始化时的 `main` 不代表已经发布。

## 确定版本

| 阶段 | Tag 示例 | 来源与用途 |
| --- | --- | --- |
| Alpha | `v0.1.0-alpha.1` | `dev`，尽早验证功能 |
| Beta | `v0.1.0-beta.1` | `dev`，扩大测试范围 |
| RC | `v0.1.0-rc.1` | `dev`，验收候选版本 |
| Stable | `v0.1.0` | `main`，正式发布 |
| Hotfix | `v0.1.1` | `main`，正式版补丁 |

破坏兼容性、兼容的新功能、兼容的修复分别递增主、次、补丁版本。预发布序号从 1 开始。按实际测试需要选择预发布阶段。每个 Tag 必须和对应提交的 [interface.json](../../../assets/interface.json) 中的 `version` 完全相同。

## 发布前后

正式版和补丁版打 Tag 前，从 `assets/interface.json` 移除 `SceneHomeTest.json` 和 `SceneNavigationTest.json` 的导入。若直接注册任务，也需移除 `SceneHomeTest`、`SceneMailboxTest`、`SceneSecretShopTest`。发布工作流在构建前检查这些入口。开发和预发布保留手测入口。

1. 更新版本并检查变更范围。正式版用合并提交将 `dev` 合入 `main`，保留每个功能的标题。核对上个正式 Tag 至候选提交的差异、未回合修复和已知问题。
2. 确认相关 CI、资源检查、[节点测试](node-testing.md)通过，分别记录 Windows 与 Android 的实机验收情况。未签名 APK 需自行签名后验收。首次发布前特别核实实际可用的任务和说明。
3. 从远端核对目标分支和提交号，确保版本递增、同名 Tag 和 Release 不存在。获得发布授权后，按下例替换版本和已验收的提交号，只推送该 Tag。

```bash
git fetch origin --tags
git log -1 origin/main
git tag -a v0.1.0 "已验收的提交号" -m "E7M v0.1.0"
git push origin refs/tags/v0.1.0
```

1. [发布工作流](../../../.github/workflows/release.yml)检查版本与分支归属，调用资源检查、Windows 构建与节点测试、Android 构建。全部成功后自动创建 GitHub Release，附 Windows x64 压缩包和 Android arm64-v8a **未签名** APK。带阶段后缀的版本标为预发布。推送 Tag 即触发发布，流程没有单独的人工确认步骤。
2. 检查 Release 指向的提交、预发布标记、附件和更新日志。私有期间仅仓库有权访问的用户可下载。发布流程不改变仓库可见性。

[git-cliff 配置](../../../.github/cliff.toml)按提交类型分组。首次发版读取当前提交的完整历史，后续从可达的最高正式版本 Tag 之后开始，忽略中间预发布 Tag，避免正式版遗漏候选阶段的改动。合并标题以 `Merge` 开头的提交和标有跳过日志的同步记录会被过滤。

## 紧急修复与同步

1. 确认故障可以在正式 Tag 复现。从 `main` 建 `hotfix/*`，只带必要修复、回归用例及补丁版本，向 `main` 提 PR。按[提交规范](git-workflow.md#提交与-pr-标题)用 `fix:` 或 `fix(范围):` 开头的标题 Squash 合并。
2. [同步工作流](../../../.github/workflows/sync-hotfix.yml)检查推送到 `main` 的最新提交。符合上述前缀时，从 `dev` 创建 `sync/main-<提交号>`，合并该正式版提交并推送同步分支。已包含修复时跳过。工作流保留仓库默认的 PR 权限，由维护者点击运行摘要中的链接建 PR。
3. 确认同步 PR 目标是 `dev`，检查版本字段和回归用例，选择 **Create a merge commit**。若开发版已有更高版本，保留开发版版本号。发生冲突时从最新 `dev` 建短分支，手动合并该正式版提交并解决冲突，再向 `dev` 提 PR。不要在 `main` 上解决开发分支冲突。
4. 补丁按正式版步骤从 `main` 打 Tag。同步完成后确认修复提交同时可从两个分支到达。

## 失败与回退

- 构建或上传失败时，先检查是否已经产生 Release 或草稿。仅在目标提交无误、没有重复发布风险时重跑失败的任务。需要改代码或工作流时走新提交和新版本。
- 已发布版本出现回归时，提示用户退回上一可用版本，记录故障范围，提交修复或撤销问题改动，验证后发布更高补丁版本。保留历史 Tag。
