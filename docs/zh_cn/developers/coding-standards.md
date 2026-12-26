# 编码规范

## AI 编程规范

### 贡献者的职责

贡献者负责设计、审查和维护提交的代码。使用 AI 前先明确任务入口、允许的操作和成功条件。按可独立验证的步骤开发，逐项检查生成的修改。禁止只给出笼统需求就让 AI 全权开发、修复并提交 PR，也禁止提交自己无法理解或维护的代码。对于 Go、C++ 等 Custom 实现，作者须能解释其职责、失败处理和维护方式。

已有公共组件或 Pipeline 能等价实现时，优先复用。禁止为简单功能引入无必要的抽象层、过度封装或大段 Go、C++ 自定义代码。禁止提交作者无法解释或维护的黑盒实现。

> [!CAUTION]
> 编写 Pipeline 前须提供游戏截图和界面跳转依据。对每个识别节点说明识别区域、所需模板、操作目标和预期画面。缺少依据时先补齐对应素材，禁止猜测坐标或直接套用其他游戏的节点。不满足以上条件的 PR 将被直接关闭。

### 推荐的 AI 开发方式

- 先学习本项目的编码规范；自行做架构设计，或将 AI 的建议作为参考。
- 用 AI 做有目标的增量开发，自行 review 生成代码是否符合预期。
- 确认无误后再提交 PR。

### 同游戏业务参考

开发和独立审计每个模块时，除核对 [MaaEnd 参考实现](README.md#上游参考)外，还要按任务主动查找 E7M-private、E7M-Next、旧版 E7M 及其他相关工作区的同类实现。仅将其业务逻辑、操作顺序、识别方案、异常处理和历史修复作为待验证线索。优先查共享截图素材库的业务索引和已有测试样本，核实具体缺口后再索图。

**战斗胜负判定。** 开发和独立审计涉及战斗结束的模块时，按玩法对照 Bria 的[公共战斗识别](https://github.com/Kirep-06/Bria/blob/02ac0f2acb32d9edf913b2102c89cf3bb2ae98a7/app/vision/battle.py)和[竞技场识别](https://github.com/Kirep-06/Bria/blob/02ac0f2acb32d9edf913b2102c89cf3bb2ae98a7/app/vision/arena.py)，核实胜利与失败各自需要哪些画面特征、如何联合判断及是否需要连续确认。用对应玩法的胜负结算画面验证识别效果，并检查角色技能特效、剧情转场和胜负共用按钮是否会导致误判。

**不预设旧版正确。** 先核实旧方案解决的需求或问题在当前游戏和 V2 路径中是否仍然存在，再结合用户确认的设计、实际画面和现有公共组件，独立判断方案是否正确、必要且适用。发现缺陷、冗余或与 MaaEnd 架构冲突时，说明原因并避免继承。不得仅因旧版已有实现就照搬，也不得仅因 V2 与旧版行为不同就判定 V2 有缺陷。

从实际任务入口追到关键操作和结果返回，记录所用项目、版本、相关本地差异及源码位置。结合对应平台的游戏画面核实操作前提和落点，区分已接入流程、未接入代码与历史测试结果。缺少源码、访问权限或画面时说明缺口，继续核对有依据的部分。当前行为和验收结论以 V2 的实际入口、源码与验证结果为准。

MaaEnd 仍是首要架构参考。Bria 和其他 E7M 项目的架构、状态机、业务决策、重试次数及异常恢复策略均不自动获得沿用授权。按下节说明差异和实际影响，已有授权按原范围执行，仅将未授权的设计交给用户决定。

### 设计审批与独立审计

每个模块写前和交付时均须按路径说明以下内容。写前列出拟议行为，交付时核实实际行为。相同部分可合并，缺证据处标明待核实。

1. **调用依据**。注明 E7M 与[参考实现](README.md#上游参考)的版本，列出从真实任务入口到结果返回调用方的完整调用链，包含平台覆盖和公共组件，标出关键节点或函数的文件与行号。逐项对照动作、等待、补点、恢复、退出及失败传递。未接入的示例、旧代码不能单独作依据。
2. **拟改位置和权限**。写清改哪里、为什么必须有差异。原版有等价路径且符合已批准边界时直接对齐，可做必要的重构和参数调整。每项例外引用用户原话和出处，注明适用的画面、操作和范围。批准行为不等于批准任意实现。已有代码、AI 交接、测试通过均不能代替授权。
3. **须先审批的差异**。禁止擅改父场景、职责与状态归属、跳转类型、自循环、补点窗口与停止条件、异常恢复位置、退出和返回语义，禁止擅增架构、业务决策、调度器或状态机。绕开或替换公共组件前，须用具体画面和调用路径证明直接复用如何失败，给出最小方案和对其他调用方的影响。缺授权只暂停相关分支，先请用户决定。
4. **输入上限**。按一次业务请求计算首击、节点补点和组件内部重复，再计入回跳、子任务重入和上层重发。区分命中与实际输入，说明计数何时清零、等待从何时重算。没有有限上限时写明无上限和可重复路径，无法核实时标为未知。
5. **异常推演**。逐条检查适用的反例，包括首击无效或延迟生效、入口消失或移位、加载超时、弹窗后断网退标题、连续弹窗、目标短暂出现后被遮挡、最后一次成功与耗尽、子任务失败。每条写清恢复位置、原目标是否保留、是否重发、调用方收到什么结果以及成功是否代表业务达成。

逐项说明 AI 的权限边界，并列出必要依据和具体反例。

- **可直接复用**。授权范围内存在可达且等价的原版实现，按原职责复用。
- **已授权适配**。注明原版无法直接覆盖的游戏差异、用户原话与出处、适用入口和实际影响。禁止把单个模块的参数、网络处理或保护条件当作全局默认。
- **须先请示**。无授权时不得增删补点保护、改变次数、等待、恢复或失败语义，不得另造架构或扩大业务范围。说明原版做法、无法直接复用的原因和各方案后果，只暂停争议部分。

开发完成后，由未参与该改动的审计者按[模块独立审计指南](../../../.agents/skills/e7m-module-audit/SKILL.md)重新核对上述各项。未授权偏离须列为阻塞项。修复由开发者在授权范围内完成，再交独立复审。

### 跨模块补点授权

后续模块先核实 MaaEnd 对应平台的可达路径。原版有明确等价实现时优先沿用，包括单击。对原版未直接覆盖、符合下表用途的操作，可直接复用相应方案，无需逐模块重复请示。

| 操作用途 | 原版公共组件 | 每次动作后的观察窗口 | 停止条件与后续处理 |
| --- | --- | --- | --- |
| 页面导航 | `RepeatUntilFoundAction` | 6000 毫秒 | `wait_nodes` 等目标页就绪或 `__ScenePrivateNetworkVisible`。网络命中后交回原目标等待，不重发入口，仅目标就绪算成功。 |
| 弹窗关闭 | `RepeatUntilNotFoundAction` | 3000 毫秒 | `wait_node` 同时核对弹窗、关闭控件及网络无遮挡。条件失效就停止，返回父场景重新判断。 |

两种方案每次调用含首次最多尝试 3 次，每 500 毫秒轮询，沿用首次识别框，耗尽返回失败。另核算父场景重入和节点命中上限。导航窗口取自 MaaEnd 大世界开菜单，网络停止是 E7M 适配。窗口最后一次观察须明确支持补点。入口移位、黑屏或未识别的弹窗不会单独停止导航补点，须说明误点首次框的风险。

AI 不得自行给购买、刷新、消耗、领取等可能重复提交的操作增加补点，即使按钮写着“确认”。既有签到确认保留单独授权和 `max_hit: 1`。超出授权的保护、次数、等待、恢复或失败语义变更仍须先请示。

## Pipeline 低代码规范

### 命名：PascalCase

节点名称使用 PascalCase，同一任务内以任务名或模块名为前缀。例如 `AutoSellPressStockRedistribution`、`DailyProtocolPassInMenu`、`RealTimeAutoSkipEntry`。

### 识别 → 操作 → 再识别

每一步操作都基于识别。

**推荐：** 识别 A → 点击 A → 识别 B → 点击 B

**禁止：** 整体识别一次 → 点击 A → 点击 B → 点击 C

例如：

1. 在界面跳转中，需要 识别 跳转按钮 → 点击 跳转按钮 → 识别 界面已跳转完成。
   _你没法保证点完 关闭按钮 之后画面是否还和之前一样。极端情况下游戏弹出新池子公告，直接点 下一个节点 可能点到抽卡里去。_
   _你没法保证界面跳转过程中是否需要后台加载，导致画面卡住，直接点击 下一个节点 可能没有反应。_

2. 在点击会更改账号数据的按钮时，需要 识别 提交按钮 → 点击 提交按钮 → 识别 按钮点击成功。
   _你没法保证每个用户的网络都是顺畅的，点击按钮事件未与服务器成功交互，整个交互界面会卡死不动，怎么点都没反应。_

### 不要盲目重试、添加限制

**项目拒绝以下两类重试：**

1. **容易导致死循环的重试** — 失败后自身再试一次，依旧失败，无限循环直到超时。
2. **掩盖失败的重试** — 用重试糊弄过去，不去修复真正的问题。

例如：

1. 当点击没反应时再点一次。
   _通过 `pre_wait_freezes`、`post_wait_freezes` 等待画面静止，或增加中间节点确认按钮可点击后再执行。第二次点击可能已作用于下一界面的其他元素。详见 [Issue #816](https://github.com/MaaEnd/MaaEnd/issues/816)。_

2. 当某个子任务失败后再跑一次。
   _重试只能略微提高成功率，并不能根本解决问题，只会让代码变得难以维护，最后演变成，A失败了换成B试试，B失败了换成C试试，A重试3次，B重试2次，问题变得难以定位。_

3. 当一个节点出现死循环后加 `max_hit`。
   _出现死循环一般都是识别问题、逻辑缺陷导致，盲目加 `max_hit` 只会让逻辑中断，类似在代码里盲目抛异常跳出任务，出现难以预估的后果_

**推荐：** 遇到bug时找问题根因，详细到具体哪个节点失败、哪个识别不符合预期，游戏因为触发了什么导致误触/没反应，去修补对应节点的识别、操作问题。

禁止重复执行相同操作碰运气或盲目增加 `max_hit`。遇到动画卡死或网络波动时，先定位失败画面和恢复条件。需要新增有限重试时，按[设计审批与独立审计](#设计审批与独立审计)核算输入上限、说明停止条件并确认授权。

### 业务入口与恢复候选

新增正式任务或修改入口名时，将 `assets/tasks/` 中实际的 `entry` 同步到[公共失败反馈](../../../agent/go-service/taskersink/taskfail/sink.go)的 `consume`，并补充[入口测试](../../../agent/go-service/taskersink/taskfail/sink_test.go)。核对 ADB 和原生 Android 上每次正式任务最终失败只提示一次，成功、取消和重复通知均不触发新提示。不要登记内部子任务和场景测试入口。

从[标准模板](../../../tools/pipeline-generate/templates/business/)复制任务、流程、识别和用例到相应目录，改名并替换实际页面和素材。示例只演示邮箱导航，不注册任务或领取邮件。同步 `assets/interface.json`、各语言文案和[恢复规则](../../../tools/pipeline-generate/recovery-rules.mjs)。按任务名登记正式入口，启动、关闭或待迁移任务在 `exceptions` 写明入口和原因。[导航测试](startup-scene-manager.md#本地导航测试)单独登记在 `sceneTestExceptions`，默认不导入。新任务不得借用旧例外。

- 仅在首次入口选择准备动作。严格入口直接导航，`SceneTryWakeHome` 对未知画面中心单击一次，七秒未唤醒则失败，`ScenePrepareHomeStart` 允许超时重启。分别核对已在目标页、误点、导航回厅和应用重启权限。业务重入跳过首次准备。
- 复用场景接口。参考 MaaEnd `261af40c2` 的 `DailyEmailStart → SubTask(SceneEnterMenuEmail)`，E7M 的 `SceneEnterMailbox` 已在导航中处理日切，必要时会回厅。进入业务后，按提交前、已尝试提交、已确认结果区分等待和退出。只有下一步允许的操作相同才合并等待。

在 `modules` 中登记示例（仅用于说明）：

```javascript
MailboxExample: {
    entry: "MailboxExampleStart",
    date: "__MailboxExampleDate",
    skip: ["MailboxExampleStart"],
    stages: {navigate: {nodes: ["MailboxExample"]}},
},
```

默认读取模块的 `Flow.json`，多文件用 `files` 列出所有流程文件。多入口共用一个目录时用 `entries` 映射正式任务名到入口，例如竞技场 NPC 和 PVP。普通识别等待默认依次检查独立登录失效、可选的 `interrupt`、网络、日切，再处理声明了 `popup: true` 的公共弹窗。可用 `network` 指定其他网络节点名，工具负责添加回跳。用 `jumpBack` 声明已审查、返回后仍可重认的业务子链。用 `skip` 排除纯过渡、特殊终止等不应展开的节点。日切出口和无后继的终点不会被展开。

按阶段在 `stages` 中列出有动作、复杂分支或特殊等待的节点，同一节点只登记一次。用阶段的 `date` 覆盖恢复出口，`beforeDate` 可保留必须优先于日切的首个业务候选，例如商店恢复锚点。领取确认和后续无动作的回执等待都要归入提交后阶段，恢复时按新画面复核，禁止盲目重发。用 `beforePopup` 保留教学、战果等必须优先的候选。回执已确认后只完成收尾。动作返回时即使失败也可能设置锚点，不能据此推断已成交。

运行 `pnpm recovery:write` 后复核原生 JSON 差异。工具只补缺项，不改已有顺序、`on_error`、补点停止条件或子任务。冲突需人工核查。提交展开后的资源，开发、节点测试与双端打包直接使用。只读的 `pnpm check` 包含 `recovery:check`、`recovery:test` 和资源检查。静态检查只覆盖已声明文件的字符串数组 `next`，无法证明阶段选择正确，仍须核查实际入口、运行时覆盖、子链失败、重入预算和终止结果。

### 中断、消费和重启边界

- 首次唤醒的七秒仅从中心单击后的等待开始计算一次。命中已知遮挡后结束唤醒，导航按自己的规则等待，不再回跳到唤醒。低权限超时失败，高权限仅在超时后复核仍未知时申请重启。独立登录立即失败。
- 用 `InCommonPopup` 截停导航补点。由 `SceneHandleCommonPopup` 等待关闭条件或确认消失。存在但暂不可关闭时不向下尝试业务按钮。关闭期间遇到网络和日切交还原等待。逐击保护需要同帧排除遮挡时复用 `InBusinessInputClear`。
- 自动重启统一经 `SceneCloseForRestart`，命中关闭额度后才执行关闭。整项上限三次，首次唤醒、启动修复和业务恢复共享。启动修复最多一次，竞技场禁用启动修复。商店每批货架最多一次业务重启，刷新只重置本批恢复计数。独立关闭任务不占额度。一次任务以宿主投递为界，日切和子任务不清零。
- 消费和实际开战只提交一次。竞技场购旗、刷新、开战及装备确认的动作失败也转到原回执等待，禁止在错误出口直接重发或因无响应直接重启。购旗后再见缺旗框，只允许取消，直到有新战果。刷新、换组及战败优先核实真实列表。确认不了是否会重复挑战时失败退出。
- 日切已经在内层等待命中时，先结束旧回跳，交外层恢复锚点处理。已确认日切后用 `SceneWaitDateHome` 确认回厅，避免在弹窗自行消失后仍等待它出现。主线战败后保持失败返回。提交后须核实原关已通过，不能仅以重入地图的位置变化推断推进。

### 处理弹窗和加载

好的流程不是"主线能跑就行"，而是：正常主线能跑、弹窗能处理、加载能等过去，同时尽量使用线性流程以提高速度和稳定性。

服务器日期变更时，所有业务任务默认由 SceneManager 识别并关闭弹窗、处理公共前景、确认回到大厅。任务保留原上下文中的配置、计时、次数等进度，清除失效的画面状态和旧 `JumpBack` 返回路径，复用首次进入流程和原有循环，按新画面重新决策。不要直接重放旧操作或因日切丢失回执而判失败。导航、识别等故障按原流程处理，特殊业务差异单独确认。

常见做法是在 `next` 里挂：

```jsonc
"next": [
   "SceneEnterXXXSuccess", // 成功进入目标场景
   "SceneEnterXXXConfirmPopUp", // 处理弹窗。此节点不使用 JumpBack，next 连接 SceneEnterXXXSuccess，确保线性流程
   "[JumpBack]SceneWaitLoadingExit"
]
```

### 禁止硬延迟

尽可能少使用 `pre_delay`、`post_delay`、`timeout`、`on_error`。通过增加中间识别节点避免盲目 sleep。

**不要为了执行稳定而使用延迟，而是通过增加中间节点判断，因为延迟实际上是在掩盖问题，在用户设备存在高延迟时仍然不会稳定。**

> [!NOTE]
>
> 关于延迟，可扩展阅读[隔壁 ALAS 的基本运作模式](https://github.com/LmeSzinc/AzurLaneAutoScript/wiki/1.-Start#%E5%9F%BA%E6%9C%AC%E8%BF%90%E4%BD%9C%E6%A8%A1%E5%BC%8F)，其推荐的实践基本等同于我们的 `next` 字段。

### `next` 列表已是循环匹配

MaaFramework 会在未命中任何 `next` 节点时持续循环，直到任一节点命中或超时。多数中间过渡状态会在此过程中被筛掉，无需额外等待画面稳定。

需要等待画面稳定的情况只能是：

1. 后续识别依赖画面稳定**才能准确识别**。例：IMS A3 `AddItemData`，浮空回收 `AeroSalvageGridRecognition`
2. 识别在动画过渡状态提前命中，需要等待动画结束再点击。例：基建任务 DijiangRewards
3. 设计上需要在画面稳定后交付，且识别目标与画面变化的主体分属不同区域，识别目标稳定时主体画面未稳定。例：万能跳转

### wait_freezes 规范

`pre_wait_freezes` / `post_wait_freezes` 的工作原理是对指定区域连续截图，相邻两次截图之间做一次模板匹配，分数达标说明画面大致稳定。

目标匹配区域 `target` 未指定时会回退到节点 `action` 的 `target`，其进一步回退到节点识别结果 `reco.box`。注意 `target` 的默认值是识别结果 `reco.box`，不是节点里填写的 roi。

原则上，必须为 `pre_wait_freezes` 显式指明 `target` 区域，不得使用默认的 `reco.box`：`reco.box` 本身已经通过一次识别，再对这一局部进行模板匹配是无意义的，会退化为 `pre_delay`。

> [!NOTE]
>
> 节点属性 `"inverse": true`，或识别类型为 `DirectHit`（在某些情况下）时，识别结果 `reco.box` 为空，必须写明 `wait_freezes` 的 `target` 参数 ，否则会被静默跳过。

E7M 的基本框架是 _识别 -> 操作 -> 再识别_。`pre_wait_freezes` 适用于识别后不能立刻操作，`post_wait_freezes` 适用于操作后不能立刻识别。

不关联操作的仅识别节点，例如识别点击成功，随后跳转其他流程，需要确保画面稳定的，应使用 `pre_wait_freezes` 而非 `post_wait_freezes`。

多数情况下，操作后都可以立刻进行识别：`next` 列表是轮询识别，不要求一次识别直接命中。因此我们对 `post_wait_freezes` 的使用有较为严格的限制：

- 不允许在 `"action": "DoNothing"` 的节点添加 `post_wait_freezes`。`post_wait_freezes` 必须紧跟在实际动作之后。
- 应充分利用 `next` 轮询特性，不要在执行动作后的 `next` 列表中混杂 `DirectHit` 破坏轮询。
- 非 `DirectHit`，但会在画面未稳定时识别命中，并取信错误的识别结果的，应避免直接接在动作后；应改为先识别动作执行成功，再等待画面稳定，最后进行识别。

根据这些限制，`post_wait_freezes` 的应用场景只能是在执行动作后，无法识别动作执行成功，并且后续识别要求画面稳定再识别。典型的例子是 `Swipe` / `Scroll` 搭配 `ListCompleteRecognition`。

### OCR 写完整文本

`expected` 必须写完整文本，不写半截。同一个数组里并列写会出现的各语言文本，英文写成忽略大小写的宽松正则。**仅当 OCR 引擎对完整文本识别不稳定时**，才允许用片段或手写正则，此时必须在数组上方注释保留完整原文。详见下文 [OCR 与 i18n](#ocr-与-i18n)。

### 先复用，再新增

写新节点前，先查[组件指南](./components-guide.md)确认是否已有现成能力。

### 否定条件的选择

以下四种用法可按需复用[公共场景识别节点](../../../assets/resource/pipeline/Interface/InScene/Overlay.json)，无需按新增 `NotMatched` 的条件重新论证。

- **独立使用 `InNetworkClear`**。网络菱形和网络提示均未命中时成立。例如 [`SceneWaitNetworkExit`](../../../assets/resource/pipeline/Interface/SceneNetwork.json) 用它判断网络遮挡是否已消失。
- **独立使用 `InSceneClear`**。`InSceneOverlay` 列出的已知遮挡均未命中时成立，检查范围包括网络提示、签到、活动公告等。
- **组合使用 `InNetworkClear`**。例如[秘密商店刷新确认](../../../assets/resource/pipeline/SecretShop/Recognition.json)用 `And` 在同一帧识别刷新提示、确认按钮并排除网络遮挡，点击框取自确认按钮。
- **不同业务步骤重新截图后复核**。例如从货架进入购买弹窗后，可以在新截图上再次检查遮挡。前一步的识别结果只适用于当时的画面。

两个公共节点只表示当前截图未识别到对应遮挡。目标页面、按钮或操作结果仍需按业务条件确认。

其他否定条件依次判断以下方案能否满足当前调用路径。

1. 独立判断某个标志是否消失，优先使用节点级 `inverse: true`。
2. 需要先处理遮挡再继续时，优先沿用 MaaEnd 的 `next` 顺序和 `[JumpBack]`。确认返回后会重新识别原目标，且不会重新执行首击。
3. 只有同一帧必须同时满足正向和否定条件，且前两种方案无法提供等价保护时，才使用 [NotMatched](./custom.md#notmatched)。写前说明具体画面、调用位置和原版方案会漏掉的保护。已有调用不能作为其他场景直接套用的依据。

## Go Service 规范

Go Service 仅用于处理 Pipeline 难以实现的复杂图像算法或特殊交互逻辑。**整体流程仍由 Pipeline 串联，禁止在 Go 中编写大量流程代码。**

例如：商品购买任务中，Go Service 仅做价格比较、商品遍历等逻辑；打开商品详情、点击购买、回到列表等界面跳转由 Pipeline 完成。

一句话：**Pipeline 管流程，Go 管难点。**
_没有必要的 Go 逻辑会大大增加代码复杂度，造成下一位开发者开发调试极其困难、跨平台适配十分艰难_

### 回调里的句柄怎么用

从 maa-framework-go v4.0.0-beta.19 起，Custom 的 `Run`、EventSink 各方法里拿到的 `ctx`、`tasker`、`controller`、`resource` 都只是**借用**，用错了不会编译报错，而是运行时出问题：

- **只在本次回调内用。** 回调返回后这些对象全部失效（`ctx.GetTasker()` 返回 `nil`，其余方法返回 `maa.ErrClosed`）。不要存进包级变量，不要交给回调返回后还在跑的 goroutine。
- **一次回调里 controller 只取一次，取到后往下传。** 每调用一次 `GetController()`，上一次拿到的那个就被销毁了，再用它是释放后使用，go-service 会随机崩溃。`GetResource()` 同理。辅助函数需要 controller 就加一个 `*maa.Controller` 参数，不要自己再从 `ctx` 取。
- **取到后先判空。** 与客户端断连时 `GetTasker()` / `GetController()` 会返回 `nil`，而回调里的空指针 panic 会直接结束整个 go-service 进程。
- **判断控制器类型用 `pienv.ControllerType()`**，不要为此去取 controller 调 `GetInfo()`。PI 协议允许 Client 省略 `PI_CONTROLLER`，需要兜底时用 `pienv.ResolveControllerKind(ctrl)`，`ctrl` 取[上面](#回调里的句柄怎么用)已经传下来的那个，仍然不要重新 `GetController()`。
- **识别未命中返回 `nil, false`。** 返回了非 nil 的结果，即使未命中，`Box` 和 `Detail` 也会写进识别详情。

```go
// ❌ capture 内部又取了一次 controller，Run 手里的 ctrl 随即失效
ctrl := ctx.GetTasker().GetController()
img := capture(ctx)
ctrl.PostClick(x, y).Wait()

// ✅ 入口取一次并判空，往下传
tasker := ctx.GetTasker()
if tasker == nil {
    return false
}
ctrl := tasker.GetController()
if ctrl == nil {
    return false
}
img := capture(ctrl)
ctrl.PostClick(x, y).Wait()
```

完整规则见 [Go Service 编写指南](../../../.agents/skills/go-service-guide/SKILL.md) 的「句柄生命周期」一节，绑定侧的变更见 [maa-framework-go beta.19 迁移指南](https://github.com/MaaXYZ/maa-framework-go/blob/v4.0.0-beta.19/docs/migration/v4.0.0-beta.19.md)。

## Cpp Algo 规范

Cpp Algo 支持原生 OpenCV 和 ONNX Runtime，但仅推荐用于实现单个识别算法。各类操作等业务逻辑推荐用 Go Service 编写。

其余规范参考 [MaaFramework 开发规范](https://github.com/MaaXYZ/MaaFramework/blob/main/AGENTS.md#%E5%BC%80%E5%8F%91%E8%A7%84%E8%8C%83)。

## 提交前检查

默认只需要格式化，不必在本地跑全量检查：

```bash
pnpm format        # JSON/YAML 格式化
pnpm format:go     # Go 格式化（改了 agent/go-service/ 时）
pnpm format:md     # Markdown 格式化（改了 md 文档时）
uv run --group dev ruff check .  # Python 静态检查
```

本项目通过 `pnpm check` 检查资源，通过 `pnpm test` 运行节点测试。[独立测试](../../../.github/workflows/test.yml)在 Linux 构建两个 Agent 后运行节点测试，发版保留 [Windows 构建流程](../../../.github/workflows/install.yml)中的节点测试。

对应的 CI 入口见[资源检查](../../../.github/workflows/check.yml)、[格式检查](../../../.github/workflows/format.yml)、[Go 检查](../../../.github/workflows/go-check.yml)和 [Python 检查](../../../.github/workflows/lint.yml)。

## 配套文件

E7M 里一个功能改动常常不只改一个地方。

### 新增或修改任务

- `assets/tasks/*.json`
- `assets/resource/pipeline/**/*.json`
- `assets/locales/interface/*.json`（全部语言）
- `assets/interface.json`
- [Android 打包配方](../../../Android/profile.yaml)和[节点测试示例](./node-testing.md)

### 维护 Go Custom 组件

- 在对应子包 `register.go`（countdown 沿用 `registry.go`）中新增、更新或移除注册
- 新增或删除子包时，在 `agent/go-service/register.go` 的 `registerAll()` 中接入或移除
- 修改完成后重新执行 `uv run build-and-install --ci`

### 维护 Cpp Algo Custom 组件

- 在 `agent/cpp-algo/source/main.cpp` 中通过 `MaaAgentServerRegisterCustomAction` 或 `MaaAgentServerRegisterCustomRecognition` 新增、更新或移除注册
- 修改完成后重新执行 `uv run build-and-install --ci --cpp-algo`

### 维护 Custom Schema

新增、修改、重命名或删除上述任一种 Custom 组件时：

- Action 对应 `tools/schema/custom.action.schema.json`，Recognition 对应 `tools/schema/custom.recognition.schema.json`
- 注册名有变化时，更新对应 Custom Schema 的 `enum`；重命名或删除前先更新 Pipeline 中的用法
- 参数有变化时，更新对应的参数 Schema，包括参数名、类型、是否必填和取值范围等
- 删除组件或参数时，一并清理不再使用的 Schema 规则和 `$ref`
- 复杂参数可拆到 `tools/schema/components/` 后引用
- 无参数或允许任意值透传时，无需创建空参数 Schema
- 无需修改已引用上述两个 Custom Schema 的 `tools/schema/pipeline.schema.json`

> E7M 桌面端使用 MFAAvalonia。日常调试可使用[开发工具](./tools-and-debug.md#开发工具)。

## 调试工作流

### 编辑 Pipeline

修改 `assets/resource/pipeline/**/*.json` 后，在开发工具中重新加载资源即可，无需重编译。

### 编辑 Go Service

修改 `agent/go-service/` 后，必须重新编译：

```bash
uv run build-and-install --ci
```

可在 VS Code 终端的运行任务中使用 `build` 任务快捷运行，也可对 go-service 挂断点或 attach 调试。

### 编辑 `interface.json`

`assets/interface.json` 是源码主文件。修改后执行：

```bash
uv run build-and-install --ci
```

若通过工具修改了 `install/interface.json`，需手动同步回 `assets/interface.json`。

### 编辑 Cpp Algo

需要 VC 生成器和 cmake，一般开发者无需更改：

```bash
uv run build-and-install --ci --cpp-algo
```

## 资源规范

### 分辨率：720p 基准

所有图片、坐标（`roi`、`target`、`box`）均以 **1280x720** 为基准。MaaFramework 在运行时会根据用户设备自动转换。推荐使用[开发工具](./tools-and-debug.md#开发工具)进行截图和坐标换算。

### HDR / 颜色管理

**当被提示 "HDR" 或 "自动管理应用的颜色" 等功能已开启时，不要进行截图、取色等操作**，可能导致模板效果与用户实际显示不符。

### 资源文件夹链接

[默认构建任务](../../../.vscode/tasks.json)使用 `--ci` 复制资源。修改 `assets` 后重新构建，以更新 `install`。未传 `--ci` 且成功建立链接时，资源目录使用目录链接，`interface.json` 使用硬链接。文件被重写或重新检出后，硬链接可能断开。

### 文件夹命名

**资源目录下的文件夹名禁止以下划线 `_` 开头**（如 `__Private`）。Android 打包逻辑无法处理下划线开头的目录名，会导致资源无法正确打入包内。

- 文件夹统一使用无下划线的普通命名，如 `Private`、`Button`；
- 此限制仅针对**文件夹名**。任务名（pipeline JSON 中的键名）仍可使用 `__` 前缀，如 `__AutoAltClickAltKeyDownAction`，两者互不影响。

### JSON 允许注释（JSONC）

资源 JSON 一律按 JSONC 处理，可以写 `//`、`/* */` 注释和尾逗号，`.json` 后缀不代表严格 JSON。

读仓库 JSON 的代码同样要按 JSONC 解析：Go 用 `pkg/jsonclean`（或 `resource.ReadJsonResource`），C++ 用 `Common/JsoncFile.h` 的 `OpenJsoncFile`，Node 用 `jsonc-parser`，Python 用 `json5`。

上游的例外是 `assets/locales/**`：`tools/essence_filter/build_autoessence_tasks.py` 和 `tools/AutoCollectRoute/registry.py` 用严格的 `json` 读它，加注释会直接解析失败；其余写回 locale 的脚本重新序列化时也会把注释清掉。由外部工具严格解析的文件（`tools/schema/**`、`package.json` 等）同理保持严格 JSON。

`.vscode/settings.json` 的 `files.associations` 已把 `assets/**`、`tests/**` 和几个 `tools/` 子目录关联成 `jsonc`，编辑器不会报错。**在 `assets/`、`tests/` 之外新建放 JSON 的目录时，要往 `files.associations` 补一行**，否则编辑器会按严格 JSON 标红。

## OCR 与 i18n

OCR 节点会在游戏里遇到各种语言的界面，所以 `expected` 要由大家手工维护，把会出现的语言文本都写进同一个数组。界面文案有 zh_cn、zh_tw、en_us、ja_jp、ko_kr 五种语言。

### 写法要求

- `expected` 写完整文本，不要只写片段。例如应写 `这是一段示例内容`，而不是只写 `示例内容`。
- 会出现的各语言文本并列写进同一个 `expected` 数组。简中必写，就写你手头这份界面的原文；其它语言尽量一并补上，拿不到对应界面时不要凭猜测自己翻译，遇到再补。
- 仅当 OCR 引擎对完整文本识别不稳定（如夹杂百分号、特殊符号、易混字符），确需用片段或手写正则才能稳定命中时，才允许截断。**截断不是默认手段，而是兜底手段。**

截断时在数组上方用普通 JSON 注释保留**完整原文**，方便审查、多语言对照以及未来 OCR 引擎升级后恢复完整匹配。

```jsonc
// OCR 引擎对 "稳定生产 100%" 中的百分号识别不稳定，截断匹配
"expected": [
    // "稳定生产 100%"
    "稳定生产"
]
```

默认写法（推荐）。这个界面五种语言都会出现，就按遇到的写全：

```jsonc
"expected": [
    "开始追踪",
    "開始追蹤",
    "(?i)Track",
    "追跡開始",
    "추적 시작"
]
```

只在简中界面见过的节点，先只写简中；之后在别的语言下跑到这个界面，再回来把对应文本补上。

### 英文写成忽略大小写的宽松正则

OCR 对英文单词之间的空白很不稳定，可能识别成多个空格等，所以英文条目不要写纯文本，改写成忽略大小写的正则，并在单词之间用 `\\s*`：

1. 整个正则以 `(?i)` 开头，让大小写不敏感。游戏里的英文标题经常全大写，不写 `(?i)` 会识别失败。
2. 把英文里的每个空格换成 `\\s*`：正则里写作 `\s*`，JSON 字符串里反斜杠要转义，所以文件里写两个反斜杠。
3. 单词里的其它字符照抄，一般不用转义。遇到 `(`、`)`、`+`、`[`、`]` 这类需要按字面匹配的正则元字符时，在正则里前面加一个反斜杠转义。由于内容也是 JSON 字符串，这个反斜杠还要再转义一次：文件里写两个反斜杠，正则引擎才会收到一个。

例：`Send Local Clues` → `(?i)Send\\s*Local\\s*Clues`。

例如，要匹配 `Mission (Hard)` 中的括号，JSONC 文件中写 `"(?i)Mission\\s*\\(Hard\\)"`；正则引擎收到的是 `(?i)Mission\s*\(Hard\)`。

标点要单独处理：OCR 认不出引号、撇号、点号和连字符，逐个用可缺省的 `.` 代替。

- 撇号：`Friend's Price` → `(?i)Friend.?s\\s*Price`。
- 点号：`N.A` → `(?i)N.?A`。
- 连字符：`Kilo-Nova` → `(?i)Kilo.?Nova`。
- 冒号：`Photo: Autumn Gold` → `(?i)Photo.?\\s*Autumn\\s*Gold`。

### `roi_offset`

同一条文本在不同语言下的显示宽度不一样，英文和韩文往往比中文长，`roi` 只按中文框住的话，换语言后两端会被切掉。这时用 `roi_offset` 把识别范围往两边放宽，不必改动 `roi` 本身。

`roi_offset` 的四个值依次加到 `roi` 的 `[x, y, w, h]` 上，顺序是 [left, top, right, bottom]：`x` 加上第一项、`y` 加上第二项、**宽度 `w` 加上第三项**、高度 `h` 加上第四项。第三项是宽度的增量，不是右边界：左边扩 `d` 像素时，第一项写 `-d`，第三项同时也要加 `d`；左右各扩 `d` 像素时，第三项写 `2d`。

例如 `roi` 是 `[1100, 300, 120, 40]`，想左右各扩 60 像素：左边写 `-60`，第三项写 `120`（左 60 + 右 60）：

```jsonc
"roi": [
    1100,
    300,
    120,
    40
],
"roi_offset": [
    -60,
    0,
    120,
    0
]
```

最终识别范围是 `[1040, 300, 240, 40]`：`x` 从 1100 挪到 1040，宽度从 120 变成 240，右边界从 1220 扩到 1280。左右各扩多少按实际文本估；在不影响任务流程的前提下，宁可多留一点。

`only_rec: true` 的节点不用管：它不做文字检测，`roi` 框住多少就识别多少，放宽范围帮不上忙。

## 测试

E7M 使用 maa-tools 进行节点测试，详见[节点测试文档](./node-testing.md)。编写识别节点时请尽量添加测试用例。

## 常见坑

| 坑 | 处理 |
| ----------------------------------- | --------------------------------------------------------------------------------------- |
| `pnpm check` 跑不起来 | `pnpm install` |
| C++ 依赖目录缺失 | 查看 [Windows 工作流](../../../.github/workflows/install.yml)的依赖准备步骤 |
| 改了 Go 却没生效 | 忘了 `uv run build-and-install --ci` |
| 上游场景示例中直接引用了 `__ScenePrivate*` 节点 | 应引用 `Interface` 目录暴露的场景接口节点 |
| 只顾主线，不处理弹窗/加载 | 把弹窗、加载、中间态视为正常情况 |
| 改了任务但没补文案 | 文案放到 `assets/locales/` |
| 本地能跑但是其他人不行 | 开滤镜了/帧数不同/GPU不同颜色有轻微偏差,RGB卡太死了 |
