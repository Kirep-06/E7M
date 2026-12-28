---
name: pipeline-guide
description: E7M Pipeline JSON 编写指南。基于 MaaFramework Pipeline 协议，提供节点命名、识别算法、动作类型、流程控制、可复用节点等编码规范与模式参考。在编写、修改或审查 Pipeline JSON、设计节点流程、使用 TemplateMatch/OCR/Custom 识别或 Click/Swipe 动作时使用。
---

# E7M Pipeline 编写指南

协议字段和默认值查 [field-reference.md](field-reference.md) 或 [PipelineProtocol](https://github.com/MaaXYZ/MaaFramework/blob/main/docs/en_us/3.1-PipelineProtocol.md)。本文只写 E7M 自己的约定，完整理由见 `docs/zh_cn/developers/coding-standards.md`。

## 流程

改动流程先执行[设计审批与独立审计](../../../docs/zh_cn/developers/coding-standards.md#设计审批与独立审计)。核实当前框架对普通跳转、`JumpBack`、`on_error` 和 `SubTask` 的处理，逐条检查返回后是否重进首击节点。改完交独立复审。

- 每次点击都基于识别结果，点击后用识别确认画面变了，不假设操作后的状态。
- `next` 覆盖这一步有证据的正常去向和可处理的阻塞画面（弹窗、加载），力争一次截图命中；不预加不相关的全局兜底。
- 不用 `pre_delay` / `post_delay` / `timeout` 换稳定，不靠重复点击、重试或 `max_hit` 掩盖识别问题。
- 原版按识别结果停止的补点属于既有流程。核对 [RepeatUntil 组件](../../../docs/zh_cn/developers/custom.md#repeatuntilfoundaction--repeatuntilnotfoundaction) 的等待条件、次数、窗口和失败去向，不擅自删减或改成单击等待。按[补点条件与上限](../../../docs/zh_cn/developers/coding-standards.md#补点条件与上限)核同一操作含首击最多三击。每击前重识别，使用最新可点击区域，核实身份、遮挡及消费价量。目标存疑即停。付款、刷新、购旗等消费操作即使原交易已经发生或未收到回执，只要原窗同一按钮持续可用，商品、币种、价格、数量和意图一致，网络正常、无遮挡且多次稳定复核无进展，仍允许按最新框补点。含首击跨重入最多三次，不能固定连点。出现结果页或正常转场就按新画面处理。竞技场恢复条件见[中断、消费和重启边界](../../../docs/zh_cn/developers/coding-standards.md#中断消费和重启边界)。
- 不需要等待的节点显式写 `rate_limit` / `pre_delay` / `post_delay` 为 0：协议默认 `rate_limit=1000ms`、`pre_delay/post_delay=200ms`。`tools/add_node_defaults.py` 会为 Common 节点补齐这些字段。

## 业务恢复

按[入口与恢复候选](../../../docs/zh_cn/developers/coding-standards.md#业务入口与恢复候选)选择首次唤醒、导航回厅和重启权限。用[业务模板](../../../tools/pipeline-generate/templates/business/)起步，在 [recovery-rules.mjs](../../../tools/pipeline-generate/recovery-rules.mjs) 登记任务、流程文件和例外。同目录多入口用 `entries`。核对 `interrupt`、`popup` 与阶段优先级，检查现有等待和 `on_error` 是否可能重发。遵循[中断、消费和重启边界](../../../docs/zh_cn/developers/coding-standards.md#中断消费和重启边界)，未经用户要求不得自行添加消费安全策略，实机测试预算不得写入正式流程。自动重启经 `SceneCloseForRestart` 共用整项额度。运行 `pnpm recovery:write` 并复核展开结果，再跑 `pnpm check` 和适用的节点测试。禁止为通过检查将业务整组排除。

## wait_freezes

只在画面不稳定会导致识别错误时用：

- `pre_wait_freezes` 显式写 `target`。默认的 `reco.box` 已识别过，对它比对等于 `pre_delay`；`inverse` 或 `DirectHit` 节点的 `reco.box` 为空，不写 `target` 会被静默跳过。
- `post_wait_freezes` 只用在无法识别动作已生效、后续识别又要求画面稳定的场景，典型是 `Swipe` / `Scroll` 后接列表识别。`DoNothing` 节点不加。

## 命名与格式

- 节点名用 PascalCase，以任务名或模块名为前缀。内部节点以 `__` 开头。
- 坐标、ROI、图片以 1280×720 为基准。优先使用无损截图，也可从清晰无遮挡的录屏帧裁剪正式模板，按[截图与录屏帧](../../../docs/zh_cn/developers/coding-standards.md#截图与录屏帧)标注来源并用其他正例和易混淆的反例验证。
- 颜色匹配用 HSV（`method: 40`）或灰度（`method: 6`），不直接卡 RGB。

## OCR

- `expected` 写完整文本。同一个数组里并列写会出现的各语言文本：简中必写，其它语言拿不到界面时不要自己翻译。
- 英文写成 `(?i)` 开头、空格换成 `\\s*` 的宽松正则，标点处理见 coding-standards 的「英文写成忽略大小写的宽松正则」。
- 只有完整文本识别不稳定时才截断，并在数组上方注释保留原文：

```jsonc
// OCR 引擎对 "稳定生产 100%" 中的百分号识别不稳定，截断匹配
"expected": [
    // "稳定生产 100%"
    "稳定生产"
]
```

- 其它语言文本更长时用 `roi_offset` 放宽范围，第三项是宽度增量，不是右边界。

## 先复用

按[否定条件的选择](../../../docs/zh_cn/developers/coding-standards.md#否定条件的选择)，可独立使用 `InNetworkClear` 或 `InSceneClear`，可将 `InNetworkClear` 与正向识别组合，也可在不同业务步骤重新截图后复核遮挡。上述复用无需按新增 `NotMatched` 的条件重新论证。

其他否定条件先核对节点级 `inverse` 和[参考实现](../../../docs/zh_cn/developers/README.md#上游参考)的 `next` 优先级、`[JumpBack]`。只有必须同帧排除且原版流程无法等价保护时，才使用 [NotMatched](../../../docs/zh_cn/developers/custom.md#notmatched)。`And`、`Or` 子识别不继承节点级 `inverse`，点击框取自正向条件。

写新节点前先查[组件指南](../../../docs/zh_cn/developers/components-guide.md)，再核对控制器覆盖和实际注册的组件。业务节点只调用 [Interface](../../../assets/resource/pipeline/Interface/) 下的公共场景接口，禁止直接引用 `__ScenePrivate*`。

- 回到大厅用 `SceneAnyEnterHome`，等待加载结束用 `SceneWaitLoadingExit`，见 [Scene.json](../../../assets/resource/pipeline/Interface/Scene.json)。
- 进入邮箱用 `SceneEnterMailbox`，进入秘密商店用 `SceneEnterSecretShop`，见 [SceneNavigation.json](../../../assets/resource/pipeline/Interface/SceneNavigation.json)。导航成功只表明到达目标页面。
- [通用按钮示例](../../../docs/zh_cn/developers/common-buttons.md)和 [MaaEnd 场景管理](https://github.com/MaaEnd/MaaEnd/blob/261af40c2ae70b96550f8def86d6a6da6d6c28cd/docs/zh_cn/developers/scene-manager.md)供对照设计。使用 [Custom 组件](../../../docs/zh_cn/developers/custom.md)前核对本地注册与参数。

例如，[邮箱导航测试](../../../assets/tasks/SceneNavigationTest.json)直接把 `entry` 设为 `SceneEnterMailbox`。排查导航失败时，从这个节点的 `next` 顺序检查前景处理、目标页识别和回厅路径。

新增任务还要同步 `assets/tasks/`、`assets/interface.json`、`assets/locales/interface/*.json`。新增正式任务或修改入口名时，按[业务入口与恢复候选](../../../docs/zh_cn/developers/coding-standards.md#业务入口与恢复候选)将实际 `entry` 登记到公共失败反馈并补测试。改动识别节点后运行 `pnpm test`，用例写法见[节点测试](../../../docs/zh_cn/developers/node-testing.md)。
