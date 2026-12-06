<!-- markdownlint-disable MD033 MD041 -->
<p align="center">
  <img alt="E7M Logo" src="./assets/logo.png" width="180" height="180" />
</p>

<h1 align="center">E7M — 第七史诗开源自动化脚本</h1>

<p align="center">
  基于 <strong>MaaFramework v5</strong> 的《第七史诗》（Epic Seven / E7）免费开源自动化助手<br />
  支持 <strong>Android 手机直跑（Shizuku 免 Root 后台虚拟屏挂机）</strong> 与 <strong>Windows 电脑模拟器</strong><br />
  覆盖 <strong>刷秘密商店</strong>（书签/神秘奖牌）、<strong>清日常</strong>、<strong>骑士团</strong>、<strong>竞技场</strong> 与 <strong>副本连刷</strong><br />
  <sub>基于 <a href="https://github.com/zNine0414/M7A">zNine0414/M7A</a> 二次开发</sub>
</p>

<p align="center">
  <a href="#电脑端使用windows--mumu-模拟器">电脑端使用</a> ·
  <a href="#手机端使用android-后台挂机">手机端使用</a> ·
  <a href="#功能一览">功能一览</a> ·
  <a href="#反馈与交流">反馈与交流</a>
</p>

---

## 支持范围

| 项目 | 说明 |
| --- | --- |
| **电脑端** | Windows 10 / 11（64 位）+ 安卓模拟器（推荐 MuMu，16:9 横屏 `1920×1080`） |
| **手机端** | Android 10 及以上（64 位 `arm64-v8a` 真机），配合 Shizuku 在后台虚拟屏运行 |
| **区服支持** | 以 **亚服（简体中文）** 为主；**国服（简体中文）**、**国服 B站（简体中文）** 已初步可用 |

---

## 电脑端使用（Windows + MuMu 模拟器）

### 1. 准备模拟器

- 推荐使用 **MuMu 模拟器**（其他支持 ADB 的模拟器也可使用）。
- 将分辨率设置为 **16:9 横屏 `1920×1080`**（短边 `1080`，DPI 保持默认）。
- 在 MuMu 模拟器的 **设备设置 → 开发者设置** 中，将 **ADB 调试** 设为 **开启本地连接**（其他模拟器开启对应 ADB 调试即可）。

### 2. 下载并启动

1. 前往 [Releases](https://github.com/Kirep-06/E7M/releases) 页面下载最新版 **`E7M-Portable-Windows_x64-*.zip`**，解压到**纯英文路径**。
   - 如果 GitHub 下载较慢，或希望在软件内一键高速更新，也可以通过 [Mirror酱高速下载](https://mirrorchyan.com/zh/projects?rid=E7M)（付费第三方加速服务；新购 CDK 首次在 E7M 中下载或检查更新时，部分订阅收益将用于支持本项目维护）。
2. 启动模拟器，双击 **`MFAAvalonia.exe`** 启动软件。
3. 在控制器设置中选择你的模拟器 ADB 设备，在资源包中选择对应区服（默认推荐 **亚服（简体中文）**）。
4. 勾选需要的任务并按需调整右侧参数，点击开始即可运行；后续版本可在软件「版本更新」中选择 **GitHub**（免费）或 **Mirror酱**（填入 CDK 高速更新）。

---

## 手机端使用（Android 后台挂机）

Android 端基于 MaaFwApp 构建，通过 Shizuku 在 **1920×1080 后台虚拟屏** 中运行游戏。任务在后台运行，不影响正常使用手机。

### 1. 下载安装

- 在 [Releases](https://github.com/Kirep-06/E7M/releases) 页面下载 **`E7M-android-<版本号>.apk`** 并安装到手机（GitHub 下载较慢时也可前往 [Mirror酱高速下载](https://mirrorchyan.com/zh/projects?rid=E7M)）。

### 2. 启动 Shizuku（免 Root）

安装并打开 Shizuku（详细图文见 [Shizuku 官方指南](https://shizuku.rikka.app/zh_Hans/guide/setup/)）：

- **Android 11 及以上（无线调试）**：
  1. 在手机「开发者选项」中开启 **USB 调试** 和 **无线调试**。
  2. 打开 Shizuku 点击 **「配对」**，按通知栏提示输入无线调试里的 6 位配对码。**需要连接 Wi-Fi，不能使用流量，配对完成后可切换流量正常使用。**
  3. 返回 Shizuku 点击 **「启动」**，确认状态显示「正在运行」。
- **Android 10**：开启 USB 调试并连接电脑，按 Shizuku 页面提示执行启动命令。

> [!NOTE]
> 非 Root 方式启动的 Shizuku 在**每次重启手机后**都需要重新启动一次。

### 3. 授权并运行任务

1. 打开 **E7M**，授予通知权限，提权方式选择 **Shizuku** 并允许授权，等待服务连接与资源解包完成。
2. 选择对应的区服资源包（例如 **亚服（简体中文）**）。
3. **将「开启游戏」放在任务队列第一位**，后面按需添加日常、秘密商店或刷图任务，点击开始。
4. 游戏会在后台虚拟屏内自动启动，待进入运行后即可切回主屏自由使用手机。

> [!TIP]
> **首次体验建议**：先只勾选 **「开启游戏」+「秘密商店」** 并把刷新次数设为 `0` 跑一次，确认后台虚拟屏与识别均正常。

### 4. 后台保活

- **防止切后台被杀**：在系统电池设置中允许 **E7M** 和 **Shizuku** 后台无限制运行，按系统选项开启自启动，并保留通知栏常驻通知。

<details>
<summary>常见机型额外设置（小米 / OPPO / 一加等）</summary>

- **小米、Redmi、POCO**：若 Shizuku 已连接但无法截图或点击，请在开发者选项中开启 **「USB 调试（安全设置）」**。
- **OPPO、一加**：若提示 ADB 权限受限，请在开发者选项中关闭 **「权限监控」**。

</details>

---

## 功能一览

任务默认从大厅出发，结束后返回大厅；手机端运行时请始终把 **「开启游戏」** 排在队列最前。

### 基础与日常

| 任务名称 | 功能说明 |
| --- | --- |
| **开启游戏** | 自动拉起游戏，直至稳定进入大厅。 |
| **日常任务** | 处理免费圣约单抽、成就、邮箱、宠物礼物与免费领养、友情点、征服点每日体力，以及迷宫商店购买（强化石、圣约书签、神秘奖牌、友情点数）。 |
| **圣域** | 收取精灵之森已完成的资源并返回大厅。 |
| **骑士团日常** | 处理骑士团签到、资源支援与请求支援（默认企鹅）、每周任务及世界首领。 |

### 秘密商店

| 任务名称 | 功能说明 |
| --- | --- |
| **秘密商店** | 自动刷新并购买圣约书签、神秘奖牌；支持设置刷新次数、金币保留额、只买神秘、遇到 85 级红装停刷，平均每刷约 3s。 |
| **秘密商店定时检查** | 按本地记录的下次免费刷新时间自动跳过未到点检查；到期后免费进店扫描购买（不消耗天空石刷新）。 |

### 竞技场 PVE 与 PVP

- 支持 **竞技场 NPC ** 与 **竞技场 PVP**（可配置最大场次、友情点购旗、免费刷新次数与连败保护）。

### 副本

- 支持 **讨伐、精灵祭坛、异界之隙、刷本** 自动连刷，可按需配置最大场次、补体策略（缺体停机 / 生命之叶 / 天空石）与满包停机。

---

## 反馈与交流

- **QQ 交流群**：`1076889910`
- **问题反馈**：[GitHub Issues](https://github.com/Kirep-06/E7M/issues)（反馈异常时建议附上运行日志与问题界面截图）

---

## 开发者文档与许可

如果你希望从源码运行、二次开发或自行构建 Android APK，请参阅：

- [开发者指南](./docs/development.md)（源码运行、项目结构、内置模块与发布维护说明）
- [Android 构建与发布指南](./docs/android_guide.md)（本地构建、Actions 发布与 APK 签名配置）

### 致谢与开源许可

- 核心驱动：[MaaFramework](https://github.com/MaaXYZ/MaaFramework)
- 电脑端界面：[MFAAvalonia](https://github.com/SweetSmellFox/MFAAvalonia)
- 手机端壳体：[MaaFwApp](https://github.com/Aliothmoon/MaaFwApp)
- 上游项目：[zNine0414/M7A](https://github.com/zNine0414/M7A)
- 秘密商店逻辑与图标参考：[steven010116/epic7autoBookmark](https://github.com/steven010116/epic7autoBookmark)（MIT License）
- 本项目基于 [GNU AGPL-3.0](./LICENSE) 开源（上游原有代码及参考组件保留其原 MIT 许可声明）。

