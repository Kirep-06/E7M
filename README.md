<!-- markdownlint-disable MD033 MD041 -->
<p align="center">
  <img alt="LOGO" src="https://cdn.jsdelivr.net/gh/MaaAssistantArknights/design@main/v1/icons/maa-logo_512x512.png" width="200" height="200" />
</p>

<h1 align="center">M7A</h1>

<p align="center">
  基于 <strong>MaaFramework v5</strong> 的《第七史诗》（国服官服 / B 服）自动化辅助工具<br />
  <sub>基于 <a href="https://github.com/zNine0414/M7A">zNine0414/M7A</a> 二次开发</sub>
</p>

---

## 功能列表

支持 **国服官服** 与 **B 服**（在界面中选择对应资源包即可）：

| 任务名称 | 状态 | 功能说明 |
| --- | --- | --- |
| **开启游戏** (`StartUp`) | ✅ 已支持 | 自动拉起游戏（官服 / B 服独立包名）、关闭登录公告、等待协议页点击登录、自动关闭友情点弹窗并确认进入大厅主页 |
| **竞技场** (`ArenaDaily`) | ✅ 已支持 | 自动进入普通竞技场 → 切换 NPC 对战 → 循环挑战（支持扫荡与扫荡用尽后自动战斗双路径）、自动处理段位/装备提示弹窗、友情点购买额外旗帜及上限判定，完成后自动返回大厅主页 |
| **秘密商店** (`SecretShop`) | ✅ 已支持 | 支持在主页通过左侧 OCR 自动进入或在商店页直接启动，支持自定义填写刷新次数，自动识别并购买圣约书签与神秘奖牌、识别跳过已售罄商品、自动处理派遣完成弹窗，结束后输出结算统计并返回主页 |
| **夏日-幸运冲刺** (`SummerLuckySprint`) | ✅ 已支持 | 限时活动自动导航、OCR 读取当前距离/等级/饮料数、按策略表自动使用道具与奔跑、自动领取饮料及处理结算弹窗 |

> 后续每完成一个阶段性新功能，本列表将同步更新。

---

## 运行环境要求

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
   - 在资源包选项中选择 **官服** 或 **B 服**；
   - 勾选需要执行的任务（如「开启游戏」「竞技场」），点击开始即可。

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
   python check_resource.py assets/resource assets/resource_bilibili
   ```
   看到 `All directories checked.` 即表示官服与 B 服资源均可正常加载。

5. **启动运行**：
   - 使用 **VS Code** 安装 `MaaSupport` 扩展，直接加载 `assets/interface.json` 进行单步调试或运行；
   - 或下载 [MFAAvalonia](https://github.com/SweetSmellFox/MFAAvalonia/releases)，将本项目作为资源目录加载（注意 `assets/interface.json` 中 `agent.child_exec` 需指向已安装 `maafw` 的 Python 环境）。

---

## 项目结构

```text
M7A/
├── assets/
│   ├── interface.json            # 任务入口、控制器与区服资源配置
│   ├── resource/                 # 官服与通用共享资源（pipeline / image / model）
│   └── resource_bilibili/        # B 服差异覆写层（包名等）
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
