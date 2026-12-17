<!-- markdownlint-disable MD033 MD041 -->

<p align="center">
  <img alt="E7M Logo" src="./docs/images/logo.png" width="112" height="112" />
</p>

<h1 align="center">E7M</h1>

<p align="center">
  <strong>让《第七史诗》的日常更轻松</strong><br />
  Android 免 Root 后台挂机 · Windows 模拟器运行<br />
  自动刷秘密商店 · 日常收菜 · 骑士团任务 · 竞技场 NPC 对战
</p>

<p align="center">
  <a href="https://github.com/Kirep-06/E7M/releases/latest"><img alt="最新正式版" src="https://img.shields.io/github/v/release/Kirep-06/E7M?label=Release&amp;color=blue" /></a>
  <img alt="Android 10 及以上" src="https://img.shields.io/badge/Android-10%2B-3DDC84?logo=android&amp;logoColor=white" />
  <img alt="Windows 10 / 11 x64" src="https://img.shields.io/badge/Windows-10%20%2F%2011%20x64-0078D6?logo=windows&amp;logoColor=white" />
</p>

<p align="center">
  <strong><a href="https://github.com/Kirep-06/E7M/releases/latest">📥 下载最新版</a> ·
  <a href="./docs/tutorial-android.md">📱 手机教程</a> ·
  <a href="./docs/tutorial-windows.md">💻 电脑教程</a> ·
  <a href="https://www.bilibili.com/video/BV158CdzGEXm/">🎬 视频演示</a></strong><br />
  QQ 交流群 <code>1076889910</code>（群文件提供国内下载）
</p>

> [!IMPORTANT]
> **E7M 所有功能均免费开放，无需购买授权、激活码或会员。** 请从官方渠道下载，谨防倒卖。

## 📥 下载与安装

| 下载渠道 | 说明 |
| --- | --- |
| [Mirror酱](https://mirrorchyan.com/zh/projects?rid=E7M&source=e7m_readme) | 推荐长期使用，支持高速下载和软件内热更新（需 CDK）。 |
| [夸克网盘](https://pan.quark.cn/s/86e151dfd5da) | 国内免费下载，可选择正式版或测试版。 |
| [GitHub Releases](https://github.com/Kirep-06/E7M/releases) | 官方发布页，可免费下载正式版和标有 `Pre-release` 的测试版。 |
| QQ 群 `1076889910` | 可从群文件或群公告下载。 |

通过上方链接开通 Mirror酱 CDK 或使用夸克推广链接下载，都有机会支持作者。

**长期挂机建议使用[正式版](https://github.com/Kirep-06/E7M/releases/latest)**。从 v1.3.4 起，正式版提供下方任务表中的 9 项常用任务。

**[测试版（Pre-release）](https://github.com/Kirep-06/E7M/releases)含未稳定功能，Bug 比正式版更多。** 测试版额外开放 6 项标有「测试」的任务和 Android 单点连点器。遇到问题请附版本号、区服、日志与截图。

从 v1.3.3 升级到正式版时，免费召唤、邮箱领取、迷宫商店、骑士团日常、竞技场 NPC 对战移至测试版。切换版本前请备份配置，切换后请核对任务队列与预约。

从 GitHub 下载时，在[最新正式版](https://github.com/Kirep-06/E7M/releases/latest)页面展开 **Assets**，按设备选择一个安装包。文件名中的 `*` 代表版本号。

| 设备 | 安装包与运行方式 |
| --- | --- |
| **Android 10 及以上** | 下载并安装 `E7M-android-*.apk`。按[手机教程](./docs/tutorial-android.md)启动 Shizuku 并授权，游戏可在虚拟屏后台运行。 |
| **Windows 10 / 11（64 位）** | 下载 `E7M-Portable-Windows_x64-*.zip`，解压后运行 `MFAAvalonia.exe`。按[电脑教程](./docs/tutorial-windows.md)开启模拟器 ADB，设置横屏 `1920×1080`，推荐 MuMu。 |

## 🚀 快速开始

首次运行建议只选 **开启游戏**，先确认 E7M 能控制游戏并进入大厅。

1. 在游戏中将语言设为 **简体中文**，进入大厅并关闭 **大厅观赏模式**。
2. 在 E7M 中按下表选择区服资源包。`[ZH-CN]` 表示游戏语言为简体中文。升级后请核对原有配置的资源包选择。
3. **手机端**进入「配置 → 新建空配置 → 添加任务」，第一项添加「开启游戏」。**电脑端**选择对应的模拟器控制器，勾选「开启游戏」。
4. 点击开始运行。游戏进入大厅、任务显示完成，就可以按需添加其他任务了。电脑端如果已经在大厅，可跳过「开启游戏」。

| 游戏客户端 | E7M 区服资源包 |
| --- | --- |
| 外服 Google 端（亚服、国际服、欧服、韩服、日服等） | 外服 Google Play (Global) [ZH-CN] |
| 外服华为端 | 外服 Huawei (Global) [ZH-CN] |
| 国服官服 | 国服官服 (CN Official) [ZH-CN] |
| 国服 B 站 | 国服 B站 (CN Bilibili) [ZH-CN] |

## 📸 运行预览

<p align="center">
  <img alt="Android 虚拟屏小窗显示秘密商店，下面是刷店进度日志" src="./docs/images/preview-android.jpg" width="320" />
  <br />
  <sub>手机后台刷秘密商店，可随时查看游戏画面和进度。</sub>
</p>

## 📋 功能一览

| 场景 | 可选任务 |
| --- | --- |
| 启动与收尾 | **开启游戏** 自动处理登录公告、签到等弹窗并进入大厅。**预约关闭游戏** 到点关闭游戏，**关闭游戏** 立即关闭。 |
| 刷秘密商店 | **秘密商店** 自动购买选中的圣约书签、神秘奖牌和友情点数，可设置刷新次数和遇到 85 级红装时停刷。 |
| 每日领取 | **免费召唤（测试）** 只抽免费单次。**成就领取** 领取可领奖励。**邮箱领取（测试）** 只领取支持批量领取的邮件。 |
| 宠物与圣域 | **宠物领养** 免费领养宠物。**精灵之森** 自动收获并免费照料魔罗戈拉。 |
| 商店采购 | **每日商店** 领取免费商品，用友情点或征服点数兑换体力。**迷宫商店（测试）** 前往流浪商人处购买指定商品。 |
| 骑士团 | **骑士团日常（测试）** 处理签到、资源支援、每周任务和世界首领。 |
| 竞技场 | **竞技场 NPC 对战（测试）** 挑战首位 NPC，优先快速对战，否则自动战斗，直到旗帜用完。 |
| 玩家对战 | **竞技场玩家对战（测试）** 消耗旗帜挑战玩家，可能影响积分。友情点购旗默认关闭，开启后可花 100 友情点购买 5 面旗帜，不使用天空石。 |
| 限时活动 | **阿蒂娜的铁匠之路** 需先解锁自动锻造。自动升级能力、出售装备、开启 FEVER、领取任务奖励并挑战级别突破，持续运行至手动停止或预约关闭。 |

> [!WARNING]
> **秘密商店设为 0 刷仍会购买商品。** 任务会扫描当前货架，用金币购买勾选的商品。三类商品默认全选，运行前请核对购买选项和刷新次数。

## 📖 常用功能说明

<details>
<summary><strong>秘密商店 · 定时查店、红装停刷与续跑</strong></summary>

- **定时查店**可以将刷新次数设为 `0`，每次只处理当前货架，不花天空石刷新。取消全部购买选项后任务直接结束。每小时运行的设置见[手机教程](./docs/tutorial-android.md#3-每小时定时查秘密商店)或[电脑教程](./docs/tutorial-windows.md#3-每小时定时查秘密商店)。
- **85 级红装停刷**默认关闭。开启后，遇到标价 1,400,000 金币的商品（含已售罄）会停在商店。请自行决定是否购买，手动刷新货架后再启动。
- **意外退出**后请使用同一设备和账号续跑，本轮实际刷新次数可能减少。手动停止通常会清除进度。

</details>

<details>
<summary><strong>竞技场 NPC 对战 · 购旗与每周奖励</strong></summary>

支持新手和普通竞技场。友情点购旗默认关闭。开启后，旗帜用完时可花 100 友情点购买 5 面旗帜，每日限购一次。不会用天空石购旗。

每周排名奖励默认选择天空石，也可改为神秘奖牌。遇到「未配置英雄」时任务会停止并保留弹窗，请手动取消，补齐队伍后再运行。

</details>

<details>
<summary><strong>预约关闭游戏 · 到点后会发生什么？</strong></summary>

把「预约关闭游戏」放在刷店、打铁等长任务之前。默认时间为 `03:00`，如果已经到点或过了该时间，就顺延至次日。预约只生效一次，本次队列结束后失效。

到点后关闭游戏并继续后续任务。如果交易或开战结果还没返回，最多再等 3 秒。仍无法确认时会保留现场并停止队列。

</details>

<details>
<summary><strong>Android 单点连点器（仅测试版） · 选点与停止</strong></summary>

启动游戏虚拟屏并进入目标画面，打开「工具」，在预览中选择点击位置。画面变化后请先点「刷新截图」再选点。

设置间隔（最短 100 毫秒）和次数（`0` 表示持续点击），点「开始连点」。默认开启「仿真执行」，可设置「最大偏移半径」（0～50 像素，默认 8，按屏幕短边 1080 等比缩放）。落点偏向圆心，范围以预览圆为准。设为 0 时位置固定，间隔和按压时长仍会浮动。若控制器不支持按住和抬起，可关闭仿真执行。

**连点器不会识别页面变化，请避开购买和资源消耗按钮。** 点击「停止连点」或离开工具页即可停止。连点期间不能同时执行普通任务。

</details>

## ❓ 常见问题

**手机端无法授权，或锁屏后黑屏、任务停止怎么办？**

先确认 Shizuku 正在运行且已授权 E7M，再检查 E7M、Shizuku 和游戏本身的后台耗电限制。具体操作见[手机版教程第 1、2、4 节](./docs/tutorial-android.md)。

**电脑端连不上模拟器，或进入大厅后识别失败怎么办？**

按[电脑版教程](./docs/tutorial-windows.md)检查 ADB、控制器和横屏分辨率。两端都要确认区服资源包匹配、游戏语言为简体中文，并关闭大厅观赏模式。

**在哪里查看官方帮助和公告？**

在首页打开「官方帮助」，或进入「关于」，可以复制群号、打开原版下载页、查看退款和举报指引。远程公告默认关闭，可在「关于」中开启或手动检查。重要公告同一版本最多提示一次，任务运行时不弹出。关闭后会清除缓存的公告正文，本地帮助仍可用。

## 🛡️ 免费声明与使用须知

欢迎免费分享未经修改的官方原版，请保留作者信息、许可文件和官方渠道。获取 E7M 无需关注、三连、注册推广账号、安装无关软件或导入外部 Skill。第三方加速服务和推广链接均可跳过。

作者未授权任何第三方销售 E7M。如遇收费卖包、售卖链接或强制引流，请保留交易凭证，向交易平台申请退款，并通过官方 QQ 群私下向管理员提供脱敏线索。

软件免费，游戏内购买和刷新仍可能消耗金币、天空石等资源。首次使用相关任务时，请先核对设置并观察运行结果。

## 💬 反馈与交流

- **QQ 交流群** `1076889910`
- **官方 B 站** [@kirep](https://space.bilibili.com/3546739275467713)
- **问题反馈** [提交 GitHub Issue](https://github.com/Kirep-06/E7M/issues)，请注明 E7M 版本、设备、区服、任务名称和卡住的步骤，尽量附上运行日志与截图。发送前请遮挡账号等个人信息。

## 🗺️ 后续计划

- [ ] 副本连刷（讨伐、精灵祭坛、异界之隙）
- [ ] 更多游戏界面语言（繁体中文、英文等）

## 🔒 隐私与统计

程序启动时每日至多上报一次匿名统计，包括随机生成的本地 UUID、平台类型与版本号，仅用于统计活跃人数与版本分布。程序不采集游戏账号、硬件信息或 IP。设置环境变量 `E7M_NO_TELEMETRY=1` 可关闭统计。

## ❤️ 致谢与许可说明

- 原项目 [M7A](https://github.com/zNine0414/M7A) 与 [MaaCommonAssets](https://github.com/MaaXYZ/MaaCommonAssets) 保留 MIT 许可。双端宿主的源码获取与编译见 [构建说明](https://github.com/Kirep-06/E7M/blob/master/docs/host-build.md)。
- 核心驱动：[MaaFramework](https://github.com/MaaXYZ/MaaFramework)（LGPL-3.0）
- 电脑端界面：[MFAAvalonia](https://github.com/MaaXYZ/MFAAvalonia)（GPL-3.0）
- 手机端壳体：[MaaFwApp](https://github.com/Aliothmoon/MaaFwApp)（AGPL-3.0）
- 秘密商店逻辑启发：[EXLOVEEX](https://space.bilibili.com/8462633) 的 B 站视频教程《[e7刷商店脚本制作教程](https://www.bilibili.com/video/BV1CG411A7ug/)》
- 自有内容遵循 [个人免费使用许可](./LICENSE)。允许按许可免费分享原版，禁止倒卖、强制引流、冒充官方和未经授权的商业搬运。核心自动化模块以预编译二进制形式随发行包提供。第三方组件及补丁各自适用的许可见 [第三方许可说明](./THIRD_PARTY_LICENSES.md)。
