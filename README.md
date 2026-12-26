# E7M

✨ 基于 [MaaFramework](https://github.com/MaaXYZ/MaaFramework) 的《第七史诗》自动化助手，帮你刷秘密商店、打竞技场、推主线。

[![E7M V2](https://img.shields.io/badge/E7M-V2-238636)](https://github.com/Kirep-06/E7M/releases)
[![Windows 和 Android](https://img.shields.io/badge/platform-Windows%20%7C%20Android-2468b1)](#-快速开始)
[![AGPL-3.0](https://img.shields.io/badge/license-AGPL--3.0-7250aa)](LICENSE)
[![基于 MaaFramework](https://img.shields.io/badge/powered%20by-MaaFramework-94611c)](https://github.com/MaaXYZ/MaaFramework)

[📦 下载 E7M](https://github.com/Kirep-06/E7M/releases) · [📖 使用教程](docs/zh_cn/users/README.md) · [✨ 功能一览](#-功能一览) · [💬 加入社区](#-加入社区) · [🔧 参与开发](#-开发者指南)

## 📖 使用须知

> [!NOTE]
> **E7M 免费开源，请勿付费购买。** 你可以从 GitHub 免费下载，也可以选用 [Mirror 酱](https://mirrorchyan.com/zh/projects?rid=E7M&source=e7m_readme) 的付费下载加速服务。

运行前请检查商店购买选项、刷新次数和竞技场购旗设置。这些操作可能消耗金币、天空石或友情点。竞技场玩家对战还会影响积分。

## 🚀 快速开始

在 [GitHub Releases](https://github.com/Kirep-06/E7M/releases) 找到最新的 **V2 正式版**，展开 **Assets**，按文件名末尾的标识选择安装包。

| 运行平台 | 安装包后缀 | 首次使用 |
| --- | --- | --- |
| [Windows](docs/zh_cn/users/README.md#windows) | `-win-x64.zip` | 完整解压后运行 `E7M.exe`，通过 ADB 连接安卓模拟器或手机。 |
| [Android](docs/zh_cn/users/README.md#android) | `-android-arm64-v8a.apk` | 在手机上安装并打开 E7M，按应用提示完成本机设置。 |

**第一次运行，先试试进入大厅。**

1. 只勾选「启动游戏（安卓端）」，在「客户端」中选好你安装的游戏版本。
2. 开始运行。如果游戏停在独立登录页，请先手动登录。
3. 进入游戏大厅后，确认任务显示完成，再按需要添加其他任务。

[查看分平台使用教程](docs/zh_cn/users/README.md)（持续完善中） · [常见问题](docs/zh_cn/users/README.md#常见问题)

## ✨ 功能一览

| 任务 | 能帮你做什么 |
| --- | --- |
| [启动与关闭游戏](docs/zh_cn/users/README.md#启动与关闭游戏) | 用「启动游戏」进入大厅，用「关闭游戏」退出所选客户端。 |
| [秘密商店](docs/zh_cn/users/README.md#秘密商店) | 先检查当前货架，再按设置刷新和购买。可设置遇到 85 级红装时停止刷新。 |
| [阿蒂娜的铁匠之路](docs/zh_cn/users/README.md#阿蒂娜的铁匠之路) | 在活动中锻造、出售装备、领奖、升级和挑战突破。可设置出售件数和挂机时长。 |
| [普通竞技场](docs/zh_cn/users/README.md#普通竞技场) | 选择 NPC 对战或玩家对战，设置购旗方式。玩家对战还可限制用金币刷新对手的次数。 |
| [主线自动推图（简中）](docs/zh_cn/users/README.md#主线自动推图) | 默认只预览，找到未通关关卡就停止。开启连续推进后，使用当前队伍战斗并消耗行动力。 |

Android 端还提供[虚拟屏单点连点器](docs/zh_cn/users/README.md#虚拟屏单点连点器)。请先停止普通任务，再到工具页选择点击位置。

## 🗺️ 后续计划

- [ ] 完善每日日常

## 💬 加入社区

- **官方 QQ 群**　`1076889910`，欢迎交流使用心得。
- **反馈问题**　先搜索 [已有 Issue](https://github.com/Kirep-06/E7M/issues)。如果没有相同的问题，请按[反馈指南](CONTRIBUTING.md#报告问题)提供版本、平台、任务设置和卡住的画面。上传截图或日志前，请遮挡账号并移除个人信息。

## 🔧 开发者指南

首次参与开发，请从[贡献指南](CONTRIBUTING.md)和[开发入门](docs/zh_cn/developers/getting-started.md)开始。构建、调试和发版说明见[开发者文档](docs/zh_cn/developers/README.md)。

`dev` 用于开发和集成测试，其中的[公共场景测试](assets/tasks/SceneNavigationTest.json)仅用于验证能否进入邮箱和秘密商店。

[Pipeline 资源](assets/resource/pipeline) · [Go Service](agent/go-service) · [C++ Agent](agent/cpp-algo) · [Windows 构建](.github/workflows/install.yml) · [Android 构建](Android/README.md)

## 🙏 致谢与许可

感谢 [MaaFramework](https://github.com/MaaXYZ/MaaFramework) 提供自动化框架，感谢 [MFAAvalonia](https://github.com/MaaXYZ/MFAAvalonia) 和 [MaaFwApp](https://github.com/Aliothmoon/MaaFwApp) 分别提供 Windows 和 Android 客户端。

E7M 复用了 [MaaEnd 的工程代码与技术文档](https://github.com/MaaEnd/MaaEnd/tree/261af40c2ae70b96550f8def86d6a6da6d6c28cd)，并针对《第七史诗》适配了登录恢复、大厅识别和场景导航。感谢所有贡献者。详见[参考版本与适配说明](docs/zh_cn/developers/README.md#上游参考)。

E7M 采用 [GNU AGPL v3.0](LICENSE) 许可。
