# 主线自动推图

本文说明选关、战前操作和推进计数的判断依据。<br>
更新于 2026-12-27。

[任务配置](../../../assets/tasks/EpisodePush.json)指定 ADB 控制器，默认不勾选。入口为 [EpisodePushStart](../../../assets/resource/pipeline/EpisodePush/Push.json)。运行前在游戏里选好章节和队伍。脚本不会主动切换时代或章节。

## 进入章节

运行任务即连续推进并消耗行动力。`EpisodePreview` 只供测试。默认模式为 `Auto`，开荒模式 `Starter` 通过 `EpisodeStarterAuto` 和 `EpisodeStarterTurn` 两个锚点处理自动战斗解锁前的操作。

`ScenePrepareEpisodeStart` 处理首次唤醒，随后由 `SceneEnterEpisode` 导航。核对 [InEpisode](../../../assets/resource/pipeline/Interface/InScene/Episode.json) 时要同时检查列表图标、菜单和教学遮挡。仅看见右上角菜单时，画面也可能处于支援或备战页。

## 寻关和进入备战

- [选关识别](../../../assets/resource/pipeline/EpisodePush/Recognition.json)只在寻关时判断行态。核对左侧焦点、列表页并排除图鉴和结算遮挡。勾选与原绿色标记一致且无锁时上滑，有锁且无已通标记时下滑。目标行须有可用亮圈、无勾无锁无已通标记，且有战斗或剧情入口。证据冲突就等待重识。
- [滑动和选行](../../../agent/go-service/episode/progress.go)按[当前行与相邻行的图标](../../../agent/go-service/episode/state.go)复核画面，滑动另核勾锁实际框和左侧轨道。每次在 `x=54`、`y=232` 与 `332` 之间滑动 320 毫秒。每轮寻关最多 25 滑。同一图标组合、同方向最多两滑，同一组合不反向，换行后最多允许一次换向。达到滑动上限后仍可进入找到的目标。相邻多行图标组合相同时可能提前停滑。
- 公共导航和主线均不读取章节文字、关卡编号或关名。选关后不再校验关卡身份或通关状态。敌阵、编队、战力、费用、勾选和截图相似度均不参与关卡判断。游戏自动进入下一章时按当前列表重新寻关，脚本不主动切章、换时代或宣告全通。
- `EpisodePrepare` 使用当前队伍。出现辅助页时等待可操作的「选择队伍」按钮，不替用户选择辅助或切队。默认行动力充足，首击和补点均不读取体力数字。备战页「进行任务」模板命中且前景无遮挡时才可开战。补充体力弹窗会阻止开战，不自动购买体力。

## 开战与提示

[战前提交](../../../agent/go-service/episode/submission.go)负责 `EpisodeStart`、`EpisodeConfirmMissingHero`、`EpisodeConfirmEquipment`、`EpisodeAcceptWarning` 四种操作。它们均用 `EpisodeSubmitStable` 复核后执行原生 `Click`。战力不足记录日志并点右侧「不再显示」，该按钮会继续战斗并关闭当天同类提示。

| 场景 | 处理 |
| --- | --- |
| 首击前目标消失、移动或被遮挡 | 取消旧框，不占用已发次数。按实际新画面重识。首次开战前出现可跳教学，跳过后仍须重新确认备战按钮。 |
| 已提交，正常等待 | `__EpisodeAwaitStart` 优先核战果、战场及实际后继。已见进展不重发旧请求。不同战前提示按各自节点处理，互相冲突时禁止输入。 |
| 同一操作无进展 | 从动作返回后的首次有效观察起至少等待 3 秒。仅当重新识别确认同一操作未成功、可点且无遮挡时才允许补点。须网络正常、两次复核稳定，使用最新框。补点复核间隔 500 毫秒，位置容差按不可逆操作取 ±2 像素。 |
| 期限与次数 | 每种战前操作含首击最多 3 次，单笔结果观察期限为 20 秒。框架先超时时仅正常等待可再核原截止，仍须满足已发出且到期。补点、网络恢复和回跳不重置原期限或次数。第三击后只核结果，不再发同一操作。 |
| 网络中断或驱动报错 | 网络恢复期间不发业务输入，恢复后先核原请求。驱动报错与正常点击共用战果、战场、战前提示和原按钮复核路径。期限内结果不明则失败。 |

## 战斗与进度

[战斗流程](../../../assets/resource/pipeline/EpisodePush/Battle.json)优先检查战果。普通胜利连续两帧核对三个任务标题，金色胜利核对完整图案和遮挡。战败要求「大厅」和「重新进行」同帧出现，确认回厅后提示战败并正常结束，回厅失败仍报错。特殊剧情先核对长按提示或资源下载提示。

无提示时，只有 `EpisodeStoryReturn` 和 `EpisodeWaitBattleResult` 可根据画面变化长按。复用 [剧情观察](../../../agent/go-service/episode/motion.go) 和每轮已有截图，排除已知页面后，连续三次相邻帧 RGB 平均绝对差达到 2 才触发组合动作。静止帧打断连续计数，弹窗、已知页面或阶段切换清除观察。战前和纯剧情初次观察只判断进展，结算仍要求明确提示。普通跳过和确认各保留五次。

三种来源都先点击屏幕中心，复拍确认后在原处长按 3.5 秒。点击与长按合计一次，同阶段含补点最多三次。点击后若出现战斗、结算、断网等已知阻挡画面，本次不再长按。

启用公共弹窗的推图等待节点复用加成、剧情奖励和功能开放处理，保留战果、教学等优先级。战前只读回执不关闭弹窗。MVP 确认按钮短暂消失时，只要战利品标题或确认按钮仍在，就退回结算继续观察。同一确认跨重入累计最多三击，仍由原按钮可用性判断授权。

## 回到列表与日切

`EpisodeAdvanced` 调用 `EpisodeProgress`。首帧先核列表页净空和本次操作的后继记录。有后继时才用 `GuardCapture` 作废上一帧并重新取帧。复拍仍为净空列表才记录推进、清除本次输入计数并返回 `EpisodeSeek`。复拍失效时，后续节点须等待新画面。日志「自动推图已推进」记录 `completed`，不含关名。

| 原路径 | 可以继续的条件 | 不得据此清除次数 |
| --- | --- | --- |
| 纯剧情 | `EpisodeReadStory` 后本次新增 `EpisodeStoryObserved`，经 `EpisodeStoryReturn` 正常回到列表。无需强制出现剧情奖励。 | 只看到视频，或点击后没有观察到剧情后继就直接看到列表。 |
| 战斗 | 本次已有战前提交，且新命中 `EpisodeVictoryConfirmed` 或经连续金色图案复核的 `EpisodeDismissGold`，经结算回到列表。 | 单帧胜利、MVP、奖励、回到地图或再次看见可打行。 |
| 寻关时日切 | 经大厅恢复后重新导航，保留滑动次数、上次图标组合、方向、未移动次数、换向次数和完成数。 | 切日和回到列表本身。 |
| 战前或战斗中日切 | 回厅重新导航，优先核实战果。未确认推进时重新寻关，保留已用的开战和战前提示次数。 | 仅返回列表不会增加已完成关数。 |

## 回归检查

[截图用例](../../../tests/EpisodePush/test_recognition.json)覆盖页面和行态识别。连续运行时另查锁定纠偏、教学遮挡、缺体、战败、剧情回图和跨日恢复，核对计数与实际推进是否一致。

`episode-motion-buff` 交替使用两张无提示动画真帧，验证弹窗中断后重新观察、长按、领奖和推进。两帧来自亚服2 2026-12-31 09:49:24 的超时现场，测试顺序不能证明原动画在实际采样间隔内连续变化。`episode-mvp-buff-return` 覆盖加成遮挡后再次确认。两项都以预设登录中断结束。

## 素材来源

素材来源为 [Kirep-06/Bria `02ac0f2ac`](https://github.com/Kirep-06/Bria/tree/02ac0f2acb32d9edf913b2102c89cf3bb2ae98a7)（仓库 GPL-3.0，保留原作者署名和来源）。取 assets/templates/battle 下 mainline_victory_task_dark、mainline_victory_task_light，story 下 special_story_resource_loading_marker、special_story_skip_hint_marker，abyss 下 abyss_defeat_retry_text。长按提示和下载提示两张用例来自 assets/raw/story 同名场景。动态判据参考同版本 `app/flows/story_fallback.py` 和 `app/flows/auto_push.py`，V2 沿用自身阶段和输入上限。均为游戏截图或裁片，发布前另核分发权限。
