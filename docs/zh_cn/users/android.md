# E7M V2 Android 使用教程

[教程首页](./README.md) · [Windows 教程](./windows.md) · [授权并运行](#授权并运行) · [每小时查店](#每小时查店) · [常见问题](./README.md#常见问题)

## 下载与升级

从 [GitHub Releases](https://github.com/Kirep-06/E7M/releases) 下载 V2 正式版中以 `-android-arm64-v8a.apk` 结尾的安装包。在装有《第七史诗》的手机上安装 E7M 和 [Shizuku](https://shizuku.rikka.app/zh-hans/download/)。

V2 单独保存运行配置和定时规则。请重新创建，勿直接导入旧版查店配置或定时备份。下方配图沿用旧版的通用操作界面，具体布局可能随系统和应用版本变化。

## 配对并启动 Shizuku

以下以 Android 11 及以上的无线调试为例。Shizuku 已在运行时可直接[授权并运行](#授权并运行)。没有无线调试入口时，请按 [Shizuku 使用手册](https://shizuku.rikka.app/zh-hans/guide/setup/)中的电脑启动方式操作。

1. 连接可信的 Wi-Fi，允许 Shizuku 发送通知。打开 Shizuku，选择「配对」。
2. 进入手机系统的「开发者选项」，开启无线调试。点进「无线调试」详情页，选择使用配对码配对。

    | Shizuku 首页的「配对」和「启动」 | 系统开发者选项中的无线调试 |
    | --- | --- |
    | ![Shizuku 无线调试启动区域](https://raw.githubusercontent.com/Kirep-06/E7M/09a89121dde21819ce7935388415de7c35a612fd/docs/tutorial/images/shizuku/04-home.png) | ![开发者选项中的无线调试开关](https://raw.githubusercontent.com/Kirep-06/E7M/09a89121dde21819ce7935388415de7c35a612fd/docs/tutorial/images/shizuku/02-debug.png) |

3. 在 Shizuku 的通知中输入手机显示的六位配对码。配对成功后，返回 Shizuku 点「启动」。
4. 启动程序显示 `Service started` 后，回到 Shizuku 首页确认显示「Shizuku 正在运行」。只完成配对时仍需点「启动」。

    | 在通知中输入配对码 | 启动程序显示服务已启动 |
    | --- | --- |
    | ![Shizuku 输入配对码通知](https://raw.githubusercontent.com/Kirep-06/E7M/09a89121dde21819ce7935388415de7c35a612fd/docs/tutorial/images/shizuku/06-notification.png) | ![启动程序显示 Service started](https://raw.githubusercontent.com/Kirep-06/E7M/09a89121dde21819ce7935388415de7c35a612fd/docs/tutorial/images/shizuku/07-started.png) |

## 授权并运行

打开 E7M，按提示允许 E7M 使用 Shizuku。若没有授权弹窗，见[授权排查](./README.md#shizuku-已运行但-e7m-仍提示未授权)。

> **待补图 A3** · Shizuku 请求授权的弹窗，显示应用名 E7M 和允许按钮。

在「任务」页点顶部的「选择配置」，选择「新建空配置」，给配置起个容易辨认的名字。点「添加任务」，先只添加「启动游戏（安卓端）」。

| 选择配置 | 添加任务 |
| --- | --- |
| ![任务页顶部的选择配置入口](https://raw.githubusercontent.com/Kirep-06/E7M/09a89121dde21819ce7935388415de7c35a612fd/docs/tutorial/images/android-07-new-config.png) | ![空配置中的添加任务按钮](https://raw.githubusercontent.com/Kirep-06/E7M/09a89121dde21819ce7935388415de7c35a612fd/docs/tutorial/images/android-08-add-task.png) |

打开启动任务的选项，按[游戏安装渠道](./README.md#客户端怎么选)设置「客户端」。

> **待补图 A5** · Android 端「启动游戏（安卓端）」任务及展开的「客户端」列表。

如果正在使用[虚拟屏单点连点器](./README.md#虚拟屏单点连点器)，先停止连点。开始运行任务，遇到登录页时手动登录。**游戏进入大厅，且 E7M 显示任务完成**，就说明首次运行成功了。

## 每小时查店

> [!WARNING]
> **刷新次数为 `0` 仍可能花金币。** 默认会购买圣约书签和神秘奖牌。只想查看当前货架时，请把「刷新次数」设为 `0`，并关闭「购买圣约书签」「购买神秘奖牌」「购买友情点数」。

先单独建一份查店配置，依次添加「启动游戏（安卓端）」和「秘密商店」。核对客户端和购买选项，手动跑一次，确认检查的是预期账号和货架，再启用定时。

> **待补图 S1（Android）** · 「刷新次数」为 `0`，三项购买均关闭的秘密商店设置。

**先切换到「后台模式」。** 前台模式到点只提醒，不会自动启动任务。

> **待补图 A6** · 运行模式设置中选中「后台模式」。

1. 打开「定时」，新建规则，给规则命名，在「运行配置」中选中刚才手动验证过的查店配置。
2. 把「触发方式」设为「固定间隔」，设置「首次触发」时间，「执行间隔」填 `0` 天 `1` 小时。
3. 如果不想打断正在执行的任务，关闭「强制启动」。保存规则并确认已启用。

| 从「定时」页新建规则 | 绑定自己的配置，设置每隔 1 小时运行 |
| --- | --- |
| ![定时任务页面右上角的加号](https://raw.githubusercontent.com/Kirep-06/E7M/09a89121dde21819ce7935388415de7c35a612fd/docs/tutorial/images/android-11-schedule-add.png) | ![运行配置、固定间隔和执行间隔示例](https://raw.githubusercontent.com/Kirep-06/E7M/09a89121dde21819ce7935388415de7c35a612fd/docs/tutorial/images/android-12-schedule-rule.png) |

第一次先保持手机亮屏解锁，到点查看「触发日志」。确认能自动运行后，再测试[锁屏运行](./README.md#亮屏能跑锁屏后跳过或黑屏)。

[查看其他任务](./README.md#任务说明) · [遇到问题](./README.md#常见问题)
