# Shizuku 常用品牌设置指南

先打开 **设置 → 关于手机（平板）**，查看型号、Android 版本和系统名称。小米也可能叫“我的设备”，三星需再点“软件信息”。**按实际系统选路径**，例如一加先分清 ColorOS 和 OxygenOS，别把厂商版本号当成 Android 版本号。

[小米、红米](#小米与红米) · [OPPO、一加、真我](#oppo-一加-真我) · [vivo、iQOO](#vivo-与-iqoo) · [荣耀](#荣耀) · [华为](#华为) · [三星](#三星) · [红魔、努比亚](#红魔与努比亚) · [联想、拯救者](#联想与拯救者) · [魅族](#魅族)

## 各品牌共用的三步

1. 从设置进入对应品牌的版本页面，连续点按下文加粗的版本项（通常 7 次），按提示输入锁屏密码。已开启开发者模式可跳过。
2. 回设置找到“开发者选项”或“开发人员选项”，打开 **USB 调试**。Android 11 及以上连接可信 Wi-Fi，点 **无线调试** 文字进入详情页。找不到菜单时先用设置搜索，或对照 [Android 官方示例](https://developer.android.com/studio/debug/dev-options)。
3. 回[主教程](./tutorial-shizuku.md)启动并授权。能显示配对码却搜不到服务或无法输入时，用 [Termux 免电脑备用方案](./tutorial-shizuku-termux.md)。Android 10 或无无线调试入口时走电脑启动。调试受设备管理策略限制时请联系管理员。

**首次配置做到这里即可。** 下文的权限、后台和休眠设置只在出现对应问题时检查。只调整受影响的应用，放宽后台限制可能增加耗电。厂商链接用于核对菜单，社区反馈只代表帖中设备，不能据此判断 E7M 已在该系统通过实测。

## 小米与红米

**MIUI / HyperOS**　我的设备或关于手机 → 全部参数与信息 → **MIUI 版本**或 **OS 版本**。返回 **更多设置 → 开发者选项**。[小米官方路径](https://www.mi.com/global/support/faq/details/KA-168765/)

- **通知输入失败或权限受限**　MIUI 可先试通知管理里的原生通知样式。仅当提示 adb 权限受限或授权后不能点击时，再查看独立的“USB 调试（安全设置）”及风险提示。[Shizuku 手册](https://shizuku.rikka.app/zh-hans/guide/setup/#常见问题)列的是 MIUI，澎湃 OS 上以实际菜单为准。
- **切后台断开**　[小米 15 示例](https://www.mi.com/global/support/faq/details/KA-538010/)在设置 → 电池里选择受影响的应用，检查“无限制”。其他机型可查应用信息 → 省电策略。
- **社区反馈**　[小米 14T Pro，HyperOS 3 / Android 16](https://github.com/RikkaApps/Shizuku/issues/2724) 用 Termux 连上 ADB 后仍未在 Shizuku 确认运行。遇到同样情况，先核对首页状态和授权结果，别只看命令退出码。

## OPPO 一加 真我

先在 **关于本机 → 版本信息** 找 **版本号**。如果 Shizuku 内的跳转按钮无响应，直接从系统设置进入。

| 手机系统 | 开发者选项入口 |
| --- | --- |
| [OPPO ColorOS 7～14](https://support.oppo.com/en/answer/?aid=neu7554) | 系统设置或其他设置 |
| [OPPO ColorOS 14.1～15](https://support.oppo.com/en/answer/?aid=neu7554) | 系统与更新 |
| [一加](https://service.oneplus.com/in/search/search-detail?id=op5091) | 国内 ColorOS 先参考上两行。海外 OxygenOS 在关于手机或版本信息中点 **Build number**，返回设置搜索 Developer options |
| [真我 realme UI](https://www.realme.com/in/support/kw/doc/2105688) | [1～2 在其他设置，3～5 在系统或其他设置，6～7 在系统与更新](https://www.realme.com/ph/support/kw/doc/2062261) |

- **权限受限**　[Shizuku 手册](https://shizuku.rikka.app/zh-hans/guide/setup/#常见问题)提到 ColorOS 的“权限监控”。若写的是“禁止权限监控”，开关含义相反。先读系统提示，正常使用无需调整。后台断开时在应用信息 → 耗电管理中检查是否允许后台活动。
- **社区反馈**　[一加 12，OxygenOS 16.1](https://www.reddit.com/r/OnePlus12/comments/1tlabd4/oos_161_removed_permission_monitoring_option/) 有用户切到英文才看到 “Disable system optimization”，并反馈可用。可临时切英文核对，之后恢复原语言。该选项可能影响其他应用，不能认定所有系统上它都等同于权限监控。
- **配对后仍要求配对**　[OPPO A56，Android 12](https://github.com/RikkaApps/Shizuku/issues/2478) 有此反馈。先确认在 Shizuku 通知里提交过配对码，再重新打开无线调试。仍卡住可试 Termux。

## vivo 与 iQOO

| 系统菜单或示例机型 | 连续点按的位置 | 开发者选项入口 |
| --- | --- | --- |
| [vivo Y36s，Android 13](https://www.vivo.com.cn/instructions/index?androidVersion=13.0&funtouchVersion=13.5&modelName=PD2318&modelNameExt=vivo+Y36s&pageId=233974&scrollTop=) | 系统管理 → 关于手机 → 版本信息 → **软件版本号** | 系统管理 |
| [vivo Y36c，Android 14](https://www.vivo.com.cn/instructions/index?androidVersion=14.0&funtouchVersion=14.0&modelName=PD2357&modelNameExt=vivo+Y36c&pageId=247971&scrollTop=) | 关于手机 → 版本信息 → **软件版本号** | 系统管理与升级 |
| [海外版菜单示例](https://asia-exstatic-vivofs.vivo.com/PSee2l50xoirPK7y/1727431071157/fb56ca15e5ae5423a2189aeb59ec6359.pdf#page=98) | About phone → Software information → **Build number** | System → Developer options |

OriginOS 先按实际菜单匹配前两行，Funtouch OS 可参考海外版。iQOO 同系统可参考，不能仅凭 Android 版本确定路径。

- **已授权却无法点击**　检查是否单列“允许通过 USB 调试修改权限或模拟点击”。未找到时记录型号和系统版本，不要逐个尝试其他开关。
- **后台停止**　按 [vivo 官方说明](https://kefu.vivo.com.cn/robot/imgmsgData/2616a9cd7cd64a5083a264d16e5767da/index_1.html)查看设置 → 电池 → 后台耗电管理或后台高耗电，再检查应用与权限 → 权限管理 → 权限 → 自启动。
- **社区反馈**　[vivo V2536A，OriginOS 7 / Android 17 的问题讨论](https://github.com/RikkaApps/Shizuku/issues/2780)涉及运行状态与授权异常。若首页显示运行但 E7M 拿不到权限，请记录 Shizuku 首页与“关于”页的版本。

## 荣耀

**Magic UI / MagicOS**　关于手机或关于平板电脑 → **版本号**，返回 **系统和更新 → 开发人员选项**。[荣耀调试说明](https://www.honor.com/cn/support/content/zh-cn15808494/)

- **切后台后应用重启**　[荣耀官方](https://www.honor.com/cn/support/content/zh-cn00428704/)建议在应用 → 应用启动管理中找到对应应用，关闭该应用的自动管理，再按需允许自启动、关联启动和后台活动。也可直接搜索“启动管理”。
- **社区反馈**　[荣耀海外版用户](https://www.reddit.com/r/Honor/comments/1ur9xaq/setedit_settings_editor_app_increase_the_app_icon/)分享了无线配对后通过 Shizuku 使用其他应用的经历。该帖未验证国行相同版本，配置 E7M 无须照做帖中的系统修改。

## 华为

**EMUI / 支持安卓 APK 的 HarmonyOS**　关于手机 → **版本号**，部分系统点 **HarmonyOS 版本**，再进 **系统和更新 → 开发人员选项**。[华为调试说明](https://consumer.huawei.com/cn/support/content/zh-cn00698619/)。不能安装和运行安卓 APK 的系统不适用。

- **只有 USB 调试**　用电脑启动。若拔线后停止，检查开发人员选项中是否有“仅充电模式下允许 ADB 调试”。[Shizuku 手册](https://shizuku.rikka.app/zh-hans/guide/setup/#常见问题)将它列为 EMUI 排查项。
- **后台退出**　在设置中搜索[应用启动管理](https://consumer.huawei.com/cn/support/content/zh-cn00428704/)，将对应应用改为手动管理，允许后台活动。
- **社区反馈**　[EMUI 12 用户](https://www.reddit.com/r/Huawei/comments/1y9aa75/bypass_app_gallery_finally_no_root_needed/)报告执行启动命令后约一分钟调试又被关闭。遇到此现象先复查 USB 调试开关是否仍开启，再判断是否需要重新启动。

## 三星

**Galaxy / One UI**　关于手机（平板）→ 软件信息 → **编译编号（Build number）**，再回设置首页底部找开发者选项。[三星开发者说明](https://developer.samsung.com/health/data/guide/phone-developer-options.html)

| 遇到的情况 | 先检查这里 |
| --- | --- |
| APK 安装或电脑调试被阻止 | 设置 → 安全与隐私 → [自动拦截程序](https://www.samsung.com.cn/support/mobile-devices/protect-your-galaxy-device-with-the-new-auto-blocker-feature/)。三星说明[出厂搭载 One UI 6.1.1 的设备默认开启](https://www.samsung.com/us/support/answer/ANS10003636/)。升级设备以实际开关为准，正常可用时保留保护。 |
| 无线调试变灰 | 确认 Wi-Fi 已连接，查看开关下的策略提示。[三星社区个案](https://us.community.samsung.com/t5/Questions/DR-Parser-Mode-ADB-amp-Wireless-debugging-Not-Working/td-p/2623453)提到自动拦截程序，尚无依据认定它会限制全部版本的无线调试。 |
| 锁屏后掉线 | 设置 → 电池 → 后台使用限制，检查是否进入深度休眠，按需加入“从不自动休眠的应用程序”。[三星电池指南](https://www.samsung.com.cn/support/galaxy-battery/optimization/) |

**社区反馈**　[One UI 8.0 的 S22 Ultra 和 S25 Ultra 用户](https://www.reddit.com/r/androidroot/comments/1ps3t2d/not_even_shizuku_works_anymore_on_samsung/)报告可用，也有[休眠后唤醒掉线](https://github.com/RikkaApps/Shizuku/issues/2475)的个案。One UI 8.5 上，[S24 Ultra 用户](https://www.reddit.com/r/ShizukuforAndroid/comments/1urvmpa/shizuku_keeps_stopping_exactly_after_1_minute_of/)报告前台约一分钟停止，[S25 Ultra 用户](https://github.com/RikkaApps/Shizuku/issues/2596)报告切后台断开。先分别测试停留首页、切换应用、息屏唤醒，记录首次掉线的阶段，无需反复配对。

## 红魔与努比亚

**REDMAGIC OS / MyOS**　按[努比亚官方示例](https://shop.nubia.com/active/commonproblem.html)，关于手机 → **版本号**，再到 **高级设置 → 开发者选项**。不同版本可直接搜索“USB 调试”。

- **升级后失效**　先确认 Shizuku 仍已安装、首页正在运行并且已授权。若只在后台停止，查看应用信息里的电池和后台限制。若服务持续正常、只有游戏颜色异常，再检查护眼或夜间色温设置。
- **社区反馈**　[红魔用户讨论](https://www.reddit.com/r/RedMagic/comments/1q5ezkd/shizuku_doesnt_work_after_the_update/)中有更新后功能失效和仍可用两种结果，未确认是无线调试导致。

## 联想与拯救者

**关于平板 → 对应版本项**，再进 **通用设置 → 开发者选项**。个别机型入口在“系统”。

- [联想小新 ZUI](https://iknow.lenovo.com.cn/detail/196528) 点 **ZUI 版本号**。[拯救者 Y700 第五代](https://iknow.lenovo.com.cn/detail/438819) 点 **ZUX 版本号**。不要只找 Android 版本。
- **后台退出**　小新平板可检查[安全中心 → 自启管理](https://iknow.lenovo.com.cn/detail/437541)。其他代际以实际菜单为准。
- **社区反馈**　[Y700 2022 用户](https://www.reddit.com/r/androidtablets/comments/1c7znm4)也反馈入口是 ZUI version。先看“关于平板”里的系统名称，再选对应版本项。

## 魅族

**Flyme**　关于手机 → **版本号**，回到 **辅助功能 → 开发者选项**。[魅族官方旧版路径](https://mwx-page.meizu.com/1012.html)。新版 Flyme / Flyme AIOS 若菜单不同，先搜索“开发者选项”，再找 USB 调试和无线调试。

- **adb 权限受限**　[Shizuku 手册](https://shizuku.rikka.app/zh-hans/guide/setup/#常见问题)提及旧版 Flyme 支付保护。它涉及支付安全，不建议为普通配对关闭。仅后台中断时先检查应用的后台运行限制。
- **新版证据有限**　暂未核实 Flyme AIOS 同版本用户通过更改支付保护解决授权问题。请保留具体机型、系统版本和报错。

[返回主教程](./tutorial-shizuku.md) · [Termux 免电脑备用方案](./tutorial-shizuku-termux.md)
