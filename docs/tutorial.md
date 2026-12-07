# E7M 图文使用教程

快速跳转：[手机版（Android）](#一手机版android) · [电脑版（Windows）](#二电脑版windows)

---

## 一、手机版（Android）

### 1. 安装软件与启动 Shizuku

1. 前往 [Releases](https://github.com/Kirep-06/E7M/releases) 下载并安装 `E7M-android-v*.apk`，同时安装 **Shizuku**（已装可跳过）

   <img alt="安装 Shizuku" src="./tutorial/images/android-01-shizuku-install.jpg" width="260" />

2. 打开 Shizuku，点击 **配对**

   <img alt="Shizuku 配对" src="./tutorial/images/android-02-shizuku-pair-start.jpg" width="260" />

3. 进入手机 **开发者选项**，开启 **无线调试**

   <img alt="开启无线调试" src="./tutorial/images/android-03-wireless-debug.jpg" width="260" />

4. 选择 **使用配对码配对** 并输入配对码（**必须连接 Wi-Fi**，完成后可切回流量；**重启手机后需重新配对启动**）

   <img alt="选择配对码配对" src="./tutorial/images/android-04-pair-code.jpg" width="240" /> <img alt="输入配对码" src="./tutorial/images/android-05-pair-input.jpg" width="240" />

5. 配对完成后返回 Shizuku，点击 **启动**

   <img alt="启动 Shizuku" src="./tutorial/images/android-02-shizuku-pair-start.jpg" width="260" />

### 2. 授权与运行

1. 打开 E7M，允许 **Shizuku 授权**

   <img alt="允许 Shizuku 授权" src="./tutorial/images/android-06-shizuku-allow.jpg" width="260" />

2. 进入 **配置 → 新建空配置**，再点击 **添加任务**（**第一条必须是「开启游戏」**），配置完成后开始运行即可

   <img alt="新建空配置" src="./tutorial/images/android-07-new-config.png" width="240" /> <img alt="添加任务" src="./tutorial/images/android-08-add-task.png" width="240" />

### 3. 每小时定时查秘密商店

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

---

## 二、电脑版（Windows）

### 1. 准备模拟器

下载并安装 MuMu 模拟器：<https://mumu.163.com/>

1. **新建设备**

   <img alt="MuMu 新建设备" src="./tutorial/images/pc-01-mumu-new-device.png" width="640" />

2. **打开设备设置**

   <img alt="打开设备设置" src="./tutorial/images/pc-02-mumu-settings.png" width="640" />

3. **设置分辨率**：`设备设置` → `显示`，分辨率设为 **`1920×1080`**

   <img alt="设置分辨率 1920x1080" src="./tutorial/images/pc-03-mumu-resolution.png" width="640" />

4. **开启 ADB**：`设备设置` → `开发者选项` → `ADB 调试`，选择 **开启本地连接**

   <img alt="开启本地 ADB 连接" src="./tutorial/images/pc-04-mumu-adb.png" width="640" />

### 2. 下载与运行

1. 前往 [Releases](https://github.com/Kirep-06/E7M/releases) 下载 `E7M-Portable-Windows_x64-v*.zip` 并解压（建议纯英文路径）

   <img alt="解压压缩包" src="./tutorial/images/pc-05-extract-zip.png" width="640" />

2. 双击 **`MFAAvalonia.exe`** 启动

   <img alt="启动 MFAAvalonia.exe" src="./tutorial/images/pc-06-launch-exe.png" width="640" />

3. 选择对应 **区服** 和 **MuMu 控制器**

   <img alt="选择区服和控制器" src="./tutorial/images/pc-07-select-server-adb.png" width="640" />

4. 勾选需要的任务，点击开始运行

   <img alt="勾选并运行任务" src="./tutorial/images/pc-08-select-tasks.png" width="640" />

> **「开启游戏」说明**：自动启动游戏并进到大厅后停止。游戏已在主页大厅时可跳过。

### 3. 每小时定时查秘密商店

MFA 暂不支持按小时间隔定时，可通过 Windows 计划任务实现每小时自动检查：

1. 添加 **开启游戏** 与 **秘密商店**，将秘密商店 **刷新次数设为 `0`**（不消耗天空石，仅查看当前商品）

   <img alt="电脑版设置刷新次数为 0" src="./tutorial/images/pc-09-shop-refresh-zero.png" width="640" />

2. 在 **启动设置** 中配置软件启动后自动运行及结束后操作

   <img alt="配置启动设置" src="./tutorial/images/pc-10-startup-settings.png" width="640" />

3. 下载并运行 [setup_mfa_hourly.bat](./tutorial/files/setup_mfa_hourly.bat)（点开后点击右上角下载图标保存），在弹窗中选择 **`MFAAvalonia.exe`**（若模拟器以管理员运行，请右键脚本以管理员身份运行）

   <img alt="运行脚本选择 MFAAvalonia.exe" src="./tutorial/images/pc-11-hourly-bat.png" width="640" />

4. **取消定时**：下载并运行 [remove_mfa_hourly.bat](./tutorial/files/remove_mfa_hourly.bat) 即可卸载计划任务
