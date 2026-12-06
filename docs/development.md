# 开发者指南

本文档面向希望从源码运行、二次开发或参与维护 E7M 的开发者。普通玩家请直接查看 [README.md](../README.md)。

## 从源码运行（Windows）

### 环境要求

- Windows 10 / 11（64 位）
- Python `3.10` ~ `3.12`
- 支持 ADB 调试的安卓模拟器（推荐 MuMu，16:9 横屏 `1920×1080`）

### 启动步骤

1. **克隆仓库**（包含 `MaaCommonAssets` 子模块，用于提供 OCR 模型）：
   ```powershell
   git clone --recursive https://github.com/Kirep-06/E7M.git
   cd E7M
   ```
   > 若克隆时漏了 `--recursive`，可补跑：`git submodule update --init --recursive`

2. **创建 Python 虚拟环境并安装依赖**：
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\activate
   pip install -r tools/requirements.txt
   ```

3. **配置本地 OCR 模型**（自动将 `ppocr_v6/small` 复制到 `assets/resource/model/ocr/`）：
   ```powershell
   python tools/configure.py
   ```

4. **校验资源包完整性**：
   ```powershell
   python check_resource.py assets/resource
   ```
   看到 `All directories checked.` 即表示资源均可正常加载。

5. **调试或运行**：
   - 使用 **VS Code** 安装 `MaaSupport` 扩展，直接加载 `assets/interface.json` 进行单步调试或运行；
   - 或下载 [MFAAvalonia](https://github.com/SweetSmellFox/MFAAvalonia/releases)，将本项目作为资源目录加载（注意 `assets/interface.json` 中 `agent.child_exec` 需指向已安装 `maafw` 的 Python 环境）。

## 项目结构

```text
E7M/
├── assets/
│   ├── interface.json            # 对外任务入口、控制器与区服资源配置
│   ├── resource/                 # 亚服（简体中文）主资源目录（pipeline / image / model）
│   └── resource_*/               # 其他区服最小化覆写层（如国服、B服）
├── agent/                        # Python 自定义 Agent（复杂状态机与策略逻辑）
├── android/                      # Android（MaaFwApp）虚拟屏配置与构建补丁
├── tools/                        # OCR 配置、打包脚本、Schema 与截图裁剪工具
└── check_resource.py             # 资源包加载校验脚本
```

## 代码已实现但未单独开放的单一功能

以下模块在 `assets/resource/pipeline/` 与 `agent/` 中均保留完整实现。由于核心日常流程已被复合任务包含，为避免界面入口重复，当前不在 `assets/interface.json` 中单独开放：

| 模块名称 | 代码入口 | 已被包含于 | 说明 |
| --- | --- | --- | --- |
| **世界首领** | `WorldBossDaily` | 骑士团日常 (`GuildDaily`) | `GuildDaily` 在骑士团日常收尾后直接衔接世界首领流程；代码保留独立入口便于单独调试。 |
| **迷宫胡奇商店** | `LabyrinthShop` | 日常领奖 (`DailyCollect`) | 已作为 `DailyCollect` 的收尾环节自动执行；代码保留独立入口。 |
| **每日商店** | `DailyShop` | 日常领奖 (`DailyCollect`) | 友情点体力与征服点体力购买已整合进 `DailyCollect`；代码保留独立入口（含友情点买旗帜选项）。 |
| **宠物日常** | `PetDaily` | 日常领奖 (`DailyCollect`) | 宠物每日礼物与免费领养已整合进 `DailyCollect`；代码保留独立入口（含雌蕊圣叶照顾）。 |

## 便携包更新与维护说明

### Windows 便携包与资源更新包说明

Windows 便携包与资源更新包（`E7M-Resource-win-x86_64-*.zip`）统一通过包内内置 Python（`./python/python.exe`）直接启动 `./agent/main.py`，不再依赖系统 Python 或 `cmd.exe` 包装脚本。

若从更早期的非便携安装目录升级，请下载最新完整便携包解压到干净目录，并将旧目录中的 `config/` 复制过去。

### Mirror酱分发（维护者）

项目已接入 Mirror酱，资源 ID 为 `E7M`，按系统与架构区分产物（`assets/interface.json` 中 `mirrorchyan_rid: "E7M"`、`mirrorchyan_multiplatform: true`）：

| 平台 | `os` / `arch` | 上传产物 |
| --- | --- | --- |
| Windows x64 | `windows` / `amd64` | `E7M-Portable-Windows_x64-<tag>.zip` |
| Android | `android` / `arm64` | `E7M-android-<tag>.apk` |

- **自动上传**：`install.yml` 发布 Release 后自动触发 `mirrorchyan_release.yml`（上传两个平台产物）与 `mirrorchyan_release_note.yml`（同步更新说明），依赖仓库 Secret `MirrorChyanUploadToken`。
- **手动补传**：在 Actions 中手动运行上述两个工作流并填写 `tag`（留空取最新 Release）。若返回 `409 / 8006`（version name already exists），说明该平台此版本已存在，无需处理。
- **校验**：`https://mirrorchyan.com/api/resources/E7M/latest?current_version=v0.0.0&os=windows&arch=amd64`（Android 改为 `os=android&arch=arm64`）应返回最新版本号。
- **基线约束**：Windows 各版本统一以便携包 ZIP 为基线上传，不要与资源 ZIP 混用，避免产生运行库删除项。

用户侧：Windows 在「版本更新」中选择 Mirror酱并填写 CDK 即可更新；Android 可从 Mirror酱下载对应版本 APK。

## 相关文档

- [Android 构建与发布指南](./android_guide.md)
- [MaaFramework 开发文档](https://maafw.com/docs/1.1-QuickStarted)
