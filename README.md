# E7M

E7M 是基于 [MaaFramework](https://github.com/MaaXYZ/MaaFramework) 的《第七史诗》自动化工具。V2 支持在 Windows 上通过 ADB 连接设备，也支持在 Android 本机运行。`dev` 用于开发和集成测试。

## 选择任务

| 任务 | 主要行为 |
| --- | --- |
| [启动游戏](assets/tasks/AndroidOpenGame.json)与[关闭游戏](assets/tasks/CloseGame.json) | 启动后自动进入大厅。关闭任务退出所选客户端。 |
| [秘密商店](assets/tasks/SecretShop.json) | 先检查当前货架，再按设置刷新和购买，可设置遇到 85 级红装时停刷。 |
| [阿蒂娜的铁匠之路](assets/tasks/ArtenaForge.json) | 在活动内自动锻造、出售装备、领奖、升级和挑战突破。 |
| [普通竞技场](assets/tasks/Arena.json) | 分别提供 NPC 对战和玩家对战，按设置选择对手和处理挑战旗不足。 |
| [主线自动推图（简中）](assets/tasks/EpisodePush.json) | 默认预览，找到未通关关卡后停止。开启连续推进后使用当前队伍并消耗行动力。 |

运行前请确认商店购买、刷新次数和竞技场购旗设置，这些操作可能消耗游戏内资源。遇到网络异常、日期变更或已知弹窗时，各任务会根据当前画面决定能否继续。

开发版还保留[进入邮箱和秘密商店的导航测试](assets/tasks/SceneNavigationTest.json)，仅用于检查能否到达目标页面。Android 端另有虚拟屏单点连点器，可在工具页选取点击位置，不能与普通任务同时运行。

## 项目入口

- [参与贡献](CONTRIBUTING.md) · [开发入门](docs/zh_cn/developers/getting-started.md) · [Git 协作](docs/zh_cn/developers/git-workflow.md) · [发版流程](docs/zh_cn/developers/release-process.md)
- [开发者文档](docs/zh_cn/developers/README.md) · [编码规范](docs/zh_cn/developers/coding-standards.md) · [工具与调试](docs/zh_cn/developers/tools-and-debug.md)
- [Pipeline 资源](assets/resource/pipeline) · [Go Service](agent/go-service) · [C++ Agent](agent/cpp-algo)
- Windows 使用 MFAAvalonia，构建入口见 [VS Code 任务](.vscode/tasks.json) 和 [Windows 工作流](.github/workflows/install.yml)。
- Android 使用 [MaaFwApp](https://github.com/Aliothmoon/MaaFwApp)，参见[构建环境](docs/zh_cn/developers/android-build-env.md)和[打包配方](Android/profile.yaml)。

## 致谢与技术来源

E7M 复用了 [MaaEnd 的工程代码与技术文档](https://github.com/MaaEnd/MaaEnd/tree/261af40c2ae70b96550f8def86d6a6da6d6c28cd)，并针对《第七史诗》实现登录恢复、大厅识别和场景导航。感谢上游贡献者。开发时请查阅[参考版本与适配说明](docs/zh_cn/developers/README.md#上游参考)。项目许可证见 [GNU AGPL v3.0](LICENSE)。
