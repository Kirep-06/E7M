# 组件指南

本文介绍 E7M-v2 的项目架构和可复用组件。开始写新节点前，请先查阅本文确认是否已有现成能力。

## 项目架构

E7M-v2 基于 [MaaFramework](https://github.com/MaaXYZ/MaaFramework)，主体流程采用 [Pipeline JSON 低代码](../../../assets/resource/pipeline)，复杂逻辑通过 [go-service](../../../agent/go-service) 编码实现。若有意加入开发，可以先阅读 [MaaFramework 相关文档](https://maafw.com/)，也可以查看 [MaaFramework 教学视频](https://www.bilibili.com/video/BV1yr421E7MW)（较旧，以文档为主）。

项目可以理解为四层：

1. `assets/interface.json` — 定义项目入口、控制器、资源、任务导入列表、Agent 启动项。
2. `assets/tasks/**/*.json`（后续授权后再接入） — 定义任务在 UI 里的展示、入口节点、可选项。
3. `assets/resource/pipeline/**/*.json` — 定义"识别什么、点哪里、下一步去哪"。**日常开发最常改的一层。**
4. `agent/go-service/**` — 仅放 Pipeline 难以表达的复杂逻辑（复杂识别、计算、遍历、特殊交互）。跨业务复用的工具在 `agent/go-service/pkg/`，见 [Go Service `pkg/` 公共包](./go-service-pkg.md)。

一条任务的执行路径：

`界面任务(Task) → 进入 Pipeline 节点 → 识别/操作循环 → 必要时调用 Go 自定义逻辑`

**大多数功能修改优先写在 Task + Pipeline，不是先写 Go。**

## 判断"这次改动该改哪"

| 改动类型 | 该看哪里 |
| -------------------------------- | ------------------------------------- |
| 界面文案、任务名、选项文案 | `assets/locales/interface/*.json`（全部语言） |
| 任务编排、入口节点、UI 选项 | `assets/tasks/**/*.json`（后续授权后再接入） |
| 识别、点击、跳转、等待、流程细节 | `assets/resource/pipeline/**/*.json` |
| 复杂逻辑（算法、遍历、计算） | `agent/go-service/**`；单个识别算法（OpenCV / ONNX）在 `agent/cpp-algo/**` |
| 跨业务通用工具（And 解包、表达式、OCR 数值、i18n…） | `agent/go-service/pkg/**`（[文档](./go-service-pkg.md)） |

## Pipeline 可复用节点

入口见 [interface.json](../../../assets/interface.json)，首期 `task` 为空，无任务导入。无通用游戏按钮，见[按钮说明](common-buttons.md)。

| 文件 | 输入、结果与限制 |
| --- | --- |
| [Status](../../../assets/resource/pipeline/Common/Status.json) | `EmptyNode` 空操作，`FailedNode` 调用 `FalseAction` 返回失败，`StopNode` 使用 `StopTask`。均不识别游戏画面。上游调用分别见 AutoStockStaple/Wuling.json:349、AutoEcoFarm/MapFilter.json:129、YuanyuanManor/Main.json:24。 |
| [Controller](../../../assets/resource/pipeline/Common/Controller.json) | `IsWin32FrontController` 只检查 Win32-Front，当前两端都不应命中。上游 SceneManager/SceneLoading.json:274 引用。 |
| [AutoAltClick](../../../assets/resource/pipeline/Common/Private/AutoAltClick/Action.json) | 子动作由 Go `autoalt` 按识别框调用。按键、点击和滑动依赖控制器。检查 [ADB 覆盖](../../../assets/resource_adb/pipeline/Common/Private/AutoAltClick/Action.json)，不要直接把组合键用于触屏。 |

## Custom 可复用节点

- [Go 动作与识别](custom.md) 与 [Go 公共包](go-service-pkg.md)。识别数字并判断条件可直接查 [ExpressionRecognition](custom.md#expressionrecognition)。
- [RecoGrid / GridTracker 架构指南](components/recogrid-engine.md)

- [C++ 启动与公共工具](../../../agent/cpp-algo/REUSE.md)、[RecoGrid](../../../agent/cpp-algo/source/RecoGrid/README.md)、[GridTracker](../../../agent/cpp-algo/source/GridTracker/README.md)。
- [构建校验](tools-and-debug.md) 与 [Android](android-build-env.md)。
