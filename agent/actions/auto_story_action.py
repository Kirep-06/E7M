import time

from maa.agent.agent_server import AgentServer
from maa.context import Context
from maa.custom_action import CustomAction

from agent.core.agent_common import (
    _ControllerActionFailed,
    _check_visible,
    _find_box,
    _ocr_text,
    _parse_param,
    safe_return_home,
)
from agent.domains.auto_battle import AutoBattleGuard
from agent.core.network_recovery import _NeedReenterHome, _NetRecoveryFailed
from agent.core.weak_net import FrameSession, RecoveryStatus
from agent.domains.story_skip import StorySkipGuard


STAGE_SWIPE_X = 82
STAGE_SWIPE_LOW_Y = 520
STAGE_SWIPE_HIGH_Y = 375
STAGE_SWIPE_DURATION_MS = 320

LONG_PRESS_X = 220
LONG_PRESS_Y = 540
LONG_PRESS_DURATION_SEC = 2.8

CLEAR_TAP_X = 960
CLEAR_TAP_Y = 540

PHASE_STAGE_SELECT = "stage_select"
PHASE_PREPARE = "prepare"
PHASE_STORY = "story"
PHASE_BATTLE = "battle"
_PHASE_ANCHORS = {
    PHASE_STAGE_SELECT: "OCR_AutoStoryEpisodeHeader",
    PHASE_PREPARE: "Find_AutoStorySelectTeam",
    PHASE_STORY: "OCR_AutoStorySkipBtn",
    PHASE_BATTLE: "Find_BattlePauseIcon",
}


def _sleep_interruptible(context: Context, seconds: float, *, clock=time.monotonic, sleep=time.sleep) -> bool:
    """可中断等待，返回 False 表示收到停止信号。"""
    if seconds <= 0:
        return not context.tasker.stopping
    deadline = clock() + seconds
    while True:
        if context.tasker.stopping:
            return False
        remaining = deadline - clock()
        if remaining <= 0:
            return True
        sleep(min(0.05, remaining))


def _long_press(
    screen: FrameSession,
    x: int = LONG_PRESS_X,
    y: int = LONG_PRESS_Y,
    duration: float = LONG_PRESS_DURATION_SEC,
    *,
    clock=time.monotonic,
    sleep=time.sleep,
) -> bool:
    """在安全区长按跳过无跳过按钮的过场动画，始终确保抬起触点。"""
    context = screen.context
    frame = screen.current_frame
    if not screen.accepts_input(frame):
        return False
    ctrl = context.tasker.controller
    screen.invalidate()
    try:
        if not ctrl.post_touch_down(x, y).wait().succeeded:
            raise _ControllerActionFailed("控制器长按按下失败")
        deadline = clock() + duration
        next_keepalive = clock() + 0.25
        completed = True
        while True:
            if context.tasker.stopping or not screen.net.input_allowed(frame.input_epoch):
                completed = False
                break
            now = clock()
            remaining = deadline - now
            if remaining <= 0:
                break
            if now >= next_keepalive:
                move = ctrl.post_touch_move(x, y).wait()
                if not move.succeeded:
                    raise _ControllerActionFailed("控制器长按保活失败")
                next_keepalive = now + 0.25
            sleep(min(0.05, remaining))
    finally:
        up = ctrl.post_touch_up().wait()
        if not up.succeeded:
            raise _ControllerActionFailed("控制器长按抬起失败")
    return completed


def _node_text_and_box(context: Context, node_name: str, image):
    result = context.run_recognition(node_name, image)
    if result and result.hit and result.box is not None:
        text = ""
        if getattr(result, "best_result", None) is not None:
            text = str(getattr(result.best_result, "text", "")).strip()
        return text, tuple(result.box)
    return "", None


class AutoStoryRunner:
    """主线自动推图状态机：支持从大厅自动进入章节页，寻找未通关已解锁关卡并推进故事/战斗，结束后返回主页。"""

    def __init__(
        self,
        context: Context,
        *,
        max_stages: int = 0,
        back_to_home: bool = True,
        story_long_press_after: float = 3.5,
        battle_long_press_after: float = 5.0,
        long_press_cooldown: float = 4.0,
        stage_timeout: float = 600.0,
        clock=time.monotonic,
        sleep=time.sleep,
    ):
        self.context = context
        self.screen = FrameSession(context, _ControllerActionFailed, clock=clock)
        self.max_stages = max(0, int(max_stages))
        self.back_to_home = bool(back_to_home)
        self.story_long_press_after = story_long_press_after
        self.battle_long_press_after = battle_long_press_after
        self.long_press_cooldown = long_press_cooldown
        self.stage_timeout = stage_timeout
        self.clock = clock
        self.sleep = sleep

        self.phase = PHASE_STAGE_SELECT
        self.completed_stages = 0
        self.phase_entered_at = clock()
        self.last_known_at = clock()
        self.last_long_press_at = float("-inf")
        self.last_battle_skip_probe_at = float("-inf")
        self.story_skip = StorySkipGuard("OCR_AutoStorySkipBtn", "Find_AutoStorySkipConfirm", skip_cooldown=0.45)
        self.settlement_seen = False
        self.battle_seen = False
        self.home_enter_clicks = 0
        self.stage_enter_retries = 0

        self.swipe_count = 0
        self.last_swipe_dir = None
        self.last_swipe_title = ""
        self.same_title_swipes = 0
        self.direction_flips = 0
        self._click_cooldowns: dict[str, float] = {}
        self.auto_battle = AutoBattleGuard()

    def _enter_phase(self, new_phase: str) -> None:
        now = self.clock()
        self.phase = new_phase
        self.phase_entered_at = now
        self.last_known_at = now
        self.last_battle_skip_probe_at = float("-inf")
        if new_phase == PHASE_STAGE_SELECT:
            self.settlement_seen = False
            self.battle_seen = False
            self.auto_battle.reset()
            self._reset_swipe_state()
        elif new_phase == PHASE_BATTLE:
            self.settlement_seen = False
            self.battle_seen = False
            self.auto_battle.reset()

    def _reset_swipe_state(self) -> None:
        self.swipe_count = 0
        self.last_swipe_dir = None
        self.last_swipe_title = ""
        self.same_title_swipes = 0
        self.direction_flips = 0

    def _can_click(self, key: str, cooldown: float) -> bool:
        return self.clock() - self._click_cooldowns.get(key, float("-inf")) >= cooldown

    def _mark_clicked(self, key: str) -> None:
        self._click_cooldowns[key] = self.clock()

    def _click_if_ready(self, key: str, box, cooldown: float = 0.5) -> bool:
        if box is None:
            return False
        if not self._can_click(key, cooldown):
            return True
        self.screen.click_box(self.screen.current_frame, box)
        self._mark_clicked(key)
        self.last_known_at = self.clock()
        return True

    def _swipe_stage(self, y1, y2):
        if not self.screen.swipe(
            self.screen.current_frame, STAGE_SWIPE_X, y1, STAGE_SWIPE_X, y2, STAGE_SWIPE_DURATION_MS,
        ):
            raise _ControllerActionFailed("控制器滑动失败")

    def _probe_top_right_skip(self, image):
        """单次 OCR 同时覆盖「跳过教学」与普通「跳过」按钮，避免重叠 ROI 重复识别。"""
        return self.story_skip.probe_skip(
            image, lambda node, img: _node_text_and_box(self.context, node, img), self.clock(),
        ) or ("", None)

    def _click_story_skip(self, box, *, confirm=False, tutorial=False):
        if not self.context.tasker.stopping and self.story_skip.ready(
            self.clock(), confirm=confirm, tutorial=tutorial,
        ):
            self.screen.click_box(self.screen.current_frame, box)
            self.last_known_at = self.clock()
            self.story_skip.record(self.last_known_at, confirm=confirm)
            return True
        return False

    def _reward_confirm(self, image):
        box = _find_box(self.context, "Find_BattleRewardConfirm", image)
        if box is None:
            box = _find_box(self.context, "OCR_BattleRewardConfirm", image)
        return box

    def _try_click_tutorial_skip(self, skip_text: str, skip_box) -> bool:
        if skip_box is None or "教学" not in skip_text:
            return False
        if self._click_story_skip(skip_box, tutorial=True):
            print("[AutoStory] 检测到跳过教学按钮，点击跳过")
        return True

    def _dismiss_common_overlays(
        self,
        image,
        *,
        check_skip_confirm: bool = True,
        check_friend: bool = True,
        skip_hit=None,
    ) -> bool:
        """优先清理会遮挡底层页面的弹窗，避免穿透误点。"""
        if check_skip_confirm:
            skip_confirm = self.story_skip.probe_confirmation(
                image, lambda node, img: _find_box(self.context, node, img),
            )
            if skip_confirm is not None:
                self._click_story_skip(skip_confirm, confirm=True)
                return True

        if skip_hit is None:
            skip_hit = self._probe_top_right_skip(image)
        if self._try_click_tutorial_skip(*skip_hit):
            return True

        if check_friend:
            friend_cancel = _find_box(self.context, "Find_AutoStoryFriendCancel", image)
            if friend_cancel is not None:
                self._click_if_ready("friend_cancel", friend_cancel, cooldown=0.5)
                return True

        click_close = _find_box(self.context, "OCR_AutoStoryClickClose", image)
        if click_close is not None:
            self._click_if_ready("click_close", click_close, cooldown=0.5)
            return True

        center_ok = _find_box(self.context, "OCR_AutoStoryCenterOk", image)
        if center_ok is not None:
            self._click_if_ready("center_ok", center_ok, cooldown=0.5)
            return True

        rank_up = _find_box(self.context, "OCR_AccountRankUp", image)
        if rank_up is not None:
            self._click_if_ready("rank_up", rank_up, cooldown=0.8)
            return True

        return False

    def _check_stop_popups(self, image) -> str | None:
        if _check_visible(self.context, "OCR_BattleStaminaPopup", image):
            return "行动力不足"
        if _check_visible(self.context, "OCR_BattleBagFull", image):
            return "背包或英雄栏已满"
        return None

    def _recover_frame(self, frame) -> bool:
        started = self.clock()
        anchor = _PHASE_ANCHORS[self.phase]
        if frame.blocked:
            if self.screen.recover_blocked(frame, anchor) is RecoveryStatus.RETURNED_HOME:
                raise _NeedReenterHome("网络恢复后已回到大厅")
        elif started - self.last_known_at < 1.5 or not self.screen.recover(
            frame, self.screen.net.check_or_raise, expected_node=anchor, full_body=True,
        ):
            return False
        elapsed = self.clock() - started
        self.phase_entered_at += elapsed
        self.last_known_at = self.clock()
        self.auto_battle.interrupt()
        return True

    def _maybe_return_home(self) -> None:
        if not self.back_to_home or self.context.tasker.stopping:
            return
        if safe_return_home(self.context, max_steps=6, step_wait=0.45, net=self.screen.net):
            print("[AutoStory] 已返回大厅主页")
        else:
            print("[AutoStory] 未能确认返回大厅主页，已停止")

    def _step_stage_select(self, image) -> bool | None:
        skip_hit = self._probe_top_right_skip(image)
        if self._dismiss_common_overlays(image, check_skip_confirm=False, check_friend=False, skip_hit=skip_hit):
            return None

        if not _check_visible(self.context, "OCR_AutoStoryEpisodeHeader", image):
            # 优先支持从大厅主页自动点击 Episode/冒险 进入主线章节页
            home_episode = _find_box(self.context, "OCR_AutoStoryHomeEpisode", image)
            if home_episode is not None:
                if self._can_click("home_episode", 1.5):
                    if self.home_enter_clicks >= 3:
                        print("[AutoStory] 多次点击大厅 Episode 入口仍未进入章节页，停止推图")
                        return False
                    self.screen.click_box(self.screen.current_frame, home_episode)
                    self._mark_clicked("home_episode")
                    self.home_enter_clicks += 1
                    now = self.clock()
                    self.last_known_at = now
                    self.phase_entered_at = now
                    print(f"[AutoStory] 从大厅点击 Episode 进入主线章节页（第 {self.home_enter_clicks}/3 次）")
                return None
            # 兜底：若用户启动时已经停在助战页/备战页/剧情页，自动接管
            if _find_box(self.context, "Find_AutoStorySelectTeam", image) is not None:
                self._enter_phase(PHASE_PREPARE)
                return None
            if _find_box(self.context, "OCR_AutoStoryStartMission", image) is not None:
                self._enter_phase(PHASE_PREPARE)
                return None
            if skip_hit[1] is not None:
                self._enter_phase(PHASE_STORY)
                return None
            if (
                self._reward_confirm(image) is not None
                or _check_visible(self.context, "OCR_AutoStoryClearBanner", image)
                or _find_box(self.context, "Find_BattleLeaveArrow", image) is not None
            ):
                self._enter_phase(PHASE_BATTLE)
                return None
            if self._recover_frame(self.screen.current_frame):
                return None
            if self.clock() - self.phase_entered_at > 15.0:
                print("[AutoStory] 未检测到主线 Episode 章节页或大厅入口，停止自动推图")
                return False
            return None

        self.home_enter_clicks = 0
        self.last_known_at = self.clock()

        if self.max_stages > 0 and self.completed_stages >= self.max_stages:
            print(f"[AutoStory] 已完成 {self.completed_stages} 关，达到设定上限")
            self._maybe_return_home()
            return True

        # 仅 2 个 65x65 小 ROI 模板匹配，零 OCR 判定三态
        is_cleared = _check_visible(self.context, "Find_AutoStoryStageCleared", image)
        is_locked = False if is_cleared else _check_visible(self.context, "Find_AutoStoryStageLocked", image)

        if is_cleared or is_locked:
            direction = "next" if is_cleared else "prev"
            if self.last_swipe_dir is not None and self.last_swipe_dir != direction:
                self.direction_flips += 1
                if self.direction_flips >= 2:
                    print("[AutoStory] 相邻关卡间未找到未通关已解锁关卡，停止推图")
                    self._maybe_return_home()
                    return False

            title = _ocr_text(self.context, "OCR_AutoStorySelectedTitle", image)
            if title and title == self.last_swipe_title and self.last_swipe_dir == direction:
                self.same_title_swipes += 1
                if self.same_title_swipes >= 2:
                    print(f"[AutoStory] 已滑到本章尽头（{title}），未找到可推进关卡，停止推图")
                    self._maybe_return_home()
                    return False
            else:
                self.same_title_swipes = 0

            if self.swipe_count >= 25:
                print("[AutoStory] 选关滑动次数达到上限，未找到可推进关卡，停止推图")
                self._maybe_return_home()
                return False

            self.last_swipe_dir = direction
            self.last_swipe_title = title
            self.swipe_count += 1

            if direction == "next":
                # 当前已通关 -> 列表上滑一格选下一关
                self._swipe_stage(STAGE_SWIPE_LOW_Y, STAGE_SWIPE_HIGH_Y)
            else:
                # 当前未解锁 -> 列表下滑一格选上一关
                self._swipe_stage(STAGE_SWIPE_HIGH_Y, STAGE_SWIPE_LOW_Y)
            # 等待列表滚动停稳
            _sleep_interruptible(self.context, 0.35, clock=self.clock, sleep=self.sleep)
            return None

        # 命中「未通关已解锁」：识别并点击右下角操作按钮
        btn_text, btn_box = _node_text_and_box(self.context, "OCR_AutoStoryStageActionBtn", image)
        if btn_box is None:
            return None

        self._reset_swipe_state()
        self.screen.click_box(self.screen.current_frame, btn_box)
        self._mark_clicked("stage_action")
        if "故事" in btn_text:
            print(f"[AutoStory] 进入故事关卡（按钮：{btn_text}）")
            self._enter_phase(PHASE_STORY)
        else:
            print(f"[AutoStory] 进入战斗关卡（按钮：{btn_text}）")
            self._enter_phase(PHASE_PREPARE)
        return None

    def _step_prepare(self, image) -> bool | None:
        skip_hit = self._probe_top_right_skip(image)
        if self._dismiss_common_overlays(image, check_skip_confirm=False, check_friend=False, skip_hit=skip_hit):
            return None

        stop_reason = self._check_stop_popups(image)
        if stop_reason:
            print(f"[AutoStory] 检测到{stop_reason}，停止自动推图")
            return False

        # 1. 助战选择页 -> 直接点「选择队伍」
        select_team = _find_box(self.context, "Find_AutoStorySelectTeam", image)
        if select_team is not None:
            self.stage_enter_retries = 0
            self._click_if_ready("select_team", select_team, cooldown=0.6)
            return None

        # 2. 队伍备战页 -> 直接点「进行任务」并切入战斗阶段
        start_mission = _find_box(self.context, "OCR_AutoStoryStartMission", image)
        if start_mission is not None:
            self.stage_enter_retries = 0
            if self._can_click("start_mission", 0.7):
                self.screen.click_box(self.screen.current_frame, start_mission)
                self._mark_clicked("start_mission")
                print("[AutoStory] 已点击进行任务，进入战斗阶段")
                self._enter_phase(PHASE_BATTLE)
            return None

        # 3. 部分关卡点击准备战斗后直接进剧情或战斗
        skip_btn = skip_hit[1]
        if skip_btn is not None:
            self.stage_enter_retries = 0
            self._click_story_skip(skip_btn)
            self._enter_phase(PHASE_BATTLE)
            return None

        if _check_visible(self.context, "Find_BattlePauseIcon", image):
            self.stage_enter_retries = 0
            self._enter_phase(PHASE_BATTLE)
            return None

        # 4. 点击未生效仍停在章节页（超过 2.5s 才退回选关阶段，连续 5 次防无限空点）
        if self.clock() - self.phase_entered_at >= 2.5 and _check_visible(
            self.context, "OCR_AutoStoryEpisodeHeader", image
        ):
            self.stage_enter_retries += 1
            if self.stage_enter_retries >= 5:
                print("[AutoStory] 多次点击准备战斗仍停留在章节页，可能被未知弹窗遮挡，停止自动推图")
                return False
            self._enter_phase(PHASE_STAGE_SELECT)
            return None

        if self._recover_frame(self.screen.current_frame):
            return None

        if self.clock() - self.phase_entered_at > 30.0:
            print("[AutoStory] 战前准备页等待超时，停止自动推图")
            return False
        return None

    def _step_story(self, image) -> bool | None:
        skip_hit = self._probe_top_right_skip(image)
        if self._dismiss_common_overlays(image, check_friend=False, skip_hit=skip_hit):
            return None

        skip_btn = skip_hit[1]
        if skip_btn is not None:
            self._click_story_skip(skip_btn)
            return None

        # 回到主线章节页 -> 故事关已完成（刚点击进入 1.2s 内忽略残留帧）
        if self.clock() - self.phase_entered_at >= 1.2 and _check_visible(
            self.context, "OCR_AutoStoryEpisodeHeader", image
        ):
            self.completed_stages += 1
            self.screen.net.mark_progress()
            print(f"[AutoStory] 故事关卡完成（累计推进 {self.completed_stages} 关）")
            self._enter_phase(PHASE_STAGE_SELECT)
            return None

        if self._recover_frame(self.screen.current_frame):
            return None

        now = self.clock()
        if (
            now - self.last_known_at >= self.story_long_press_after
            and now - self.last_long_press_at >= self.long_press_cooldown
        ):
            print(f"[AutoStory] 故事过场无跳过按钮，执行长按 {LONG_PRESS_DURATION_SEC:.1f}s 尝试跳过")
            self.last_long_press_at = now
            if not _long_press(self.screen, clock=self.clock, sleep=self.sleep):
                return False
            self.last_known_at = self.clock()
            return None

        if now - self.phase_entered_at > self.stage_timeout:
            print("[AutoStory] 故事关卡等待超时，停止自动推图")
            return False
        return None

    def _step_battle(self, image) -> bool | None:
        now = self.clock()

        # 热路径优先纯模板检测暂停图标（< 1ms，零 OCR）；进入结算后不再走打怪热路径
        if not self.settlement_seen and _check_visible(self.context, "Find_BattlePauseIcon", image):
            if not self.battle_seen:
                self.screen.net.mark_progress()
            self.battle_seen = True
            self.last_known_at = now
            self._step_auto_battle(image)
            if not self.screen.is_current(self.screen.current_frame):
                return None
            # 暗化结算/升级/对话层下右上角暂停图标仍可能命中，每 2.0s 抽检一次
            if now - self.last_battle_skip_probe_at >= 2.0:
                self.last_battle_skip_probe_at = now
                skip_text, skip_box = self._probe_top_right_skip(image)
                if skip_box is not None:
                    self.auto_battle.interrupt()
                    if "教学" in skip_text:
                        self._try_click_tutorial_skip(skip_text, skip_box)
                    else:
                        self._click_story_skip(skip_box)
                    return None
                rank_up = _find_box(self.context, "OCR_AccountRankUp", image)
                if rank_up is not None:
                    self.auto_battle.interrupt()
                    self._click_if_ready("rank_up", rank_up, cooldown=0.8)
                    return None
                if _check_visible(self.context, "OCR_AutoStoryClearBanner", image):
                    self.auto_battle.interrupt()
                    if self._can_click("clear_banner", 0.6):
                        self.screen.click_at(self.screen.current_frame, CLEAR_TAP_X, CLEAR_TAP_Y)
                        self._mark_clicked("clear_banner")
                    return None
                if _check_visible(self.context, "OCR_AutoStoryDefeatBanner", image):
                    print("[AutoStory] 检测到战斗失败，停止自动推图")
                    return False
            return None

        # 非战斗打怪帧：优先清理遮罩弹窗（跳过教学 / 确认跳过 / 好友申请取消 / 点击关闭 / 升级）
        skip_hit = self._probe_top_right_skip(image)
        if self._dismiss_common_overlays(image, skip_hit=skip_hit):
            self.auto_battle.interrupt()
            return None

        # 误触暂停菜单或放弃/重新开始战斗确认框 -> 仅在连续失配 >= 1.0s 后抽查，降低正常过渡帧 OCR 开销
        if now - self.last_known_at >= 1.0:
            abort_cancel = _find_box(self.context, "Find_AutoStoryAbortCancel", image)
            if abort_cancel is not None:
                self.auto_battle.interrupt()
                if self._can_click("abort_cancel", 0.6):
                    self.screen.click_box(self.screen.current_frame, abort_cancel)
                    self._mark_clicked("abort_cancel")
                    self.last_known_at = self.clock()
                    print("[AutoStory] 检测到退出/重开战斗确认弹窗，点击取消")
                return None

            pause_resume = _find_box(self.context, "Find_AutoStoryPauseResume", image)
            if pause_resume is not None:
                self.auto_battle.interrupt()
                if self._can_click("pause_resume", 0.6):
                    self.screen.click_box(self.screen.current_frame, pause_resume)
                    self._mark_clicked("pause_resume")
                    self.last_known_at = self.clock()
                    print("[AutoStory] 检测到战斗暂停菜单，点击返回恢复战斗")
                return None

        # 战前 / 战中 / 战后穿插剧情（跳过确认后 1.8s 冷却期内不点右上角，防误触暂停图标）
        skip_btn = skip_hit[1]
        if skip_btn is not None:
            self.auto_battle.interrupt()
            self._click_story_skip(skip_btn)
            return None

        # 战斗失败 -> 立即停止
        if _check_visible(self.context, "OCR_AutoStoryDefeatBanner", image):
            print("[AutoStory] 检测到战斗失败，停止自动推图")
            return False

        # 体力不足 / 背包满（点进行任务后可能弹出）-> 立即停止
        stop_reason = self._check_stop_popups(image)
        if stop_reason:
            print(f"[AutoStory] 检测到{stop_reason}，停止自动推图")
            return False

        # 奖励结算页（获得的道具 + 确认）
        reward_confirm = self._reward_confirm(image)
        if reward_confirm is not None:
            self.settlement_seen = True
            self.auto_battle.interrupt()
            self._click_if_ready("reward_confirm", reward_confirm, cooldown=0.6)
            return None

        # 结算页点完确认后若停留在「离开 / 大厅 / 重新进行」，点左下角离开回到章节页
        leave_arrow = _find_box(self.context, "Find_BattleLeaveArrow", image)
        if leave_arrow is not None:
            self.settlement_seen = True
            self.auto_battle.interrupt()
            self._click_if_ready("leave_arrow", leave_arrow, cooldown=0.8)
            return None

        # CLEAR 横幅 -> 点击屏幕中心推进到奖励页
        if _check_visible(self.context, "OCR_AutoStoryClearBanner", image):
            self.auto_battle.interrupt()
            if self._can_click("clear_banner", 0.6):
                self.screen.click_at(self.screen.current_frame, CLEAR_TAP_X, CLEAR_TAP_Y)
                self._mark_clicked("clear_banner")
                self.last_known_at = now
            return None

        # 结算后回到主线章节页 -> 本关完成
        if (self.settlement_seen or self.battle_seen) and _check_visible(
            self.context, "OCR_AutoStoryEpisodeHeader", image
        ):
            self.completed_stages += 1
            self.screen.net.mark_progress()
            print(f"[AutoStory] 战斗关卡完成（累计推进 {self.completed_stages} 关）")
            self._enter_phase(PHASE_STAGE_SELECT)
            return None

        # 若点完进行任务后被吞掉仍留在备战页，超过 2.5s 自动回 PREPARE 重试一次
        if not self.battle_seen and not self.settlement_seen and now - self.phase_entered_at >= 2.5:
            if _find_box(self.context, "OCR_AutoStoryStartMission", image) is not None:
                self._enter_phase(PHASE_PREPARE)
                return None

        if self._recover_frame(self.screen.current_frame):
            return None

        # 无跳过按钮的过场 CG：无任何 HUD/结算/弹窗连续超时后长按 2.2s
        if (
            not self.settlement_seen
            and now - self.last_known_at >= self.battle_long_press_after
            and now - self.last_long_press_at >= self.long_press_cooldown
        ):
            print(f"[AutoStory] 战斗过场无跳过按钮且无战斗界面，执行长按 {LONG_PRESS_DURATION_SEC:.1f}s 尝试跳过")
            self.last_long_press_at = now
            if not _long_press(self.screen, clock=self.clock, sleep=self.sleep):
                return False
            self.last_known_at = self.clock()
            return None

        if now - self.phase_entered_at > self.stage_timeout:
            print("[AutoStory] 战斗关卡等待超时，停止自动推图")
            return False
        return None

    def _step_auto_battle(self, image) -> None:
        self.auto_battle.step(
            image,
            battle_ready=True,
            battle_ending=self.settlement_seen,
            find_off_box=lambda img: _find_box(self.context, "Find_BattleAutoOff", img),
            click_box=lambda box: self.screen.click_box(self.screen.current_frame, box) or True,
            is_stopping=lambda: self.context.tasker.stopping,
            now=self.clock(),
            clock=self.clock,
        )

    def run(self) -> bool:
        print("[AutoStory] 启动自动推图")
        try:
            while not self.context.tasker.stopping:
                frame = self.screen.capture()
                if frame.image is None:
                    if not _sleep_interruptible(self.context, 0.2, clock=self.clock, sleep=self.sleep):
                        return False
                    continue
                if frame.blocked:
                    self._recover_frame(frame)
                    continue

                image = frame.image
                if self.phase == PHASE_STAGE_SELECT:
                    done = self._step_stage_select(image)
                elif self.phase == PHASE_PREPARE:
                    done = self._step_prepare(image)
                elif self.phase == PHASE_STORY:
                    done = self._step_story(image)
                else:
                    done = self._step_battle(image)

                if done is not None:
                    return done

                poll = 0.25 if (self.phase == PHASE_BATTLE and self.battle_seen) else 0.15
                if not _sleep_interruptible(self.context, poll, clock=self.clock, sleep=self.sleep):
                    return False
            return False
        except (RuntimeError, _NeedReenterHome, _NetRecoveryFailed) as error:
            print(f"[AutoStory] 运行中断：{error}")
            return False


@AgentServer.custom_action("auto_story_core")
class AutoStoryCore(CustomAction):
    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        param = _parse_param(argv.custom_action_param)
        runner = AutoStoryRunner(
            context,
            max_stages=param.get("max_stages", 0),
            back_to_home=param.get("back_to_home", True),
        )
        return runner.run()
