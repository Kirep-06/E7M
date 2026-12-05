<!-- markdownlint-disable MD033 MD041 -->
<p align="center">
  <img alt="LOGO" src="https://cdn.jsdelivr.net/gh/MaaAssistantArknights/design@main/v1/icons/maa-logo_512x512.png" width="200" height="200" />
</p>

<h1 align="center">M7A</h1>

<p align="center">
  基于 <strong>MaaFramework v5</strong> 的《第七史诗》（亚服・简体中文）自动化辅助工具<br />
  <sub>基于 <a href="https://github.com/zNine0414/M7A">zNine0414/M7A</a> 二次开发</sub>
</p>

---

## 功能列表

当前基于 **亚服（简体中文）** 开发，仅支持亚服（后续将逐步补充其他区服覆写层）。

> [!NOTE]
> 当前开放开启游戏、秘密商店、秘密商店定时检查、日常领奖、圣域收菜和骑士团日常；其余已开发的任务暂时隐藏，后续逐项复验并优化后重新开放。

| 任务名称 | 状态 | 功能说明 |
| --- | --- | --- |
| **开启游戏** (`StartUp`) | ✅ 对外开放 | 自动拉起亚服客户端，处理标题页进入、用户协议、公告弹窗、友情点弹窗、大厅半透明遮罩弹窗以及断线弹窗，直至稳定到达大厅（`HomeFlag`）。 |
| **秘密商店** (`SecretShop`) | ✅ 对外开放 | 支持从主页自动进店或在商店页直接启动，可设置刷新次数和金币保留额，默认购买圣约书签与神秘奖牌，也可只买神秘奖牌。可配置遇到 85 级传说装备时停在商店（默认开启），正常完成后返回主页。自动跳过已售罄商品并处理派遣弹窗。运行中实时彩色播报，结算汇总已核实的消耗与购入数量，并单列待核实交易。 |
| **秘密商店定时检查** (`SecretShopScheduledCheck`) | ✅ 对外开放 | 根据本地记录的下次自动刷新时间跳过未到点的重复进店检查；到期或开启「手动核验下次时间」时免费扫描当前货架（不消耗天空石刷新），并按界面倒计时（读取分钟 +1）更新下次检查时间。 |
| **日常领奖** (`DailyCollect`) | ✅ 对外开放 | 检查免费圣约单抽、成就、邮箱和宠物礼物，免费领养宠物，用友情点、征服点购买每日体力，并前往迷宫（混乱的提雷尔城 1 区域）胡奇商店购买强化石、圣约书签、神秘奖牌与友情点数；仅在识别到「可免费召唤 1/1」及免费按钮时召唤，购买前核对商品与金币余额，结束后返回大厅。 |
| **圣域收菜** (`SanctuaryDaily`) | ✅ 对外开放 | 收取精灵之森已完成的资源，并返回大厅。 |
| **骑士团日常** (`GuildDaily`) | ✅ 对外开放 | 已加入骑士团时处理签到、资源支援、每周任务和世界首领，结束后返回大厅。世界首领的挑战和领奖已分段实测，更新后的完整单场流程待复验。 |

> 各功能在亚服实机环境下的参考耗时与性能基线请参阅 [各功能参考耗时文档](./docs/performance.md)。后续其他功能完成速度优化后将陆续重新开放并同步更新本列表。

---

## Windows 运行环境要求

- **操作系统**：Windows 10 / 11（64 位）
- **安卓模拟器**：推荐 **MuMu 模拟器**（其他支持 ADB 的模拟器亦可）
  - 分辨率要求：**16:9 横屏**，建议 `1920×1080`（短边 `1080`，DPI 默认）
  - 需在模拟器设置中开启 **ADB 调试**
- **Python 环境**：从源码运行或使用旧版非便携安装时，需安装 Python `3.10` ~ `3.12` 及项目依赖。便携包自带 Python。

---

## 在本机使用指南

### 方式一：下载 Release 整合包（推荐日常使用）

1. 前往本仓库的 [Releases](https://github.com/Kirep-06/M7A/releases) 页面，下载 `M7A-Portable-Windows_x64-*.zip` 并完整解压（例如 `D:\M7A`）。较早版本的整合包名为 `M7A-win-x86_64-*.zip`。从 v0.0.11 起，Windows x64 包内置 Python、.NET 和所需的 Visual C++ 运行库，可以直接启动。
2. 启动已开启 ADB 调试的安卓模拟器，建议分辨率为 `1920×1080`（16:9 横屏）。
3. 双击运行解压目录中的 `MFAAvalonia.exe`：
   - 在控制器设置中选择你的模拟器 ADB 设备；
   - 在资源包选项中选择 **亚服（简体中文）**；
   - 日常任务从游戏大厅启动，可按需勾选「日常领奖」「圣域收菜」和「骑士团日常」；
   - 勾选「秘密商店」并设置刷新次数。每次刷新消耗 3 天空石，填 `0` 时只扫描当前货架，仍会按设置购买目标商品。
   - 「金币保留额」填购买后至少要剩下的金币数，填 `0`（默认）关闭该检查。开启检查后，若无法核实金币余额，或剩余可用金币买不起任何已选商品，任务会停止。
   - 「只买神秘」默认关闭，此时会买圣约书签和神秘奖牌。开启后只买神秘奖牌。按需设置「85级红装是否停止」，然后点击开始。

#### 更新已安装的便携包

- 已安装兼容便携包时，在「版本更新」中选择 GitHub，再点击「更新资源」。MFAAvalonia v2.16.6 会优先选中 `M7A-Resource-win-x86_64-*.zip`。它更新 `interface.json` 并替换整个 `resource/` 和 `agent/`，因此包含 OCR 模型。包内 Python、.NET、MaaFramework 和配置目录均保留。自行修改过的资源或 Agent 文件请先备份。
- 从旧版非便携安装迁移、旧包仍指向模板仓库，或发布说明要求升级运行库时，请下载 `M7A-Portable-Windows_x64-*.zip` 并完整解压到新目录。资源 ZIP 仅包含项目资源与 Agent。「更新软件」连接的是 MFAAvalonia 官方发行源。
- 若已将资源 ZIP 覆盖到旧安装，Agent 会依次查找包内 Python、`M7A_PYTHON`、安装目录或上一级目录的 `.venv` / `venv`，最后使用 PATH 上的 Python。旧安装若使用了自定义 Python 路径，请将 `M7A_PYTHON` 设为原来已安装项目依赖的 `python.exe` 完整路径，然后重启 MFAAvalonia。
- GitHub 连接较慢时，可在「版本更新」设置已有的 HTTP 或 SOCKS5 代理。客户端用该代理访问 GitHub API 和下载资产。

#### Mirror酱接入（维护者）

先准备带发布包的 Release，按 [Mirror酱接入指南](https://github.com/MirrorChyan/docs) 提交仓库地址、MFAAvalonia v2.16.6 和 Windows x64 的分发需求。服务方确认真实 RID、平台和上传规则后，按接入 PR 配置仓库 Secret `MirrorChyanUploadToken`，在 `assets/interface.json` 填入 `mirrorchyan_rid`。只有服务方按系统和架构区分产物时才将 `mirrorchyan_multiplatform` 设为 `true`，此时 Windows x64 客户端会发送 `os=windows&arch=amd64`。

上传流程应明确选取同一种 ZIP 作为各版本的基线。若选用资源 ZIP，需在接入时确认兼容的便携底座和已发布版本的基线，避免把含运行库的历史整合包与资源 ZIP 混用并产生运行库删除项。Mirror酱会对已上传的 ZIP 按版本生成增量和 `changes.json`。服务端缺少可用的版本基线时可回退到全量包。接入并验证后，用户可在「版本更新」里选择 Mirror酱、填写 CDK，再点击「更新资源」。

### 方式二：从源码运行（推荐二次开发 / 尝鲜）

1. **克隆仓库**（包含 `MaaCommonAssets` 子模块，用于提供 OCR 模型）：
   ```powershell
   git clone --recursive https://github.com/Kirep-06/M7A.git
   cd M7A
   ```
   > 如果克隆时漏了 `--recursive`，可补跑：`git submodule update --init --recursive`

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

5. **启动运行**：
   - 使用 **VS Code** 安装 `MaaSupport` 扩展，直接加载 `assets/interface.json` 进行单步调试或运行；
   - 或下载 [MFAAvalonia](https://github.com/SweetSmellFox/MFAAvalonia/releases)，将本项目作为资源目录加载（注意 `assets/interface.json` 中 `agent.child_exec` 需指向已安装 `maafw` 的 Python 环境）。

---

## Android 后台运行

M7A 提供基于 MaaFwApp 的 Android APK 构建，APK 与 Windows 包在同一个 Release 发布。通过 Shizuku 在 1920×1080 虚拟屏运行游戏，安装和构建步骤见 [Android 指南](./docs/android_guide.md)。

---

## 项目结构

```text
M7A/
├── assets/
│   ├── interface.json            # 任务入口、控制器与区服资源配置
│   └── resource/                 # 亚服（简体中文）主资源目录（pipeline / image / model）
├── agent/                        # Python 自定义 Agent（复杂状态机与策略逻辑）
├── tools/                        # OCR 配置、打包脚本、Schema 与截图裁剪工具
└── check_resource.py             # 资源包加载校验脚本
```

---

## 常见问题

遇到连接、识别或环境问题，请先查阅 [常见问题](./docs/zh_cn/develop/faq.md)。

---

## 致谢与许可

- 核心驱动：**[MaaFramework](https://github.com/MaaXYZ/MaaFramework)**
- 图形界面：**[MFAAvalonia](https://github.com/SweetSmellFox/MFAAvalonia)**
- 上游项目：**[zNine0414/M7A](https://github.com/zNine0414/M7A)**
- 秘密商店逻辑与图标参考：**[steven010116/epic7autoBookmark](https://github.com/steven010116/epic7autoBookmark)**（MIT License）
- 本项目基于 [MIT License](./LICENSE) 开源。
