# E7M

E7M 是基于 [MaaFramework](https://github.com/MaaXYZ/MaaFramework) 的《第七史诗》自动化项目。当前版本已搭建 Windows 和 Android 的基础设施，[任务列表](assets/interface.json)为空，尚未接入游戏任务。

## 项目入口

- [参与贡献](CONTRIBUTING.md) · [开发入门](docs/zh_cn/developers/getting-started.md) · [Git 协作](docs/zh_cn/developers/git-workflow.md) · [发版流程](docs/zh_cn/developers/release-process.md)

- [开发者文档](docs/zh_cn/developers/README.md) · [编码规范](docs/zh_cn/developers/coding-standards.md) · [工具与调试](docs/zh_cn/developers/tools-and-debug.md)
- [Pipeline 资源](assets/resource/pipeline) · [Go Service](agent/go-service) · [C++ Agent](agent/cpp-algo)
- Windows 使用 MFAAvalonia，构建入口见 [VS Code 任务](.vscode/tasks.json) 和 [Windows 工作流](.github/workflows/install.yml)。
- Android 使用 [MaaFwApp](https://github.com/Aliothmoon/MaaFwApp)，参见[构建环境](docs/zh_cn/developers/android-build-env.md)和[打包配方](Android/profile.yaml)。

## 来源与许可

项目沿用 [MaaEnd 原版工程与技术文档](https://github.com/MaaEnd/MaaEnd/tree/261af40c2ae70b96550f8def86d6a6da6d6c28cd)，按《第七史诗》的项目结构适配。许可证见 [GNU AGPL v3.0](LICENSE)。
