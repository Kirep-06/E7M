# 组件指南

本文介绍 E7M 的项目架构和可复用组件。开始写新节点前，请先查阅本文确认是否已有现成能力。

## 项目架构

E7M 基于 [MaaFramework](https://github.com/MaaXYZ/MaaFramework)，主体流程采用 [Pipeline JSON 低代码](../../../assets/resource/pipeline)，复杂逻辑通过 [Go Service](../../../agent/go-service) 或 [C++ Agent](../../../agent/cpp-algo) 实现。若有意加入开发，可以先阅读 [MaaFramework 相关文档](https://maafw.com/)，也可以查看 [MaaFramework 教学视频](https://www.bilibili.com/video/BV1yr421E7MW)（较旧，以文档为主）。

项目可以理解为四层：

1. `assets/interface.json` — 定义项目入口、控制器、资源、任务导入列表、Agent 启动项。
2. `assets/tasks/**/*.json` — 任务的展示、入口节点和可选项。当前由 `import` 导入启动、关闭和场景测试任务。
3. `assets/resource/pipeline/**/*.json` — 定义"识别什么、点哪里、下一步去哪"。**日常开发最常改的一层。**
4. `agent/go-service/**` 和 `agent/cpp-algo/**` — 仅放 Pipeline 难以表达的复杂逻辑（复杂识别、计算、遍历、特殊交互）。跨业务复用的工具在 `agent/go-service/pkg/`，见 [Go Service `pkg/` 公共包](./go-service-pkg.md)。

一条任务的执行路径：

`界面任务(Task) → 进入 Pipeline 节点 → 识别/操作循环 → 必要时调用 Go 或 C++ 组件`

**开发新功能时，优先复用任务配置与 Pipeline 节点。**

## 判断"这次改动该改哪"

| 改动类型 | 该看哪里 |
| -------------------------------- | ------------------------------------- |
| 界面文案、任务名、选项文案 | `assets/locales/interface/*.json`（全部语言） |
| 任务编排、入口节点、UI 选项 | `assets/tasks/**/*.json` |
| 识别、点击、跳转、等待、流程细节 | `assets/resource/pipeline/**/*.json` |
| 复杂逻辑（算法、遍历、计算） | `agent/go-service/**`；单个识别算法（OpenCV / ONNX）在 `agent/cpp-algo/**` |
| 跨业务通用工具（And 解包、表达式、OCR 数值、i18n…） | `agent/go-service/pkg/**`（[文档](./go-service-pkg.md)） |

## Pipeline 可复用节点

先查 [Common](../../../assets/resource/pipeline/Common) 和 [Interface](../../../assets/resource/pipeline/Interface)。[大厅与加载](../../../assets/resource/pipeline/Interface/Scene.json)提供回厅和等待接口，[邮箱与秘密商店](../../../assets/resource/pipeline/Interface/SceneNavigation.json)提供导航接口。下表列出 MaaEnd 的界面示例，具体节点及调用条件以 E7M 源码为准。

| 节点 | 说明 | 文档 |
| ------------ | -------------------------------------- | ---------------------------------------- |
| 通用按钮 | 白色/黄色确认、取消、关闭、传送等 | [common-buttons.md](./common-buttons.md) |
| InScene | 万能场景识别：判断当前画面所在场景 | [in-scene.md](https://github.com/MaaEnd/MaaEnd/blob/261af40c2ae70b96550f8def86d6a6da6d6c28cd/docs/zh_cn/developers/in-scene.md) |
| SceneManager | 万能跳转：从任意界面自动导航到目标场景 | [scene-manager.md](https://github.com/MaaEnd/MaaEnd/blob/261af40c2ae70b96550f8def86d6a6da6d6c28cd/docs/zh_cn/developers/scene-manager.md) |

## Custom 可复用节点

下列 MaaEnd 节点基于 Go/C++ 实现，具有高业务化特点。根据[编码规范](./coding-standards.md#go-service-规范)，不应在非必要情况下使用。E7M 已接入的 Go 组件见 [registerAll](../../../agent/go-service/register.go)，C++ 构建目标见 [CMakeLists.txt](../../../agent/cpp-algo/source/CMakeLists.txt)。

| 节点 | 说明 | 文档 |
| ----------------------------------------------- | ----------------------------------------------------------- | -------------------------------------------------------------------------- |
| SubTask / ClearHitCount / ExpressionRecognition | 子任务调度、计数清理、表达式识别 | [custom.md](./custom.md) |
| AutoDelivery | 单入口完成仓储取货与终点交付，并提供阶段出口 anchor | [components/auto-delivery.md](https://github.com/MaaEnd/MaaEnd/blob/261af40c2ae70b96550f8def86d6a6da6d6c28cd/docs/zh_cn/developers/components/auto-delivery.md) |
| AutoFight | 战斗内自动操作 | [components/auto-fight.md](https://github.com/MaaEnd/MaaEnd/blob/261af40c2ae70b96550f8def86d6a6da6d6c28cd/docs/zh_cn/developers/components/auto-fight.md) |
| CharacterController | 角色视角旋转、移动、朝向目标 | [components/character-controller.md](https://github.com/MaaEnd/MaaEnd/blob/261af40c2ae70b96550f8def86d6a6da6d6c28cd/docs/zh_cn/developers/components/character-controller.md) |
| BetterSliding | 离散数量滑条调节 | [components/better-sliding.md](https://github.com/MaaEnd/MaaEnd/blob/261af40c2ae70b96550f8def86d6a6da6d6c28cd/docs/zh_cn/developers/components/better-sliding.md) |
| MapLocator | AI + CV 小地图定位 | [components/map-locator.md](https://github.com/MaaEnd/MaaEnd/blob/261af40c2ae70b96550f8def86d6a6da6d6c28cd/docs/zh_cn/developers/components/map-locator.md) |
| MapNavigator | 自动寻路：给定目标坐标免录制直达，含交互/过图的路线支持录制 | [components/map-navigator.md](https://github.com/MaaEnd/MaaEnd/blob/261af40c2ae70b96550f8def86d6a6da6d6c28cd/docs/zh_cn/developers/components/map-navigator.md) |
| WorldMap | 大地图坐标识别：给定区域与底图坐标，确认图标后交回屏幕位置 | [components/world-map.md](https://github.com/MaaEnd/MaaEnd/blob/261af40c2ae70b96550f8def86d6a6da6d6c28cd/docs/zh_cn/developers/components/world-map.md) |
| RecoGrid / GridTracker / EssenceGrid | C++ 单帧网格识别、跨帧追踪与基质业务适配 | [components/recogrid-engine.md](./components/recogrid-engine.md) |
| IconRecognition | C++ 物品图标识别、固定 ROI 和 Maa Custom Recognition | [components/icon-recognition.md](https://github.com/MaaEnd/MaaEnd/blob/261af40c2ae70b96550f8def86d6a6da6d6c28cd/docs/zh_cn/developers/components/icon-recognition.md) |
| CharacterRecognition | C++ 干员头像识别，ROI 可选、默认全屏 | [components/character-recognition.md](https://github.com/MaaEnd/MaaEnd/blob/261af40c2ae70b96550f8def86d6a6da6d6c28cd/docs/zh_cn/developers/components/character-recognition.md) |
| IMS | 物品管理系统：A2 同步 / A1 加减 / A3 累加 / A4 设值，R1 数量 / R2 就绪 | [components/ims.md](https://github.com/MaaEnd/MaaEnd/blob/261af40c2ae70b96550f8def86d6a6da6d6c28cd/docs/zh_cn/developers/components/ims.md) |
| EveryNthHit / EveryNthHitReset | 每 N 次评估命中一次 / 清零计数 | [custom.md](./custom.md) |
| RunOnce / RunOnceReset | 整个运行只命中一次 / 重置后再命中一次 | [custom.md](./custom.md) |

## MaaEnd 任务维护文档

以下为上游业务示例。

| 任务 | 文档 |
| ------------------------- | ------------------------------------------------------------------------ |
| AutoStockpile 自动囤货 | [tasks/auto-stockpile-maintain.md](https://github.com/MaaEnd/MaaEnd/blob/261af40c2ae70b96550f8def86d6a6da6d6c28cd/docs/zh_cn/developers/tasks/auto-stockpile-maintain.md) |
| DijiangRewards 基建任务 | [tasks/dijiang-rewards-maintain.md](https://github.com/MaaEnd/MaaEnd/blob/261af40c2ae70b96550f8def86d6a6da6d6c28cd/docs/zh_cn/developers/tasks/dijiang-rewards-maintain.md) |
| CreditShopping 信用点商店 | [tasks/credit-shopping-maintain.md](https://github.com/MaaEnd/MaaEnd/blob/261af40c2ae70b96550f8def86d6a6da6d6c28cd/docs/zh_cn/developers/tasks/credit-shopping-maintain.md) |
| AutoStockStaple 稳定需求物资 | [tasks/auto-stockstaple-maintain.md](https://github.com/MaaEnd/MaaEnd/blob/261af40c2ae70b96550f8def86d6a6da6d6c28cd/docs/zh_cn/developers/tasks/auto-stockstaple-maintain.md) |
| EnvironmentMonitoring 环境监测 | [tasks/environment-monitoring-maintain.md](https://github.com/MaaEnd/MaaEnd/blob/261af40c2ae70b96550f8def86d6a6da6d6c28cd/docs/zh_cn/developers/tasks/environment-monitoring-maintain.md) |
| OutpostTrading 据点交易 | [tasks/outpost-trading-maintain.md](https://github.com/MaaEnd/MaaEnd/blob/261af40c2ae70b96550f8def86d6a6da6d6c28cd/docs/zh_cn/developers/tasks/outpost-trading-maintain.md) |
| SeizeDeliveryJobs 抢委托送货 | [tasks/seize-delivery-jobs-maintain.md](https://github.com/MaaEnd/MaaEnd/blob/261af40c2ae70b96550f8def86d6a6da6d6c28cd/docs/zh_cn/developers/tasks/seize-delivery-jobs-maintain.md) |
| GiftOperator 赠送干员礼物 | [tasks/gift-operator-maintain.md](https://github.com/MaaEnd/MaaEnd/blob/261af40c2ae70b96550f8def86d6a6da6d6c28cd/docs/zh_cn/developers/tasks/gift-operator-maintain.md) |
| DeliveryJobs 转交委托 | [tasks/delivery-jobs-maintain.md](https://github.com/MaaEnd/MaaEnd/blob/261af40c2ae70b96550f8def86d6a6da6d6c28cd/docs/zh_cn/developers/tasks/delivery-jobs-maintain.md) |

## 外部文档

- [MaaFramework 官方文档](https://maafw.com/)
- [Pipeline 协议](https://github.com/MaaXYZ/MaaFramework/blob/main/docs/zh_cn/3.1-%E4%BB%BB%E5%8A%A1%E6%B5%81%E6%B0%B4%E7%BA%BF%E5%8D%8F%E8%AE%AE.md)
- [项目接口 V2](https://github.com/MaaXYZ/MaaFramework/blob/main/docs/zh_cn/3.3-ProjectInterfaceV2%E5%8D%8F%E8%AE%AE.md)
