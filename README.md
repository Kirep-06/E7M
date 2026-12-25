# E7M

E7M 是基于 [MaaFramework](https://github.com/MaaXYZ/MaaFramework) 的《第七史诗》自动化项目。本分支用于开发 V2，支持 Windows 连接 ADB 和 Android 本机运行。已接入游戏启动和关闭任务。回到大厅、进入邮箱和进入秘密商店的入口用于验证场景导航，详见[任务配置](assets/tasks)。

## 项目入口

- [参与贡献](CONTRIBUTING.md) · [开发入门](docs/zh_cn/developers/getting-started.md) · [Git 协作](docs/zh_cn/developers/git-workflow.md) · [发版流程](docs/zh_cn/developers/release-process.md)
- [开发者文档](docs/zh_cn/developers/README.md) · [编码规范](docs/zh_cn/developers/coding-standards.md) · [工具与调试](docs/zh_cn/developers/tools-and-debug.md)
- [Pipeline 资源](assets/resource/pipeline) · [Go Service](agent/go-service) · [C++ Agent](agent/cpp-algo)
- Windows 使用 MFAAvalonia，构建入口见 [VS Code 任务](.vscode/tasks.json) 和 [Windows 工作流](.github/workflows/install.yml)。
- Android 使用 [MaaFwApp](https://github.com/Aliothmoon/MaaFwApp)，参见[构建环境](docs/zh_cn/developers/android-build-env.md)和[打包配方](Android/profile.yaml)。

## 致谢与技术来源

E7M 复用了 [MaaEnd 的工程代码与技术文档](https://github.com/MaaEnd/MaaEnd/tree/261af40c2ae70b96550f8def86d6a6da6d6c28cd)，并针对《第七史诗》实现登录恢复、大厅识别和场景导航。感谢上游贡献者。开发时请查阅[参考版本与适配说明](docs/zh_cn/developers/README.md#上游参考)。项目许可证见 [GNU AGPL v3.0](LICENSE)。
