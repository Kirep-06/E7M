<!-- markdownlint-disable MD033 MD041 -->

<p align="center">
  <img alt="E7M Logo" src="./docs/images/logo.png" width="160" height="160" />
</p>

<h1 align="center">E7M</h1>

<p align="center">
  基于 <strong>MaaFramework v5</strong> 的《第七史诗》（Epic Seven）免费自动化助手<br />
  支持 <strong>Android 免 Root 后台虚拟屏挂机</strong> 与 <strong>Windows 模拟器</strong>，开箱即用
</p>

<p align="center">
  <a href="https://github.com/Kirep-06/E7M/releases"><img alt="GitHub Release" src="https://img.shields.io/github/v/release/Kirep-06/E7M?include_prereleases&label=Release&color=blue" /></a>
  <a href="./THIRD_PARTY_LICENSES.md"><img alt="Third-Party Licenses" src="https://img.shields.io/badge/Third--Party%20Licenses-GPL%20%2F%20AGPL%20%2F%20LGPL-green.svg" /></a>
  <img alt="Android" src="https://img.shields.io/badge/Android-10%2B%20(Shizuku)-3DDC84?logo=android&logoColor=white" />
  <img alt="Windows" src="https://img.shields.io/badge/Windows-10%20%2F%2011%20x64-0078D6?logo=windows&logoColor=white" />
</p>

<p align="center">
  <a href="#支持范围">支持范围</a> ·
  <a href="#运行预览">运行预览</a> ·
  <a href="#功能一览">功能一览</a> ·
  <a href="#下载与使用">下载与使用</a> ·
  <a href="./docs/tutorial-android.md">手机版教程</a> ·
  <a href="./docs/tutorial-windows.md">电脑版教程</a> ·
  <a href="#反馈与交流">反馈与交流</a> ·
  <a href="#致谢与许可说明">致谢与许可说明</a>
</p>

> [!IMPORTANT]
> 本项目**完全免费**，从未授权任何个人或平台售卖。如果你从付费渠道购得本软件，请立即申请退款。

---

## 支持范围

| 项目 | 说明 |
| --- | --- |
| **手机端** | Android 10 及以上，配合 Shizuku 后台虚拟屏挂机，不影响前台正常使用手机 |
| **电脑端** | Windows 10 / 11（64 位）+ 支持 ADB 的安卓模拟器（推荐 MuMu，16:9 横屏 `1920×1080`） |
| **区服支持** | 外服全区（亚服 / 国际服 / 欧服 / 韩服 / 日服等，支持 Google 端与华为端）、国服官服、国服 B 站（B 服）；游戏语言均须设为**简体中文** |

---

## 运行预览

<p align="center">
  <img alt="Android 虚拟屏后台刷秘密商店运行截图" src="./docs/images/preview-android.jpg" width="320" />
  <br />
  <sub>Android 免 Root 后台虚拟屏运行效果：实时小窗画面与秘密商店刷取进度日志</sub>
</p>

---

## 功能一览

| 任务 | 说明 |
| --- | --- |
| **开启游戏** | 自动启动游戏并关闭登录公告、活动宣传、签到与友情点等弹窗，直至稳定进入大厅 |
| **预约定时重启** | 预约 24 小时制重启时间（默认 `03:00`）后立即放行后续任务；后续打铁、刷店等长任务运行到该时间将自动重启游戏回大厅并继续挂机 |
| **秘密商店** | 可多选圣约书签、神秘奖牌和友情点数，默认全选，全部取消时直接结束。支持 85 级红装停刷（默认关闭）与 0 刷仅扫描当前货架。电脑版约 3 秒/刷，手机版约 5 秒/刷 |
| **日常一键收菜** | 免费召唤（仅领免费单抽，严防误触付费）、成就领取、邮箱领取（仅批量领可领邮件）、宠物领养、每日商店体力兑换、迷宫商店 |
| **圣域** | 精灵之森自动收获 |
| **骑士团日常** | 自动签到、资源支援、每周任务与世界首领 |
| **竞技场 NPC 对战** | 自动清理普通竞技场 NPC 对战（含免费购旗上限保护），支持周一结算奖励自动二选一 |
| **阿蒂娜的铁匠之路** | 限时活动持续挂机（需已解锁自动锻造，手动停止）：自动升级能力、出售装备、FEVER 开启、右上角任务领取与级别突破挑战 |

---

### 秘密商店停刷与续跑

开启红装停刷后，货架出现 1,400,000 标价就会停在商店，即使该行已售罄。请自行决定是否购买，手动刷新掉这批商品后再启动。

购买时核对商品、价格和金币币种，不读取金币余额。游戏提示金币不足时停止任务。

遇到持续断网、卡死或货架定位失败时，脚本会先在店内恢复。控制器支持启停游戏时，可反复重启游戏并重新登录，直到恢复或手动停止。连续失败时额外等待 0、10、30、60 秒，之后每次等待 60 秒。进程退出后需重新启动任务。

续跑请使用同一设备和账号。脚本会重新扫描当前货架，采用最新购买选项和刷新目标。目标是包含已用次数的总数，设为 0 只扫描当前货架。无法核实的历史购买可能少计；无法确定是否扣石的刷新会预留一次预算，单独显示，实际刷新可能少一次。正常手动停止结束任务，未决操作和中断恢复时的进度会保留。

请勿在续跑前切换账号或手动消费。写入失败时会暂停交易并重试。遇到疑似异常扣石、设备冲突或主备记录均损坏时，请先核实消费和剩余次数。确定要放弃旧进度时，关闭任务，将提示路径下对应的 `config/secret_shop/*.json` 和同名 `.bak` 一起移出，再按剩余次数启动。

## 下载与使用

- **版本选择**：日常使用请下载带 `Latest` 标签的**正式版**；如需体验新功能预发布版本，可按需选择带 `Pre-release` 标签的**测试版**。
- **下载地址**：[GitHub Releases](https://github.com/Kirep-06/E7M/releases) ｜ [Mirror酱](https://mirrorchyan.com/zh/projects?rid=E7M&source=e7m_readme)（高速下载 / 软件内热更新，通过此链接开通 CDK 可直接支持作者持续维护）
- **手机端（Android）**：下载 `E7M-android-*.apk`，配合 Shizuku 后台虚拟屏运行 → [查看手机版图文教程](./docs/tutorial-android.md)
- **电脑端（Windows）**：下载 `E7M-Portable-Windows_x64-*.zip` 解压运行 `MFAAvalonia.exe` → [查看电脑版图文教程](./docs/tutorial-windows.md)

### 使用前确认

1. 在软件内选择对应的**区服资源包**：亚服、国际服、欧服、韩服、日服等外服默认选择「亚服（简体中文）」（华为应用市场海外端选择「亚服 华为端（简体中文）」），国服对应选择「国服」或「国服 B 站」。
2. 将游戏内语言设置为**简体中文**，并在游戏大厅**关闭大厅观赏模式**。
3. 电脑端请将模拟器分辨率设为 `1920×1080`（16:9 横屏）；手机端请先完成 Shizuku 配对与授权。

> **隐私与统计说明**：程序启动时每日至多上报一次匿名统计（随机生成的本地 UUID、平台类型与版本号，不采集游戏账号、硬件信息或 IP），仅用于统计活跃人数与版本分布；设置环境变量 `E7M_NO_TELEMETRY=1` 即可关闭。

---

## TODO

- [ ] **竞技场玩家对战**：普通竞技场 PVP 自动挑战
- [ ] **副本连刷**：讨伐、精灵祭坛、异界之隙
- [ ] **更多语言支持**：繁体中文 / 英文等非简体中文界面适配

---

## 反馈与交流

- **QQ 交流群**：`1076889910`
- **问题反馈**：[GitHub Issues](https://github.com/Kirep-06/E7M/issues)（提交异常时请尽量附上运行日志与问题界面截图，便于快速定位）

---

## 致谢与许可说明

- 核心驱动：[MaaFramework](https://github.com/MaaXYZ/MaaFramework)（LGPL-3.0）
- 电脑端界面：[MFAAvalonia](https://github.com/SweetSmellFox/MFAAvalonia)（GPL-3.0）
- 手机端壳体：[MaaFwApp](https://github.com/Aliothmoon/MaaFwApp)（AGPL-3.0）
- 本项目免费提供给玩家个人使用，核心自动化模块以预编译二进制形式随发行包提供；所使用的第三方开源组件及全部本地修改补丁详见 [THIRD_PARTY_LICENSES.md](./THIRD_PARTY_LICENSES.md)。
