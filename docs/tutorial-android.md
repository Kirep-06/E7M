# E7M 手机版图文教程（Android）

切换：[电脑版图文教程](./tutorial-windows.md) · [返回首页](../README.md)

---

## 1. 安装软件与启动 Shizuku

1. 前往 [GitHub Releases](https://github.com/Kirep-06/E7M/releases) 或 [Mirror酱](https://mirrorchyan.com/zh/projects?rid=E7M)（高速下载，通过此链接开通 CDK 可支持作者持续维护）下载并安装 `E7M-android-v*.apk`，同时安装 **Shizuku**（已装可跳过）

   <img alt="安装 Shizuku" src="./tutorial/images/android-01-shizuku-install.jpg" width="260" />

2. 打开 Shizuku，点击 **配对**

   <img alt="Shizuku 配对" src="./tutorial/images/android-02-shizuku-pair-start.jpg" width="260" />

3. 进入手机 **开发者选项**，开启 **无线调试**

   <img alt="开启无线调试" src="./tutorial/images/android-03-wireless-debug.jpg" width="260" />

4. 选择 **使用配对码配对** 并输入配对码（**必须连接 Wi-Fi**，完成后可切回流量；**重启手机后需重新配对启动**）

   <img alt="选择配对码配对" src="./tutorial/images/android-04-pair-code.jpg" width="240" /> <img alt="输入配对码" src="./tutorial/images/android-05-pair-input.jpg" width="240" />

5. 配对完成后返回 Shizuku，点击 **启动**

   <img alt="启动 Shizuku" src="./tutorial/images/android-02-shizuku-pair-start.jpg" width="260" />

---

## 2. 授权与运行

1. 打开 E7M，允许 **Shizuku 授权**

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

> **息屏运行提示**：锁屏状态下跑定时需先配置 **唤醒解锁**，并在系统电池设置中将 **E7M** 和 **Shizuku** 设为 **后台无限制**。
>
> **快捷导入**：也可直接下载并在软件内导入现成配置 [E7M-secret-shop-hourly-config.json](./tutorial/files/E7M-secret-shop-hourly-config.json)（点开后点击右上角下载图标保存）。
