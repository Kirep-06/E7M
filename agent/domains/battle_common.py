import re
import time
from dataclasses import dataclass

import numpy as np
from maa.context import Context

from agent.core.navigation import cancel_exit_prompt, is_at_home
from agent.core.click_budget import ClickBudget
from agent.core.config import bool_param, int_param, merge_config_attach, validate_keys
from agent.core.agent_common import KEY_BACK
from agent.domains.auto_battle import AutoBattleGuard
from agent.core.network_recovery import NET_FAILED, NET_OK, NET_RECOVERED_HOME, NET_RECOVERED_INPLACE, _NetRecoveryFailed
from agent.core.weak_net import (
    ActionOutcome, FrameSession, OperationStatus, PendingOperation, RecoveryGate, RecoveryStatus,
)


class BattleError(RuntimeError):
    pass


class BattleReturnedHome(BattleError):
    pass


def recover_battle_network(context, image, guard, *, blocked=False, expected_node=None):
    try:
        status = guard.check(context, image, blocked=blocked, force=blocked, expected_node=expected_node)
    except _NetRecoveryFailed as error:
        raise BattleError(str(error)) from error
    except RuntimeError as error:
        raise BattleError("网络恢复动作失败") from error
    return {
        NET_OK: RecoveryStatus.OK,
        NET_RECOVERED_INPLACE: RecoveryStatus.RECOVERED_IN_PLACE,
        NET_RECOVERED_HOME: RecoveryStatus.RETURNED_HOME,
        NET_FAILED: RecoveryStatus.FAILED,
    }[status]


class BattleStopped(RuntimeError):
    """资源不足等正常停机条件。"""

    def __init__(self, message: str, completed: int = 0):
        super().__init__(message)
        self.completed = completed


def run_battle_action(session, tag, execute, *, on_error=None, before_home=None,
                      fallback_home_policy=None, log_when_stopping=False, errors=(BattleError, ValueError),
                      return_home=None):
    """Treat a controlled battle stop as completion and verify the return home."""
    succeeded = returned = False
    try:
        execute()
        succeeded = True
    except BattleStopped as error:
        print(f"[{tag}] {error}")
        succeeded = True
    except errors as error:
        print(f"[{tag}] {error}")
        if on_error is not None:
            on_error(error)
    finally:
        if before_home is not None:
            before_home()
        if fallback_home_policy is None:
            allowed = session.can_return_home
        else:
            allowed = fallback_home_policy()
        if allowed:
            try:
                returned = (return_home or session.return_home)()
            except BattleError as error:
                print(f"[{tag}] 返回主页失败：{error}")
            if not returned and (log_when_stopping or not session.context.tasker.stopping):
                print(f"[{tag}] 收尾时未能确认主页")
    return succeeded and returned and not session.context.tasker.stopping


@dataclass(frozen=True)
class BattleOptions:
    max_runs: int
    refill_mode: str
    stop_on_full_bag: bool

    @classmethod
    def from_param(cls, param: dict):
        max_runs = int_param(param.get("max_runs", 1), "max_runs", 0)
        refill_mode = str(param.get("refill_mode", "none")).strip().lower()
        if refill_mode not in ("none", "leif", "skystone"):
            raise ValueError("refill_mode 必须为 none、leif 或 skystone")
        # 0 使用保底上限，避免任务无限占用设备。
        return cls(
            max_runs or 100,
            refill_mode,
            bool_param(param.get("stop_on_full_bag", True), "stop_on_full_bag"),
        )


@dataclass
class LaunchState:
    target: str
    before: tuple | None
    evidence: dict
    kind = "开战"


class BattleSession:
    """集中处理截图、识别、点击和网络弹窗。"""

    recovery_miss_seconds = 1.2
    launch_scan_seconds = 1.5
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
                    self.recognize("OCR_BattleRetry", image)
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
                if (launch is not None and launch.kind == "开战" and self.pending is launch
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
        return not self.exit_back_nodes or any(self.recognize(node, frame) for node in self.exit_back_nodes)

    def _return_home(self):
        actions = 0
        recover_after = float("inf")
        next_action = float("-inf")
        waiting_unknown = False
        deadline = self.clock() + 30
        while not self.context.tasker.stopping and self.clock() < deadline:
            # 正常返回的前三次操作只轮询主页，仍未到达时启用弱网恢复。
            image = self._capture_frame()
            if image is None or self._black_transition(image):
                waiting_unknown = False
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
                        outcome = self._dismiss_on_exit(image)
                    if outcome is None:
                        if not waiting_unknown and not self._back_page(image):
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
                            return self._exit_dialog(check) is None and (waiting_unknown or self._back_page(check))

                        outcome = self.screen.dispatch_key(
                            image, "post_click_key", KEY_BACK, reverify=allow_back,
                        )
                        if saw_home:
                            return True
                    if self.sent(outcome):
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


class RepeatedBattle:
    """调用方负责确认关卡和队伍准备页，底座负责开战、计数与结算。"""

    blocker_check_seconds = 25.0
    field_check_seconds = 5.0
    round_timeout_per_run = 600
    refill_extend_seconds = 600
    settlement_extend_seconds = 60
    max_extra_timeout = 600

    def __init__(self, session: BattleSession, options: BattleOptions):
        self.ui = session
        self.options = options
        self.completed = 0
        self._start_node = None
        self._reverify_start = None
        self._retry_prepare_nodes = ()
        self._retry_returns = 0
        self._round_won = False
        self._round_returned = False
        self._next_debit_check = 0.0
        self._auto_recovery_count = 0

    def run(self, prepare, start_node, returned_node, *, retry_prepare_nodes=(), reverify_start=None):
        """prepare 返回已验证的准备页截图，returned_node 识别离开结算后的页面。"""
        self._reverify_start = reverify_start
        try:
            self._run(prepare, start_node, returned_node, retry_prepare_nodes)
        except BattleStopped as stopped:
            if self.ui.pending is not None:
                raise BattleError("仍有未决操作，无法确认战斗已停止") from stopped
            raise
        finally:
            if isinstance(self.ui.pending, PendingOperation):
                print(self.ui.pending.log())

    def _run(self, prepare, start_node, returned_node, retry_prepare_nodes=()):
        self._start_node = start_node
        self._retry_prepare_nodes = tuple(retry_prepare_nodes)
        retry_intent = None
        self._retry_returns = 0
        deferred_until = None
        while self.completed < self.options.max_runs:
            if self.ui.context.tasker.stopping:
                raise BattleError("任务已停止")
            if retry_intent is None:
                image = prepare()
                launch_node = start_node
            else:
                launch_node, image = retry_intent

            self._round_won = False
            self._round_returned = False
            if self._launch(launch_node, image) is ActionOutcome.DEFERRED:
                if deferred_until is None:
                    deferred_until = self.ui.clock() + 12
                elif self.ui.clock() >= deferred_until:
                    raise BattleError("未能复核开战按钮")
                self.ui.sleep(0.25)
                continue
            deferred_until = None
            try:
                count, result_image = self._wait_round(launch_node, returned_node)
            except BattleStopped as stopped:
                if stopped.completed > 0:
                    self.completed += stopped.completed
                    print(f"[Battle] 中断前已确认结算 {self.completed}/{self.options.max_runs} 场")
                raise
            if count is None:
                self._retry_returns += 1
                if self._retry_returns >= 3:
                    raise BattleError("连续多次点击重新进行后均返回准备战斗页，停止连刷")
                retry_intent = None
                continue
            self.completed += count
            print(f"[Battle] 已确认结算 {self.completed}/{self.options.max_runs} 场")

            # 重新开战后再次战败，仍可能延续同一串回退。
            if self._round_won or launch_node == "OCR_BattleRetry":
                self._retry_returns = 0
            retry_intent = None
            if self._round_returned:
                self._retry_returns = 0
                continue
            if self.completed < self.options.max_runs:
                if self.ui.recognize("OCR_BattleRetry", result_image):
                    # 保存分辨本轮按钮所用的帧，实际发送前仍需通过帧门禁。
                    retry_intent = "OCR_BattleRetry", result_image
                    continue
            self._retry_returns = 0
            self._finish_settlement(returned_node)

    def _launch(self, node, image):
        if self.ui.pending is not None:
            raise BattleError("上一次开战结果未核实")
        refresh = node == "OCR_BattleRetry" and not self.ui.screen.is_current(image)
        stamina = self._read_stamina(image) if not refresh and node != "OCR_RiftResume" else None
        allowed = self._reverify_start if node == self._start_node else None
        outcome = self.ui.dispatch_click(node, image, refresh=refresh, allowed=allowed)
        if outcome is ActionOutcome.DEFERRED:
            return outcome
        self.ui.pending = LaunchState(node, stamina, {"发送成功": outcome is ActionOutcome.DISPATCHED})
        self._next_debit_check = self.ui.clock()
        return outcome

    def _resolve_pending(self, status, evidence):
        if isinstance(self.ui.pending, PendingOperation):
            self.ui.pending.status = status
            self.ui.pending.evidence["界面"] = evidence
        self.ui.pending = None

    def _launch_blocked(self, image, blocker):
        operation = self.ui.pending
        if operation is None:
            return None
        self._check_launch_debit(image)
        if (not operation.evidence.get("发送成功") or operation.target == "OCR_RiftResume"
                or "扣体后" in operation.evidence):
            operation.evidence["阻断弹窗"] = blocker
            raise BattleError("开战发送结果无法核实")
        self._resolve_pending(OperationStatus.NOT_EXECUTED, blocker)
        return operation.before

    def _check_launch_debit(self, image):
        operation = self.ui.pending
        if operation is None or operation.before is None:
            return
        current = self._read_stamina(image)
        if current is not None and current[1] == operation.before[1] and current[0] < operation.before[0]:
            operation.evidence["扣体后"] = current

    def _sample_launch_debit(self, image, now):
        if self.ui.pending is not None and now >= self._next_debit_check:
            self._next_debit_check = now + 3
            self._check_launch_debit(image)

    def _read_stamina(self, image):
        # 只接受顶部资源栏的带上限读数或明确标注的体力读数。
        text = self._battle_ocr(image, [650, 0, 1240, 60], r"^(?:[体體]力\s*[:：]?\s*\d{1,5}(?:\s*[/／]\s*\d{2,4})?|\d{1,5}\s*[/／]\s*\d{2,4})$")
        if not text:
            return None
        values = [int(value) for value in re.findall(r"\d+", text)]
        return values[0], values[1] if len(values) == 2 else None

    def _read_launch_resource(self, image):
        # 读取开战按钮旁的“消耗/持有”读数（普通副本如 8/4，异界之隙如 1/0）。
        text = self._battle_ocr(image, [1430, 940, 180, 90], r"^\d{1,4}\s*[/／]\s*\d{1,5}$")
        if not text:
            return None
        values = [int(value) for value in re.findall(r"\d+", text)]
        return (values[0], values[1]) if len(values) == 2 else None

    def _read_refill_balance(self, image, suffix):
        roi = [570, 495, 340, 175] if suffix == "Leif" else [1000, 495, 340, 175]
        text = self._battle_ocr(image, roi, r"^持有\s*[:：]\s*\d{1,7}$")
        if not text:
            return None
        match = re.search(r"\d+", text)
        return int(match.group()) if match else None

    def _read_top_skystone(self, image):
        text = self._battle_ocr(image, [1260, 15, 220, 60], r"^\d{1,3}(?:,\d{3})*$|^\d{1,7}$")
        if not text:
            return None
        digits = text.replace(",", "")
        return int(digits) if digits.isdigit() else None

    def _battle_ocr(self, image, roi, expected):
        node = "OCR_BattleStaminaPopup"
        result = self.ui.recognize(node, image, {
            node: {"recognition": {"type": "OCR", "param": {"roi": roi, "expected": expected}}},
        })
        return getattr(result.best_result, "text", "").strip() if result else ""

    def _click_round_prompt(self, image, button, clicks, *, scene=None):
        budget = clicks.get(button)
        if budget is None:
            cooldown = 1.5 if button in ("OCR_BattleClearBanner", "OCR_BattleResultConfirm", "OCR_RiftRewardTap") else 0.6
            budget = clicks[button] = ClickBudget(3, cooldown)
        if not budget.ready(image):
            return False
        allowed = (lambda check: self.ui.recognize(scene, check)) if scene else None
        outcome = self.ui.dispatch_click(button, image, allowed=allowed)
        if outcome is not ActionOutcome.DEFERRED:
            budget.record_sent(self.ui.clock)
        return self.ui.sent(outcome)

    def _click_rank_up(self, image, clicks):
        node = "OCR_AccountRankUp"
        if node not in clicks:
            clicks[node] = ClickBudget(10, 0.8)
        budget = clicks[node]
        if not budget.ready(image):
            return False
        outcome = self.ui.dispatch_click(node, image)
        if outcome is not ActionOutcome.DEFERRED:
            budget.record_sent(self.ui.clock)
        return self.ui.sent(outcome)

    def _handle_full_bag(self, image, bag_dismissed):
        self._launch_blocked(image, "背包已满")
        dismissed = not bag_dismissed and self._close_round_popup(
            image, "OCR_BattleBagFull", "OCR_BattleBagDismiss",
        )
        if self.options.stop_on_full_bag or not dismissed:
            raise BattleStopped("装备或英雄背包已满")

    def _handle_stamina_popup(self, image, launch_node, in_battle, refilled):
        before_stamina = self._launch_blocked(image, "资源不足")
        if in_battle or refilled or self.options.refill_mode == "none":
            self._close_round_popup(image, "OCR_BattleStaminaPopup", "OCR_BattlePopupCancel")
            raise BattleStopped("行动力或光谱核心不足，停止连刷")
        return self._refill(image, launch_node, before_stamina)

    def _close_round_popup(self, image, popup_node, button):
        clicks = {}
        self._click_round_prompt(image, button, clicks)
        clear_frames = 0
        for check in self.ui.frames(3.5, interval=0.5, expected=(popup_node,)):
            self.ui.check_stopping()
            if not self.ui.recognize(popup_node, check):
                clear_frames += 1
                if clear_frames >= 2:
                    return True
            else:
                clear_frames = 0
                self._click_round_prompt(check, button, clicks)
        return False

    def _clear_banner(self, image):
        banner = self.ui.recognize("OCR_BattleClearBanner", image)
        if banner:
            label = getattr(banner.best_result, "text", "").upper().split()
            self._round_won |= "".join(label) in ("CLEAR", "VICTORY", "胜利")
        return banner

    def _wait_round(self, launch_node, returned_node):
        in_battle = False
        settlement_seen = False
        next_rank_check = 0.0
        last_blocker_check = float("-inf")
        pause_misses = None
        next_launch_scan = float("-inf")
        auto_battle = AutoBattleGuard()
        refilled = False
        bag_dismissed = False
        resume_launch = False
        resume_frames = 0
        retry_prepare_frames = 0
        retry_prepare_nodes = (
            (self._start_node, *self._retry_prepare_nodes)
            if launch_node == "OCR_BattleRetry"
            else ()
        )
        prompt_clicks = {}
        started_at = time.monotonic()
        launch_deadline = started_at + 45
        base_timeout = 45 + self.round_timeout_per_run
        hard_timeout = base_timeout + self.max_extra_timeout
        round_deadline = started_at + base_timeout
        hard_deadline = started_at + hard_timeout
        expected = [
            "Find_BattlePauseIcon", "Find_BattleInProgress",
            "OCR_BattleSettlement", "OCR_BattleStaminaPopup",
            "OCR_BattleBagFull", "OCR_BattleClearBanner", "OCR_AccountRankUp",
        ]
        expected.extend(retry_prepare_nodes)
        poll_frame = previous_sample = None
        similar_frames = 0

        def poll_phase():
            return in_battle, settlement_seen, resume_launch, self.ui.pending is not None

        def poll_interval():
            nonlocal poll_frame, previous_sample, similar_frames
            frame, poll_frame = poll_frame, None
            if (frame is None or self.ui.pending is not None or frame_phase != poll_phase()
                    or frame.generation != self.ui.screen.generation):
                previous_sample, similar_frames = None, 0
                return 0.35
            if in_battle and not settlement_seen and pause_misses not in (1, 2):
                previous_sample, similar_frames = None, 0
                return 1.0
            pixels = frame.image
            if not isinstance(pixels, np.ndarray) or pixels.ndim < 2 or not pixels.size:
                previous_sample, similar_frames = None, 0
                return 0.35
            sample = pixels[::32, ::32].astype(np.float32)
            if (previous_sample is not None and previous_sample.shape == sample.shape
                    and np.abs(sample - previous_sample).mean() <= 2.0):
                similar_frames += 1
            else:
                similar_frames = 1
            previous_sample = sample
            return 0.7 if similar_frames >= 3 else 0.35

        def current_expected():
            if settlement_seen:
                return ("OCR_BattleSettlement", returned_node, "OCR_BattleClearBanner", "OCR_AccountRankUp")
            if in_battle and pause_misses is not None and self.ui.pending is None:
                return ("Find_BattlePauseIcon", "Find_BattleFieldIcon")
            if in_battle and not settlement_seen and self.ui.pending is None:
                nodes = ("Find_BattlePauseIcon", "Find_BattleFieldIcon", "OCR_BattleGoLobby",
                         "OCR_BattleBagFull", "OCR_BattleStaminaPopup", "OCR_BattleSettlement", "OCR_BattleClearBanner")
                if self.ui.recovery_gate.misses >= 2:
                    return (*nodes, "OCR_AccountRankUp")
                return nodes
            if resume_launch:
                return (launch_node, *expected)
            if not in_battle and self.ui.clock() < next_launch_scan:
                return ("Find_BattlePauseIcon", "Find_BattleFieldIcon")
            if not in_battle and launch_node != "OCR_BattleRetry":
                return (
                    "Find_BattlePauseIcon", "Find_BattleInProgress",
                    "OCR_BattleStaminaPopup", "OCR_BattleBagFull",
                    *retry_prepare_nodes,
                )
            return tuple(expected)

        for image in self.ui.frames(
            hard_timeout,
            interval=poll_interval,
            expected=current_expected,
        ):
            if self.ui.context.tasker.stopping:
                raise BattleError("任务已停止")
            now = time.monotonic()
            if now >= round_deadline:
                break
            poll_frame, frame_phase = image, poll_phase()
            pause_visible = self.ui.recognize("Find_BattlePauseIcon", image)
            pause_lost = False
            if pause_visible:
                pause_misses = 0
            elif in_battle and not settlement_seen and self.ui.pending is None and pause_misses is not None:
                pause_misses += 1
                if pause_misses == 1:
                    continue
                if pause_misses == 2 and not (self.ui.recognize("OCR_BattleGoLobby", image)
                                               or self.ui.recognize("OCR_BattleRetry", image)):
                    continue
                pause_lost = True
                pause_misses = None
            icon = pause_visible or self.ui.recognize("Find_BattleFieldIcon", image)
            stable_battle = in_battle and icon and self.ui.pending is None and not settlement_seen
            if not in_battle and now >= launch_deadline:
                self._check_launch_debit(image)
                raise BattleError("开战后未看到新战斗或结算")
            if not in_battle and not icon and not resume_launch:
                # 读条期间每帧找 HUD，低频检查资源弹窗和无 HUD 的开战证据。
                if now < next_launch_scan:
                    continue
                next_launch_scan = now + self.ui.launch_scan_seconds
            if not settlement_seen and not stable_battle and self.ui.recognize("HomeFlag", image):
                raise BattleError("战斗中已返回主页，场次无法核对")

            # 暂停图标短暂消失只查结算入口，持续消失或命中入口后再排除遮罩。
            patrol_interval = self.blocker_check_seconds if pause_visible else self.field_check_seconds
            check_blockers = (pause_lost or not icon or (not in_battle and not pause_visible)
                              or settlement_seen or self.ui.pending is not None
                              or (stable_battle and now - last_blocker_check >= patrol_interval))
            if check_blockers or not in_battle:
                last_blocker_check = now
            if in_battle and (icon or pause_lost) and check_blockers and self.ui.recover_masked_disconnect(image):
                continue
            if not settlement_seen and check_blockers and self.ui.recognize("OCR_BattleBagFull", image):
                retry_prepare_frames = 0
                auto_battle.interrupt()
                self._handle_full_bag(image, bag_dismissed)
                bag_dismissed = True
                resume_launch = not in_battle
                round_deadline = min(hard_deadline, max(round_deadline, time.monotonic() + self.refill_extend_seconds))
                continue

            if not settlement_seen and check_blockers and self.ui.recognize("OCR_BattleStaminaPopup", image):
                retry_prepare_frames = 0
                auto_battle.interrupt()
                entered_battle = self._handle_stamina_popup(image, launch_node, in_battle, refilled)
                if entered_battle is None:
                    continue
                refilled = True
                resume_launch = not entered_battle
                if entered_battle:
                    in_battle = True
                refill_now = time.monotonic()
                launch_deadline = refill_now + 45
                round_deadline = min(hard_deadline, max(round_deadline, refill_now + self.refill_extend_seconds))
                continue

            if not in_battle and self.ui.pending is not None:
                if (self.ui.recognize("OCR_BattleResultTitle", image)
                        and not (self.ui.recognize("OCR_BattleRetry", image)
                                 or self.ui.recognize("OCR_BattleGoLobby", image))
                        and self.ui.recognize("OCR_BattleResultConfirm", image)):
                    self._resolve_pending(OperationStatus.CONFIRMED, "已进入新一轮奖励结算")
                    in_battle = True

            # 没有 HUD 的连续过场仍逐帧查结算按钮，横幅也逐帧识别，升级提示最多每两秒检查一次。
            check_rank = (icon or not in_battle or settlement_seen or self.ui.pending is not None
                          or now >= next_rank_check)
            if icon:
                next_rank_check = 0.0
            elif check_rank:
                next_rank_check = now + 2

            # 暗化结算层有时仍能识别到暂停图标，定期检查并在轮次截止前复核末帧结算。
            if in_battle and (not stable_battle or check_blockers or round_deadline - now <= 3.0):
                prompt = None
                if self.ui.recognize("OCR_BattleRetry", image):
                    if self._retry_returns and not self._round_won:
                        self._clear_banner(image)
                    return 1, image
                if self.ui.recognize("OCR_BattleGoLobby", image):
                    return 1, image
                if (self.ui.recognize("OCR_BattleResultConfirm", image)
                        and self.ui.recognize("OCR_BattleResultTitle", image)):
                    prompt = "OCR_BattleResultConfirm"
                elif self._clear_banner(image):
                    auto_battle.interrupt()
                    prompt = "OCR_BattleClearBanner"
                if prompt:
                    if not settlement_seen:
                        # 看到结算后才将回流页加入后续帧的弱网判定。
                        settlement_seen = True
                    round_deadline = min(hard_deadline, max(round_deadline, now + self.settlement_extend_seconds))
                    self._click_round_prompt(image, prompt, prompt_clicks)
                    continue

            if stable_battle:
                if not settlement_seen and check_blockers and self.ui.recognize("OCR_AccountRankUp", image):
                    auto_battle.interrupt()
                    self._click_rank_up(image, prompt_clicks)
                    continue
                self._step_auto_battle(auto_battle, image, battle_ready=True, battle_ending=False)
                continue

            settled = self.ui.recognize("OCR_BattleSettlement", image)
            if (in_battle and settlement_seen and not settled
                    and not icon and self.ui.recognize(returned_node, image)):
                self._round_returned = True
                return 1, image
            field = (not settlement_seen and not settled and not (self.ui.pending and self.ui.recognize(launch_node, image))
                     and (self.ui.battle_icon(image) if in_battle and self.ui.pending is None
                          else self.ui.battle_visible(image)))
            if field:
                self._resolve_pending(OperationStatus.CONFIRMED, "已进入战斗")
                in_battle = True
                resume_launch = False
                self._step_auto_battle(auto_battle, image, battle_ready=field, battle_ending=settled)
                continue
            if in_battle and check_rank and self.ui.recognize("OCR_AccountRankUp", image):
                auto_battle.interrupt()
                round_deadline = min(hard_deadline, max(round_deadline, now + self.settlement_extend_seconds))
                self._click_rank_up(image, prompt_clicks)
                continue
            self._step_auto_battle(auto_battle, image, battle_ready=False, battle_ending=settled)

            self._sample_launch_debit(image, now)
            if (retry_prepare_nodes and not in_battle and not settled
                    and not self.ui.recognize("OCR_BattleRetry", image)
                    and any(self.ui.recognize(node, image) for node in retry_prepare_nodes)):
                retry_prepare_frames += 1
                if retry_prepare_frames >= 2:
                    self._check_launch_debit(image)
                    operation = self.ui.pending
                    evidence = "重新进行返回准备页"
                    if (operation is None or not operation.evidence.get("发送成功")
                            or "扣体后" in operation.evidence):
                        if operation is not None:
                            operation.evidence["界面"] = evidence
                        raise BattleError("重新进行返回准备页，开战结果无法核实")
                    self._resolve_pending(OperationStatus.NOT_EXECUTED, evidence)
                    return None, image
            else:
                retry_prepare_frames = 0
            if resume_launch and self.ui.recognize(launch_node, image):
                resume_frames += 1
                if resume_frames < 2 and not refilled:
                    continue
                if self._launch(launch_node, image) is ActionOutcome.DEFERRED:
                    continue
                resume_launch = False
                resume_frames = 0
                launch_deadline = time.monotonic() + 45
                continue
            resume_frames = 0
        raise BattleError("等待战斗结算超时")

    def _step_auto_battle(self, guard, frame, *, battle_ready, battle_ending):
        recoveries = self.ui.recovery_gate.recovery_seq
        if recoveries != self._auto_recovery_count:
            guard.interrupt()
            self._auto_recovery_count = recoveries
        if guard.confirmed_on:
            return

        def off_box(check):
            result = self.ui.recognize("Find_BattleAutoOff", check)
            return result.box if result is not None else None

        guard.step_frame(
            self.ui.screen, frame, battle_ready=battle_ready, battle_ending=battle_ending,
            find_off_box=off_box,
            click_box=lambda box: self.ui.screen.dispatch_box(frame, box, reverify=off_box),
        )

    def _refill(self, image, launch_node, before_stamina=None):
        suffix = "Leif" if self.options.refill_mode == "leif" else "Skystone"
        card_node = f"Find_BattleRefill{suffix}"
        card = self.ui.recognize(card_node, image)
        if card is None or card.box is None:
            self._close_round_popup(image, "OCR_BattleStaminaPopup", "OCR_BattlePopupCancel")
            raise BattleStopped("找不到指定货币的补体入口")

        balance = self._read_refill_balance(image, suffix)
        min_required = 1 if suffix == "Leif" else 30
        if balance is not None and balance < min_required:
            self._close_round_popup(image, "OCR_BattleStaminaPopup", "OCR_BattlePopupCancel")
            raise BattleStopped("指定补体货币余额不足，停止连刷")

        before_stamina = self._read_stamina(image) or before_stamina
        before_resource = self._read_launch_resource(image)
        before_skystone = self._read_top_skystone(image) if suffix == "Skystone" else None

        def recheck_card(frame):
            if not self.ui.recognize("OCR_BattleStaminaPopup", frame):
                return None
            result = self.ui.recognize(card_node, frame)
            return result.box if result else None

        outcome = self.ui.screen.dispatch_box(image, card.box, reverify=recheck_card)
        if outcome is ActionOutcome.DEFERRED:
            return None
        if outcome is ActionOutcome.UNCERTAIN:
            raise BattleError("选择补体货币发送结果未知")

        self.ui.sleep(0.15)
        for check in self.ui.frames(6, interval=0.25, expected=("OCR_BattleStaminaPopup",)):
            if not self.ui.recognize("OCR_BattleStaminaPopup", check):
                return None
            if not self.ui.recognize(card_node, check):
                continue
            buy = self.ui.recognize("OCR_BattleRefillBuy", check)
            if buy is None or buy.box is None:
                continue

            def recheck_buy(frame):
                if (not self.ui.recognize("OCR_BattleStaminaPopup", frame)
                        or not self.ui.recognize(card_node, frame)):
                    return None
                latest = self.ui.recognize("OCR_BattleRefillBuy", frame)
                return latest.box if latest else None

            outcome = self.ui.screen.dispatch_box(check, buy.box, reverify=recheck_buy)
            if outcome is ActionOutcome.DEFERRED:
                return None
            operation = PendingOperation(
                "补体",
                currency=self.options.refill_mode,
                before={
                    "体力": before_stamina if before_stamina is not None else self._read_stamina(check),
                    "资源": before_resource if before_resource is not None else self._read_launch_resource(check),
                    "天空石": (
                        before_skystone
                        if before_skystone is not None
                        else (self._read_top_skystone(check) if suffix == "Skystone" else None)
                    ),
                },
                phase="等待补体结果",
            )
            self.ui.pending = operation
            if outcome is ActionOutcome.UNCERTAIN:
                operation.evidence["发送失败"] = "补体购买发送结果未知"
            return self._verify_refill(launch_node, operation)
        raise BattleError("未能同时核实补体货币与购买按钮")

    def _verify_refill(self, launch_node, operation):
        clear_frames = 0
        for image in self.ui.frames(12, interval=0.3):
            if self.ui.recognize("OCR_BattleStaminaPopup", image):
                clear_frames = 0
                continue
            clear_frames += 1
            ready = self._refill_launch_ready(image, launch_node)
            entered = (not ready
                       and not self.ui.recognize("OCR_BattleSettlement", image)
                       and self.ui.recognize("Find_BattlePauseIcon", image))
            if entered:
                self._resolve_pending(OperationStatus.CONFIRMED, "补体后已进入战斗")
                return True

            stamina = self._read_stamina(image)
            before_stamina = operation.before["体力"]
            stamina_increased = bool(
                stamina and before_stamina and stamina[1] == before_stamina[1] and stamina[0] > before_stamina[0]
            )
            if stamina_increased:
                operation.evidence["补体后体力"] = stamina

            resource = self._read_launch_resource(image)
            before_resource = operation.before["资源"]
            resource_increased = bool(
                resource and before_resource and resource[0] == before_resource[0] and resource[1] > before_resource[1]
            )
            if resource_increased:
                operation.evidence["补体后资源"] = resource

            before_skystone = operation.before["天空石"]
            skystone_decreased = False
            if before_skystone is not None:
                skystone = self._read_top_skystone(image)
                if skystone is not None and skystone < before_skystone:
                    skystone_decreased = True
                    operation.evidence["补体后天空石"] = skystone

            if clear_frames >= 2 and ready and (stamina_increased or resource_increased or skystone_decreased):
                self._resolve_pending(OperationStatus.CONFIRMED, "资源发生变化并回到开战入口")
                return False
        raise BattleError("补体后缺少可核实的资源或战斗变化，交易未决")

    def _refill_launch_ready(self, image, launch_node):
        return self.ui.recognize(launch_node, image)

    def _finish_settlement(self, returned_node):
        # 奖励确认、升级弹窗与返回大厅各有独立的补点预算。
        sent = {}
        for image in self.ui.frames(20, interval=0.5, expected=(
            "OCR_BattleSettlement", returned_node, "HomeFlag", "OCR_AccountRankUp",
        )):
            self.ui.check_stopping()
            if self.ui.recognize("OCR_BattleGoLobby", image):
                button = "OCR_BattleGoLobby"
            elif self.ui.recognize("Find_BattleRewardConfirm", image):
                button = "Find_BattleRewardConfirm"
            elif self.ui.recognize("OCR_AccountRankUp", image):
                button = "OCR_AccountRankUp"
            elif self.ui.recognize(returned_node, image) or self.ui.recognize("HomeFlag", image):
                return
            else:
                continue
            clicks, last_click_at = sent.get(button, (0, float("-inf")))
            if clicks < 3 and image.captured_at - last_click_at >= 2.5:
                if self.ui.sent(self.ui.dispatch_click(button, image)):
                    sent[button] = clicks + 1, self.ui.clock()
        raise BattleError("结算后未回到可识别页面")
