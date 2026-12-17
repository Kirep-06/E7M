# 用 Termux 在手机上启动 Shizuku（免电脑备用）

各品牌共用以下命令。**能否使用取决于手机的无线调试是否可用。**

**适合** Android 11 及以上、能打开无线调试配对码弹窗，但 Shizuku 搜不到配对服务、收不到配对通知或无法输入配对码的用户。已显示“正在运行”就直接回[主教程](./tutorial-shizuku.md)授权 E7M。

**不适合** Android 10、无线调试被禁用或没有配对码入口的设备。请看主教程的电脑启动步骤。adb 权限受限、无法模拟点击或服务被后台清理时，请查[品牌设置指南](./tutorial-shizuku-brands.md)。

这条路线让手机上的 Termux 运行 ADB，手动连接本机，省去在通知里输入配对码的步骤。它结合了 [Termux 的 android-tools 软件包](https://github.com/termux/termux-packages/blob/master/packages/android-tools/build.sh)、[Android 官方无线调试说明](https://developer.android.com/tools/adb)和[社区同机连接实践](https://gist.github.com/kairusds/1d4e32d3cf0d6ca44dc126c1a383a48d)。Shizuku 官方手册介绍了电脑 ADB 启动，未承诺每台手机都支持同机连接。

[Android 14 用户分享](https://github.com/RikkaApps/Shizuku/discussions/462)展示了同机操作。[小米 14T Pro 用户](https://github.com/RikkaApps/Shizuku/issues/2724)也报告过命令执行成功但服务未获识别。下文只需手动输入手机显示的端口，不需要安装自动启动脚本。

## 1. 准备手机和 Termux

1. 从 [Shizuku 官方下载页](https://shizuku.rikka.app/zh-hans/download/)和 [Termux 官方安装说明](https://github.com/termux/termux-app#installation) 获取应用。Termux 可选择 [F-Droid](https://f-droid.org/packages/com.termux/)，已有安装请沿用原渠道。两个应用都装在手机主空间。
2. 连接可信 Wi-Fi，按[手机品牌](./tutorial-shizuku-brands.md)开启开发者选项、USB 调试和无线调试。
3. 首次打开 Termux，等初始化结束后粘贴以下命令，按回车。已安装可用的 adb 时跳过。

```sh
pkg update -y && pkg install android-tools -y
```

安装后输入 `adb version`，看到版本信息再继续。若提示找不到软件包，先检查网络和软件源。出现镜像连接错误时可运行 `termux-change-repo` 选择可用镜像，再重新安装。

## 2. 首次配对

将 Termux 和系统设置分屏，或让 Termux 以小窗显示。若切换应用就会关闭配对弹窗，且无法分屏或小窗，请改用[电脑启动](./tutorial-shizuku.md)。在系统 **无线调试** 详情页点 **使用配对码配对设备**，保持弹窗打开。不要把配对码发给别人。

| 从哪里读 | 用来做什么 | 示例（每次以手机显示为准） |
| --- | --- | --- |
| 配对弹窗的 IP 地址和端口 | 配对，配合弹窗里的 6 位数字 | 192.168.1.8:**37123** |
| 无线调试详情页的 IP 地址和端口 | 连接，重开无线调试后可能变化 | 192.168.1.8:**40567** |

在 Termux 输入下面的命令，把 **37123** 换成弹窗里的配对端口。`127.0.0.1` 代表这台手机。

```sh
adb pair 127.0.0.1:37123
```

看到 `Enter pairing code`，输入弹窗中的 6 位配对码并回车。看到 `Successfully paired` 后继续。弹窗若提前关闭，重新获取配对码和配对端口。Shizuku 自己的配对记录与 Termux 的记录分开，首次用 Termux 仍需配对。

## 3. 连接并确认设备

回到无线调试**详情页**，将下面的 **40567** 换成详情页的连接端口。逐行运行。

```sh
adb connect 127.0.0.1:40567
adb devices
```

在列表里找到刚连接的地址。只有确认目标是自己的手机，并且右侧状态为 `device` 时才继续。若出现多条记录，先断开其他连接，或按下一节指定目标。

## 4. 启动并授权

1. 打开 Shizuku → **通过连接电脑启动 → 查看命令**，复制当前版本显示的完整 `adb shell` 命令。
2. 只有一台设备时，直接粘贴到 Termux 执行。若有多台，只把命令开头的 `adb shell` 替换成 `adb -s 127.0.0.1:40567 shell`，其中地址必须与上一步列表中的目标完全一致，保留后面全部内容。
3. 回到 Shizuku 首页，确认 **Shizuku 正在运行**。即使终端显示 `exit with 0`，也要检查首页。打开 E7M，按[主教程](./tutorial-shizuku.md)完成授权并单独试跑“开启游戏”。若只在切后台后停止，请查品牌指南里的后台设置。

## 5. 手机重启或连接失败

- **重启后**，重新连接 Wi-Fi 并打开无线调试。配对记录还在就从第 3 节重新读取端口、连接并启动。记录失效才重新配对。
- **配对提示 `protocol fault`**，即使行末写着 `Success`，也不要当作配对成功。重新打开配对弹窗，使用新端口和配对码重试。反复失败就改用电脑。[Termux 用户报告](https://github.com/termux/termux-packages/issues/24984)
- **连接被拒绝或超时**，先核对端口来自哪一页。若本机回环地址不可用，可把对应命令中的 `127.0.0.1` 换成当前手机同一页面显示的 IP，保留该页的端口。仍失败时改用[电脑启动](./tutorial-shizuku.md)，不要尝试其他设备的地址。
- **没有设备、显示 offline 或 unauthorized**，先确认无线调试仍开启，重新连接。仍未授权时，在无线调试已配对设备中仅移除自己能确认的 Termux 配对记录，重新配对。无法辨认时不要清空其他记录。
- **服务未启动、提示权限受限**，查看[品牌设置指南](./tutorial-shizuku-brands.md)，不要反复执行启动命令。
- **用完后**，可用 `adb disconnect 127.0.0.1:40567` 断开本次连接，地址换成实际目标。以后不再使用时，可在系统无线调试页面取消对应配对。
