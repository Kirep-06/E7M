# E7M

✨ 基于 [MaaFramework](https://github.com/MaaXYZ/MaaFramework) 的《第七史诗》自动化助手，帮你解放双手（持续开发中~）

[![E7M V2](https://img.shields.io/badge/E7M-V2-238636)](https://github.com/Kirep-06/E7M/releases)
[![Windows 和 Android](https://img.shields.io/badge/platform-Windows%20%7C%20Android-2468b1)](#-快速开始)
[![AGPL-3.0](https://img.shields.io/badge/license-AGPL--3.0-7250aa)](LICENSE)
[![基于 MaaFramework](https://img.shields.io/badge/powered%20by-MaaFramework-94611c)](https://github.com/MaaXYZ/MaaFramework)

[📦 下载 E7M](https://github.com/Kirep-06/E7M/releases) · [📖 使用教程](docs/zh_cn/users/README.md) · [常见问题](docs/zh_cn/users/README.md#常见问题) · [反馈与交流](#-加入社区) · [参与开发](#-开发者指南)

## 🚀 快速开始

**E7M 免费开源，请勿付费购买。** 在 [GitHub Releases](https://github.com/Kirep-06/E7M/releases) 选择需要的 V2 版本，展开 **Assets**，按后缀选择安装包。标有 **Pre-release** 的版本供测试使用。Alpha 仅通过 GitHub 分发，实际可下载版本以发布页为准。正式版也可使用 [Mirror 酱](https://mirrorchyan.com/zh/projects?rid=E7M&source=e7m_readme) 付费加速下载。

| 使用平台 | 安装包后缀 | 准备工作 |
| --- | --- | --- |
| [Windows 电脑模拟器](docs/zh_cn/users/README.md#windows) | `-win-x64.zip` | 完整解压，运行 `E7M.exe`，通过 ADB 连接模拟器。 |
| [安卓手机](docs/zh_cn/users/README.md#android) | `-android-arm64-v8a.apk` | 在装有游戏的手机上安装 E7M，按提示完成设置。 |

**iOS 用户**可尝试通过红手指等云手机服务，在云端安卓设备上安装游戏和 E7M 安卓版。

首次运行时，在「服务器」中选择游戏安装渠道，再**只勾选「启动游戏」**。确认进入大厅且任务完成后，再添加其他任务。

## ✨ 功能一览

以下为 `v2.0.0-alpha.1` 的任务范围。自动强化装备暂未开放。

| 任务与教程 | 功能 |
| --- | --- |
| [启动与关闭游戏](docs/zh_cn/users/README.md#启动与关闭游戏) | 启动所选客户端并进入大厅，或关闭游戏。 |
| [每日免费召唤、邮件领取、精灵之森](docs/zh_cn/users/README.md#日常任务) | 分别执行免费单抽、批量领取邮件奖励、森林领取与照料。 |
| [秘密商店](docs/zh_cn/users/README.md#秘密商店) | 自动刷新和购买，可在遇到 85 级红装时停止刷新。可在日志中查看刷新结果。 |
| [商店-购买体力](docs/zh_cn/users/README.md#商店-购买体力) | 领取免费商品，还会使用友情点、征服点购买行动力。 |
| [竞技场](docs/zh_cn/users/README.md#普通竞技场) | 支持 PVE 与 PVP。 |
| [骑士团世界首领战](docs/zh_cn/users/README.md#骑士团世界首领战) | 根据剩余次数自动配置并出战，每场消耗 20 体力。 |
| [阿蒂娜的铁匠之路](docs/zh_cn/users/README.md#阿蒂娜的铁匠之路) | 自动锻造、出售活动保管箱内的物品、领奖、升级和挑战突破。 |
| [次元探查](docs/zh_cn/users/README.md#次元探查) | 从大厅、已选难度页或地图开始，按目标通关次数运行。 |
| [主线自动推图](docs/zh_cn/users/README.md#主线自动推图) | 适用于简体中文游戏界面。部分新手关卡尚未适配。进入 EP 后，请确认当前章节是你要推进的章节。 |
| [连点器](docs/zh_cn/users/README.md#虚拟屏单点连点器) | 手机支持，可用于过月光剧场。 |

## 🗺️ 后续计划

- [ ] 完善每日日常
- [ ] 优化智能寻址

## 💬 加入社区

- 官方 QQ 群　`1076889910`
- 反馈前请先搜索[已有 Issue](https://github.com/Kirep-06/E7M/issues)，再按[反馈指南](CONTRIBUTING.md#报告问题)提交。上传截图或日志前请移除个人信息。

## 🔧 开发者指南

[贡献指南](CONTRIBUTING.md) · [开发入门](docs/zh_cn/developers/getting-started.md) · [开发者文档](docs/zh_cn/developers/README.md) · [Windows 构建](.github/workflows/install.yml) · [Android 构建](Android/README.md)

[Pipeline 资源](assets/resource/pipeline) · [Go Service](agent/go-service) · [C++ Agent](agent/cpp-algo) · [公共场景测试](docs/zh_cn/developers/startup-scene-manager.md#本地导航测试)

## 🙏 致谢与许可

感谢 [MaaFramework](https://github.com/MaaXYZ/MaaFramework) 提供自动化框架，感谢 [MFAAvalonia](https://github.com/MaaXYZ/MFAAvalonia) 和 [MaaFwApp](https://github.com/Aliothmoon/MaaFwApp) 分别提供 Windows 和 Android 客户端。

E7M 复用了 [MaaEnd 的工程代码与技术文档](https://github.com/MaaEnd/MaaEnd/tree/261af40c2ae70b96550f8def86d6a6da6d6c28cd)，并针对《第七史诗》进行了适配，感谢所有贡献者。详见[参考版本与适配说明](https://github.com/Kirep-06/E7M/blob/dev/docs/zh_cn/developers/README.md#%E4%B8%8A%E6%B8%B8%E5%8F%82%E8%80%83)。

E7M 采用 [GNU AGPL v3.0](LICENSE) 许可。

### 资源版权声明

- 本项目中涉及《第七史诗》的游戏截图、识别模板、图标及其他游戏素材，其相关权利归原权利人所有。项目的开源许可不代表对上述第三方素材的额外授权。
- E7M 原创 Logo、品牌标识及其他明确标注的原创美术资源不适用 AGPL-3.0 许可，相关权利由各自权利人保留。未经授权，不得将其用于商业推广或冒充 E7M 官方发布。
- 第三方代码、文档及其他资源遵循其各自的许可协议。
