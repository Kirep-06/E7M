# E7M 开发者文档

E7M 的游戏任务尚未接入。下表链接到当前仓库的文档，涉及其他游戏的流程与截图沿用 MaaEnd 示例。

## 参与开发

- [贡献指南](../../../CONTRIBUTING.md)与[开发入门](getting-started.md)介绍问题反馈、环境和首个 PR。
- [Git 协作规范](git-workflow.md)说明分支、提交和合并方式，Codex 操作见 [git-workflow Skill](../../../.agents/skills/git-workflow/SKILL.md)。
- [发版流程](release-process.md)说明版本、构建产物和正式版修复同步。

## 游戏任务开发

- [启动游戏与公共场景开发交接](startup-scene-manager.md)记录已确认的业务边界、原版源码、截图证据、开发顺序和验收标准。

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

- [MaaEnd 开发者文档目录](https://github.com/MaaEnd/MaaEnd/blob/261af40c2ae70b96550f8def86d6a6da6d6c28cd/docs/zh_cn/developers/README.md)包括场景导航、原游戏任务维护和贡献指南。
- [MaaFramework Pipeline 协议](https://maafw.com/docs/3.1-PipelineProtocol/)
