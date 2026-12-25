# E7M 开发者文档

从 [interface.json](../../../assets/interface.json) 的 `import` 找到[任务文件](../../../assets/tasks/)，再按 `entry` 追踪到 [Pipeline](../../../assets/resource/pipeline/)。例如，[启动任务](../../../assets/tasks/AndroidOpenGame.json)从 [`OpenGameToHome`](../../../assets/resource/pipeline/OpenGame.json) 进入，依次执行 `OpenGame` 和 `SceneAnyEnterHome`。关闭任务从 `CloseGame` 开始。

## 参与开发

- [贡献指南](../../../CONTRIBUTING.md)与[开发入门](getting-started.md)介绍问题反馈、环境和首个 PR。
- [Git 协作规范](git-workflow.md)说明分支、提交和合并方式，Codex 操作见 [git-workflow Skill](../../../.agents/skills/git-workflow/SKILL.md)。
- [发版流程](release-process.md)说明版本、构建产物和正式版修复同步。

## 游戏任务开发

- 新增业务先看[业务入口与恢复候选](coding-standards.md#业务入口与恢复候选)，复用[模板](../../../tools/pipeline-generate/templates/business/)并登记恢复阶段。

- [EP 主线自动推图开发交接](episode-push.md)记录任务入口、用户决定、独立复审和实测清单。
- [启动游戏与公共场景开发交接](startup-scene-manager.md)记录已确认的业务边界、原版源码、截图证据、开发顺序和验收标准。

## 工程与工具

| 文档 | 内容 |
| --- | --- |
| [组件指南](components-guide.md) | 项目架构、修改入口和组件目录 |
| [编码规范](coding-standards.md) | Pipeline、Go、C++、资源与 OCR 规范 |
| [工具与调试](tools-and-debug.md) | 开发工具和 Windows 构建入口 |
| [Android 构建环境](android-build-env.md) | SDK、NDK、JDK 和打包入口 |
| [节点测试](node-testing.md) | 截图用例、命中框与测试命令 |
| [节点取反与截图测试排查交接](inverse-recognition-followup.md) | 8 个回厅用例的失败现场、独立复现和上游跟进 |

## 组件与示例

- [Custom 动作与识别](custom.md)
- [Go Service 公共包](go-service-pkg.md)
- [RecoGrid 与 GridTracker](components/recogrid-engine.md)
- [MaaEnd 通用按钮示例](common-buttons.md)

## 上游参考

E7M 复用 [MaaEnd 工程与文档](https://github.com/MaaEnd/MaaEnd/tree/261af40c2ae70b96550f8def86d6a6da6d6c28cd)。本文档中的“参考实现”和“原版”均指 MaaEnd 对应版本。其他游戏的按钮、截图和流程仅供理解组件用法。E7M 的任务入口、识别条件和操作结果须以本仓库的配置、源码与游戏画面为准。

开发和审计优先采用用户或模块交接指定的版本。未指定时，按[独立审计指南](../../../.agents/skills/e7m-module-audit/SKILL.md#核对参考实现)查找同级源码，记录实际提交与本地差异。按[设计审批与独立审计](coding-standards.md#设计审批与独立审计)核对两个项目在各平台的可达路径、输入上限与异常恢复。缺少源码时列明缺口，不能用文档示例推断实际行为。

其他 E7M 项目和 [Bria](https://github.com/Kirep-06/Bria) 用于[同游戏业务参考](coding-standards.md#同游戏业务参考)。例如，主线特殊剧情可参考 Bria 的连续帧判断。涉及战斗结束时，重点核对对应玩法的胜利与失败判定。即使 MaaEnd 没有对应玩法，也应查找已有的《第七史诗》实现，说明哪些行为已有依据、哪些设计仍需用户决定。

- [英文开发者文档](https://github.com/MaaEnd/MaaEnd/blob/261af40c2ae70b96550f8def86d6a6da6d6c28cd/docs/en_us/developers/README.md)

- [MaaEnd 开发者文档目录](https://github.com/MaaEnd/MaaEnd/blob/261af40c2ae70b96550f8def86d6a6da6d6c28cd/docs/zh_cn/developers/README.md)包括场景导航、原游戏任务维护和贡献指南。
- [MaaFramework Pipeline 协议](https://maafw.com/docs/3.1-PipelineProtocol/)
