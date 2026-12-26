# 启动游戏与公共场景开发交接

本文记录 ADB 启动游戏、登录恢复和公共场景的职责与验收范围。更新于 2026-12-26。

## 接手入口

优先使用当前任务所在的 worktree，在其中运行 `git rev-parse --show-toplevel` 确认根目录。V2 的开发基线为 `dev`。场景实现及截图用例已随 `cdbafed` 提交。接手时以实际分支、提交和工作区差异为准。

原分支 `refactor/adb-scenes` 从旧仓库 `8b9cee1` 开始开发。迁移后，`8b9cee1` 对应 `3d707ba`，`16d435f` 对应 `cdbafed`。下文的旧提交号和未提交状态用于追溯当时的现场。

[项目接口](../../../assets/interface.json)使用 `ADB` 和 `Default`，加载 `resource` 与 `resource_adb`。从 [启动游戏](../../../assets/tasks/AndroidOpenGame.json) 进入 [`OpenGameToHome`](../../../assets/resource/pipeline/OpenGame.json)，先执行 `OpenGame`，再调用 [`SceneAnyEnterHome`](../../../assets/resource/pipeline/Interface/Scene.json) 确认到厅。

1. 收到开发指令后，先核对当前分支、工作区改动和接口现状。读 [AGENTS.md](../../../AGENTS.md)、[编码规范](coding-standards.md)、[Pipeline 指南](../../../.agents/skills/pipeline-guide/SKILL.md)、[截图测试指南](../../../.agents/skills/e7m-test-image/SKILL.md)及[节点测试手册](node-testing.md)。涉及 Go 时读 [Go 指南](../../../.agents/skills/go-service-guide/SKILL.md)。
2. 先读下文列出的 MaaEnd 启动和场景入口，再对照 E7M 的实际截图。已有对应实现的架构、流程、异常处理和代码尽量原样复用，只改游戏差异。已确认事项无需再次询问。缺图只影响依赖该图的分支。
3. 接到核查任务时只执行[独立只读复审](#独立只读复审)。下文开发计划和修复建议供对照，不授权改动。
4. 参考仓库和本机共享素材保持只读。当前交接不授权提交、推送或修改共享资料。完成各阶段后在开发会话中回报变更、证据、未验项及下一步。

## 本地导航测试

源码和双端 CI 包默认隐藏公共场景测试。开发者可在本地开启[邮箱和秘密商店导航测试](../../../assets/tasks/SceneNavigationTest.json)，独立回厅测试保持隐藏。打包检查见[发布前后](release-process.md#发布前后)。

在开发短分支的独立工作区根目录运行 `node tools/pipeline-generate/scene-tests.mjs --enable`，再按常规流程构建或更新本地客户端。该命令会修改 `assets/interface.json`。测试结束后运行 `node tools/pipeline-generate/scene-tests.mjs --disable`，重新构建即可隐藏。提交前核对接口差异，勿提交临时导入。

## 十项审计决策与适用范围

下表记录对照 MaaEnd `261af40c2` 时的场景决策。编号仅用于追溯，适用范围以表中的具体行为为准。

| 决策 | 开发边界 |
| --- | --- |
| 01B | 秘密商店入口保留首次问号框内的默认随机点击，撤销中心点击要求。 |
| 02A | [分辨率检查](../../../agent/go-service/taskersink/aspectratio/checker.go)沿用原版触控端逻辑。任务开始读取原始尺寸，最多截图 20 次，失败间隔 1 秒。读取耗尽或控制器未知时跳过，已识别的 ADB 类控制器尺寸不为 1280×720 时提示并请求停止。 |
| 03A | 保留 `InSceneClear`、`InNetworkClear` 和 `__ScenePrivateHomeNotReady` 三处 `NotMatched`。其他场景按[否定条件的选择](coding-standards.md#否定条件的选择)先核对原生能力与授权范围，不能凭现有调用自行推广。 |
| 04C | 按下表分层处理，优先复用父场景。保留有具体页面依据的局部处理，不新增统一前景入口。 |
| 05A、06A | 保留双 Agent 和已有公共组件。新调用方先核实状态作用域与重入行为。 |
| 07A、08A、09A | 保持原版截图异常、等待及注册错误处理。截图失败可能读旧缓存，持续命中可能长期等待，注册成功日志不能证明全部注册成功。以上风险不自动推广到新业务。 |
| 10A | Android 验收前按[构建指南](android-build-env.md)重建双 Agent，确认 Go 产物包含本轮注册项。 |

### 六处前景处理的归属

MaaEnd 的 `SceneEnterMenuEmail` 和 `SceneEnterMenuShop` 在无法直达时通过 `[JumpBack]SceneAnyEnterWorld` 恢复。E7M 两个入口通过各自的 `ViaHome` 调用 `SceneAnyEnterHome`，返回后重认。能直达时优先直达，完整大厅缺少入口或目标标题已出现时不回退。

| 调用位置 | 交给父场景和留在本层的条件 |
| --- | --- |
| 回厅 | 负责标题登录、加载和页面退出。专有退出优先，ADB 公共退出最后尝试。 |
| 登录观察 | 保留登录专属的 20 次网络处理预算和大厅连续 5 秒复核。交给普通回厅会丢失这些条件。 |
| 邮箱入口 | 先处理可识别的前景，保留商店直达邮箱。若商店被弹窗覆盖时直接回厅，关闭后可能退出商店。其余无法直达的页面由父场景恢复。 |
| 商店入口 | 已在商店时关闭遮挡后重认。从邮箱退出后可能直接回到商店，先检查实际落点，避免父场景再次退出商店。其他需要回厅的页面交给父场景。 |
| 邮箱落页 | 已点击后保留邮箱目标，前景消失后等邮箱容量等特征就绪。回厅可能退出已打开的邮箱。 |
| 商店落页 | 已点击后等商店就绪。断线重登后仍在大厅则等待超时失败。两个落页等待均不返回首击节点，每次直达请求含首次最多 3 次。 |

[父场景截图用例](../../../tests/Scene/test_parent.json)检查大厅、页面标题、直达及退出条件。当前截图工具返回的识别详情反映取反前的命中，不能用它断言 `ViaHome` 的节点级 `inverse`、候选优先级和回跳结果。实机需验证商店遮挡后直达邮箱、邮箱退出后直接落在商店、标题已出现但目标未就绪三条路径。

## 整改后实机验收

场景整改允许调整 Go 公共组件及参数、消除重复导航链。重启额度耗尽后必须返回失败。实机验收前退出旧版并确认新运行包和源码一致。

1. 冷启动和已在前台各跑一次。已知遮挡持续 90 秒应失败并保持应用打开。独立登录页不输入。未知画面超时仅重启一次，再次失败应向上返回失败。独立关闭和修复中关闭失败不应继续启动。
2. 从回厅入口验证持续加载超过 20 秒、登录后迟到签到与礼包、重回标题。登录大厅复核须在中断后重新观察 5 秒。只有标题文字与网络标志同帧可识别，或已进入登录观察时，才走登录错误预算。分别核对第 20 次恢复和之后再次报错。无标题证据的网络提示不据此判为登录。
3. 分别从大厅进邮箱、商店进邮箱、大厅进秘密商店。目标已就绪时零输入，首次窗口内观察到目标就绪时只点一次。网络命中后停止补点，恢复后仍在大厅则等待原目标超时失败。记录持续超过 6 秒的黑屏、入口移位或普通弹窗是否发生旧位置误点。
4. 对照活动弹窗移动、按钮迟到、业务回执覆盖时的点击位置和任务结果。保留连续帧核实卡死常驻特征与计数清理、维护和协议等缺图分支，禁止只凭黑屏判卡死。

## 独立只读复审

目标是查清当前还有哪些行为偏离 MaaEnd，特别是未经用户批准的架构变化。按 [AGENTS.md](../../../AGENTS.md) 和[模块审计指南](../../../.agents/skills/e7m-module-audit/SKILL.md)执行。复审从 E7M 当前任务入口追踪，场景迁移基线为 `cdbafed`，原版为 MaaEnd `261af40c2`。先核对版本和工作区，纳入已跟踪和未跟踪的实现、ADB 覆盖、实际调用方与测试。只读，不改文件、不写 Git、不操作模拟器、不新建回放脚本。

先读下文的源码对应关系。从启动、关闭、回厅、邮箱、秘密商店任务追到最终返回。核实实际版本的 MaaFramework 源码或随附协议及 Go 组件，不能仅凭节点名称、注释或前次 AI 结论判定。上轮 `pnpm check` 和 118 个截图用例通过，未实机验证。历史结果不能证明时序、输入次数和最终返回。

### 必须逐项回答的六个问题

1. **还有未经用户批准的架构偏离吗？** 比较入口、父场景、状态归属、公共组件、等待与异常处理。每处列两边可达路径和批准依据。区分原版一致、已批准适配、明确违反要求、未找到授权记录、原版无等价场景。核实是否有另造流程、重复实现、弱化或扩大操作范围。缺批准记录不能推断用户已同意或已明确拒绝。
2. **补点次数是否严格受限？** 逐条计算首次输入、补点、组件内部重复和上层再次调用的总上限。大厅进邮箱、商店进邮箱、大厅进商店分别验证。同一导航请求含首次最多尝试三次，轮询命中目标就绪或网络提示后不得重发。另查登录标题和活动弹窗，不能把导航上限套到所有动作。
3. **连续网络异常能否终止？** 分开追踪登录、回厅、导航及落页等待。检查重试与倒计时反复切换、重试转断线关闭、第 20 次后成功或继续失败。区分节点命中次数和实际输入次数，检查达到上限后是否绕路重入、空转或误报成功。查清登录外路径是否有独立退出条件，禁止擅自扩大限制。
4. **`JumpBack` 重入会重置计数吗？** 核对命中计数、等待计时及调用上下文的作用范围。区分同一任务内回跳、普通跳转、嵌套 `SubTask` 和重新启动任务。给出框架证据及项目调用位置。另查即使计数不清零，重新进入首击节点能否绕过次数限制。
5. **启动和关闭失败能否传给调用方？** 从所选渠道资源覆盖后的真实动作追踪启动失败、独立关闭失败、修复中关闭失败、二次超时和重启次数耗尽。核对 `on_error`、`FalseAction`、`FailedNode` 与 `SubTask` 的返回，分别列是否继续输入、最终应用状态和任务结果。卡死常驻特征与计数清理缺口需单列，不能拿黑屏猜测。
6. **连续出现多个异常能恢复吗？** 至少推演导航首击后活动弹窗再断网、倒计时转重试再退回标题、登录后迟到签到叠加礼包。逐步写明当前画面、谁先命中、点哪里、恢复后回到哪一步、如何结束。检查使用旧坐标、误关业务回执、丢失目标页或重复提交的可能性。

### 授权依据与交付

登录后保留 5 秒大厅复核。仅登录阶段的网络错误限制为最多处理 20 次。补点保留首次识别框，含首击最多三次，窗口和停止条件见[场景补点对齐](#场景补点对齐)。整段观察没有可靠画面时停止补点。国服启动公告与进入游戏后的活动弹窗使用不同的识别条件。

只在新会话回报。先列六项结论及证据强度，再按风险给出两边文件行号、最小触发路径、已有保护为何有效或失效、影响、最小修复和验收办法。单列待用户决策与待实机项。最后指出哪些偏离能在写代码前发现、现行 AI 规则还缺什么。不要把审计直接转为重构。

## 已确认的行为

| 场景 | 开发约定 |
| --- | --- |
| 启动与关闭 | 内部 `OpenGame` 确认大厅或可继续的标题页后完成。独立启动任务随后由 `SceneAnyEnterHome` 处理登录和回厅。启动等待可关闭已识别的国服启动公告并处理补丁确认。超时复核仍有已知遮挡时失败，不关闭应用。关闭游戏使用独立任务。 |
| 补丁下载 | 仅启动流程点击。正文和右侧“进行”同时命中且没有网络遮挡时点一次，随后等标题或大厅，90 秒超时失败不关游戏。下载进度页按用户要求暂缓。MaaEnd ADB 的 `EnterGameResourceInitializeComplete` 处理更新完成，下载确认参考 Linux `GameLauncherUpdateConfirm`，不移植启动器操作。 |
| 客户端 | 双端通过「服务器」选择渠道，依次加载公共资源、`resource_client/<渠道>` 和 ADB 附加资源。各渠道只覆盖启动与关闭动作。Google Play 沿用内部资源名 `Default`，包名 `com.stove.epic7.google`，启动组件 `com.stove.epic7.google/kr.supercreative.epic7.AppActivity`。 |
| 启动异常 | 按原版分开启动和等待，保留超时、卡死判定、关闭应用、清除对应计数、仅重新拉起一次的机制。等待时不反复拉起。 |
| 标题与登录 | “轻触画面开始”由登录流程处理。断线退回该标题后允许自动重进。独立“登录”按钮页不处理，无论是否显示 `Not allowed ip`，均不点登录、不代认证、不判为可继续标题。 |
| 签到、礼包和活动弹窗 | `InEventNotice` 和现有 `Notice*.png` 对应进入游戏后的活动弹窗，和增益、友情一样由场景导航处理。不要与国服启动公告混用关闭条件。登录签到统一确认，商业礼包统一关闭。关闭后重新观察，可能还有下一层。无需为签到另开邮箱，不点击购买或补签，不把骑士团签到等同于登录签到。 |
| 网络异常 | 白色菱形、红色倒计时期间不输入。数字与“点击重试”并存时等待。倒计时结束后核对当前提示再点重试，重新出现倒计时则继续观察。断线提示的“点击关闭”允许自动操作，按新画面决定去向。 |
| 恢复后的业务 | 恢复网络或回到大厅不证明上一笔操作成功，也不授权重发购买、刷新、领取等操作。由原任务核对业务回执。 |
| 公共关闭 | 按 MaaEnd 的通用退出机制。只有当前流程需要退出且更具体的分支未命中时才走公共退出。业务可显式复用关闭识别。禁止全局持续扫描并关闭所有弹窗。 |
| 维护和协议 | 有对应画面时沿用原版维护轮询、协议更新转人工并停止任务链。没有素材时保留缺口，不猜按钮。 |
| 暂不适配 | 战斗、连续重复战斗、新手教程留给对应模块。本阶段不代打、不停战、不退战、不接管引导。不要用公共退出绕过这些边界。战斗入口菜单和正在进行的对局须区分。 |

## 场景架构对齐

本轮覆盖已写的 SceneManager、对应的 Interface、ADB 覆盖、实际调用方和相关测试。先按[模块审计指南](../../../.agents/skills/e7m-module-audit/SKILL.md)只读追踪，再进入开发修复。以本文已确认的 E7M 业务边界和下文指定版本的 MaaEnd 可达源码为依据。已有 E7M 代码不能自行证明设计得到批准。

先在开发会话列出每条路径的原版入口、E7M 入口、职责归属、实际差异及处理依据。按公开接口、父场景与返回、公共异常和退出、动作与补点的顺序修复。已有等价实现直接复用，保留必要的游戏识别和安全条件。未经用户确认，禁止另设架构、拆改职责、新增调度层或状态机、改写等待与失败语义。存在冲突时只暂停争议分支，给出原版位置、具体反例和最小方案。

以下为整改后的实现与已确认的边界，实机由用户验收。

1. [回厅](../../../assets/resource/pipeline/Interface/Scene.json)与[登录观察](../../../assets/resource/pipeline/SceneManager/SceneLogin.json)沿用父场景和 `JumpBack`。邮箱或商店点击后迟到的活动弹窗、签到和礼包，处理后回到目标页等待，避免误入只等待大厅的登录流程。没有全局弹窗扫描。
2. `SceneAnyEnterHome` 与原版 `SceneAnyEnterWorld` 均在末尾接 `[JumpBack]__ScenePrivateAnyExit`。E7M 的 [ADB 退出](../../../assets/resource_adb/pipeline/SceneManager/SceneCommon.json)无需匹配页面名称。亮态返回箭头与 `InSceneClear` 同时命中时，点击箭头框一次，回跳后重新判断落点。`InSceneClear` 只排除已知遮挡。验证专有退出优先、战前编队回厅、战斗详情透出箭头和业务回执保护。
3. 用户已确认保留登录后 5 秒大厅复核，防止迟到签到。验证中断后重认和大厅条件丢失时的行为。原版常驻特征计数仍缺 E7M 等价证据，不能拿单帧黑屏替代。
4. MaaEnd 的 `__ScenePrivateCloseErrorDialog` 限制登录期间的错误弹窗处理次数。E7M 只在 `__ScenePrivateLoginObserve` 中限制网络错误，重试和断线关闭共用 20 次处理机会。命中可操作提示后计一次，再取新帧决定是否点击。若提示已变为倒计时则不点。次数耗尽后再出现可操作提示就失败。其他页面沿用原有网络处理。第 20 次后恢复成功和继续报错两条路径待实测。

## 场景补点对齐

目标是让 E7M 已有场景沿用 MaaEnd 对应路径的点击、观察、补点和失败处理。先读[模块审计指南](../../../.agents/skills/e7m-module-audit/SKILL.md)核对调用链，再按开发任务修改确认有偏差的部分。仅处理现有场景导航、登录弹窗和退出动作及受影响的测试。保留公开接口和 ADB 覆盖，不扩展业务。公共组件适配仅限本轮授权的保护与补点。

### 已核实的基线

- E7M `8b9cee1` 工作区的 [repeataction/action.go](../../../agent/go-service/common/repeataction/action.go) 和参数 Schema 与 MaaEnd `261af40c2` 一致。每次调用含首击最多尝试 3 次，默认每次观察 3000 毫秒，三条直达导航单独配置 6000 毫秒，轮询间隔 500 毫秒。补点沿用首次框，按钮移位但仍可识别时可能误点。耗尽返回失败。内部动作报错仍轮询，识别异常的处理见[组件说明](custom.md#repeatuntilfoundaction--repeatuntilnotfoundaction)。
- 原版邮箱由 `DailyRewards → DailyEmailRewardSub → DailyEmailStart → SubTask(SceneEnterMenuEmail)` 进入菜单，ADB 覆盖取消悬停，选邮箱单击。商店由 `CreditShoppingMain` 调用。原版从 `Interface/SceneMenu.json` 的 `SceneEnterMenuShop` 追到 `SceneManager/SceneMenu.json`。大世界进菜单用 `RepeatUntilFoundAction`，窗口为 6000 毫秒。菜单选商店经 `agent/go-service/scenemanager/action.go` 单击。未接入的 `__ScenePrivateWorldEnterMenuEntryShopClick` 不能作为强制补点的依据。原版登录公告用 `RepeatUntilNotFoundAction`。E7M 进游戏后的活动弹窗复用该动作，不能作为启动公告的识别依据。
- 本轮只核实源码，未验证实机时序。以下差异逐项处理，不能据此认定每个单击都有问题。

### 改动顺序与边界

1. 从[导航测试任务](../../../assets/tasks/SceneNavigationTest.json)经[公开入口](../../../assets/resource/pipeline/Interface/SceneNavigation.json)追到[导航实现](../../../assets/resource/pipeline/SceneManager/SceneNavigation.json)。大厅进邮箱、商店进邮箱、大厅进秘密商店直接复用原版 `RepeatUntilFoundAction`。E7M 没有中间菜单，获批类比大世界开菜单设置 6000 毫秒，仅等待 `InMailbox` 或 `InSecretShop` 对应目标就绪，另加 `__ScenePrivateNetworkVisible`。网络命中交给现有落页等待处理，恢复后不再首击，仅原目标就绪才成功。耗尽或落页超时失败。入口消失、标题单独出现、普通加载、黑屏或非网络遮挡均不独立停止补点，超过窗口可能点击首次框。后续模块按[跨模块补点授权](coding-standards.md#跨模块补点授权)区分页面导航和弹窗关闭，优先沿用原版明确对应的路径。核对[截图断言](../../../tests/Scene/test_navigation.json)和实际点击次数。
2. 签到、商业礼包和活动弹窗使用 `RepeatUntilNotFoundAction`，轮询原画面、控件和网络条件，沿用首次框。签到沿用强制奖励的 `max_hit: 1`，萌新和梅露共用一次节点预算。礼包仅点底部关闭框。礼包与活动弹窗可由父场景再次调用，每次重新计数，整项任务没有固定总上限。禁止扩展到购买、消耗或重复提交。
3. 有等价原版路径时直接沿用其组件、等待条件、尝试预算、成功复核和失败去向。禁止擅自减次数、改窗口、用单击等待替代条件式补点或另写重试流程。原版没有对应行为、需改变预算或复用会丢失已授权的防误触保护时，保留该分支并列出源码、触发画面、方案和风险请用户决定，继续其他可确定的部分。

### 验收与回报

按第五阶段运行受影响的检查。分别从 `SceneMailboxTest`、`SceneSecretShopTest` 和回厅入口验证已到达零输入、首次生效、首击无效、延迟落页、入口消失或移位、黑屏、弹窗或网络中断、次数耗尽。确认中断后重新识别前景，记录控件移位时旧坐标是否误点，检查 `JumpBack` 重入是否重置预算，失败不能误报成功。无法复现的场景明确列为待验。按[设计审批与独立审计](coding-standards.md#设计审批与独立审计)在写前和交付时说明 AI 权限边界，逐项列原版与 E7M 路径、改动或保留理由、检查结果、实机点击次数与最终返回、待决差异。

## MaaEnd 源码对应关系

以下路径以 MaaEnd `261af40c2` 的仓库根目录为准。下表中 `pipeline/` 相对 `assets/resource/`，其他路径相对原版根目录。先读 `docs/zh_cn/developers/scene-manager.md` 和 `assets/interface.json`，再以实际可达的节点及 ADB 覆盖为准。

| 原版文件 | 关键职责及 E7M 对应 |
| --- | --- |
| `assets/tasks/AndroidOpenGame.json`、`assets/tasks/CloseGame.json` | MaaEnd 使用 `game_launch` 分组，E7M 暂不分组。`AndroidOpenGame` 经 `OpenGameToHome` 依次执行 `OpenGame` 和 `SceneAnyEnterHome`，独立关闭直接执行 `CloseGame`。所选渠道覆盖 `StartUpGame` 与 `CloseGame` 的动作。 |
| `pipeline/OpenGame.json` | 先识别再拉起，区分已在游戏、可继续标题、加载中、资源初始化完成、卡死和首次拉起。详见下方启动链。 |
| `pipeline/Interface/InScene/Region.json` | `InWorld`、`InDijiangWorld` 为纯识别。E7M 以 `InHome` 等实际场景替换，避免直接复用原游戏图标。 |
| `pipeline/Interface/Scene.json`、`pipeline/Interface/Example/Scene.json` | `SceneAnyEnterWorld` 对应 `SceneAnyEnterHome`。业务先识别目标，再用 `[JumpBack]` 进入目标，返回后重认。示例还展示了 `SubTask` 与奖励后继锚点。 |
| `pipeline/Interface/SceneMenu.json`、`pipeline/SceneManager/SceneMenu.json` | 分层导航、菜单渐显、退出后确认落点。较深路径可参考 `pipeline/Interface/SceneTeleportAnchor.json` 的父场景调用方式。 |
| `pipeline/SceneManager/SceneWorld.json` | 已到世界的成功判断、特殊页面退出、对话离开和剧情跳过。原版在部分战斗状态借地图传送切换模式，E7M 不移植该行为。 |
| `pipeline/SceneManager/SceneLogin.json` | 登录识别、维护、错误弹窗、公告、协议、账号确认、点击继续、等待继续文字消失、加载、强制奖励与成功判断。E7M 跳过独立登录按钮分支。 |
| `pipeline/SceneManager/SceneCommon.json` | 登出或重连失败提示、通用退出、`__ScenePrivateNextTrue`。E7M 将服务器异常正文和操作文字配对判断。 |
| `assets/resource_adb/pipeline/SceneManager/SceneCommon.json` | `__ScenePrivateAnyExit` 用 `Or` 聚合可触摸退出入口。底部 `__ScenePrivateClickToContinue` 对应 E7M 的“点击关闭”。复用识别框时不会执行子节点的业务动作。 |
| `assets/resource_adb/pipeline/SceneManager/SceneLogin.json` | 原版用固定位置关闭登录遮罩。E7M 缺少相同点击语义，改用有画面依据的关闭或确认控件，不复制坐标。 |
| `pipeline/Interface/Scene.json`、`pipeline/SceneManager/SceneLoading.json`、`pipeline/SceneManager/SceneImageCheck.json` | 公开加载和黑屏等待在 `Interface/Scene.json`，加载仍在则继续等待，消失后返回上层。`SceneLoading.json` 另含画面检查和 `__SceneCheckAbortPipeline`。核对已注释调用，不移植 Windows 特有检测。 |

PC、PlayCover、CloudWeb 的启动由 `agent/go-service/pretask/pretask.go` 分发，Linux 使用 `pipeline/GameLauncher.json`。普通 ADB 直接使用 Pipeline，无需引入启动器、云游戏排队或额外 Pretask。

### 启动链及异常边界

1. `OpenGame` 先检查 `OpenGameInGame`、`EnterGame`，再处理已知关闭、资源更新、加载和卡死状态，最后才到 `StartUpGame`。原版已在游戏的条件仅覆盖指定世界，不能由此推断所有子页面均判启动成功。
2. 原版 `EnterGame = EnterGameOCR + EnterGameRecognition`。前者为继续文字，后者为常驻公告图标。仅出现后者时通过 `[JumpBack]` 等待。E7M 须先验证加载特征，标题动态背景、Logo 或“修复资源”均未证明可单独承担计数。
3. `StartUpGame` 执行 `StartApp` 后进入 `StartUpGameWait`。原版等待节点 `timeout` 为 90000 毫秒，属于单节点配置。等待列表不含再次启动，也没有入口处的通用 `CloseButtonType1`。原版 `EnterGameRecognitionMaxHit` 默认 60，只对应常驻特征等待。
4. 等待超时经 `on_error`、计数耗尽但特征仍在经 `EnterGameStuck`，都会进入 `StuckRepairAction`。后者用 `SubTask` 执行 `CloseGame` 和 `ResetEnterGameRecognition`，经 `ClearHitCount` 清除等待计数。`StartUpGameRetry` 限一次且直接回 `StartUpGame`，不能清掉重启次数。
5. 原版 `StartUpGameFailed` 只有提示，未显式调用 `FalseAction`。需观察真实任务返回值。项目禁止擅增 `focus`、选项 `description` 或 Custom 参数，移植时遵守本项目约束。

### 场景调用与公共关闭

业务入口的 `next` 先放引用 `InTarget` 的业务继续节点，再放 `[JumpBack]SceneEnterTarget`。后者先尝试当前页直达路径，无法直达时调用父场景，最终才需要回厅。每次操作后按后继页面重认，避免落在目标页仍反复进入导航。外部只调用 `Interface/` 的公开节点。

例如邮箱任务先判断 `InMailbox`，未到达时调用 `SceneEnterMailbox`，大厅入口可见且可用才点击，随后核对邮箱落页。已经在邮箱时零额外输入。返回大厅时先处理专有退出和前景遮挡，完整大厅成功分支必须排除遮挡。登录、加载、网络或弹窗处理后回来重认，最后才尝试 `[JumpBack]__ScenePrivateAnyExit`。

“点击关闭”在成长祭坛、世界竞技场战斗详情、故事奖励、礼包和断线提示中均会出现。成长祭坛本身可为任务目标，战斗详情背后仍可见返回箭头。公共识别只返回按钮位置。业务读取回执后再关窗，可参考原版 `SceneNoticeRewardsConfirm` 先核实奖励页和按钮、记录奖励、再关闭的顺序。不能先关掉业务证据。

## 场景迁移时的目录与节点职责

以下为规划路径。只创建实际使用的文件，保留已有 `Common` 及公共组件。E7M 特有节点名可随已有接口调整。

| 项目路径 | 实现内容 |
| --- | --- |
| `assets/tasks/AndroidOpenGame.json`、`assets/tasks/CloseGame.json` | 任务和选项，同步 `assets/interface.json` 与 `assets/locales/interface/` 下简中、繁中、英文、日文、韩文界面文案。 |
| `assets/resource/pipeline/OpenGame.json` | 应用生命周期及启动等待、修复链。 |
| `assets/resource/pipeline/Interface/InScene/` | 按页面拆分纯识别，先做 `Home.json`、`Login.json`，再接 `InMenu`、`InMailbox`、`InSecretShop` 等。 |
| `assets/resource/pipeline/Interface/Scene.json` | `SceneAnyEnterHome`、`SceneWaitLoadingExit`、`SceneWaitBlackScreenLoadingExit` 和公共接口。按需在同目录 `SceneMenu.json`、`SceneSanctuary.json` 等提供 `SceneEnter*`。 |
| `assets/resource/pipeline/SceneManager/` | `SceneHome.json` 负责大厅与返回，`SceneLogin.json` 负责标题、活动弹窗及签到，`SceneLoading.json` 负责加载辅助判断，`SceneNetwork.json` 负责网络异常，`SceneCommon.json` 负责退出及关闭。内部节点以 `__ScenePrivate` 开头。 |
| `assets/resource_adb/pipeline/SceneManager/` | 有触控差异时覆盖同名节点，核对基础资源与附加资源合并后的行为。 |
| `assets/resource/image/Common/`、`assets/resource/image/SceneManager/` | 复用核验过的游戏模板或从无损原图裁剪，资源目录名不得以下划线开头。 |
| `tests/E7MTestset/ADB/Default/`、`tests/<模块>/test_*.json` | 按测试加载器和 `imageRoot` 放置脱敏截图与正反例断言。 |

已从 [register.go](../../../agent/go-service/register.go) 核实 `SubTask`、`ClearHitCount`、`FalseAction`、`PostStop`、重复动作、表达式识别等组件已注册。优先用现有能力。只有真实证据表明 Pipeline 不足时再评估最小 Custom，届时同步注册和 schema。

## 旧版依据和素材定位

### 源码与历史记录的差异

以下路径相对于旧版 E7M 根目录，用于核实游戏机制、素材和历史问题。

| 旧版相对路径 | 调研结论 |
| --- | --- |
| `agent/go-service/entry.go`、`assets/resource/pipeline/LaunchGame.json` | 旧版 `E7MLaunchGame → EnterGame` 检查前台、调用启动、等待大厅。可取包名、标题亮度、公告和分步大厅依据。旧版前台查询、宿主虚拟屏约束与到厅才成功的逻辑不直接迁入。 |
| `agent/go-service/recovery.go`、`assets/resource/pipeline/Recovery.json` | 对照菱形、遮罩、红色数字、重试、登录和标题识别。旧版遇断线“点击关闭”只等待，本次已批准自动关闭。旧版 30 秒恢复预算和冷启动总时限不自动成为 v2 规则。 |
| `assets/resource/pipeline/Home.json` | 当前 `HomeFlag` 要求英雄、英雄亮度和圣域。资料 `Mailbox.LobbyMissingSanctuary` 记录低等级大厅缺圣域，历史修复用英雄、亮度和 Episode。两者有差异，须以原图验证，不能把圣域设为所有大厅的必备入口。 |
| `assets/resource/pipeline/Interface/E7MScene.json`、`assets/resource/pipeline/SceneManager/E7M/` | 旧版有 55 个公开接口。参考进入和退出路径。旧版邮箱依赖 `MailboxNavigate`，`agent/go-service/scene_tap.go` 还限制任务入口，直接复制会影响普通业务的嵌套调用。 |
| `assets/resource/pipeline/SceneManager/E7M/SceneSanctuary.json`、`assets/resource/pipeline/Mailbox.json` | 成长祭坛按页面与关闭控件组合判断，退出后确认精灵之森。邮箱按 `MailReceipt + MailClose` 关闭回执。 |

另查 旧版主线工作区中的 `assets/resource/pipeline/Guest.json` 的 `GuestClose` 和 `GuestStoryReward`。前者是全文 OCR 识别，后者组合奖励标题、已发放回执和关闭按钮。历史 `Guest.Close` 有七张正例及 CLEAR、MVP 反例，不能据此推断所有页面都应点击。

### 原图与场景目录

如有本地共享素材库，先读库内的 `README.md`。在各业务 `index-*.csv` 按画面、来源、渠道和哈希检索，优先 `home`、`scenes`，再查 `guest`、`shop`、`mailbox`、`episode`、`forge` 等。调研时前两个目录合计 153 条 1280×720 原图记录、45 条参考记录。只用对应 `raw/` 无损原图制模，`reference/` 仅作参考。共享库禁止提交、上传或同步。

场景目录为 场景资料工作区的 `docs/scene-navigation/catalog`。从 `cases.json` 查案例及帧键，按 `frames.json` 中的 `path` 拼接素材库根目录并核对完整 SHA256。`pages.json` 提供 `parent`、`back`、`entry` 和 `items`，`anchors.json` 记录已有局部特征。下表是 SHA256 前缀，可在 CSV 或帧键中查找。前缀只用于定位。

| 画面和案例 | 原图前缀 | 需要验证的差异 |
| --- | --- | --- |
| `Login.ManualStart`、`Login.LoadingToHome` | `2EC4D997`、`E93D1EB7`、`6962AA39`、`F3A74E1F` | 启动画面、标题加载、亮态“轻触画面开始”，排除动态背景依赖。 |
| 标题到大厅连续帧 | `D4BE2B97` → `3AC5FA66` → `FB770987` → `E64CDC2D` → `DEFD8162` → `AAA499B1` | 标题、渐暗、黑屏、两帧部分控件、底栏出现。黑屏也见于 `Login.AndroidGameExit`，单帧不能判定卡死。 |
| `Network.LoginPrompt` | `930202AB`、`AF52C26E` | 独立登录分别有、无底部报错，均不应触发进入操作。 |
| `Home.LobbyBackground` 及大厅对照 | `7252E6FE`、`986EBC10`、`16C35A96`、`90574456`、`CA984D5E`、`DA763309` | 浅色、酒馆、手机、观赏模式与菜单。入口是否存在须单独判断。 |
| `Login.AndroidEventNotice`、`Login.MuMuEventNotice` | `CA7D65D1` → `721B34B7`，另有 `1FE4D80D`、`1E2D13E6`、`B246B47D` → `238FB415` | 进入游戏后的活动弹窗标题会变，核对网页工具栏、关闭图标及加载态。关闭后可能到大厅或萌新签到。 |
| `Home.NoviceSignIn`、`Home.MeruSignIn` | `CEB6D5E1`、`42AB1B87`、`6A62C8A4`、`C0A61E14` | 完整大厅出现后仍可能弹签到。两种签到均有确认，不能仅凭通用按钮判定。 |
| `Home.StarterPack`、`Common.SupportFriendPoints` | `655A152A`、`2DE7E92B` | 礼包含购买信息，仅关窗。友情点数有关闭提示，尚缺操作后落点。 |
| `Network.CenterDiamond`、`Network.InGame` | `E6A108B3`、`C5C22E24`、`A4A3DA66`、`9A097889`、`8C0B1FB8` | 菱形或网络提示下仍能看见业务控件，区分倒计时和可重试。 |
| `Network.VersionServer` | `031AD743`、`AB859DB2`、`53A75F26` | 第一帧数字 4 与重试同屏，后两帧为不同背景的重试。 |
| `Network.ServerInterrupted` | `BA69E2CE`、`4898F141`、`7631129E`、`8D27C84F` | 中断正文可对应关闭或重试，最后一帧提示将返回初始界面，操作后去向待验。 |
| `Scene.Growth`、`Scene.WorldBattleInfo`、`Episode.StoryReward` | `E041F60A`、`4DBA77B0`、`12088E0D` | 同一关闭文字分别出现在可购买页面、详情、奖励回执。验证当前任务是否需要离开。 |

本轮直接查看过标题 `6962AA39`、大厅 `AAA499B1`、两种签到 `6A62C8A4` 和 `C0A61E14`、成长祭坛 `E041F60A`、战斗详情 `4DBA77B0` 的降采样图。其余主要依据源码、索引或历史案例，未逐帧测分。历史实机、旧版离线结果和 v2 测试须分开记录。

### 可复用模板与测试样本

旧模板位于 旧版仓库的 `assets/resource/image`。以下为候选文件名，扩展名均为 `.png`。先核对对应旧节点的 ROI 和原图，再验证跨背景、渠道和遮挡反例。旧值不能直接作为 v2 验收结果。

| 子目录 | 候选模板 |
| --- | --- |
| `Recovery/` | `Title`、`Login`、`Episode`、`NoticeTitle`、`NoticeClose`、`DiamondTop`、`DiamondBase`、`Network`、`Interrupted`、`Version`、`Retry`、`VersionRetry`。旧活动标题无法覆盖换图活动弹窗。 |
| `Home/`、`Mailbox/` | `Hero`、`Sanctuary`，以及 `Envelope`、`Arrow`、`Title`、`Close`。 |
| `Scene/` | 调研时 121 个文件，包括场景入口、标题、标签和选中态。按旧版同名节点回查。 |

旧测试目录 `tests/frames/ADB/E7M` 有 `Home/positive`、`Home/negative`、`Mailbox`、`Shop`。另有 `tests/frames/AndroidNative/E7M` 手机样本。不能凭 Windows 宿主或画面猜控制器。核实来源后按截图指南逐张脱敏，原图留在库外部存储位置，不将 AndroidNative 样本直接标成 ADB。

## 待验证、缺失素材和待确认事项

**业务决策已确认，第一阶段没有待用户选择的前置项。** 下列内容按证据推进。已有原版对应行为无需再问，遇到新发现且原版无对应的业务选择时再向用户确认。

| 类型 | 缺口和处理 |
| --- | --- |
| 已有图，待验证 | 先比较启动加载、可点击与渐暗标题，确定是否存在原版常驻计数特征。检验低等级大厅、活动换图、迟到签到、网络遮挡及同文案关闭的识别边界。核对独立登录是否误入卡死重启路径。 |
| 缺操作后证据 | 补服务器中断“点击关闭”后的连续落页、返回初始界面后是否到可进入标题、友情点数关闭后落点。世界竞技场详情仅有观察记录，不据此承诺返回路径。 |
| 缺异常原图 | 维护正文与按钮、协议更新、资源下载和更新进度、完成要求重启、强制客户端更新、游戏退出确认及取消后画面。卡死需要连续帧及应用状态，普通黑帧不足以证明。 |
| 缺覆盖 | 新活动或其他语言缺原图时不自行翻译 OCR。独立登录后的认证、战斗、新手教程均不在当前范围，无需为此索图。 |
| 待确认的新增业务 | 若出现原版没有等价行为的强更外跳、付费操作、其他渠道或额外账号处理，列实际截图与后果再问。现阶段不新增这些策略。 |

索图前再次查共享索引、原工作区、旧模板、旧测试帧和场景资料。仅列仍缺的界面、操作前后、渠道与分辨率，优先请求无标注的 1280×720 原始 PNG。不得凭空设计 ROI、阈值或点击位置。

## 分阶段验收

### 第一阶段：标题、大厅和遮挡识别

按素材表挑选正反例，先建立纯识别及截图断言。测试亮态标题与独立登录、渐暗标题，完整大厅与分步加载、观赏、活动弹窗、签到、菱形和网络弹窗。底层图标单独命中时，受遮挡页面仍不能进入可操作分支。测试确认实际命中框，不能把 ROI 当命中框。

### 第二阶段：启动与关闭任务

分别验证启动子流程和独立任务。已在大厅时不重复拉起。进入可继续的标题页时，`OpenGame` 可结束，`OpenGameToHome` 仍须完成回厅。冷启动时核对国服公告、补丁确认和等待超时。验证关闭目标包、启动动作失败、修复一次及额度耗尽后的返回值。独立登录页不能充当卡死样本。

### 第三阶段：公共回厅与登录恢复

接入 `SceneAnyEnterHome`、登录、加载、公共退出、网络和已具备证据的弹窗。验收标题进入、短黑屏、部分大厅、活动弹窗后签到、礼包关闭、断线关闭后重认、倒计时转重试及重回标题。独立登录零登录输入，礼包零购买，不重复提交原业务。弹窗延迟出现时，下一次业务操作仍需核实前景。

### 第四阶段：按需迁移公共导航

以场景目录的 57 个页面或状态为资料范围，旧版 55 个接口供对照。数量不代表首批交付承诺。先验证大厅与邮箱、秘密商店等已有证据的往返，再按实际任务接入圣域、快捷菜单、骑士团、铁匠铺、商店、召唤等。仅处理导航，战斗和新手教程留待对应模块。

每条路径验证已在目标页零多余输入、从大厅进入、跨页进入、返回真实落点和入口缺失。不要按父子关系推算返回路径。骑士团从菜单进入却返回大厅，成长祭坛返回精灵之森，强化石和炼制转换石返回圣域，部分交付页返回铁匠铺，商店栏目返回大厅。标签记忆、位置变化和背景可见均需反例。

### 第五阶段：组合验收与回报

按项目规范格式化改动。资源运行 `pnpm check`，截图运行 `pnpm test`，核对新增用例确实执行。涉及 Custom 识别时按节点测试手册准备 Agent。Go 变更只运行受影响的必要校验。单帧命中不能证明输入次数、时序或跳转正确。

实机分别验证冷启动、热启动、启动接业务、目标已到达、跨页回厅及可复现异常。记录控制器、资源、渠道、起点、关键节点、输入次数、落点和任务结果。对缺图、未复现、未跑 CI 或未实机的项目明确标注。最终在开发会话按文件、检查结果、实机证据、剩余缺口回报。
