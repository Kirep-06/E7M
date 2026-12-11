import time

from maa.agent.agent_server import AgentServer
from maa.context import Context
from maa.custom_action import CustomAction

from agent.core.agent_common import (
    _ControllerActionFailed,
    _check_visible,
    _find_box,
    _parse_param,
    safe_return_home,
)
from agent.core.network_recovery import _NeedReenterHome, _NetRecoveryFailed
from agent.core.weak_net import FrameSession, RecoveryStatus
from agent.domains.auto_battle import AutoBattleGuard


PHASE_NAV = "nav"
PHASE_BATTLE = "battle"

BATTLE_LIST_SWIPE_X1 = 1520
BATTLE_LIST_SWIPE_X2 = 420
BATTLE_LIST_SWIPE_Y = 560
BATTLE_LIST_SWIPE_MS = 360


def _sleep_interruptible(context: Context, seconds: float, *, clock=time.monotonic, sleep=time.sleep) -> bool:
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


class AbyssAutoRunner:
    """新版深渊自动推层状态机：支持从大厅或任意深渊页面接管，局内开自动战斗，结算直点「下一层」连推。"""

    def __init__(
        self,
        context: Context,
        *,
        max_floors: int = 0,
        back_to_home: bool = True,
        floor_timeout: float = 900.0,
        nav_timeout: float = 45.0,
        clock=time.monotonic,
        sleep=time.sleep,
    ):
        self.context = context
        self.screen = FrameSession(context, _ControllerActionFailed, clock=clock)
        self.max_floors = max(0, int(max_floors))
        self.back_to_home = bool(back_to_home)
        self.floor_timeout = floor_timeout
        self.nav_timeout = nav_timeout
        self.clock = clock
        self.sleep = sleep

        self.phase = PHASE_NAV
        self.completed_floors = 0
        self.phase_entered_at = clock()
        self.last_known_at = clock()
        self.last_battle_probe_at = float("-inf")
        self.last_battle_overlay_probe_at = float("-inf")
        self.list_swipes = 0
        self.battle_seen = False
        self.floor_counted = False
        self._click_cooldowns: dict[str, float] = {}
        self.auto_battle = AutoBattleGuard()

    def _enter_phase(self, new_phase: str) -> None:
        now = self.clock()
        self.phase = new_phase
        self.phase_entered_at = now
        self.last_known_at = now
        self.last_battle_probe_at = float("-inf")
        self.last_battle_overlay_probe_at = float("-inf")
        if new_phase == PHASE_BATTLE:
            self.battle_seen = False
            self.floor_counted = False
            self.auto_battle.reset()

    def _can_click(self, key: str, cooldown: float) -> bool:
        return self.clock() - self._click_cooldowns.get(key, float("-inf")) >= cooldown

    def _mark_clicked(self, key: str) -> None:
        self._click_cooldowns[key] = self.clock()

    def _click_if_ready(self, key: str, box, *, cooldown: float = 0.8, offset_y: int = 0) -> bool:
        if box is None:
            return False
        if not self._can_click(key, cooldown):
            return True
        self.screen.click_box(self.screen.current_frame, box, dy=offset_y)
        self._mark_clicked(key)
        self.last_known_at = self.clock()
        return True

    def _maybe_return_home(self) -> None:
        if not self.back_to_home or self.context.tasker.stopping:
            return
        if safe_return_home(self.context, max_steps=6, step_wait=0.45, net=self.screen.net):
            print("[AbyssAuto] 已返回大厅主页")
        else:
            print("[AbyssAuto] 未能确认返回大厅主页，已停止")

    def _check_stop_popups(self, image) -> str | None:
        if _check_visible(self.context, "OCR_BattleStaminaPopup", image):
            return "行动力不足"
        if _check_visible(self.context, "OCR_BattleBagFull", image):
            return "背包或英雄栏已满"
        return None

    def _recover_frame(self, frame) -> bool:
        started = self.clock()
        anchor = "Find_AbyssBattleStart" if self.phase == PHASE_NAV else "Find_BattlePauseIcon"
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

    def _handle_result_screen(self, image) -> tuple[bool, bool | None]:
        next_btn = _find_box(self.context, "OCR_AbyssNextFloorBtn", image)
        if next_btn is None:
            return False, None

        self.auto_battle.interrupt()
        if not self.floor_counted:
            self.completed_floors += 1
            self.screen.net.mark_progress()
            self.floor_counted = True
            print(f"[AbyssAuto] 深渊通关（累计推进 {self.completed_floors} 层）")

        if self.max_floors > 0 and self.completed_floors >= self.max_floors:
            print(f"[AbyssAuto] 已达到设定层数上限（{self.completed_floors}/{self.max_floors}）")
            back_btn = _find_box(self.context, "OCR_AbyssResultBackBtn", image)
            if back_btn is not None and self._can_click("result_back", 0.8):
                self.screen.click_box(self.screen.current_frame, back_btn)
                self._mark_clicked("result_back")
                _sleep_interruptible(self.context, 0.5, clock=self.clock, sleep=self.sleep)
            self._maybe_return_home()
            return True, True

        if self._can_click("next_floor", 1.5):
            self.screen.click_box(self.screen.current_frame, next_btn)
            self._mark_clicked("next_floor")
            print("[AbyssAuto] 点击「下一层」，等待下一层备战页")
            self._enter_phase(PHASE_NAV)
        return True, None

    def _step_nav(self, image) -> bool | None:
        # 1. 深渊备战页优先 -> 下一层跳转过来直接 0 秒点「战斗开始」
        battle_start = _find_box(self.context, "Find_AbyssBattleStart", image)
        if battle_start is not None:
            if self._can_click("battle_start", 1.5):
                self.screen.click_box(self.screen.current_frame, battle_start)
                self._mark_clicked("battle_start")
                print("[AbyssAuto] 点击「战斗开始」，进入深渊战斗")
                self._enter_phase(PHASE_BATTLE)
            return None

        # 2. 已在结算页（支持中途接管或点击「下一层」后短暂残留帧）
        matched_result, result_done = self._handle_result_screen(image)
        if matched_result:
            return result_done

        # 3. 已在战斗中 -> 直接接管
        if _check_visible(self.context, "Find_BattlePauseIcon", image):
            self._enter_phase(PHASE_BATTLE)
            return None

        # 主状态未命中时再查大 ROI 体力/背包停止弹窗，避免切层热路径每帧空跑 OCR
        stop_reason = self._check_stop_popups(image)
        if stop_reason:
            print(f"[AbyssAuto] 检测到{stop_reason}，停止自动推深渊")
            return False

        # 4. 深渊楼层页 -> 点击「选择队伍」
        select_team = _find_box(self.context, "Find_AbyssSelectTeam", image)
        if select_team is not None:
            self._click_if_ready("select_team", select_team, cooldown=1.5)
            return None

        # 5. 深渊模式选择页 -> 点击右侧普通「深渊」卡片
        mode_entry = _find_box(self.context, "Find_AbyssModeEntry", image)
        if mode_entry is not None:
            self._click_if_ready("mode_entry", mode_entry, cooldown=1.6)
            return None

        # 6. 战斗列表页（必须同时命中「战斗」标题与「一般」页签，避免深渊内部过渡帧误判横滑）
        if _check_visible(self.context, "Find_AbyssBattleList", image):
            self.last_known_at = self.clock()
            abyss_card = _find_box(self.context, "OCR_AbyssBattleCard", image)
            if abyss_card is not None:
                self._click_if_ready("abyss_card", abyss_card, cooldown=1.5, offset_y=160)
                return None
            if self.list_swipes >= 4:
                print("[AbyssAuto] 战斗列表多次滑动仍未找到「深渊」入口，停止任务")
                return False
            if self._can_click("list_swipe", 0.9):
                if not self.screen.swipe(
                    self.screen.current_frame, BATTLE_LIST_SWIPE_X1, BATTLE_LIST_SWIPE_Y,
                    BATTLE_LIST_SWIPE_X2, BATTLE_LIST_SWIPE_Y, BATTLE_LIST_SWIPE_MS,
                ):
                    raise _ControllerActionFailed("控制器滑动失败")
                self._mark_clicked("list_swipe")
                self.list_swipes += 1
                print(f"[AbyssAuto] 战斗列表左滑寻找深渊（第 {self.list_swipes}/4 次）")
                _sleep_interruptible(self.context, 0.45, clock=self.clock, sleep=self.sleep)
            return None

        # 7. 大厅主页 -> 点击右侧「战斗」
        home_battle = _find_box(self.context, "OCR_AbyssHomeBattle", image)
        if home_battle is not None:
            self._click_if_ready("home_battle", home_battle, cooldown=1.8)
            return None

        if self._recover_frame(self.screen.current_frame):
            return None

        if self.clock() - self.phase_entered_at > self.nav_timeout:
            print("[AbyssAuto] 进入深渊导航超时，停止自动推深渊")
            return False
        return None

    def _step_battle(self, image) -> bool | None:
        now = self.clock()

        # 热路径：纯模板检测暂停图标（<1ms），定时抽检结算/战败/升级
        if _check_visible(self.context, "Find_BattlePauseIcon", image):
            if not self.battle_seen:
                self.screen.net.mark_progress()
            self.battle_seen = True
            self.last_known_at = now
            self.auto_battle.step(
                image,
                battle_ready=True,
                battle_ending=False,
                find_off_box=lambda img: _find_box(self.context, "Find_BattleAutoOff", img),
                click_box=lambda box: self.screen.click_box(self.screen.current_frame, box) or True,
                is_stopping=lambda: self.context.tasker.stopping,
                now=now,
                clock=self.clock,
            )
            if not self.screen.is_current(self.screen.current_frame):
                return None
            if now - self.last_battle_probe_at >= 1.8:
                self.last_battle_probe_at = now
                matched_result, result_done = self._handle_result_screen(image)
                if matched_result:
                    return result_done
                if _check_visible(self.context, "OCR_AbyssDefeatBanner", image):
                    print("[AbyssAuto] 检测到深渊战斗失败，停止自动推深渊")
                    return False
                if now - self.last_battle_overlay_probe_at >= 3.6:
                    self.last_battle_overlay_probe_at = now
                    rank_up = _find_box(self.context, "OCR_AccountRankUp", image)
                    if rank_up is not None:
                        self.auto_battle.interrupt()
                        self._click_if_ready("rank_up", rank_up, cooldown=0.8)
                        return None
                    click_close = _find_box(self.context, "OCR_AutoStoryClickClose", image)
                    if click_close is not None:
                        self.auto_battle.interrupt()
                        self._click_if_ready("click_close", click_close, cooldown=0.6)
                        return None
            return None

        # 非打怪帧：优先检测结算页、弹窗与战败
        stop_reason = self._check_stop_popups(image)
        if stop_reason:
            print(f"[AbyssAuto] 检测到{stop_reason}，停止自动推深渊")
            return False

        matched_result, result_done = self._handle_result_screen(image)
        if matched_result:
            return result_done

        if _check_visible(self.context, "OCR_AbyssDefeatBanner", image):
            print("[AbyssAuto] 检测到深渊战斗失败，停止自动推深渊")
            return False

        rank_up = _find_box(self.context, "OCR_AccountRankUp", image)
        if rank_up is not None:
            self._click_if_ready("rank_up", rank_up, cooldown=0.8)
            return None

        click_close = _find_box(self.context, "OCR_AutoStoryClickClose", image)
        if click_close is not None:
            self._click_if_ready("click_close", click_close, cooldown=0.6)
            return None

        # 结算页若没有「下一层」（例如到达最高层），识别到 CLEAR + 返回 -> 正常结束回主页
        if _check_visible(self.context, "OCR_AbyssClearBanner", image):
            back_btn = _find_box(self.context, "OCR_AbyssResultBackBtn", image)
            if back_btn is not None:
                if not self.floor_counted:
                    self.completed_floors += 1
                    self.screen.net.mark_progress()
                    self.floor_counted = True
                print(f"[AbyssAuto] 当前层已通关且无下一层按钮（累计推进 {self.completed_floors} 层），结束任务")
                self.screen.click_box(self.screen.current_frame, back_btn)
                _sleep_interruptible(self.context, 0.5, clock=self.clock, sleep=self.sleep)
                self._maybe_return_home()
                return True

        # 点击「战斗开始」或「下一层」后若被吞掉仍停在备战页/楼层页（>2.5s 回 NAV 重试）
        if not self.battle_seen and now - self.phase_entered_at >= 2.5:
            if (
                _find_box(self.context, "Find_AbyssBattleStart", image) is not None
                or _find_box(self.context, "Find_AbyssSelectTeam", image) is not None
            ):
                self._enter_phase(PHASE_NAV)
                return None

        # 连续失配 >= 1.0s 时检查误触暂停菜单/退出确认框
        if now - self.last_known_at >= 1.0:
            abort_cancel = _find_box(self.context, "Find_AutoStoryAbortCancel", image)
            if abort_cancel is not None:
                self._click_if_ready("abort_cancel", abort_cancel, cooldown=0.6)
                return None
            pause_resume = _find_box(self.context, "Find_AutoStoryPauseResume", image)
            if pause_resume is not None:
                self._click_if_ready("pause_resume", pause_resume, cooldown=0.6)
                return None

        if self._recover_frame(self.screen.current_frame):
            return None

        if now - self.phase_entered_at > self.floor_timeout:
            print("[AbyssAuto] 单层深渊战斗等待超时，停止自动推深渊")
            return False
        return None

    def run(self) -> bool:
        print("[AbyssAuto] 启动自动推深渊")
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
                if self.phase == PHASE_NAV:
                    done = self._step_nav(image)
                else:
                    done = self._step_battle(image)

                if done is not None:
                    return done

                poll = 0.25 if (self.phase == PHASE_BATTLE and self.battle_seen) else 0.15
                if not _sleep_interruptible(self.context, poll, clock=self.clock, sleep=self.sleep):
                    return False
            return False
        except (RuntimeError, _NeedReenterHome, _NetRecoveryFailed) as error:
            print(f"[AbyssAuto] 运行中断：{error}")
            return False


@AgentServer.custom_action("abyss_auto_core")
class AbyssAutoCore(CustomAction):
    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        param = _parse_param(argv.custom_action_param)
        runner = AbyssAutoRunner(
            context,
            max_floors=param.get("max_floors", 0),
            back_to_home=param.get("back_to_home", True),
        )
        return runner.run()
