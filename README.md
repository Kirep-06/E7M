<!-- markdownlint-disable MD033 MD041 -->

<p align="center">
  <img alt="E7M Logo" src="./assets/logo.png" width="160" height="160" />
</p>

<h1 align="center">E7M</h1>

<p align="center">
  基于 <strong>MaaFramework v5</strong> 的《第七史诗》（Epic Seven）免费开源自动化助手<br />
  支持 <strong>Android 免 Root 后台虚拟屏挂机</strong> 与 <strong>Windows 模拟器</strong>，秘密商店电脑版约 3 秒/刷、手机版约 5 秒/刷<br />
  <sub>基于 <a href="https://github.com/zNine0414/M7A">zNine0414/M7A</a> 二次开发</sub>
</p>

<p align="center">
  <a href="#功能一览">功能一览</a> ·
  <a href="#下载与使用">下载与使用</a> ·
  <a href="./docs/tutorial-android.md">手机版教程</a> ·
  <a href="./docs/tutorial-windows.md">电脑版教程</a> ·
  <a href="#反馈与交流">反馈与交流</a> ·
  <a href="#致谢与开源许可">致谢与开源许可</a>
</p>

---

## 支持范围

| 项目 | 说明 |
| --- | --- |
| **手机端** | Android 10 及以上，配合 Shizuku 后台虚拟屏挂机，不影响前台使用 |
| **电脑端** | Windows 10 / 11（64 位）+ 支持 ADB 的安卓模拟器（推荐 MuMu `1920×1080`） |
| **区服支持** | 亚服、国服、B服（简体中文） |

---

## 功能一览

| 任务 | 说明 |
| --- | --- |
| **开启游戏** | 自动启动游戏并关闭弹窗，直至进入大厅 |
| **秘密商店** | 自动刷取圣约书签、神秘奖牌（电脑版约 3 秒/刷，手机版约 5 秒/刷），支持 85 红装停刷、金币保留、只买神秘、0 刷仅扫当前货架 |
| **竞技场 NPC 对战** | 自动清理普通竞技场 NPC 对战，支持周一结算奖励自动二选一 |
| **阿蒂娜的铁匠之路** | 限时活动持续挂机（需已解锁自动锻造，手动停止）：自动升级能力、出售装备、FEVER开启、右上角任务领取与级别突破挑战 |
| **冒险与支线连刷** | 支持后记/Episode 与当前已打开准备页连刷，可配置场次上限、补体策略与满包停机 |

---

## 下载与使用

- **下载地址**：[GitHub Releases](https://github.com/Kirep-06/E7M/releases) ｜ [Mirror酱](https://mirrorchyan.com/zh/projects?rid=E7M)（高速下载 / 软件内热更新，通过此链接开通 CDK 可直接支持作者持续维护）
- **手机端（Android）**：下载 `E7M-android-*.apk`，配合 Shizuku 后台虚拟屏运行 → [查看手机版图文教程](./docs/tutorial-android.md)
- **电脑端（Windows）**：下载 `E7M-Portable-Windows_x64-*.zip` 解压运行 `MFAAvalonia.exe` → [查看电脑版图文教程](./docs/tutorial-windows.md)
- **隐私与统计说明**：程序启动时每日至多上报一次匿名统计（随机生成的本地 UUID、平台类型与版本号，不采集游戏账号、硬件信息或 IP），用于统计活跃人数与版本分布；设置环境变量 `E7M_NO_TELEMETRY=1` 即可关闭。

---

## TODO

- [ ] **日常杂项领奖**：免费单抽、邮箱、成就、宠物日常、体力兑换与迷宫商店
- [ ] **圣域**：精灵之森自动收获
- [ ] **骑士团日常**：签到、资源支援、每周任务与世界首领
- [ ] **竞技场玩家对战**：普通竞技场 PVP 自动挑战
- [ ] **副本连刷**：讨伐、精灵祭坛、异界之隙
- [ ] **多区服完善**：国服、B服进一步适配及其他区服支持

---

## 反馈与交流

- **QQ 交流群**：`1076889910`
- **问题反馈**：[GitHub Issues](https://github.com/Kirep-06/E7M/issues)（提交异常时建议附上运行日志与问题界面截图）

---

## 致谢与开源许可

- 核心驱动：[MaaFramework](https://github.com/MaaXYZ/MaaFramework)
- 电脑端界面：[MFAAvalonia](https://github.com/SweetSmellFox/MFAAvalonia)
- 手机端壳体：[MaaFwApp](https://github.com/Aliothmoon/MaaFwApp)
- 上游项目：[zNine0414/M7A](https://github.com/zNine0414/M7A)
- 秘密商店逻辑与图标参考：[steven010116/epic7autoBookmark](https://github.com/steven010116/epic7autoBookmark)（MIT License）
- 本项目基于 [GNU AGPL-3.0](./LICENSE) 开源（上游原有代码及参考组件保留其原 MIT 许可声明）。
