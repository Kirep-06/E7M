# E7M V2 Windows 使用教程

[教程首页](./README.md) · [Android 教程](./android.md) · [第一次运行](#第一次运行) · [常见问题](./README.md#常见问题)

## 下载与升级

从 [GitHub Releases](https://github.com/Kirep-06/E7M/releases) 下载 V2 正式版中以 `-win-x64.zip` 结尾的文件，完整解压到新文件夹。

用过旧版每小时查店脚本的玩家，请先在 Windows 任务计划程序中停用 `E7M_MFA_Hourly`，避免它继续启动旧程序。

## 连接模拟器或手机

选择下面一种方式。先在目标设备上安装《第七史诗》，手动登录一次，确认能进入大厅。

### MuMu 模拟器

1. 在 MuMu 中新建设备，已有设备可跳过这一步。

    ![MuMu 新建设备窗口](https://raw.githubusercontent.com/Kirep-06/E7M/09a89121dde21819ce7935388415de7c35a612fd/docs/tutorial/images/pc-01-mumu-new-device.png)

2. 打开目标设备右侧的菜单，选择「设备设置」。

    ![MuMu 实例菜单中的设备设置](https://raw.githubusercontent.com/Kirep-06/E7M/09a89121dde21819ce7935388415de7c35a612fd/docs/tutorial/images/pc-02-mumu-settings.png)

3. 进入「开发者选项」，将「ADB 调试」设为「开启本地连接」，然后启动该设备。不同版本的设置入口可能不同。

    ![MuMu 开发者选项中的 ADB 本地连接](https://raw.githubusercontent.com/Kirep-06/E7M/09a89121dde21819ce7935388415de7c35a612fd/docs/tutorial/images/pc-04-mumu-adb.png)

### 安卓手机

在开发者选项中打开 USB 调试，用支持数据传输的 USB 线连接电脑，在手机上核对并允许这台电脑调试。

## 第一次运行

1. 双击解压目录中的 `E7M.exe`。旧版快捷方式若仍指向 `MFAAvalonia.exe`，请改为指向 `E7M.exe`。
2. 选择「安卓端」控制器，通过 ADB 连接刚才准备的设备。若列出多台设备，请核对模拟器实例或手机，避免操作其他账号。若列表为空，见[找不到设备](./README.md#windows-找不到设备怎么办)。

    > **待补图 W2** · Windows 端的「安卓端」控制器和已连接的目标设备。

3. 只勾选「启动游戏（安卓端）」，打开任务选项，按[游戏安装渠道](./README.md#客户端怎么选)设置「客户端」。

    > **待补图 W3** · 勾选启动任务并展开「客户端」列表。

4. 开始运行。若出现独立登录页，请手动完成登录。**游戏进入大厅，且 E7M 显示任务完成**，就说明首次运行成功了。

[查看其他任务](./README.md#任务说明) · [遇到问题](./README.md#常见问题)
