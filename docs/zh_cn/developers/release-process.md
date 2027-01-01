# 发版流程

E7M 使用 `dev` 集成开发，`main` 承接正式发布。参考 [MaaEnd 发版流程](https://github.com/MaaEnd/MaaEnd/blob/bd22e81/docs/zh_cn/developers/release-process.md)，当前只维护一个正式版本系列。首次发布前，先把包含发版工作流的 `dev` 合入 `main`。仓库初始化时的 `main` 不代表已经发布。

## 确定版本

| 阶段 | Tag 示例 | 来源与用途 |
| --- | --- | --- |
| Alpha | `v2.0.0-alpha.1` | `dev`，尽早验证功能 |
| Beta | `v2.0.0-beta.1` | `dev`，扩大测试范围 |
| RC | `v2.0.0-rc.1` | `dev`，验收候选版本 |
| Stable | `v2.0.0` | `main`，正式发布 |
| Hotfix | `v2.0.1` | `main`，正式版补丁 |

破坏兼容性、兼容的新功能、兼容的修复分别递增主、次、补丁版本。预发布序号从 1 开始。按实际测试需要选择预发布阶段。每个 Tag 必须和对应提交的 [interface.json](../../../assets/interface.json) 中的 `version` 完全相同。

## 发布前后

[项目接口](../../../assets/interface.json)默认只加载正式任务。Windows 和 Android 的所有 CI 构建（包括 `dev`、PR 和预发布包）都在打包前[检查测试入口](../../../tools/pipeline-generate/scene-tests.mjs)。若接口导入公共场景测试文件或直接注册这些测试任务，构建将失败。

本地按需开启见[场景测试](startup-scene-manager.md#本地导航测试)。提交前关闭测试入口。[发布工作流](../../../.github/workflows/release.yml)仍会拦截正式版误导入的 `SceneHomeTest.json`、`SceneNavigationTest.json` 和直接注册的 `SceneHomeTest`、`SceneMailboxTest`、`SceneSecretShopTest`。

1. 更新版本并检查变更范围。正式版用合并提交将 `dev` 合入 `main`，保留每个功能的标题。核对上个正式 Tag 至候选提交的差异、未回合修复和已知问题。
2. 确认相关 CI、资源检查、[节点测试](node-testing.md)通过，分别记录 Windows 与 Android 的实机验收情况。[Android 工作流](../../../Android/README.md#linux-ci)在[按影响选中 Android 完整构建](git-workflow.md#增量与回归)的普通推送和 PR 检查中生成带调试签名的独立 Debug 包。Release 构建产出未签名 APK，安装前需签名。发布说明须标明 Android 首次切换签名需要重新安装。首次发布前特别核实实际可用的任务和说明。
3. 从远端核对目标分支和提交号，确保版本递增、同名 Tag 和 Release 不存在。获得发布授权后，按下例替换版本和已验收的提交号，只推送该 Tag。

```bash
git fetch origin --tags
git log -1 origin/main
git tag -a v2.0.0 "已验收的提交号" -m "E7M v2.0.0"
git push origin refs/tags/v2.0.0
```

1. [发布工作流](../../../.github/workflows/release.yml)检查版本与分支归属，调用资源检查、Windows 构建与节点测试、Android 构建。正式版还须在该 Tag 上独立跑完全部 Linux 节点与流程分片、Go 和 Python 检查，不复用 PR 回执。任一必需检查未通过时不进入签名和发布。发布任务使用公开仓库的 V2 正式签名，检查 APK 对齐并比对 V2 证书指纹。通过后自动创建 GitHub Release，附 Windows x64 压缩包和 Android arm64-v8a 已签名 APK 以及两份宿主源码。带阶段后缀的版本标为预发布。推送 Tag 即触发发布，流程没有单独的人工确认步骤。
2. 检查 Release 指向的提交、预发布标记、附件和更新日志。私有期间仅仓库有权访问的用户可下载。发布流程不改变仓库可见性。

[git-cliff 配置](../../../.github/cliff.toml)按提交类型分组。首次发版读取当前提交的完整历史，后续从可达的最高正式版本 Tag 之后开始，忽略中间预发布 Tag，避免正式版遗漏候选阶段的改动。合并标题以 `Merge` 开头的提交和标有跳过日志的同步记录会被过滤。

## Mirror 酱分发

公开仓库 `Kirep-06/E7M` 沿用 RID `E7M`。首次正式版为 `v2.0.0`。保持旧 Tag、Release 和附件可用。不要将 V2 退回旧版版本段。Tag 同时决定 GitHub 版本、客户端版本和 Android 升级顺序。

- Alpha 默认只发 GitHub。仅 `v2.0.0-alpha.1` 允许从 `dev` 手动补发到 Mirror 酱 `beta`，使用已发布的双端附件，两个平台都返回该版本和 `beta` 渠道后再同步日志。禁止为补发重建已发布的 Tag 或重复创建 Release。Beta、RC 上传到 beta，正式版和补丁版上传到 stable。
- [版本预检](../../../.github/scripts/mirrorchyan.py)核对渠道内可见的既有 Tag。较高的开发预发布不阻塞正式版补丁。公开分发前再查 Windows 和 Android 的 Mirror 酱最新版本。目标版本必须更高，查询异常时停止。用户已安装较高测试版时，请等待更高版本，勿强行降级。
- 仓库 Secret 为 `MirrorChyanUploadToken`、`E7M_RELEASE_KEYSTORE_BASE64`、`E7M_RELEASE_KEYSTORE_PASSWORD`、`E7M_RELEASE_KEY_ALIAS` 和 `E7M_RELEASE_KEY_PASSWORD`。Android 工作流的 Release 构建只出未签名 APK。发布时缺少签名或证书不符会阻止创建 Release。
- [统一分发工作流](../../../.github/workflows/mirrorchyan_release.yml)按完整 Tag 校验 Release、预发布标记、双端安装包和两份宿主源码。自动模式仅补缺失平台。两端各自检查后独立上传，一个失败仍允许另一端完成。两端的公开版本都等于目标版本后才同步更新日志。
- 使用官方 [上传 Action](https://github.com/MirrorChyan/uploading-action/tree/65d6a715a242c8c37216347e238b99a4928717f4) 和 [日志 Action](https://github.com/MirrorChyan/release-note-action/tree/5bf59f3b46948f2cfd10d55996110834c33cdee0)。预置同提交的官方脚本，启用 TLS 证书校验。安装包每端每次至多提交一次，仍保留官方服务端处理状态轮询。
- 验收时检查实际 E7M 更新请求的 `user_agent` 及购买链接的 `source`。Windows 两项应为 `e7m_win`，平台为 `windows/amd64`。Android 两项应为 `e7m_android`，平台为 `android/arm64`。分别用 Mirror 酱和 GitHub 源验证检查、下载、安装及升级后再次检查。

### 失败恢复与默认分支过渡

先核对 GitHub Release 与 Mirror 酱后台的 Tag、渠道、平台、架构和处理状态。同一版本同一平台禁止重复上传。公开接口只能查最新版本，不能证明没有后台排队任务。超时、查询异常、返回较高版本或状态不明时暂停并确认。不要删除旧记录、覆盖资产或重跑整个发版流程。

| 手动模式 | 行为 |
| --- | --- |
| `all` | 仅上传缺失端，两端均可见后同步日志 |
| `windows` | 仅补 Windows，已存在时跳过 |
| `android` | 仅补 Android，已存在时跳过 |
| `notes` | 确认两端均可见后仅同步日志 |

GitHub 原运行的重跑不会再次提交缺失包。后台确认没有同版本记录及处理中任务后，启动新的手动运行，选包含 V2 工作流的分支，填写完整 Tag，并勾选 `confirmed`。单端补发成功后再执行 `notes`。若上传已成功但查询尚未刷新，等两端可见后只补日志。

默认分支仍为 `master` 时，旧版编辑监听会按七附件校验 V2 Release 并可能报错。暂不改动旧分支。编辑正文时保留免费源码链接，从含 V2 工作流的分支手动同步日志。若网页只显示旧表单，使用 GitHub CLI 指定分支和参数。以下示例仅供获得分发授权后使用。

```bash
gh workflow run mirrorchyan_release.yml --ref dev -f tag=v2.0.0 -f mode=notes
```

若过渡期需要消除旧工作流报错，须另行获准在默认分支让旧编辑监听只处理旧版。V2 工作流合入 `main` 后，另行授权将默认分支从 `master` 切换至 `main`。核对 V2 Release 编辑只触发日志同步，并确认[自动巡检](git-workflow.md#自动巡检)从 `main` 调度、检查 `dev`、向 `dev` 提 PR。保留旧版历史和附件。

### 升级验收与证书

升级前备份数据并暂停旧任务。Windows 分别从 `v1.3.4`、`v1.3.5-beta.1` 升级到 V2，再覆盖安装下一个 V2 版本。检查旧配置原件仍在、新资源实际生效、旧任务没有自动执行、重新建立的任务可以正常运行。不能只检查包内文件或关于页版本。

- Windows 通过 E7M 整包升级，禁用独立 MFA 软件检查、软件更新和 MaaFramework 更新。V2 使用 `E7M-v2/config` 与 `E7M-v2/appsettings.json`，仅选择性继承语言、主题、来源、加密 CDK 和遥测偏好。旧系统计划任务（例如 `E7M_MFA_Hourly`）由用户先在 Windows 任务计划程序停用，宿主无法区分无参数的外部启动。
- Android 沿用 `com.aliothmoon.maafw.e7m`。旧签名版本（含 `v2.0.0-alpha.1`）无法直接覆盖安装新签名版本。先停用定时任务，把需保留的数据备份到应用外并核实可读，再卸载旧版、安装新版、重新授权并配置任务。卸载会清除应用私有数据。不要直接导入旧定时备份。检查重启及首次启动不会执行旧任务，再用同一新证书的后续版本验证覆盖安装和设置保留。
- [Android 适配脚本](../../../tools/prepare_android_host.py)支持主版本 2 至 20，次版本和补丁号 0 至 99，预发布序号 1 至 999。版本码按主、次、补丁、Alpha、Beta、RC、正式版的顺序递增。两份旧包均为 `1119`，`v2.0.0` 为 `200009999`。PI 解包标记还包含 `assets/pi.zip` 的 CRC。

V2 新正式证书 SHA-256 为 `c023c3127db727d7e946ccd2f94fcfce69598125bea2ca1cf9fa1050e1feeecb`。密钥库、密码及独立加密备份由维护者在仓库外保管，恢复口令分开保存。变更前先恢复备份并试签，在隔离分支用相同签名步骤演练，禁止上传演练包、打 Tag 或发布。校验失败时暂停发布，不得回退到 Debug 或其他证书。

下表历史版本证书 SHA-256 为 `079644794e67c4ba3dfa088c26aa900a335361c17226c8adddf6c76f79a5aeee`。使用 Android Build Tools 36.0.0 的 `apksigner verify --print-certs` 独立核对下列 APK 的签名者证书，再用 `aapt2 dump badging` 检查应用标识与版本码。工作流只比对已确认的证书指纹，无需下载历史 APK。

| 旧版 APK | 文件 SHA-256 |
| --- | --- |
| [v1.3.4](https://github.com/Kirep-06/E7M/releases/download/v1.3.4/E7M-android-v1.3.4.apk) | `50814dbd3d8e6472975ae6ebe4a0ce4fb7f07b20aaa6150f37cbcfae09f368ba` |
| [v1.3.5-beta.1](https://github.com/Kirep-06/E7M/releases/download/v1.3.5-beta.1/E7M-android-v1.3.5-beta.1.apk) | `d9698fad44e47a0bfb0fda41f8b7fe7ee9b5008a07dbb5c89654ad206fdb580c` |

### 免费对应源码与构建

从同一 GitHub Release 免费下载 `E7M-<Tag>-windows-host.tar.gz` 和 `E7M-<Tag>-android-host.tar.gz`，无需 Mirror 酱 CDK。两份归档均含已修改的宿主和原许可证，构建时无需正式密钥。E7M 工程及打包脚本取同 Tag 的 [AGPL-3.0 源码](../../../LICENSE)，框架取 [MaaFramework v6.1.0-rc.1](https://github.com/MaaXYZ/MaaFramework/tree/v6.1.0-rc.1)。以下两种宿主均可从固定上游提交运行适配脚本重建，使用已修改的归档时跳过对应脚本，避免重复应用。

1. Windows 基于 [MFAAvalonia v2.16.6，GPL-3.0](https://github.com/MaaXYZ/MFAAvalonia/tree/8646e0c34fa1fc52cd32505bc2020bae7da9d76a)。把 Windows 源码解压至 `mfa`，在其中用 .NET SDK 10 执行 `dotnet publish MFAAvalonia.Desktop/MFAAvalonia.Desktop.csproj -c Release -r win-x64`。按 [Windows 构建](../../../.github/workflows/install.yml)构建双 Agent，将 `bin/AnyCPU/Release/win-x64/publish` 和匹配的框架运行库组装至 `install`。从干净上游构建时先执行 `python tools/prepare_windows_host.py mfa`。
2. Android 基于 [MaaFwApp，AGPL-3.0](https://github.com/Aliothmoon/MaaFwApp/tree/ef25bedca10785e446d8c2d891390f23d6019df6)。将该提交连同完整历史检出到 `Android/MaaFwApp`，在其中覆盖解压 Android 源码。按 [Android 构建](../../../.github/workflows/android.yml)准备双 Agent、JDK 17、SDK、NDK 和框架。按同 Tag 配置 `local.properties`，例如 `build.versionName=2.0.0`、`build.versionCode=200009999`、`pi.profile=../profile.yaml` 和 `build.releaseAbi=arm64-v8a`。在宿主目录执行 `bash gradlew --no-daemon :app:packPiArchive :app:assembleRelease` 生成未签名 APK。从干净上游构建时先在工程根目录执行 `python tools/prepare_android_host.py Android/MaaFwApp v2.0.0`，替换成实际 Tag，输出为版本码。

## 紧急修复与同步

1. 确认故障可以在正式 Tag 复现。从 `main` 建 `hotfix/*`，只带必要修复、回归用例及补丁版本，向 `main` 提 PR。按[提交规范](git-workflow.md#提交与-pr-标题)用 `fix:` 或 `fix(范围):` 开头的标题 Squash 合并。
2. [同步工作流](../../../.github/workflows/sync-hotfix.yml)检查推送到 `main` 的最新提交。符合上述前缀时，从 `dev` 创建 `sync/main-<提交号>`，合并该正式版提交并推送同步分支。已包含修复时跳过。工作流保留仓库默认的 PR 权限，由维护者点击运行摘要中的链接建 PR。
3. 确认同步 PR 目标是 `dev`，检查版本字段和回归用例，选择 **Create a merge commit**。若开发版已有更高版本，保留开发版版本号。发生冲突时从最新 `dev` 建短分支，手动合并该正式版提交并解决冲突，再向 `dev` 提 PR。不要在 `main` 上解决开发分支冲突。
4. 补丁按正式版步骤从 `main` 打 Tag。同步完成后确认修复提交同时可从两个分支到达。

## 失败与回退

- 构建或上传失败时，先检查是否已经产生 Release 或草稿。未创建 Release 时才重跑构建。Mirror 酱补发按上文的失败恢复流程处理。需要改代码或工作流时走新提交和新版本。
- 已发布版本出现回归时，提示用户退回上一可用版本，记录故障范围，提交修复或撤销问题改动，验证后发布更高补丁版本。保留历史 Tag。
