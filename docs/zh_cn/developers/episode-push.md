# 主线自动推图

本文说明选关、战前操作和推进计数的判断依据。<br>
更新于 2026-12-27。

[任务配置](../../../assets/tasks/EpisodePush.json)指定 ADB 控制器，默认不勾选。入口为 [EpisodePushStart](../../../assets/resource/pipeline/EpisodePush/Push.json)。运行前在游戏里选好章节和队伍。脚本不会主动切换时代或章节。

## 进入章节

默认预览只寻找未通关关卡。打开连续推进后才会处理剧情、进入备战并消耗行动力。预览成功和行动力不足都可能正常结束，统计推进数时应查看实际结算。

首次启动通过 `SceneTryWakeHome` 处理未知画面，再由 `SceneEnterEpisode` 导航。已在章节页时无需再点入口。唤醒失败后检查画面遮挡、加载和导航超时。

## 寻关与备战

[选关识别](../../../assets/resource/pipeline/EpisodePush/Recognition.json)按当前行的绿勾和锁定图标判断滑动方向。两者冲突时等待重新识别，每轮最多滑动 25 次。可用亮圈和战斗或剧情入口共同标记候选关卡。

备战使用当前队伍，核对关名、费用和行动力。缺体时结束任务。战前提交后等待结果，避免因页面响应慢而重复开战。

## 战斗与进度

[战斗流程](../../../assets/resource/pipeline/EpisodePush/Battle.json)先判战果，再检查自动战斗和倍速。战败后回到大厅并返回失败。日切恢复后须核实原关已通过，不能仅凭章节列表位置变化增加完成数。

## 回归检查

[截图用例](../../../tests/EpisodePush/test_recognition.json)覆盖页面和行态识别。连续运行时另查锁定纠偏、教学遮挡、缺体、战败、剧情回图和跨日恢复，核对计数与实际推进是否一致。

## 素材来源

素材来源为 [Kirep-06/Bria `02ac0f2ac`](https://github.com/Kirep-06/Bria/tree/02ac0f2acb32d9edf913b2102c89cf3bb2ae98a7)（仓库 GPL-3.0，保留原作者署名和来源）。取 assets/templates/battle 下 mainline_victory_task_dark、mainline_victory_task_light，story 下 special_story_resource_loading_marker、special_story_skip_hint_marker，abyss 下 abyss_defeat_retry_text。两张视频用例来自 assets/raw/story 同名场景。均为游戏截图或裁片，发布前另核分发权限。
