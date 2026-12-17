# E7M 手机版图文教程（Android）

切换：[电脑版图文教程](./tutorial-windows.md) · [返回首页](../README.md)

---

## 1. 安装软件与启动 Shizuku

1. 前往 [GitHub Releases](https://github.com/Kirep-06/E7M/releases) 或 [Mirror酱](https://mirrorchyan.com/zh/projects?rid=E7M&source=e7m_doc_android)（高速下载，通过此链接开通 CDK 可支持作者持续维护）下载并安装 `E7M-android-v*.apk`，同时安装 **最新版 Shizuku**（已装可跳过）：
   - **Shizuku 下载**：[官方下载页](https://shizuku.rikka.app/zh-hans/download/) · [官方 GitHub Releases](https://github.com/RikkaApps/Shizuku/releases)（下载 `.apk` 安装）
   - **Android 15/16 若官方版启动超时**：改用社区兼容版 [thedjchi/Shizuku Releases](https://github.com/thedjchi/Shizuku/releases)

   <img alt="安装 Shizuku" src="./tutorial/images/android-01-shizuku-install.jpg" width="260" />

2. **提前开启 Shizuku 基础权限**（长按 Shizuku 图标 → **应用信息**，仅需设置一次）：
   - **通知管理**：允许通知（配对时需在通知栏输入 6 位配对码）
   - **自启动**：开启（小米/红米等机型未开会导致启动时卡在 `Waiting for service...`）
   - **省电策略 / 电池**：设为 **无限制**（vivo/iQOO 设为 **允许后台高耗电**）

3. 打开 Shizuku，点击 **配对**

   <img alt="Shizuku 配对" src="./tutorial/images/android-02-shizuku-pair-start.jpg" width="260" />

4. 进入手机 **开发者选项**，开启 **无线调试**，并按手机品牌补开对应开关（从「设置」进入下表路径，连续点指定版本项 7 次并输入锁屏密码即可开启开发者选项；不同系统版本的菜单名可能略有差异）：

   | 品牌 | 连点哪一项 | 开发者选项入口 | 调试与后台设置 |
   | --- | --- | --- | --- |
   | 小米 / 红米 | 我的设备 → 全部参数与信息 → OS 版本或 MIUI 版本 | 更多设置 → 开发者选项 | 打开 **USB 调试** 与 **USB 调试（安全设置）**（可能需插 SIM 卡并登录小米账号）；保持 **启用系统优化 / MIUI 优化** 开启，改完后**关闭再重开无线调试（或重启手机）**。无线调试自动关闭时检查 WLAN 助理或智能选网。 |
   | OPPO / 一加 / 真我 | 关于本机 → 版本信息 → 版本号 | 系统与更新 / 其他设置 → 开发者选项 | 先关个人热点；开启 **禁止权限监控**（若名称为「权限监控」则关闭）。部分一加、真我机型需临时切英文系统打开 `Disable system optimisation` 后切回中文。 |
   | vivo / iQOO | 系统管理与升级 / 系统管理 → 关于手机 → 版本信息 → 软件版本号 | 系统管理 → 开发者选项 | 开启 **允许通过 USB 调试修改权限或模拟点击**（部分机型叫 **USB 调试（安全设置）** 或 **USB 模拟点击**）；在应用管理中允许 Shizuku 自启动与后台高耗电。 |
   | 华为 / 荣耀 | 关于手机 → 版本号 | 系统和更新 / 系统与更新 → 开发人员选项 / 开发者选项 | 开启 **仅充电模式下允许 ADB 调试**（防拔线或切网后掉线）；在手机管家 → 应用启动管理中手动允许 Shizuku 自启动、关联启动和后台活动。无无线调试入口时用电脑和数据线启动。HarmonyOS NEXT 不适用。 |

   <img alt="开启无线调试" src="./tutorial/images/android-03-wireless-debug.jpg" width="260" />

5. 选择 **使用配对码配对** 并在通知栏输入 6 位配对码（**必须连接 Wi-Fi**，完成后可切回流量；**重启手机后只需重新打开无线调试并回 Shizuku 点启动**，仅配对失效时才需重新配对）

   <img alt="选择配对码配对" src="./tutorial/images/android-04-pair-code.jpg" width="240" /> <img alt="输入配对码" src="./tutorial/images/android-05-pair-input.jpg" width="240" />

6. 配对完成后返回 Shizuku，点击 **启动**，确认首页顶部显示 **「Shizuku 正在运行」**

   <img alt="启动 Shizuku" src="./tutorial/images/android-02-shizuku-pair-start.jpg" width="260" />

> **常见问题排查**：
> - **卡在 `Waiting for service...` 或 1 分钟后报 `Failed to receive binder within 1 minute`**：先点左上角 `×` 退回主页看是否已显示「Shizuku 正在运行」；若未运行，确认已开启 Shizuku 的 **自启动** 与 **省电无限制 / 允许后台高耗电**，**拔掉数据线** 后将 Shizuku 从后台划掉，在开发者选项里 **关闭再重新打开无线调试** 后重新点启动；如仍超时，请更新到最新版 Shizuku。
> - **提示 `Shizuku: adb 权限受限`**（常见于小米/红米）：确认 **USB 调试（安全设置）** 已开启且未关闭 **启用系统优化 / MIUI 优化**，改完后**重开关一次无线调试或重启手机**再启动。

---

## 2. 授权与运行

1. 打开 E7M，允许 **Shizuku 授权**（若没收到弹窗或 Shizuku 权限一直转圈：先确认 Shizuku 首页顶部已显示 **「Shizuku 正在运行」**；若已运行仍无弹窗，可直接进 **Shizuku → 已授权应用** 手动开启 **E7M**，再回 E7M 点 **重新加载服务**）

   <img alt="允许 Shizuku 授权" src="./tutorial/images/android-06-shizuku-allow.jpg" width="260" />

2. 进入 **配置 → 新建空配置**，再点击 **添加任务**（**第一条必须是「开启游戏」**），配置完成后开始运行即可

   <img alt="新建空配置" src="./tutorial/images/android-07-new-config.png" width="240" /> <img alt="添加任务" src="./tutorial/images/android-08-add-task.png" width="240" />

---

## 3. 每小时定时查秘密商店

1. 新建配置，添加 **开启游戏** 与 **秘密商店**，将秘密商店 **刷新次数设为 `0`**（不消耗天空石，仅查当前商品）

   <img alt="新建秘密商店定时配置" src="./tutorial/images/android-09-shop-config.jpg" width="240" /> <img alt="设置刷新次数为 0" src="./tutorial/images/android-10-shop-refresh-zero.jpg" width="240" />

2. 进入 **定时任务** 新建规则：**运行配置** 选择刚建的 0 刷配置，**触发方式** 选 `固定间隔` → `1 小时`

   <img alt="添加定时任务" src="./tutorial/images/android-11-schedule-add.png" width="240" /> <img alt="配置固定间隔 1 小时" src="./tutorial/images/android-12-schedule-rule.png" width="240" />

3. **高级选项推荐**：
   - **触发时**：关闭 `强制启动`（避免打断当前任务）
   - **运行期间**：默认关闭即可
   - **结束后**：开启 `自动熄屏`、`启动时已亮屏则不熄屏`、`关闭目标应用`（追求更省电可再开 `收起应用`）

   <img alt="定时任务配置完成" src="./tutorial/images/android-13-schedule-finish.jpg" width="260" />

> **息屏与后台保活提示**：长时挂机或锁屏跑定时任务时，建议在 E7M 首页「权限管理」中开启 **电源管理白名单** 与 **通知权限**，在系统多任务界面 **锁定 E7M 与 Shizuku**，并将 **E7M、Shizuku 与《第七史诗》游戏本体**三者的电池均设为 **后台无限制**；锁屏运行定时任务还需先配置 **唤醒解锁**。
>
> **快捷导入**：也可直接下载并在软件内导入现成配置 [E7M-secret-shop-hourly-config.json](./tutorial/files/E7M-secret-shop-hourly-config.json)（点开后点击右上角下载图标保存）。示例默认使用外服 Google Play，导入后请按[游戏客户端对照表](../README.md)核对区服资源包。

---

## 4. 锁屏后自动停止 / 虚拟屏黑屏排查

部分机型在锁屏几分钟后会自动冻结或强杀后台高耗电进程（包括虚拟屏里的游戏主进程），导致任务自己停止或黑屏。遇到该情况请按顺序检查：

1. **三方电池均设为无限制（不要漏掉游戏本体）**：同时为 **E7M**、**Shizuku**、**《第七史诗》** 开启后台保活，各品牌常见入口如下：
   - **小米 / 红米**：应用信息 → 省电策略设为 **无限制**，并开启 **自启动**
   - **vivo / iQOO**：应用信息 → 耗电管理设为 **允许后台高耗电**，并开启 **自启动**
   - **华为 / 荣耀**：应用启动管理 → 关闭「自动管理」，手动打开 **允许自启动 / 允许关联启动 / 允许后台活动**
   - **OPPO / 一加 / 真我**：应用信息 → 耗电管理开启 **允许完全后台行为**，并开启 **自启动**
2. **E7M 权限与多任务加锁**：在 E7M 首页「权限管理」中开启 **电源管理白名单（忽略电池优化）** 与 **通知权限**；在系统最近任务界面 **锁定 E7M 与 Shizuku**，防止被一键清理或系统回收。
3. **关闭系统的锁屏清理**：在手机管家或电池设置中，关闭「锁屏后自动清理内存」「睡眠待机优化」「智能冻结高耗电应用」等选项，或将上述三个应用加入白名单。
4. **定时任务锁屏设置**：在定时任务中配置 **唤醒解锁**；高级选项里「运行期间」保持关闭，仅在「结束后」开启 `自动熄屏`。
