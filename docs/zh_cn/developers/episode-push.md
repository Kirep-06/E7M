# EP 主线自动推图开发交接

2026-12-25，D:/AI/E7M-linear-episode，feat/episode-push，基线 c754598cf。正式入口已接入，Windows 构建和独立源码复审完成，待用户实机验收。用户明确「完成编码后，你不实测，我自己去实测」。未操作设备、未提交、未推送、未合并、未发布。保留工作区文件，不动共享进度。

## 当前入口与用户决定

本节以本次开发会话的用户答复为准。后文历史基线中的无入口、战败留场、按关号选关、切队、辅助必须选中、限定 N 关和不改倍速均已被取代。

- [接口](../../../assets/interface.json) → [主线自动推图（简中）](../../../assets/tasks/EpisodePush.json) → [EpisodePushStart → EpisodePush](../../../assets/resource/pipeline/EpisodePush/Push.json)。ADB、Default，任务默认不勾选。按「默认预览，找到未通关关卡即停，剧情也不点」，只有打开连续推进开关才启用剧情与备战入口，开启后消耗行动力。无关数上限。预览成功、缺体正常结束都不代表实际推进。
- 首次启动经 [SceneTryWakeHome](../../../assets/resource/pipeline/Interface/Scene.json)。大厅、章节、教学等已知画面交给原导航。未知画面中心单击一次，可能误点未识别页面，七秒未见大厅则失败，不回厅、不重启。业务重入不重复唤醒。明确的日期变更可从首次入口恢复，普通未知画面仍无自动回厅或重启权限。
- 沿用 WarEchoEntry 的严格 SubTask 调 [SceneEnterEpisode](../../../assets/resource/pipeline/Interface/SceneNavigation.json)。仅从无遮挡大厅或章节页开始，不重启。已就绪零点击。导航按公共授权沿用首次框，每 500 毫秒检查，单次含首击最多 3 次，每击等 6 秒，网络截停后只等目标。入口消失、动画或移位可能使首次框失效。超时或子任务失败向上传递。
- 按「脚本不需要识别当前是多少号关卡」，章节标题只确认页面，选中行文本去掉序号前缀，只用关名核对停滞、备战和进度。绿勾与绿色标记一致上滑，锁定下滑，勾锁冲突不动，未通须亮圈及相应入口。沿用讨论的单轮最多 25 滑、连续两次不动或第二次反向不再滑，未命中目标等超时失败。允许游戏自动落到下一章，未实现主动切章、换时代或末章通关宣告。
- 按「默认当前队伍，不支持切换队伍」「脚本的逻辑不会受辅助是否选择而变化」。出现辅助页面等待加载提示消失，点一次选择队伍，不选择辅助。关名和费用与余额核对后才点进行任务，缺体不买。每关入口、辅助继续、开战各至多一次，迟到或回到编队不重发。战力警告按「打日志，并且在游戏内点击不再提示」，以实图右侧“不再显示”为准，每场最多一次，当日不再提示并继续战斗。
- [战斗](../../../assets/resource/pipeline/EpisodePush/Battle.json)沿用先判战果和方案 C。按「之前设置过为2倍速，则当前自动推图都是二倍速不会再次识别」，亮态单倍整任务至多点击一次，确认双倍后在本次任务禁用倍速检查。每场独立检查自动，三帧白色静止模板并比较外围箭头，最多点一次。灰态不点。战斗持续可无限等待。用户「战败返回大厅」覆盖历史停点，判败本身零输入，外层复核后点一次大厅，验厅再走 FailedNode，不重战。
- [结算](../../../assets/resource/pipeline/EpisodePush/Settlement.json)只在已判胜后处理胜利、亲密度、加入和 MVP。胜利、加入、MVP 每次单击后等离页。已发放的故事奖励和亲密度关窗按公共授权每击 3 秒、最多 3 击。纯剧情单独处理故事奖励。剧情、关窗、网络和多关重入没有整任务有限输入上限。网络走 SceneWaitNetworkExit，教学命中失败留场，不主动处理好友请求或未知弹窗。无提示动态长按仍可能误判未识别的动画。
- 日切期间，选关及开战前由 `EpisodeResetView` 清除失效的关名和行位置，保留完成数、滑动次数与反向次数。已点击剧情或开战后保留原关名，由 `__EpisodeReconcile` 回厅重入并复核原关连续两帧已通。证据不足时超时失败，不重发。已确认战败则回厅后直接返回失败。
- [Go 记录](../../../agent/go-service/episode/progress.go)沿用任务上下文 attach，只识别与记数，不调度输入。日志“自动推图已推进”含 completed 和 stage。纯剧情先观察剧情或奖励，未观察到时仅接受原关连续两帧已通。战后或见过剧情后须两帧同名落点，若仍为原关则两帧均须已通。已确认的滑动、开战和进度不因网络回跳重发。宿主重新投递视为新任务。

## 本轮验证及独立复审

- 已验证。Windows 的 go test ./...、构建安装、pnpm check 和 pnpm test 通过。共 214/214，含 [EP 四组](../../../tests/EpisodePush/) 36 例。Go episode 包无单独单测。战力警告与教学截图分别来自共享 guest 的 4002B338、6293091B，亲密度和 MVP 样本遮挡左上 [0,0,259,82]。教学与结算模板沿用旧版 integration 4218a7ac5 的同游戏素材。既有 Bria 素材来源见下文。
- 独立源码审计按现有入口核对 MaaEnd bd22e81af、公共版 261af40c2 和 E7M。修复剧情首击无效时 OCR 抖动误计、已判胜后直达奖励仍等第三帧、未见剧情落到其他已通行误计。复审通过。补教学阻断、自动箭头变化检查。安装包已重建。未实测运行时输入与返回，不据此认定双端或 CI 通过。
- 用户验收建议。先从大厅和章节页验证预览不进关，再自行开启连续推进。核对锁定纠偏、辅助未选、剧情回图、短战、倍速跨关停查、战力告警、战败回厅、缺体、断网和手停。核对日志计数是否与实际推进一致。缺同局跨章和末章、好友申请、亮态单倍与双倍连续无损图，自动旋转与静止的实效仍待验证。

## 历史记录（接入正式入口前）

### 原始接手要求

你是 E7M V2 自动推图开发主控。继续完成大厅进入 EP、定位未通关关卡、选队备战、剧情跳过、自动战斗、胜后结算、连续推关、跨章和异常退出。用户已要求开始编码。保留已完成部分，只对尚缺授权的业务决定先讨论，确认后继续实现、验证和独立审计。不要重复询问战果或特殊剧情方案。

### 先核对现场

1. 直接进入 D:/AI/E7M-linear-episode，核对 git status --short --branch、git rev-parse HEAD 和未跟踪文件。交接时为 feat/episode-push，HEAD c754598cfb6871f9fb58671002bd6607b8b928ef。工作成果尚未提交。git diff 看不到全部改动，勿重建工作树、清理或覆盖现有文件。
2. 保留 [Pipeline](../../../assets/resource/pipeline/EpisodePush/)、[模板](../../../assets/resource/image/EpisodePush/)、[Go 包](../../../agent/go-service/episode/)、[测试](../../../tests/EpisodePush/test_recognition.json) 及 tests/E7MTestset/ADB/Default/EpisodePush/ 原有和新增内容。另有 agent/go-service/register.go、tools/schema/custom.recognition.schema.json、开发者索引和本文。install 是构建产物，源文件在 assets 和 agent。
3. 必读 [AGENTS.md](../../../AGENTS.md)、[贡献指南](../../../CONTRIBUTING.md)、[编码规范](coding-standards.md)、[启动与公共场景交接](startup-scene-manager.md) 和对应项目技能。先读 D:/AI/E7M-materials/README.md 和 D:/AI/E7M-episode/docs/episode-push.md。按下文重新核实 D:/AI/MaaEnd 的实际版本和差异，公共场景固定 D:/VMShare/MaaEnd 261af40c2。MaaEnd 架构优先，其他 E7M 和 Bria 只作业务参考。旧版结论与现有分支不一致时以可达源码和实图为准。

### 下一步先做选关与备战

- 从 [正式接口](../../../assets/interface.json)、[公共导航](../../../assets/resource/pipeline/Interface/SceneNavigation.json) 和 [当前识别](../../../assets/resource/pipeline/EpisodePush/Recognition.json) 切入。先对照 WarEcho 和本文件「选关专项复核」，给用户说明同屏操作、次数、误点反例、失败返回和需要决定的差异。当前没有任务入口，不能把内部等待节点直接挂为正式任务。
- 第一批讨论启动位置、是否预览、选关与滑动停止规则、是否接受非相邻落点、目标队伍和辅助选择。早期方案要求关号加一，后期同游戏实现依当前行判断。两者都未获用户定案。建议保留当前行、可用亮圈、勾锁互斥、章关号防重和备战复核。没有确认的金额、次数、开战或异常处理不得自行沿用旧版。
- 后续确定关数和停止条件、战斗自动与倍速、教学和战力警告、好友请求、体力不足、战败停点、网络恢复、主动切章和跨时代范围。下文「待批准的 V2 方案」仅是备选。缺同局章末到下一章首关、末章终点等证据时先查共享库，再只索取缺失画面。实机开战与消耗须另获明确授权。
- 按已批准边界接入任务文件、interface 导入和各语言文案。战斗接入前先补全已知页面排除，确保新页面不会因动画而触发长按。纯剧情回图、胜利后结算、战败留场及不同停止原因分别验证，明确任务成功是否代表实际推进。

### 验收与回报

- 最新用户纠正已落地。失败只认左下「大厅」和右下「重新进行」同帧，均为 0.85，零点击。已移除其他候选，源码与 install 一致。增量独立复审通过。当前 EP 19 个截图用例，全仓 197 个均通过。下文 188/190 是开发前基线。
- 新改动按类型格式化和校验。Go 在 agent/go-service 运行 go test ./... 并重新构建。根目录运行 pnpm check、pnpm test，必要时用 pnpm test --file tests/EpisodePush/test_recognition.json 定向复核。不要新写离线回放或合成脚本。静态、单帧、真实入口流程、实机、双端和 CI 分别汇报。
- 完成后交未参与实现的独立审计者按 e7m-module-audit 从正式入口重新对照 MaaEnd，覆盖全链路操作次数、重入、取消、失败和反例。现有独立复审仅覆盖本轮子流程。问题修复后再审，未审或未授权偏离不验收。主控将结论、证据与下一步回填本文并在对话中报告，不改共享 PROGRESS.md。

## 接手续查与独立复审

本次接手仍在 feat/episode-push 的 c754598cf。保留已有未提交文件。已向用户提交启动与预览、选关与跨章、备战、推进与异常处理四项选择，等待明确答复。下文备选方案尚未批准。未实机操作，未接入新入口。

- 已验证。MaaEnd bd22e81af 与公共版 261af40c2 均干净。WarEcho 的编队、父流程判胜败与可重试路径见下表。E7M 的 assets 与 install 都未导入 EP，三个 EP Pipeline 文件逐一核对 SHA256 相同。旧版 integration 4218a7ac5 的 stageRow 和 seek 使用实际落点，prepare 沿用入口关号。此处不能据以省略 V2 的备战复核。未在本机核到 private 和 Bria 对应对象。
- 本次重跑 git diff --check、pnpm check、go test ./... 均通过，pnpm test 为 197/197，含 EP 19 例。独立审计者只读复核现有战果与剧情，未发现可确认的新缺陷。源码推演表明候选中断后重新判胜，失败经 FailedNode 返回假，动态长按每帧检查排除项。正式调用方缺失，整模块未验收。未核运行中二进制来源，未跑多帧流程、设备、双端或 CI。
- 接入前单独处理纯剧情回图，扩展 EpisodeMotionExcluded 排除新增奖励、教学和战前弹窗。EveryNthHit 按评估次数计数，不能证明实际推进。共享索引与场景目录仍缺同局跨章和末章终点。竞技场自动旋转图不能代替 EP 实战对照。业务确认后继续开发，正式入口接通后需再做全链独立审计。

## 本轮实现与验证

用户「现在开始编码吧」后在已确认范围内实现 [EpisodeWaitBattleResult](../../../assets/resource/pipeline/EpisodePush/Battle.json)。这是待接入的内部子流程，不能直接作为用户任务启动。未增加大厅、选队、开战、自动切换、消费、结算或跨章输入。后续应从已进入战斗或其剧情的调用点进入。调用方仍需处理跳过后直接回地图等无战斗路径。

- 单帧 EpisodeClear 只作候选。下一次截图先判败，再验三区，否则丢弃候选。失败走 FailedNode，胜利才成功返回，不点战果页。战斗暂停图标与亮度同帧成立则无输入回跳，未设整场上限。
- 普通剧情按跳过、确认各单击一次。确认框仍保留暗色跳过按钮，先接确认并用 NotMatched 排除底层。特殊剧情每次长按后重判，允许重复。[EpisodeStoryMotion](../../../agent/go-service/episode/motion.go) 每次回调最多三次新截图，每帧均须通过已知页面排除，截图或识别失败返回未命中。任一帧差不足则结束本次观察，下次从新首帧算，和 Bria 保留最近帧的实现有采样差异。Go 不输入。
- 素材来源为 Kirep-06/Bria 02ac0f2ac（仓库 GPL-3.0，保留原作者署名和来源）。取 assets/templates/battle 下 mainline_victory_task_dark、mainline_victory_task_light，story 下 special_story_resource_loading_marker、special_story_skip_hint_marker，abyss 下 abyss_defeat_retry_text。两张视频用例来自 assets/raw/story 同名场景。均为游戏截图或裁片，发布前另核分发权限。未移植 Python 调度器。
- 旧 E7M 4218a7ac5 的 Guest 和 Episode 提供剧情、自动、MVP 模板。Lobby 来自 Failed，Pause 来自 Combat。用户 MuMu-20261225-181531-590.png 已归档为 82B1EB9E7732B196 开头的 FailedMuMu，右下为「重新进行」。
- Story 的高亮区域命中 76 像素。Locked 仍见灰色准备按钮，匹配 0.952，保留锁标记断言，补全两图实际命中。Combat 的亮像素也有 78，故高亮另核右上菜单。上述任一单节点都不能据以开战。
- Windows Go 编译和 go test ./... 通过，episode 暂无独立单测。uv 拉取依赖遇到 UnknownIssuer，改用 D:/AI/E7M-v2/.venv/Scripts/python.exe 执行本区 python -m tools.setup.build_and_install --ci 成功。pnpm check 通过，pnpm test 共 197/197。截图仅证单帧，未跑多帧流程、实机或 Android。
- 独立审计发现战斗持续时默认等待超时、跳过后仍见底层按钮两项 P1。均已修复并经源码和截图复审。待验证超过 20 秒的实际战斗、胜利计数中断、动态视频长按与手停。没有授权实机开战。

## 已验证的入口与反例

[接口](../../../assets/interface.json)第 16 至 58 行仅有 ADB，Default 加载 resource 和 resource_adb，声明 Go 和 C++ Agent。未导入 EP 任务。[识别节点](../../../assets/resource/pipeline/EpisodePush/Recognition.json)和[截图断言](../../../tests/EpisodePush/test_recognition.json)尚无正式调用链，当前从界面发起 EP 的输入次数为零。本轮构建已生成 install/interface.json，尚无 EP 任务。

开发前素材索引 D:/AI/E7M-materials/episode 有 49 条 raw 和 37 条 reference。12 张用例中 10 张与该索引 SHA256 一致，Failed 和 Ready 在此索引未匹配。已看 Cleared 和 Fight 两张缩略图，前者 Episode 1 的 1-1 有绿勾，后者第6时代的 4-7 无绿勾，右下都有准备战斗。左上时代、章节和关号须分别识别。第6时代不是第6章。

改动前 pnpm check 通过，pnpm test 为 188/190。Story.png 第 22 行报 EpisodeStageFocus should missed but hit，Locked.png 第 64 行报 EpisodeFightStage should missed but hit。第 135 行高亮只看颜色，第 229 行战斗页只看菜单和按钮，均不能单独授权操作。本轮已核对，修复见下。必须额外证明锁定、已通、遮挡、按钮迟到均不能开战。

## 上游调用链

D:/AI/MaaEnd 为干净稀疏检出 bd22e81af，缺文件用 git show HEAD:路径。下列任务由 assets/interface.json 导入 assets/tasks 同名文件，再进入 assets/resource/pipeline。公共场景按干净的 D:/VMShare/MaaEnd 261af40c2。

| 路径 | 可达行为及边界 |
| --- | --- |
| 公共版 interface.json:311 → AndroidOpenGame:6 → OpenGame.json:2,203–239 | ADB 先分辨当前页，必要时启动和等待。Interface/Scene.json:3–26,396–451 的 SceneAnyEnterWorld 可回跳处理登录、剧情及加载，黑屏可持续循环。SceneManager/SceneMenu.json:79–121 用首次框打开菜单，再验目标。V2 的 AndroidOpenGame → OpenGame.json:2–84 单独负责启动，独立登录失败，重启节点最多一次。Interface/Scene.json:28 的 SceneWaitLoadingExit 等大厅底栏，不能直接等 EP 战斗。 |
| 302 → WarEcho:6–27,78–236 → WarEcho.json:2–34,130–187,253–426,524–617 | Windows 前台和三种 Linux。SubTask 进作战手册，按通关勾切难度和标签，末标签结束。编队回跳 Common/PrepareTeamChoose.json:101–136，确认单击。胜败优先于加载和 AutoFight，胜后重读进度，败后按配置重试或离开，离开可正常结束。每次进编队清零，首次加 N 次，默认 N 为 3，可无限。换队和进度重入没有整次上限。 |
| 256 → AutoMission:6–18 → AutoMission/AutoMission.json:2–193 | 仅 Windows 前台。回世界看追踪，开任务簿，automission/matchquest.go:66–110,135–182,397–419 排除主线，换大任务或候选耗尽可经 EmptyNode 正常结束。executequest.go:88–167,345–384 按目标运行子任务，部分成功即可返回真。初开最多 3 次，回查每次最多 6 次，可反复回查。 |
| Interface/InScene/Story.json:2–62 → AutoMission/AutoMissionEntity.json:61–79,203–243 的相关剧情处理 | InStory 只识别，移动据此停下。任务内点跳过再等确认，战斗回跳 AutoFight。公共版 SceneManager/SceneWorld.json:60–89 允许无确认返回。一次分支跳过和确认各至多一次，重入无总上限。 |
| 240 → TrialOfSwordmancy:6–20 → Main → Loop → TrialOfSwordmancyFight.json:26–89,139–315 | 含 ADB 及其资源覆盖。演算入口最多 3 次，编队确认最多 20 次，战败回世界再进，整次无界。262 → ProtocolSpace:6–26 → ProtocolSpace.json → Prepare:154–181 → InSpace:878–935,1055–1110 同样支持 ADB，按结果续刷或退出，有补药和重开路径。均不能直接套用到消耗行动力的 EP。 |
| Interface/AutoFight.json:2–9 → agent/go-service/register.go:128 → autofight/autofight.go:276–312,447–462,515–583,869–897 | 按平台识别战斗并持续操作，初判最多再取两帧，暂停或离战可返回真，采图失败可返回假。由父节点判胜负。无整场输入次数上限。ADB 测试任务未上架，正式调用来自其他任务。 |

## 同游戏证据

- D:/AI/E7M-episode c966a3cd9 含本地修改，先读 docs/episode-push.md。assets/interface.json:18 → tasks/EpisodePush.json:5 → pipeline/EpisodePush.json:2（位于 resource）→ register.go:9 → episode.go:212、guest.go:213、recovery.go:318 → episode_frame.go:89,181 → episode.go:33–159。只接高亮未通、同章加一或下一章首关。预览可推进剧情，缺体也可成功。开战和自动各一次，静止 850 毫秒才复核自动。battle_settlement.go:30 的 MVP 最多两次，亲密度最多四次。4-4 留窗修复对普通目标可再点两次。整次无固定上限。
- D:/AI/E7M-governance c3d675211 工作树和 integration 4218a7ac5 的较新实现另核。interface.json:17 → EpisodePush → register.go:9 → episode.go:43–83,199–309、episode_frame.go:158–207。已通向后、锁定向前，每轮最多滑 25 次，两次不动或第二次反向停止，换关清零。允许非相邻关，处理辅助和加入，原编队滞留 15 秒失败。与旧文档不一致。旧 E7M 6fcb737f2、E7M-Next 四区 dd46469、39d55c0、61ef1d5、8d17b35 未定位同名入口。
- Kirep-06/E7M-private dev ac515099b 的 assets/interface.json 未见 AutoStory 入口。assets/resource/pipeline/auto_story.json:3–22 → agent/main.py:277 注册导入 → agent/actions/auto_story_action.py:325–435,707–781 的 Python 实现有大厅最多三击、每轮最多滑 25 次、关数配置及尝试回厅。仅作业务线索，不能证明用户可启动。

## 选关专项复核

D:/VMShare/E7M-Next 的 dd46469 工作树和 install 的 interface.json:42–43 只导入 Mailbox。核对 dev、main、launch、scene、各工作树未提交内容和本地分支历史。launch 的 SceneManager/SceneCommon.json:245,1142 将 Episode 图标用于大厅边缘识别。a2d66c1 的 docs/reuse-index.md（launch 第 193 行）引用旧 E7M 4218a7ac5 的增益弹窗，未找到 Next 自身执行选关的路径。若有其他版本需补核。

实际寻关见 D:/AI/E7M-integration 4218a7ac5，历史提交 fecf857dc。先读 docs/episode-push.md:9–15，再核以下调用。下述次数和时间均为该版本证据，尚未批准用于 V2。

1. agent/go-service/episode_frame.go:92–98,155–186。只看选中行，要求焦点。通关模板与绿色标记须一致，勾锁不能并存。已通或锁定可以没有右下按钮。两者皆无还须命中可用亮圈、真实入口、章关号并排除图鉴。标记冲突不操作。对应 assets/resource/pipeline/EpisodePush.json:614–717。V2 已有前三种识别，尚缺独立绿色复核与可用亮圈。
2. episode.go:43–84,320–347,443–459,495–509。开始、过渡或已点 MVP 的结算阶段才可找关。首次寻关滑后候选需稳定 220 毫秒，战后另有结算保护，提交前再确认同一无遮挡目标。已通从 (54,332) 上滑到 (54,232)，锁定反向，320 毫秒。每次只提交一滑，提交成功才更新搜索计数。滑后读实际落点。相同关号却反转状态先等待。第 25 滑后仍可进关，不发第 26 滑。进入不同关清零。
3. episode_test.go:123–187 和 episode_integration_test.go:803–823 覆盖原地、滑过头、反向纠偏、锁定无入口和非相邻落点。共享库 episode/raw 中 092706、092708 两张局部原图显示 1-1 的绿勾随行上移，原位置变为 1-2 蓝圈，下一行 1-3 带锁。索引另有六次上下滑动。跨章为独立截图组合，未证明实际切章。
4. 该版仅用章号与关号，备战在 episode_frame.go:192 沿用入口记录，不重新读关名。与早期 E7M-episode 有差异。前一关绿勾和关号加一均非该版要求。对 V2 建议将找关动作与允许跨章的规则分开。是否允许非相邻落点、如何复核备战目标仍待决定。

## 已确认的战斗结果识别

依据本轮用户「战斗结果识别」指令，仅确认判定条件。识别本身不点击，不授权重试、结算输入或实机开战。

- 胜利。左、中、右分别匹配「关卡任务」文字。每区深色、浅色模板任选其一命中即可，阈值均为 0.85。三处在同一帧全部命中算一次，连续两次独立取帧均成功才判胜。首次命中后不输入。中间任一区漏识别则清零，不能用同一截图重复计算，不能在三帧中凑齐三个区域。不同场次不继承。
- 失败。同一帧左下「大厅」与右下「重新进行」同时命中即判败。两个模板阈值均为 0.85。不要求连续两帧。只有一个按钮、仅有 FAILED 或仅有 CLEAR 均不足以认定战果。
- 复核用例。三处深浅混合连续命中应判胜。全中、缺一、全中仍不能判胜。两按钮分帧出现不能判败，两个同帧出现直接判败。节点测试验证单帧，流程测试验证连续性和中断清零。

[战果识别](../../../assets/resource/pipeline/EpisodePush/BattleRecognition.json)已替换旧标题与大厅 OCR 组合，保留原有图片。旧 E7M-episode 的 Guest.json:411–440,645–654 匹配三项说明，不能替代三个相同标题。MaaEnd WarEcho 由外层判断战果，具体模板与连续判胜条件按用户本轮指定。

已核对共享库 episode/raw/20261222-110954-MuMu-4-6-Clear.png 中的三个标题。两种外观使用 Bria 的深浅模板。测试 Failed.png 与 guest/raw 中 3-4 失败帧 SHA256 一致（FE7F62E6E868D957 开头）。3-8 录像索引及场景目录 cases.json:2020–2025 记录右下为「重新进行」。用户已确认 EP 失败页仅适用「重新进行」。

## Bria 主线推图对照

本轮用户指定 [Kirep-06/Bria](https://github.com/Kirep-06/Bria/tree/02ac0f2acb32d9edf913b2102c89cf3bb2ae98a7)，核对 main 提交 02ac0f2ac。仅作同游戏业务参考。源码与测试已读，未运行 Bria，模板和测试素材用途见本轮实现记录。战果与特殊剧情按下文用户确认的范围执行，其余建议待批准。V2 仍按 MaaEnd 分配场景、任务与战斗职责。

### 已验证的普通任务入口

[桌面入口](https://github.com/Kirep-06/Bria/blob/02ac0f2acb32d9edf913b2102c89cf3bb2ae98a7/app/desktop/runner.py#L122)与命令行 --auto-push（app/main.py:697,1666）到 [单设备入口](https://github.com/Kirep-06/Bria/blob/02ac0f2acb32d9edf913b2102c89cf3bb2ae98a7/app/main.py#L1466)。ADB 启动前检查前台、登录及公共弹窗，lifecycle.py:344–369 先回大厅。main.py:1565–1583 的普通分支启用战斗设置和两次判胜。新手分支只需一次，newbie_push.py:144–215 的手动技能与编队序列不属于普通推图。

[AutoPushRunner](https://github.com/Kirep-06/Bria/blob/02ac0f2acb32d9edf913b2102c89cf3bb2ae98a7/app/flows/auto_push.py#L1288) 先处理前台、公共弹窗和大厅待机，再交 AutoPushFlow.decide:593–826 判断，BattleFlow.step:243–466 处理战斗。换页动作由 _execute_and_confirm:1122–1151 执行后再取图。回图后重判下一关。满足让出条件返回 YIELDED。main.py:1614–1648、1411–1462 按阶段收尾，手停跳过回厅，通常先回厅再区分成功和失败。普通流程未找到按指定关数或末章成功结束的分支，默认步骤上限为空。不能把重新出现地图当作胜利或全部完成。

### 可考虑引入的画面与行为

| 画面 | Bria 实际行为及依据 | V2 建议与影响 |
| --- | --- | --- |
| 大厅动画仍在、尚未进入地图 | vision/stage.py:47–55,196–218 区分昼夜入口，用左上 Episode 标题确认地图。flows/auto_push.py:680–695 入口还在就不滑 | 公共导航保留大厅识别，确认具体章节列表可操作才滑。先补夜间反例，避免左上标题单独漏掉历史 1-3 剧情关。 |
| 右下按钮发灰、勾锁与按钮不一致 | [选关分类](https://github.com/Kirep-06/Bria/blob/02ac0f2acb32d9edf913b2102c89cf3bb2ae98a7/app/vision/detectors.py#L131) 用按钮绿色占比和亮度判断能否点，用当前圆形图标绿色连通面积判断已通。冲突或中间值为未知。stage.py:232–243 的奖励勾得分未参与分类 | 保留 E7M 当前行、锁和勾判断。只在有误判实图时引入按钮可用性复核，不能凭灰色直接下滑。 |
| 点完仍见旧页、下一帧才有战斗 | [换页判断](https://github.com/Kirep-06/Bria/blob/02ac0f2acb32d9edf913b2102c89cf3bb2ae98a7/app/flows/page_transition.py#L40) 先目标后来源，两者都消失保留等待。auto_push.py:267–365,610–636 允许迟到战斗页接管 | Pipeline 当前步骤的 next 优先识别新页面，识别成功前不算到达。已提交开战不回到可开战节点。前台恢复先确认当前页，清除过期候选，保留已提交事实。 |
| 备战弹窗 | [战前处理](https://github.com/Kirep-06/Bria/blob/02ac0f2acb32d9edf913b2102c89cf3bb2ae98a7/app/flows/battle_overlays.py#L70) 区分战力低、未装备、缺英雄、自动配置和背包满。vision/battle.py:567–586 还验证自动配置框下有备战页 | 先识别再决定是否放行。建议仅战力低可选继续，其余默认留场，避免改队、清包和重复开战。共享 guest 索引已有战力提示后返回备战的记录，须验重发为零。 |
| 自动按钮与倍速 | [自动图标](https://github.com/Kirep-06/Bria/blob/02ac0f2acb32d9edf913b2102c89cf3bb2ae98a7/app/vision/battle_indicators.py#L224) 先匹配 A 再排除中心，只比较外围箭头。默认两次帧差各达到 5% 判开，都低于才判关，混合为未知。battle_settings.py:100–119 先 2 倍再自动，成功后跨关复用，重登重置 | 复用观察方式，阈值待本地验证。每场复核自动，明确关闭才切一次，切后验证。倍速单独决定，不让未解锁倍速阻塞自动。 |
| 过场、奖励后又插入剧情 | auto_push.py:70–81,329–365,477–580。普通跳过、确认和下一段可相互衔接。特殊提示或资源加载会触发中央长按 3 秒。story_fallback.py:79–131 还允许未知动画连续变化三次后长按 | 跳过后重判战斗、下一段、结算或地图。已选方案 C。明确提示、特殊剧情资源下载和符合条件的无提示动画均可触发长按。 |
| 短战、额外货币奖励、好友申请 | [战斗流程](https://github.com/Kirep-06/Bria/blob/02ac0f2acb32d9edf913b2102c89cf3bb2ae98a7/app/flows/battle.py#L353) 可处理很快结束的战斗，货币演出等待，奖励前后都可能拒绝助战好友申请 | 开战后立即允许判胜败，无需先看见自动图标。已判胜才继续战后操作。好友申请和新英雄加入分开识别，拒绝好友申请另请授权。 |
| 异常定位 | page_transition.py:87 起对相同异常去重留图，auto_push.py:1051–1102,1344–1356 记录挑战和耗时 | 优先沿用现有日志，区分已提交、已判胜、已结算。不把挑战次数或回图次数当作推关数。 |

### 特殊剧情长按

**已确认方案 C**。用户明确「选择方案C」，并说明「是用户没有加载完毕特殊剧情的资源，正在下载资源，长按跳过即可」。EP 推进时接受下表三种触发方式。命中特殊剧情下载提示可直接跳过，无需等下载完成。该授权不涵盖启动补丁下载、公共网络等待或其他任务。

Bria 普通推图有三条独立路径。已核对两个模板图、[判别顺序](https://github.com/Kirep-06/Bria/blob/02ac0f2acb32d9edf913b2102c89cf3bb2ae98a7/app/vision/battle.py#L548)、[长按决定](https://github.com/Kirep-06/Bria/blob/02ac0f2acb32d9edf913b2102c89cf3bb2ae98a7/app/flows/auto_push.py#L477)和[帧差判断](https://github.com/Kirep-06/Bria/blob/02ac0f2acb32d9edf913b2102c89cf3bb2ae98a7/app/flows/story_fallback.py#L79)。以下区域按 1280×720 的 x、y、宽、高表示，前两项在 V2 截图用例命中，动态帧差和实际长按尚未验证。

| 优先级 | 触发与限制 | Bria 处理 |
| --- | --- | --- |
| 1 | 底部「长按画面即可跳过视频。」模板，区域 [450, 620, 380, 70]，0.85 | 单次命中即请求长按，无需检测动态。 |
| 2 | 中央「正在下载资源，请稍等...」模板，区域 [502, 331, 274, 53]，0.90，仅主线识别配置 | 同样直接请求长按，不等下载完成。 |
| 3 | 页面未知且来源为 none。首帧作基准，连续三次相邻全帧所有像素及通道的绝对差均值不低于 2.0，默认至少四帧 | 触发一次后清掉历史帧和变化计数。差值不足清连续计数，已识别页面或局部战斗证据会重置候选。 |

前两项由 vision/template.py:126–159 灰度归一化相关匹配，先于战斗、胜败和普通跳过。识别器返回 UNKNOWN 加专用来源。flows/auto_push.py:205–213,329–365,448–505,531–580 只在 BATTLE 或目标为 BATTLE 的待转换中允许长按。此处包含战前和结算。恢复前台先查大厅与可信画面。明确模板分支不走第三条的排除条件，不能推断三条都有战斗画面保护。

auto_push.py:1251–1265 和 device/adb.py:720–729 用同点滑动在 (640, 360) 按住 3000 毫秒，等待后重截图。没有直接判定剧情跳完。每次决定一次长按，持续命中模板可再次按，动态分支须重新积累，均无独立总次数上限。tests/test_auto_push.py:534–578 将连续变化次数改为 2 仅供该测试，默认仍为 3。tests/test_battle_detector.py:282–310 验证两模板来自固定区域。

MaaEnd 已查的普通剧情路径没有等价长按分支。V2 采用用户选定的 Pipeline 加 Go 方案。Pipeline 负责两类模板、普通跳过和确认、在 (640, 360) 长按 3000 毫秒以及按后重新识别。Go 只负责无提示动画的跨帧判断。仅在 EP 推进的战斗相关阶段或等待进入该阶段时启用，覆盖战前、战中和结算插入剧情。长按后不能直接判定剧情结束、战斗胜利或重新开战。

**已确认长按重试**。用户回复「仍然沿用bria的处理方式」。每次只长按一次，结束后重新取帧。仍处于允许的 EP 阶段且长按提示或特殊剧情下载模板再次命中，可再次长按。无提示动画须从新基准帧重新连续累计三次达标帧差。每段剧情和整次任务均不单设长按次数上限，触发条件持续满足时可反复输入。退出适用阶段或用户手停后不再追加长按。该授权只覆盖特殊剧情，不改变开战、消费、普通剧情确认或其他操作的重试规则。

验收需覆盖提示持续、下载切到视频、帧差被战斗特征打断、长按后恢复战斗、前台恢复和手停。仅有画面变化可能把漏识别的战斗或奖励动画判成视频，须用真实连续帧检查。未实机验证。

### 不宜照搬的分支与验收反例

- 战果。[模板定义](https://github.com/Kirep-06/Bria/blob/02ac0f2acb32d9edf913b2102c89cf3bb2ae98a7/app/vision/battle.py#L279)与同文件 638–653、763–793 核实三区各选深浅模板及双按钮，阈值均为 0.85。Bria 右下只有一个模板。tests/test_battle_detector.py:213–237 指明深浅取自同一胜利原图左右两侧，连续测试用同图调用两次。V2 复核失败页双按钮同帧命中和胜利页连续两次独立取帧。注意 Bria 的 Rect 是两角坐标，不能直接作为 V2 的宽高。
- 连续判胜。auto_push.py:366–374 缓存同一帧的识别。vision/battle.py:548–575 的特殊剧情或背包满提前返回只清战斗指示器，未清胜利计数。源码推演「三区全中 → 背包满 → 三区全中」可沿用第一次命中。V2 必须从一次重新计数。Bria 可直接处理奖励页，且战斗阶段回地图可能报告成功。V2 漏见胜利时不得仅凭 MVP、奖励或回图补判。
- 次数。auto_push.py:103–116,224–229,716–741 单次滑 50 像素、250 毫秒，以分类变化判换页。连续两关都已通时类别相同，无法证明是否移动。普通流程未见每轮寻关次数上限。转场一次提交一次输入，源页持续时仍有重入可能，不能拿 tap_retry.py 的默认 4 次作为整个任务上限。battle.py:128,204–219 每个战斗对象奖励确认限 5 次。连续剧情、特殊长按、未验证成功的设置及多关重入无整次有限上限。
- 异常。battle_timeout.py:9,28–44 和 battle.py:227–241 对战中或等结果计时，超过 600 秒可调用 battle_abort.py:44–55 放弃战斗。auto_push.py:809–819 战败点大厅，保留失败结果。公共体力补充按叶子、天空石顺序，各自默认关闭、次数为零。上述操作均不继承。auto_push.py:1364–1365 只记录观察值，未见普通循环调用 task_runtime.py:256–260 的过期判断，不能宣称未知页一定在 60 秒结束。
- 验证顺序。先用真实图覆盖昼夜、锁关、战力提示、自动旋转与静止、长按提示、货币奖励、好友申请和战果中断，再验延迟换页、两次相同分类滑动、首击滞留、短战与停止时零追加输入。缺图分支不填推测参数。具体业务决策确认后才开发，完成后安排独立审计。

## 历史备选方案（已由本次答复取代）

1. 在 interface、tasks 和各语言文案接入 ADB 简中任务。仿 WarEcho 以严格 SubTask 调新增公共 SceneEnterEpisode。按 Interface/SceneNavigation.json:2 和 SceneManager/SceneNavigation.json:53–80 分离场景与操作。先看前景和已到章节页，再从无遮挡大厅点 InHomeEpisode。其他起点失败，不主动重启。业务只用公共接口。
2. EpisodePush 下用 Pipeline 串联找关、剧情或备战、战斗、结算和下一关。首关从当前选择按勾和锁双向找，单次寻关建议最多 25 滑，两次不动或第二次反向失败。较保守的备选方案只接同一时代同章下一关或自动出现的下一章首关。跳号、回退、换时代、需手动切章均停。主动切章需另验完整画面。未证实末关不报全通。
3. 建议默认预览，停在首个可推进关，剧情也不点。推进模式默认一关，允许指定正整数 N，剧情关计数。已选辅助就绪后继续，普通队选 1 至 3，固定故事队沿用。开战前核关名、队伍选中、体力和费用。不同于 WarEcho 只核确认按钮，避免错队。缺体正常停止，不打开购买页。
4. 普通剧情处理跳过和确认，特殊剧情按已确认的方案 C，教学另议。战中先判胜败和剧情，自动明确关闭才开一次。旋转与静止若单帧无法区分，建议用小型 Go 识别跨帧判断。关号比较与次数优先核对现成组件，无法表达时再呈报具体状态归属，不移植旧 Go 调度器。胜后依次重判亲密度、加入、MVP 和故事奖励，无遮挡且进度已变才计数。战败、容量满、未决或未知遮挡失败留场。达到 N 或明确末关正常停止，不回厅。
5. 战果与特殊剧情的授权见上文，导航和关窗按[跨模块补点授权](coding-standards.md#跨模块补点授权)。导航每次含首击最多三次，每击观察 6 秒，关闭普通弹窗每击 3 秒，均每 500 毫秒轮询。首次框可能在入口消失、移位或黑屏后误点。网络截停导航后只等目标。收取奖励、选队、剧情确认和开战不套补点。提议每关选队、开战、自动各至多一次，整次各不超过 N，需证明回跳不重置。公共网络、连续剧情及弹窗重入无整次有限输入上限。外部重新投递另计，未确认宿主跨任务保护。

## 反例和验收

- 开战首击无效或延迟，留在战后等待分支，禁止重发。末次观察已成功则继续，耗尽或子任务失败向上传失败。V2 的 common/subtask/action.go:38–46,108–134 默认严格，register.go:44,58,61 注册子任务、失败和补点组件。
- 连续弹窗夹断网走 SceneWaitNetworkExit 后重判原目标，退标题、错关错队、未知加载超时均失败。短暂章节页被奖励遮挡不计数，不点下层。手停无追加操作。上述为设计推演，待验证框架跳转、超时、计数和最终返回。
- 已查共享索引、旧版文档和现有 EP 用例。缺同一局章末至下一章首关的连续证据，需补自动或手动切章、最终章终点。战斗自动静止和旋转有录像参考，正式模板需核无损帧。
- 正式任务接入后还须验证完整调用链、真实设备时序及 Windows 和 Android 差异，按 e7m-module-audit 再独立复审。
