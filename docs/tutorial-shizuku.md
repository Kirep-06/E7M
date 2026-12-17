# 在手机上配置 Shizuku 并授权 E7M

[English](./tutorial-shizuku-en.md)

E7M 支持 Android 10 及以上。第一次使用，请先安装 [Shizuku 官方版](https://shizuku.rikka.app/zh-hans/download/) 和 [E7M 手机版](https://github.com/Kirep-06/E7M/releases)（选择 Android APK）。如果 Shizuku 首页已经显示 **正在运行**，直接看第 3 节。

| 手机情况 | 从哪里开始 | 手机重启以后 |
| --- | --- | --- |
| Android 11 及以上，有无线调试 | 第 1 节，只用手机 | 通常只需再启动，无需重新配对 |
| 能显示配对码，但通知或搜索失败 | [Termux 免电脑备用方案](./tutorial-shizuku-termux.md) | 在 Termux 里重新连接并启动 |
| Android 10，或没有无线调试入口 | 第 2 节，需要电脑和 USB 数据线 | 重新连接电脑执行启动命令 |
| 已有 Root 权限 | 在 Shizuku 首页选择通过 Root 启动，按提示授权后看第 3 节 | 先检查运行状态，未运行时再启动 |

**先看系统版本。** 在设置 → 关于手机或平板中查看 Android 版本和厂商系统版本。按[九组常用品牌指南](./tutorial-shizuku-brands.md)找到对应入口。已经能打开无线调试的用户，可直接配对，无需提前调整安全或省电设置。

只在自己的设备上操作。遇到调试或授权请求时，先确认是你刚刚发起的操作。不要把配对码发给别人。

## 1. 用无线调试启动（Android 11 及以上）

### 第一步　打开调试开关

1. 手机连接 Wi-Fi，允许 Shizuku 发送通知。稍后要在通知栏里输入配对码。
2. 打开系统设置，搜索 **开发者选项**。找不到时，按[品牌指南](./tutorial-shizuku-brands.md)点按对应版本项，直到系统提示已进入开发者模式。
3. 确认 **开发者选项** 总开关已打开。向下找到“调试”，开启 **USB 调试** 和 **无线调试**，点“无线调试”文字进入详情页。

<img src="./tutorial/images/shizuku/01-developer.png" alt="打开开发者选项总开关" width="300" /> <img src="./tutorial/images/shizuku/02-debug.png" alt="开启 USB 调试和无线调试" width="300" />

### 第二步　首次配对

1. 打开 Shizuku，在 **通过无线调试启动** 区域点中间的 **配对**。
2. 回到系统 **无线调试** 详情页，确认顶部开关已打开。选择二维码选项下方的 **使用配对码配对设备**。

<img src="./tutorial/images/shizuku/04-home.png" alt="Shizuku 无线调试区域中间的配对和底部的启动" width="300" /> <img src="./tutorial/images/shizuku/03-wireless.png" alt="无线调试详情页下方的使用配对码配对设备" width="300" />

**输入配对码**

1. **保留弹窗**，记下“WLAN 配对码”下方的 6 位数字。图中的数字仅作示例，请输入自己手机当前显示的配对码。
2. 从屏幕顶部下拉通知栏，找到 Shizuku 通知，点 **输入配对码**，填入这 6 位数字并发送。看不到输入框时先展开通知。

<img src="./tutorial/images/shizuku/05-code.png" alt="WLAN 配对码位于 IP 地址和端口上方" width="300" /> <img src="./tutorial/images/shizuku/06-notification.png" alt="Shizuku 通知中的输入配对码" width="300" />

### 第三步　启动服务

配对成功后，回到上图的 Shizuku 无线调试区域，点最下方的 **启动**。启动程序显示 **Service started** 表示服务已启动，窗口随后会自动关闭。回到 Shizuku 首页确认 **正在运行**，再去第 3 节授权 E7M。

<img src="./tutorial/images/shizuku/07-started.png" alt="启动程序显示 Service started" width="420" />

**手机重启后**，连接 Wi-Fi，确认无线调试已开启，回到 Shizuku 再点 **启动**。只有提示需要配对时才重做第二步。

## 2. 用电脑启动（Android 10 或没有无线调试入口）

1. 按[品牌指南](./tutorial-shizuku-brands.md)开启 **开发者选项** 和 **USB 调试**。这条路线不需要无线配对。
2. 在电脑上从 [Shizuku 官方手册的「安装 adb」小节](https://shizuku.rikka.app/zh-hans/guide/setup/#安装-adb) 下载对应系统的 SDK 平台工具，解压后打开包含 `adb` 或 `adb.exe` 的文件夹。
3. Windows 用户在该文件夹的地址栏输入 `powershell` 并回车。macOS 和 Linux 用户在该目录打开终端。
4. 用能传输数据的 USB 线连接手机与电脑，解锁手机，在终端运行下面的命令。

```sh
./adb devices
```

手机弹出 USB 调试请求后，确认是自己的电脑再允许。重新执行上面的命令，检查设备编号右侧的状态。

- 显示 `device` 就可以继续。
- 显示 `unauthorized` 时，回到手机确认调试请求。
- 列表为空时，检查 USB 调试开关和数据线。若列出多台设备，先断开其他设备或退出模拟器。

确认只有目标手机且状态为 `device` 后，打开 Shizuku → **通过连接电脑启动 → 查看命令**，在同一窗口执行手机显示的命令。使用上面的终端时把开头的 `adb` 换成 `./adb`。以下为[官方手册](https://shizuku.rikka.app/zh-hans/guide/setup/)中的示例，若不同以应用显示为准。

```sh
./adb shell sh /sdcard/Android/data/moe.shizuku.privileged.api/start.sh
```

回到手机，确认 Shizuku 首页显示 **正在运行**。重启手机后，保留已解压的工具，从连接手机这一步重新操作即可。

## 3. 授权 E7M

1. 打开 E7M，确认授权弹窗中的应用是 **E7M**，点 **允许**。
2. 如果没有弹窗，打开 **Shizuku → 已授权应用**，确认 E7M 的开关已打开，再回到 E7M 点 **重新加载服务**。
3. 确认 E7M 不再提示缺少 Shizuku 权限后，按 [手机版教程第 2 节](./tutorial-android.md#2-授权与运行) 新建配置，第一条任务选择 **开启游戏**。
4. 首次验证只添加这一项，选对区服，在亮屏状态运行，观察游戏能否启动并进入大厅。若 Shizuku 已运行且 E7M 已授权，却卡在启动游戏，先检查区服、游戏安装位置及具体报错，别反复配对。

<img src="./tutorial/images/android-06-shizuku-allow.jpg" alt="确认请求授权的是 E7M 后点允许" width="260" />

## 4. 常见问题

| 遇到的情况 | 先做什么 |
| --- | --- |
| 一直在搜索配对服务 | 允许 Shizuku 在后台运行并访问本地网络，再回到无线调试页面重新获取配对码。若能打开配对弹窗但仍搜不到服务或无法输入，试用 [Termux 免电脑备用方案](./tutorial-shizuku-termux.md)。 |
| MIUI 点输入配对码立即失败 | 在系统的通知管理中找到通知显示设置，尝试将通知样式改为原生样式。 |
| 已配对，点启动没反应 | 关闭再开启无线调试，回到 Shizuku 重试启动。 |
| 提示 adb 权限受限 | 查看[品牌设置与权限排查](./tutorial-shizuku-brands.md)。改用 Termux 也会受到系统权限限制。 |
| 运行中途停止 | 检查系统是否限制了 Shizuku 后台运行，确认开发者选项和 USB 调试仍开启，再按原方式启动。 |

**仍未解决时**，请提供手机型号、Android 和厂商系统版本、Shizuku 版本、启动方式，以及卡在配对、启动、授权还是切后台后断开。截图请遮住配对码和设备地址。

第 1 节使用中文手机实机截图。启动步骤和排查建议参考 [Shizuku 官方用户手册](https://shizuku.rikka.app/zh-hans/guide/setup/)。不同系统版本的菜单名称和截图可能有差异。
