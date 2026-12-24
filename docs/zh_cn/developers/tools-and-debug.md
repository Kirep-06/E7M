# 工具与调试

## 开发工具

MaaFramework 提供了丰富的[开发工具](https://github.com/MaaXYZ/MaaFramework/tree/main?tab=readme-ov-file#%E5%BC%80%E5%8F%91%E5%B7%A5%E5%85%B7)，调试时工作目录设为**项目根目录**。

| 工具 | 简介 |
| -------------------------------------------------------------------------- | ----------------------------------------------------------- |
| [MaaDebugger](https://github.com/MaaXYZ/MaaDebugger) | 独立调试工具 |
| [Maa Pipeline Support](https://github.com/neko-para/maa-support-extension) | VSCode 插件，提供调试、截图、获取 ROI、取色等功能 |
| [MFAToolsPlus](https://github.com/SweetSmellFox/MFAToolsPlus) | 跨平台开发工具箱，提供便捷的数据获取和模拟测试方法 |
| [MaaPipelineEditor](https://mpe.codax.site/docs) | 可视化阅读与构建 Pipeline，功能完备，提供渐进式本地功能扩展 |
| [MaaLogAnalyzer](https://github.com/MaaXYZ/MaaLogAnalyzer) | 可视化分析基于 MaaFramework 开发应用的日志 |
| [MAA-pipeline-generate](https://github.com/Joe-Bao/MAA-pipeline-generate) | 批量生成仅有细微差异的 Pipeline 模板 |
| [Auto-green-background](https://github.com/Joe-Bao/Auto-green-background) | 自动绿幕工具 |

## 通用检查与构建

以下命令从项目根执行。Python 3.14 的 `schema` 和 `pipeline` 依赖见 [pyproject.toml](../../../pyproject.toml)，本次使用 `.venv`，MaaFramework SDK 和 Python binding 均为 6.1.0-rc.1。Node 22+ 使用锁文件和 pnpm 10.28.0。若系统的 pnpm 启动器损坏，可用 `corepack pnpm`。自动校验与双端构建见 [GitHub Actions](#github-actions)。

| 入口 | 用途与失败判据 |
| --- | --- |
| `pnpm install --frozen-lockfile`、`pnpm check` | [maatools.config.mts](../../../maatools.config.mts) 读取 PI 与 [parser](../../../tools/parser/index.ts)。检查节点、锚点和模板。未知引用会失败。无原版测试集，不保留依赖它的 test 入口。 |
| `python tools/validate_schema.py --overlay-dirs assets/resource_adb` | 校验基础资源、平台覆盖和 PI。规则在 [schema](../../../tools/schema)，新增任务后可用 `--task-dirs assets/tasks`。缺文件或协议不符需处理。 |
| `python tools/check_resource.py assets/resource assets/resource_adb` | 用原生库顺序加载，任一 bundle 失败退出。需要本机可加载的 MaaFramework。 |
| `python tools/add_node_defaults.py --dry-run` | 只报告 Common 顶层缺省延时。去掉 dry-run 会改文件，先查是否改变行为。 |
| `go test ./...` | 在 `agent/go-service` 下执行。当前只有 fsutil 和 pienv 有上游单测，其他包只编译。 |
| `python -m tools.setup.build_and_install --ci --cpp-algo` | [构建入口](../../../tools/setup/build_and_install.py) 复制资源并构建两套 Agent，输出 install。去掉 --cpp-algo 只编 Go，不能据此认定双 Agent 可用。任何编译错误均需检查实际产物。 |
| `python tools/check_android_profile.py`、`python -m unittest tools.test_check_android_profile` | 检查资源覆盖与既有三项回归用例。漏路径会报错。原生库与 APK 见[安卓构建](android-build-env.md)。 |
| `pnpm format:check`、`pnpm format:md:check` | JSON、YAML 和 Markdown 检查，修复用对应的 format、format:md。Go 用 gofmt。 |

## GitHub Actions

[工作流目录](../../../.github/workflows/)沿用 MaaEnd 的文件名。向 `dev`、`main` 推送或发起 PR 时，各工作流按路径独立触发。同一工作流在同一分支或 PR 上收到更新时取消旧运行。除 PR 标题外也可在 Actions 手动运行。仓库权限限于读取内容，未设置强制合并条件。

| 工作流 | 检查与产物 |
| --- | --- |
| [check](../../../.github/workflows/check.yml) | 资源、Schema、ADB 覆盖和 Android 配方。检查入口见上表。 |
| [go-check](../../../.github/workflows/go-check.yml) | 推送或 PR 目标为 `dev`、`main` 时，对 Linux、Windows、macOS 分别执行 `go vet ./...`，在 Linux 执行 `go test ./...`。 |
| [lint](../../../.github/workflows/lint.yml) | Python 变动时执行 `uv run --group dev ruff check .` 和 Android 配方单测。 |
| [format](../../../.github/workflows/format.yml) | 检查 Prettier、Markdown、Go、C++。Go 格式化仅在临时检出内执行并比对差异。工作流 YAML 沿用仓库 Prettier 排除规则，改动后用 `actionlint` 校验。 |
| [pr-title](../../../.github/workflows/pr-title.yml) | PR 创建、更新、重开或编辑时，先自测再用 git-cliff 2.14.2 校验标题。例如 `build: 更新双端构建`。类型表见[检查脚本](../../../.github/scripts/check_pr_title.py)与[分类配置](../../../.github/cliff.toml)。 |
| [install](../../../.github/workflows/install.yml) | Windows x64 编译两个 Agent，装配完整 MFAAvalonia 2.16.6 和匹配的框架库，检查关键文件。测试机需 .NET 10。 |
| [android](../../../.github/workflows/android.yml) | Ubuntu 先编译 arm64-v8a 两个 Agent 并检查 ELF，再由 MaaFwApp 打包，检查对齐、PI、运行配置和原生库。未签名 Release APK 仅用于验包，不能直接安装。 |

两个构建与质量检查并行，构建成功不代表其他检查通过。产物在各自运行页保留 7 天。发布、签名、机器人回写均未启用。首次推送后用包含工作流的 PR 查看各项结果，下载 Windows 包核对双 Agent 握手，安卓核对验包结果。真机运行仍需另外验收。变更固定版本时同时核对[桌面装配](#桌面装配)、[安卓构建](android-build-env.md)和验包清单。

## 桌面装配

Windows 使用 [VS Code 默认任务 Build](../../../.vscode/tasks.json)，或激活项目 `.venv` 后在根目录执行 `python -m tools.setup.build_and_install --ci --cpp-algo`。Build 使用 `.venv/Scripts/python.exe`，并将同目录加入本次构建的 PATH。两种入口都复制资源并构建双 Agent。修改 `assets` 后需重新构建才能更新安装副本。

省略 `--ci` 会创建目录链接和文件链接，MFA 生成的布局可能写入源码目录。若旧安装使用过链接模式，先关闭宿主并将原 `install` 整体改名备份，再按下列步骤全新装配，避免在硬链接上覆盖同一文件。

1. 将 [MaaUtils](https://github.com/MaaXYZ/MaaUtils/tree/a069aac39078e4d0312bfcffc55060ddf384fd74) 源码放在 `agent/cpp-algo/MaaUtils`。`python tools/maadeps-download.py x64-windows` 下载 MaaDeps v3.0.0。[MaaFramework Windows SDK](https://github.com/MaaXYZ/MaaFramework/releases/tag/v6.1.0-rc.1) 的 include、share、lib 和 bin 放到 `deps`，CMake 从 share 查找 MaaAgentServer。需要完整 MSVC、Windows SDK、CMake 3.28+ 和 Ninja。
2. 执行上表构建。将 SDK 的 bin 内容放进 `install/maafw`，将 [MFAAvalonia v2.16.6](https://github.com/MaaXYZ/MFAAvalonia/releases/tag/v2.16.6) Windows x64 包解到 `install`，保留其 runtimes 和 libs。使用 .NET 10。客户端依赖在 `runtimes/win-x64/native`，独立 Agent 默认找 `maafw`。不得只复制 GUI 可执行文件。
3. [AppPaths](https://github.com/MaaXYZ/MFAAvalonia/blob/v2.16.6/MFAAvalonia/Helper/AppPaths.cs) 从数据根读 PI。[AgentHelper](https://github.com/MaaXYZ/MFAAvalonia/blob/v2.16.6/MFAAvalonia/Extensions/MaaFW/AgentHelper.cs) 检查路径、设置工作目录、注入 PI 环境并追加连接标识。启动前检查 `agent/go-service.exe` 和 `agent/cpp-algo.exe`。ADB 叠加 `resource_adb`。第一阶段没有任务或预设。
4. [merge_pipeline.py](../../../tools/merge_pipeline.py) 的 `merge_pipeline` 会重写目录，限用一次性复制出的安装包，不能指向源码或链接目录。[fill_interface.py](../../../tools/fill_interface.py) 使用 `--interface install/interface.json --version v0.1.0` 写版本和资源哈希。两者用于发布准备，本期不发布。

上游 MXU 下载、云外壳、原版预编译 Agent 拉取和原升级渠道均未启用。

本机 Windows x64 已用双 Agent 清单完成握手。全新装配还需手工完成以下两步，构建脚本不会自动完成。升级时保持三处运行库同版。

1. 从 `install/maafw` 复制 `MaaAgentServer.dll`、`MaaUtils.dll` 和 `opencv_world4_maa.dll` 到 `install/agent`。参考 [CMake 安装规则](../../../agent/cpp-algo/source/CMakeLists.txt) 里随可执行文件放置 DLL 的做法。用 `dumpbin /dependents` 核对直接和间接依赖。Windows 在进入 main 前加载这些 DLL，仅靠 main 中的 SetDllDirectoryW 会出现 `0xc0000135`。
2. 关闭 MFA，备份原 `install/runtimes/win-x64/native`，将同一 Windows SDK 的 `deps/bin` 目录内容装入该路径。本机 MFA v2.16.6 原带 v5.14.3，协议 8 无法连接协议 9 的 Agent。使用 v6.1.0-rc.1 后在 `install/debug/maafw.log` 中确认两个 `_StartUpResponse`。本次只验证空任务下的连接和资源加载。

[VS Code 配置](../../../.vscode/settings.json) 将 PI、Pipeline、任务导入与测试用例映射到本地 Schema。保留构建和格式化任务，移除上游工作区安装器和游戏生成任务。[调试配置](../../../.vscode/launch.json) 由插件传入连接标识。Windows C++ 调试需要先构建可执行文件。客户端启动后会生成 `install/resource/mfa_layout.json`，这属于界面布局。校验安装副本时用 `--exclude-dirs install/resource/mfa_layout.json` 排除该文件。源码校验不排除任何资源。
