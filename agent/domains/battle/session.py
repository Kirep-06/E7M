import time

import numpy as np
from maa.context import Context

from agent.core.agent_common import KEY_BACK
from agent.core.navigation import cancel_exit_prompt, is_at_home
from agent.core.network_recovery import _NetRecoveryFailed
from agent.core.weak_net import ActionOutcome, FrameSession, RecoveryGate, RecoveryStatus, changed
from .helpers import BattleError, BattleReturnedHome, recover_battle_network


class BattleSession:
    """集中处理截图、识别、点击和网络弹窗。"""

    recovery_miss_seconds = 1.2
    launch_scan_seconds = 1.5
    poll_launch_hud = False
    allow_pending_recovery = False

    def __init__(self, context: Context, *, clock=None):
        self.context = context
        self._matches = {}
        session_clock = (lambda: time.monotonic()) if clock is None else clock
        self.screen = FrameSession(
            context, BattleError, clock=session_clock, on_capture=self._matches.clear, cache_misses=True,
        )
        self.clock = self.screen.clock
        self.recovery_gate = RecoveryGate(clock=self.clock, miss_seconds=self.recovery_miss_seconds, net=self.screen.net)
        self.recovery_status = RecoveryStatus.OK
        self.pending = None
        self.capture_misses = 0

    @property
    def can_return_home(self):
        return self.pending is None and not self.context.tasker.stopping and self.recovery_status not in (
            RecoveryStatus.FAILED, RecoveryStatus.RETURNED_HOME, RecoveryStatus.STOPPED,
        )

    def _switch_to_normal_battle(self, image):
        return self.sent(self.screen.dispatch_box(image, (1855, 975, 0, 0), max_age=None))

    def check_stopping(self):
        if self.context.tasker.stopping:
            raise BattleError("任务已停止")

    def sleep(self, seconds: float):
        deadline = self.clock() + seconds
        while True:
            self.check_stopping()
            remaining = deadline - self.clock()
            if remaining <= 0:
                return
            time.sleep(min(0.2, remaining))

    def _has_pipeline_node(self, node):
        return hasattr(self.context, "get_node_data") and self.context.get_node_data(node) is not None

    def recognize(self, node, image, override=None):
        self.check_stopping()
        if not self.screen.is_current(image):
            return None
        if override is not None:
            result = self.screen.recognize(image, node, override)
            return result if result and result.hit else None
        if node not in self._matches:
            if node == "OCR_BattleSettlement":
                result = (
                    self.recognize("Find_BattleRewardConfirm", image)
                    or self.recognize("OCR_BattleRetry", image)
                    or self.recognize("OCR_BattleGoLobby", image)
                )
                if not result:
                    confirm = self.recognize("OCR_BattleResultConfirm", image)
                    if confirm and self.recognize("OCR_BattleResultTitle", image):
                        result = confirm
                if not result and not self._has_pipeline_node(node):
                    raw = self.screen.recognize(image, node)
                    result = raw if raw and raw.hit else None
            elif node == "Find_BattleInProgress":
                result = (
                    self.recognize("Find_BattlePauseIcon", image)
                    or self.recognize("Find_BattleFieldIcon", image)
                    or self.recognize("OCR_BattleWaveCounter", image)
                    or self.recognize("OCR_BattleFieldText", image)
                )
                if not result and not self._has_pipeline_node(node):
                    raw = self.screen.recognize(image, node)
                    result = raw if raw and raw.hit else None
            else:
                raw = self.screen.recognize(image, node)
                result = raw if raw and raw.hit else None
            if self.screen.is_current(image):
                self._matches[node] = result
        return self._matches[node] if self.screen.is_current(image) else None

    def scroll_types(self, image, *, down, duration):
        start_y, end_y = (860, 320) if down else (320, 860)
        if not self.screen.swipe(image, 1720, start_y, 1720, end_y, duration):
            raise BattleError("列表滑动失败、画面已失效或任务已停止")

    def click(self, node, image):
        return self.sent(self.dispatch_click(node, image))

    @staticmethod
    def sent(outcome):
        return outcome is ActionOutcome.DISPATCHED

    def dispatch_click(self, node, image, *, allowed=None, refresh=False, dy=0):
        def find_button(check):
            return self.recognize(node, check)

        return self.dispatch_result(
            image, None if refresh else find_button(image), find_button,
            allowed=allowed, refresh=refresh, dy=dy,
            max_age=0.8 if allowed or node == "OCR_BattleRetry" else None,
        )

    def dispatch_result(self, image, result, find_button, *, allowed=None, refresh=False, dy=0, max_age=0.8):
        def reverify(check):
            if allowed is None or allowed(check):
                match = find_button(check)
                return match.box if match else None

        box = result.box if result else None
        if box is None and not refresh:
            return ActionOutcome.DEFERRED
        if max_age is None and not refresh:
            return self.screen.dispatch_box(image, box, max_age=None, dy=dy)
        return self.screen.dispatch_box(image, box, reverify=reverify, refresh=refresh, dy=dy, max_age=max_age)

    def battle_icon(self, image):
        return self.recognize("Find_BattlePauseIcon", image) or self.recognize("Find_BattleFieldIcon", image)

    def battle_visible(self, image):
        return self.recognize("Find_BattlePauseIcon", image) or self.recognize("Find_BattleInProgress", image)

    def first_launch_scan_at(self):
        return float("-inf")

    def _capture_frame(self, expected_node=None):
        self.check_stopping()
        self.screen.expected_node = expected_node
        try:
            frame = self.screen.capture()
        except _NetRecoveryFailed as exc:
            self.recovery_status = RecoveryStatus.FAILED
            raise BattleError(str(exc)) from exc
        except RuntimeError:
            frame = None
        if frame is None or frame.image is None:
            self.capture_misses += 1
            if self.capture_misses >= 5:
                raise BattleError("连续截图失败")
            return None
        self.capture_misses = 0
        if frame.blocked:
            status = self._recover(frame, expected_node=expected_node)
            if status == RecoveryStatus.RETURNED_HOME:
                raise BattleReturnedHome("网络恢复后已回到主页，当前流程中断")
            if status == RecoveryStatus.FAILED:
                raise BattleError("网络恢复失败")
            return None
        return frame

    def frame(self, *expected):
        frame = self._capture_frame(expected[0] if expected else None)
        if frame is None:
            return None
        return self._check_frame(frame, expected)

    def _check_frame(self, frame, expected):
        # 补体确认发出后仅收集证据；普通副本未决开战仅收集证据，允许子类按需在未决态触发失配恢复。
        if self.pending is not None:
            if not self.allow_pending_recovery or self.pending.kind == "补体":
                return frame
            old_state = "OCR_BattleSettlement" if self.pending.target == "OCR_BattleRetry" else self.pending.target
            expected = tuple(node for node in expected if node != old_state)
        self.recovery_status = self.recovery_gate.check(
            self.context, any(self.recognize(node, frame) for node in expected),
            lambda: self._recover(frame, expected_node=expected[0] if expected else None),
        )
        if self.recovery_status == RecoveryStatus.RECOVERED_IN_PLACE:
            return None
        if self.recovery_status == RecoveryStatus.RETURNED_HOME:
            raise BattleReturnedHome("网络恢复后已回到主页，当前流程中断")
        if self.recovery_status == RecoveryStatus.FAILED:
            raise BattleError("网络恢复失败")
        self.check_stopping()
        return frame

    def recover_masked_disconnect(self, frame):
        # 弹窗下方的图标可继续命中，此时失配计数无法触发弱网探测。
        if self.pending is not None or not self.recognize("OCR_BattleNetworkPopup", frame):
            return False
        if self.recovery_gate.budget.exhausted:
            self.recovery_status = RecoveryStatus.FAILED
            raise BattleError("网络恢复次数超限")
        status = self._recover(frame)
        self.check_stopping()
        if status == RecoveryStatus.RETURNED_HOME:
            raise BattleReturnedHome("网络恢复后已回到主页，当前流程中断")
        if status == RecoveryStatus.FAILED:
            raise BattleError("网络恢复失败")
        return True

    def _recover(self, frame, expected_node=None):
        status = RecoveryStatus.FAILED
        try:
            status = recover_battle_network(self.context, frame.image, self.screen.net,
                                            blocked=frame.blocked, expected_node=expected_node)
            return status
        finally:
            if status != RecoveryStatus.OK:
                self.recovery_status = status
                self.screen.invalidate()

    def frames(self, seconds, interval=0.6, *, expected=(), allow_overrun=False):
        deadline = self.clock() + seconds
        while self.clock() < deadline:
            self.check_stopping()
            current_expected = expected() if callable(expected) else expected
            image = self.frame(*current_expected)
            launch = self.pending
            if image is not None and (allow_overrun or self.clock() < deadline):
                yield image
            remaining = deadline - self.clock()
            if remaining > 0:
                step = interval() if callable(interval) else interval
                # 子流程可能自行处理剧情或续打。只有同一次开战仍未决且画面未操作才放慢读条轮询。
                if (not self.poll_launch_hud and launch is not None and launch.kind == "开战" and self.pending is launch
                        and self.screen.is_current(image) and "Find_BattlePauseIcon" in current_expected
                        and "OCR_BattleStaminaPopup" in current_expected and not self.battle_icon(image)):
                    step = max(step, self.launch_scan_seconds)
                self.sleep(min(step, remaining))

    def return_home(self):
        if not self.can_return_home:
            return self.recovery_status == RecoveryStatus.RETURNED_HOME and self.pending is None
        try:
            return self._return_home()
        except BattleReturnedHome:
            return True

    exit_back_nodes = ()

    def _at_home(self, frame):
        return is_at_home(self.screen, frame, exclude_nodes=("OCR_ExitGamePrompt",))

    def _back_page(self, frame):
        return any(self.recognize(node, frame) for node in (self.exit_back_nodes or ("Find_CommonBackArrow",)))

    def _return_home(self):
        actions = 0
        recover_after = float("inf")
        next_action = float("-inf")
        waiting_unknown = False
        last_back_frame = None
        deadline = self.clock() + 30
        while not self.context.tasker.stopping and self.clock() < deadline:
            # 正常返回的前三次操作只轮询主页，仍未到达时启用弱网恢复。
            image = self._capture_frame()
            if image is None or self._black_transition(image):
                waiting_unknown = False
                last_back_frame = None
            else:
                if self._at_home(image):
                    return True
                if self.clock() >= deadline:
                    break
                if self.clock() >= recover_after:
                    image = self._check_frame(image, ("HomeFlag",))
                if image is None:
                    waiting_unknown = False
                    self.sleep(0.25)
                    continue
                if actions < 7 and image.captured_at >= next_action:
                    outcome = cancel_exit_prompt(self.screen, image)
                    if outcome is None:
                        known_page = self._back_page(image)
                        stalled = last_back_frame is not None and self._same_back_page(last_back_frame, image)
                        if not known_page or stalled:
                            outcome = self._dismiss_on_exit(image)
                    sent_back = False
                    if outcome is None:
                        if self.exit_back_nodes and not waiting_unknown and not known_page:
                            # 给未知菜单一次切页宽限；黑帧会取消这次返回资格。
                            waiting_unknown = True
                            next_action = image.captured_at + 1.2
                            self.sleep(0.25)
                            continue
                        saw_home = False

                        def allow_back(check):
                            nonlocal saw_home
                            if self._black_transition(check):
                                return False
                            if self._at_home(check):
                                saw_home = True
                                return False
                            if self.recognize("OCR_ExitGamePrompt", check):
                                return False
                            # 未知页仅允许在复核帧仍是已检查的画面时返回。
                            return self._back_page(check) or self._same_back_page(image, check)

                        outcome = self.screen.dispatch_key(
                            image, "post_click_key", KEY_BACK, reverify=allow_back,
                        )
                        if saw_home:
                            return True
                        sent_back = outcome is not ActionOutcome.DEFERRED
                        if sent_back:
                            last_back_frame = image
                    if self.sent(outcome):
                        if not sent_back:
                            last_back_frame = None
                        waiting_unknown = False
                        actions += 1
                        next_action = self.clock() + 1.2
                        if actions == 3:
                            recover_after = next_action
            self.sleep(0.25)
        # 导航预算耗尽后只读确认，给最后一次返回留下淡出、淡入的时间。
        settle_until = self.clock() + (5.0 if actions else 0.0)
        while not self.context.tasker.stopping:
            final = self._capture_frame()
            if final is not None and not self._black_transition(final) and self._at_home(final):
                return True
            if self.clock() >= settle_until:
                break
            self.sleep(0.25)
        return False

    @staticmethod
    def _same_back_page(before, after):
        first, second = before.image, after.image
        if isinstance(first, np.ndarray) and isinstance(second, np.ndarray):
            if first.shape != second.shape:
                return False
            first = first[::16, ::16].astype(np.float32)
            second = second[::16, ::16].astype(np.float32)
            return not changed(first, second)
        return first is second

    @staticmethod
    def _black_transition(frame):
        pixels = frame.image
        if not isinstance(pixels, np.ndarray) or pixels.ndim not in (2, 3) or not pixels.size:
            return False
        colors = pixels[..., :3] if pixels.ndim == 3 else pixels
        sample = colors[::4, ::4]
        return (sample > 16).mean() < 0.005

    EXIT_DIALOGS = (
        ("OCR_ExitGamePrompt", "Find_ExitGameCancel"),
        ("OCR_BattleStaminaPopup", "OCR_BattlePopupCancel"),
        ("OCR_BattleBagFull", "OCR_BattleBagDismiss"),
        ("OCR_AccountRankUp", "OCR_AccountRankUp"),
        ("OCR_BattleClearBanner", "OCR_BattleClearBanner"),
        ("OCR_BattleGoLobby", "OCR_BattleGoLobby"),
        ("OCR_BattleSettlement", "OCR_BattleResultConfirm"),
        ("OCR_BattleExitPopup", "OCR_BattleExitConfirm"),
    )

    def _exit_dialog(self, image):
        for dialog, button in self.EXIT_DIALOGS:
            if self.context.tasker.stopping:
                raise BattleError("任务已停止")
            if self.recognize(dialog, image):
                return dialog, button
        return None

    def _dismiss_on_exit(self, image):
        popup = self._exit_dialog(image)
        if popup is not None:
            _, button = popup
            return self.dispatch_click(button, image)
        return None
