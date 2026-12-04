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
> 当前对外仅开放已完成速度优化的 **秘密商店自动刷新** 功能；其余已开发的日常与副本功能（开启游戏、竞技场、圣域收菜、骑士团日常、日常领奖、宠物日常、每日商店、深渊净化、世界首领、讨伐连刷、精灵祭坛、异界之隙、冒险与支线等）已在 `assets/interface.json` 中暂时隐藏，底层代码与资源仍保留，待后续逐项完成速度优化后重新对外开放。

| 任务名称 | 状态 | 功能说明 |
| --- | --- | --- |
| **秘密商店** (`SecretShop`) | ✅ 对外开放 | 支持从主页自动进店或在商店页直接启动，可设置刷新次数和金币保留额，默认购买圣约书签与神秘奖牌，也可只买神秘奖牌。可配置遇到 85 级传说装备时停在商店（默认开启），正常完成后返回主页。自动跳过已售罄商品并处理派遣弹窗。运行中实时彩色播报，结算汇总已核实的消耗与购入数量，并单列待核实交易。 |

> 各功能在亚服实机环境下的参考耗时与性能基线请参阅 [各功能参考耗时文档](./docs/performance.md)。后续其他功能完成速度优化后将陆续重新开放并同步更新本列表。

---

## Windows 运行环境要求

- **操作系统**：Windows 10 / 11（64 位）
- **安卓模拟器**：推荐 **MuMu 模拟器**（其他支持 ADB 的模拟器亦可）
  - 分辨率要求：**16:9 横屏**，建议 `1920×1080`（短边 `1080`，DPI 默认）
  - 需在模拟器设置中开启 **ADB 调试**
- **Python 环境**：Python `3.10` ~ `3.12`（因部分复杂任务依赖 Python 自定义 Agent）

---

## 在本机使用指南

### 方式一：下载 Release 整合包（推荐日常使用）

1. 前往本仓库的 [Releases](https://github.com/Kirep-06/M7A/releases) 页面，下载最新的 `M7A-win-x86_64-*.zip` 并解压到**纯英文路径**（如 `D:\M7A`）。
2. 确保本机已安装 Python，并安装运行 Agent 所需的依赖：
   ```powershell
   pip install maafw>=5.0 opencv-python json-with-comments
   ```
3. 启动安卓模拟器并确保分辨率为 `1920×1080`（16:9 横屏）。
4. 双击运行解压目录中的 `MFAAvalonia.exe`：
   - 在控制器设置中选择你的模拟器 ADB 设备；
   - 在资源包选项中选择 **亚服（简体中文）**；
   - 勾选「秘密商店」并设置刷新次数。每次刷新消耗 3 天空石，填 `0` 时只扫描当前货架，仍会按设置购买目标商品。
   - 「金币保留额」填购买后至少要剩下的金币数，填 `0`（默认）关闭该检查。开启检查后，若无法核实金币余额，或剩余可用金币买不起任何已选商品，任务会停止。
   - 「只买神秘」默认关闭，此时会买圣约书签和神秘奖牌。开启后只买神秘奖牌。按需设置「85级红装是否停止」，然后点击开始。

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

M7A 提供基于 MaaFwApp 的 Android APK 构建。通过 Shizuku 在 1920×1080 虚拟屏运行游戏，安装和构建步骤见 [Android 指南](./docs/android_guide.md)。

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
