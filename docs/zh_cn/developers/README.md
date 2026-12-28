# E7M 开发者文档

从 [interface.json](../../../assets/interface.json) 的 `import` 找到[任务文件](../../../assets/tasks/)，再按 `entry` 追踪到 [Pipeline](../../../assets/resource/pipeline/)。例如，[启动任务](../../../assets/tasks/AndroidOpenGame.json)从 [`OpenGameToHome`](../../../assets/resource/pipeline/OpenGame.json) 进入，依次执行 `OpenGame` 和 `SceneAnyEnterHome`。关闭任务从 `CloseGame` 开始。

## 参与开发

- [开发入门](getting-started.md) · [贡献指南](../../../CONTRIBUTING.md) · [Git 协作规范](git-workflow.md) · [发版流程](release-process.md)
- [业务入口与恢复候选](coding-standards.md#业务入口与恢复候选)介绍如何使用[业务模板](../../../tools/pipeline-generate/templates/business/)登记新任务。
- [启动与公共场景](startup-scene-manager.md)说明导航接口、异常恢复和本地测试方法。
- [主线自动推图](episode-push.md)说明寻关、备战和进度统计。
- [流程回归与验收](quality-assurance.md) · [视觉算法对照测试](algorithm-research.md)

## 工程与工具

| 文档 | 内容 |
| --- | --- |
| [组件指南](components-guide.md) | 项目架构、修改入口和组件目录 |
| [编码规范](coding-standards.md) | Pipeline、Go、C++、资源与 OCR 规范 |
| [工具与调试](tools-and-debug.md) | 开发工具和 Windows 构建入口 |
| [Android 构建环境](android-build-env.md) | SDK、NDK、JDK 和打包入口 |
| [节点测试](node-testing.md) | 截图用例、命中框与测试命令 |

## 组件与示例

- [Custom 动作与识别](custom.md)
- [Go Service 公共包](go-service-pkg.md)
- [RecoGrid 与 GridTracker](components/recogrid-engine.md)
- [MaaEnd 通用按钮示例](common-buttons.md)

## 上游参考

E7M 复用 [MaaEnd 工程与文档](https://github.com/MaaEnd/MaaEnd/tree/261af40c2ae70b96550f8def86d6a6da6d6c28cd)。本文档中的“参考实现”和“原版”均指 MaaEnd 对应版本。其他游戏的按钮、截图和流程仅供理解组件用法。E7M 的任务入口、识别条件和操作结果须以本仓库的配置、源码与游戏画面为准。

主线剧情识别还参考了 [Bria](https://github.com/Kirep-06/Bria)，详见[素材来源](episode-push.md#素材来源)。

- [英文开发者文档](https://github.com/MaaEnd/MaaEnd/blob/261af40c2ae70b96550f8def86d6a6da6d6c28cd/docs/en_us/developers/README.md)

- [MaaEnd 开发者文档目录](https://github.com/MaaEnd/MaaEnd/blob/261af40c2ae70b96550f8def86d6a6da6d6c28cd/docs/zh_cn/developers/README.md)包括场景导航、原游戏任务维护和贡献指南。
- [MaaFramework Pipeline 协议](https://maafw.com/docs/3.1-PipelineProtocol/)
