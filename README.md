<!-- markdownlint-disable MD033 MD041 -->

<p align="center">
  <img alt="E7M Logo" src="./assets/logo.png" width="160" height="160" />
</p>

<h1 align="center">E7M</h1>

<p align="center">
  基于 <strong>MaaFramework v5</strong> 的《第七史诗》（Epic Seven）免费开源自动化助手<br />
  支持 <strong>Android 免 Root 后台虚拟屏挂机</strong> 与 <strong>Windows 模拟器</strong>，秘密商店平均约 3 秒/刷<br />
  <sub>基于 <a href="https://github.com/zNine0414/M7A">zNine0414/M7A</a> 二次开发</sub>
</p>

<p align="center">
  <a href="#功能一览">功能一览</a> ·
  <a href="#手机端使用">手机端使用</a> ·
  <a href="#电脑端使用">电脑端使用</a> ·
  <a href="#反馈与交流">反馈与交流</a> ·
  <a href="#开发与许可">开发与许可</a>
</p>

---

## 支持范围

| 项目 | 说明 |
| --- | --- |
| **手机端** | Android 10 及以上（64 位 `arm64-v8a` 真机），通过 Shizuku 在 `1920×1080` 后台虚拟屏运行，不打断前台日常使用 |
| **电脑端** | Windows 10 / 11（64 位）+ 支持 ADB 的安卓模拟器（推荐 MuMu，16:9 横屏 `1920×1080`） |
| **区服支持** | **亚服（简体中文）** ；**国服（简体中文）**、**B站（简体中文）** |

---

## 功能一览

任务默认从大厅出发、结束后返回大厅；手机端运行时请始终将 **「开启游戏」** 排在任务队列第一位。

| 任务名称 | 功能说明 | 可配参数 |
| --- | --- | --- |
| **开启游戏** | 自动拉起游戏并处理启动弹窗，直至稳定进入大厅。 | 无 |
| **秘密商店** | 自动刷新并购买圣约书签、神秘奖牌，平均每刷约 3 秒。 | `刷新次数`（填 `0` 仅扫描当前货架）、`85级红装是否停止`、`金币保留额`（填 `0` 不限）、`只买神秘` |
| **竞技场 NPC 对战** | 自动清理普通竞技场 NPC 对战。 | `每周结算奖励`（周一弹窗自动二选一：`天空石` / `神秘奖牌`） |

<details>
<summary>进阶用法：手机端每小时定时检查秘密商店货架</summary>

1. 在定时规则绑定的运行配置中，依次启用 **「开启游戏」** 和 **「秘密商店」**。
2. 将秘密商店的 **`刷新次数`** 设为 **`0`**（不消耗天空石，仅扫描当前货架并按设置用金币购买目标商品）。
3. 定时规则选择 **固定间隔 1 小时**，关闭 **「强制启动」** 以等待当前正在执行的任务自然结束。
4. 若旧配置中曾使用「秘密商店定时检查」，请直接替换为 **「秘密商店」** 并将刷新次数改为 `0`。

</details>

> [!NOTE]
> 其余日常模块仍在持续打磨性能与稳定性，将在后续版本逐步开放。

---

## 手机端使用

Android 端基于 MaaFwApp 构建，借助 Shizuku 在后台虚拟屏运行游戏，无需 Root。

### 1. 下载安装

前往 [GitHub Releases](https://github.com/Kirep-06/E7M/releases) 下载最新版 **`E7M-android-<版本号>.apk`** 并安装；若 GitHub 下载较慢，可通过 [Mirror酱高速下载](https://mirrorchyan.com/zh/projects?rid=E7M)（付费第三方加速服务）。

### 2. 启动 Shizuku

安装并启动 Shizuku（官方图文见 [Shizuku 指南](https://shizuku.rikka.app/zh_Hans/guide/setup/)）：

- **Android 11 及以上（无线调试）**：在「开发者选项」中开启 **USB 调试** 与 **无线调试** → 打开 Shizuku 点击 **「配对」** 并输入 6 位配对码（配对时需连接 Wi-Fi，完成后可切回流量）→ 返回点击 **「启动」**，确认显示「正在运行」。
- **Android 10**：开启 USB 调试并连接电脑，按 Shizuku 页面提示执行启动命令。

> [!NOTE]
> 在**每次重启手机后**需重新配对启动一次。

### 3. 授权并运行

1. 打开 **E7M**，授予通知权限，提权方式选择 **Shizuku** 并允许授权，等待服务连接与资源解包完成。
2. 选择对应区服的资源包。
3. 将 **「开启游戏」** 排在任务队列第一位，后面按需添加其他任务并启动；游戏会在后台虚拟屏运行，切回桌面即可正常使用手机。

<details>
<summary>后台保活与常见机型设置（小米 / OPPO / 一加等）</summary>

- **防止后台被杀**：在系统电池设置中将 **E7M** 和 **Shizuku** 设为后台无限制，按需开启自启动，并保留通知栏常驻通知。
- **小米 / Redmi / POCO**：若 Shizuku 已连接但无法截图或点击，请在开发者选项中开启 **「USB 调试（安全设置）」**。
- **OPPO / 一加**：若提示 ADB 权限受限，请在开发者选项中关闭 **「权限监控」**。

</details>

---

## 电脑端使用

### 1. 准备模拟器

- 推荐使用 **MuMu 模拟器**（其他支持 ADB 的模拟器均可）。
- 分辨率设为 **16:9 横屏 `1920×1080`**（短边 `1080`，DPI 保持默认）。
- 在 **设备设置 → 开发者设置** 中将 **ADB 调试** 设为 **开启本地连接**。

### 2. 下载并启动

1. 前往 [GitHub Releases](https://github.com/Kirep-06/E7M/releases) 下载最新版 **`E7M-Portable-Windows_x64-*.zip`**。
   - 也可通过 [Mirror酱高速下载](https://mirrorchyan.com/zh/projects?rid=E7M)，或在软件内「版本更新」中选择 Mirror酱 / GitHub 直接更新资源。
2. 启动模拟器，双击 **`MFAAvalonia.exe`** 运行软件。
3. 在控制器设置中选择你的模拟器 ADB 设备，在资源包中选择对应区服。
4. 勾选任务并按需调整参数，点击开始即可运行。

---

## TODO

以下功能正在进行稳定性打磨或后续适配，将在后续版本逐步开放：

- [ ] **日常杂项领奖**：免费单抽、邮箱、成就、宠物日常、体力兑换与迷宫胡奇商店
- [ ] **圣域一键收菜**：精灵之森自动收获
- [ ] **骑士团日常**：签到、资源支援、每周任务与世界首领
- [ ] **竞技场玩家对战**：普通竞技场 PVP 自动挑战
- [ ] **副本连刷**：讨伐、精灵祭坛、异界之隙（龟裂）、冒险与支线
- [ ] **多区服完善**：国服、B站服进一步适配及其他区服支持

---

## 反馈与交流

- **QQ 交流群**：`1076889910`
- **问题反馈**：[GitHub Issues](https://github.com/Kirep-06/E7M/issues)（提交异常时建议附上运行日志与问题界面截图）

---

## 开发与许可

源码运行、二次开发与 Android 构建维护说明：

- [开发者指南](./docs/development.md)（源码环境、项目结构、内置模块与发布维护）
- [Android 构建与发布指南](./docs/android_guide.md)（本地构建、Actions 发布与 APK 签名）

### 致谢与开源许可

- 核心驱动：[MaaFramework](https://github.com/MaaXYZ/MaaFramework)
- 电脑端界面：[MFAAvalonia](https://github.com/SweetSmellFox/MFAAvalonia)
- 手机端壳体：[MaaFwApp](https://github.com/Aliothmoon/MaaFwApp)
- 上游项目：[zNine0414/M7A](https://github.com/zNine0414/M7A)
- 秘密商店逻辑与图标参考：[steven010116/epic7autoBookmark](https://github.com/steven010116/epic7autoBookmark)（MIT License）
- 本项目基于 [GNU AGPL-3.0](./LICENSE) 开源（上游原有代码及参考组件保留其原 MIT 许可声明）。
