# E7M-v2

基于 MaaFramework 的《第七史诗》自动化项目。当前仅提供基础设施，任务列表为空。

## 构建与调试

- [桌面装配](docs/zh_cn/developers/tools-and-debug.md#桌面装配)使用 MFAAvalonia v2.16.6。客户端和双 Agent 使用同一 MaaFramework v6.1.0-rc.1 SDK。
- [安卓构建](docs/zh_cn/developers/android-build-env.md)使用 MaaFwApp `66ba63e`，应用 ID 为 `com.aliothmoon.maafw.e7mv2`。
- [开发者文档](docs/zh_cn/developers/README.md)和 [AI 编码指南](AGENTS.md)。

## 来源

基础设施来自 E7M-Next `39d55c0`，沿用 Go 模块路径 `e7m-next/agent/go-service`。工程规范和六个技能以 [MaaEnd 261af40c2](https://github.com/MaaEnd/MaaEnd/tree/261af40c2ae70b96550f8def86d6a6da6d6c28cd) 为基础，按项目目录、宿主和实际组件适配。见 [LICENSE](LICENSE)。
