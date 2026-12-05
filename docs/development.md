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

## 便携包旧版迁移与维护说明

### 资源包覆盖旧安装的 Python 查找顺序

若已将 `E7M-Resource-win-x86_64-*.zip` 覆盖到旧版非便携安装目录，Agent 会依次查找：

1. 包内内置 Python
2. 环境变量 `E7M_PYTHON`（兼容旧版 `M7A_PYTHON`）
3. 安装目录或上一级目录的 `.venv` / `venv`
4. 系统 `PATH` 上的 Python

旧安装若使用了自定义 Python 路径，可将 `E7M_PYTHON` 设为已安装项目依赖的 `python.exe` 完整路径，然后重启 MFAAvalonia。

### Mirror酱接入（维护者）

1. 先准备带发布包的 Release，按 [Mirror酱接入指南](https://github.com/MirrorChyan/docs) 提交仓库地址、MFAAvalonia v2.16.6 和 Windows x64 的分发需求。
2. 服务方确认真实 RID、平台和上传规则后，按接入 PR 配置仓库 Secret `MirrorChyanUploadToken`，在 `assets/interface.json` 填入 `mirrorchyan_rid`。仅当服务方按系统和架构区分产物时，才将 `mirrorchyan_multiplatform` 设为 `true`（此时 Windows x64 客户端会发送 `os=windows&arch=amd64`）。
3. 上传流程应统一选用同一种 ZIP 作为各版本基线。若选用资源 ZIP，需确认兼容的便携底座与已发布版本基线，避免将含运行库的历史整合包与资源 ZIP 混用而产生运行库删除项。接入验证后，用户即可在「版本更新」中选择 Mirror酱并填写 CDK 更新资源。

## 相关文档

- [Android 构建与发布指南](./android_guide.md)
- [MaaFramework 开发文档](https://maafw.com/docs/1.1-QuickStarted)
