# E7M 电脑版图文教程（Windows）

切换：[手机版图文教程](./tutorial-android.md) · [返回首页](../README.md)

---

## 1. 准备模拟器

下载并安装 MuMu 模拟器：<https://mumu.163.com/>

1. **新建设备**

   <img alt="MuMu 新建设备" src="./tutorial/images/pc-01-mumu-new-device.png" width="640" />

2. **打开设备设置**

   <img alt="打开设备设置" src="./tutorial/images/pc-02-mumu-settings.png" width="640" />

3. **设置分辨率**：`设备设置` → `显示`，分辨率设为 **`1920×1080`**

   <img alt="设置分辨率 1920x1080" src="./tutorial/images/pc-03-mumu-resolution.png" width="640" />

4. **开启 ADB**：`设备设置` → `开发者选项` → `ADB 调试`，选择 **开启本地连接**

   <img alt="开启本地 ADB 连接" src="./tutorial/images/pc-04-mumu-adb.png" width="640" />

---

## 2. 下载与运行

1. 前往 [GitHub Releases](https://github.com/Kirep-06/E7M/releases) 或 [Mirror酱](https://mirrorchyan.com/zh/projects?rid=E7M&source=e7m_doc_win)（高速下载，通过此链接开通 CDK 可支持作者持续维护）下载 `E7M-Portable-Windows_x64-v*.zip` 并解压（建议纯英文路径）

   <img alt="解压压缩包" src="./tutorial/images/pc-05-extract-zip.png" width="640" />

2. 双击 **`MFAAvalonia.exe`** 启动

   <img alt="启动 MFAAvalonia.exe" src="./tutorial/images/pc-06-launch-exe.png" width="640" />

3. 按[游戏客户端对照表](../README.md)选择对应的 **区服资源包** 和 **MuMu 控制器**

   <img alt="选择区服和控制器" src="./tutorial/images/pc-07-select-server-adb.png" width="640" />

4. 勾选需要的任务，点击开始运行

   <img alt="勾选并运行任务" src="./tutorial/images/pc-08-select-tasks.png" width="640" />

> **「开启游戏」说明**：自动启动游戏并进到大厅后停止。游戏已在主页大厅时可跳过。

---

## 3. 每小时定时查秘密商店

MFA 暂不支持按小时间隔定时，可通过 Windows 计划任务实现每小时自动检查：

1. 添加 **开启游戏** 与 **秘密商店**，将秘密商店 **刷新次数设为 `0`**（不消耗天空石，仅查看当前商品）

   <img alt="电脑版设置刷新次数为 0" src="./tutorial/images/pc-09-shop-refresh-zero.png" width="640" />

2. 在 **启动设置** 中配置软件启动后自动运行及结束后操作

   <img alt="配置启动设置" src="./tutorial/images/pc-10-startup-settings.png" width="640" />

3. 下载并运行 [setup_mfa_hourly.bat](./tutorial/files/setup_mfa_hourly.bat)（点开后点击右上角下载图标保存），在弹窗中选择 **`MFAAvalonia.exe`**（若模拟器以管理员运行，请右键脚本以管理员身份运行）

   <img alt="运行脚本选择 MFAAvalonia.exe" src="./tutorial/images/pc-11-hourly-bat.png" width="640" />

4. **取消定时**：下载并运行 [remove_mfa_hourly.bat](./tutorial/files/remove_mfa_hourly.bat) 即可卸载计划任务
