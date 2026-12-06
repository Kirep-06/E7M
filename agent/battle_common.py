import json
import re
import time
from dataclasses import dataclass

from maa.context import Context

from auto_battle import AutoBattleGuard
from my_action import KEY_BACK, NET_FAILED, NET_OK, NET_RECOVERED_HOME, NET_RECOVERED_INPLACE, _recover_network
from weak_net import ActionOutcome, FrameSession, OperationStatus, PendingOperation, RecoveryGate, RecoveryStatus


class BattleError(RuntimeError):
    pass


class BattleReturnedHome(BattleError):
    pass


def recover_battle_network(context, image):
    try:
        status = _recover_network(context, image)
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


def parse_strict_param(raw_param) -> dict:
    if raw_param is None:
        return {}
    if isinstance(raw_param, dict):
        return raw_param
    if isinstance(raw_param, str):
        text = raw_param.strip()
        if not text:
            return {}
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError as error:
            raise ValueError(f"custom_action_param 不是合法 JSON：{error.msg}") from error
        if parsed is None:
            return {}
        if not isinstance(parsed, dict):
            raise ValueError("custom_action_param 必须为 JSON 对象")
        return parsed
    raise ValueError("custom_action_param 必须为 JSON 对象")


def merge_config_attach(context, param: dict, config_nodes: tuple[str, ...]) -> dict:
    """将各独立配置节点的 attach 字段作为默认值合并进 param（显式 param 优先）。"""
    merged = {}
    if context is not None and hasattr(context, "get_node_data"):
        for node in config_nodes:
            data = context.get_node_data(node)
            attach = data.get("attach") if isinstance(data, dict) else None
            if isinstance(attach, dict):
                merged.update(attach)
    merged.update(param)
    return merged


def int_param(value, name: str, minimum: int) -> int:
    if type(value) is int:
        number = value
    elif isinstance(value, str) and re.fullmatch(r"[0-9]{1,9}", value.strip()):
        number = int(value)
    else:
        raise ValueError(f"{name} 必须为整数")
    if number < minimum:
        raise ValueError(f"{name} 不能小于 {minimum}")
    return number


def bool_param(value, name: str) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.strip().lower() in ("true", "false"):
        return value.strip().lower() == "true"
    raise ValueError(f"{name} 必须为 true 或 false")


@dataclass(frozen=True)
class BattleOptions:
    max_runs: int
    refill_mode: str
    stop_on_full_bag: bool
    pet_repeat: bool

    @classmethod
    def from_param(cls, param: dict):
        max_runs = int_param(param.get("max_runs", 10), "max_runs", 0)
        refill_mode = str(param.get("refill_mode", "none")).strip().lower()
        if refill_mode not in ("none", "leif", "skystone"):
            raise ValueError("refill_mode 必须为 none、leif 或 skystone")
        # 0 使用保底上限，避免任务无限占用设备。
        return cls(
            max_runs or 100,
            refill_mode,
            bool_param(param.get("stop_on_full_bag", True), "stop_on_full_bag"),
            bool_param(param.get("pet_repeat", False), "pet_repeat"),
        )


class BattleSession:
    """集中处理截图、识别、点击和网络弹窗。"""

    recovery_miss_seconds = 1.2
    allow_pending_recovery = False

    def __init__(self, context: Context, *, clock=None):
        self.context = context
        self._matches = {}
        session_clock = (lambda: time.monotonic()) if clock is None else clock
        self.screen = FrameSession(context, BattleError, clock=session_clock, on_capture=self._matches.clear)
        self.clock = self.screen.clock
        self.recovery_gate = RecoveryGate(clock=self.clock, miss_seconds=self.recovery_miss_seconds)
        self.recovery_status = RecoveryStatus.OK
        self.pending = None
        self.capture_misses = 0

    @property
    def can_return_home(self):
        return self.pending is None and not self.context.tasker.stopping and self.recovery_status not in (
            RecoveryStatus.FAILED, RecoveryStatus.RETURNED_HOME, RecoveryStatus.STOPPED,
        )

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

    def recognize(self, node, image, override=None):
        self.check_stopping()
        if not self.screen.is_current(image):
            return None
        if override is not None or node not in self._matches:
            result = self.screen.recognize(image, node, override)
            result = result if result and result.hit else None
            if override is not None:
                return result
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
        if outcome is ActionOutcome.UNCERTAIN:
            raise BattleError("控制器点击或按键结果不明")
        return outcome is ActionOutcome.DISPATCHED

    def dispatch_click(self, node, image, *, allowed=None, refresh=False, dy=0):
        def find_button(check):
            return self.recognize(node, check)

        return self.dispatch_result(
            image, None if refresh else find_button(image), find_button,
            allowed=allowed, refresh=refresh, dy=dy,
        )

    def dispatch_result(self, image, result, find_button, *, allowed=None, refresh=False, dy=0):
        def reverify(check):
            if allowed is None or allowed(check):
                match = find_button(check)
                return match.box if match else None

        box = result.box if result else None
        if box is None and not refresh:
            return ActionOutcome.DEFERRED
        return self.screen.dispatch_box(image, box, reverify=reverify, refresh=refresh, dy=dy)

    def battle_visible(self, image):
        return self.recognize("Find_BattlePauseIcon", image) or self.recognize("Find_BattleInProgress", image)

    def _capture_frame(self):
        self.check_stopping()
        try:
            frame = self.screen.capture()
        except RuntimeError:
            frame = None
        if frame is None or frame.image is None:
            self.capture_misses += 1
            if self.capture_misses >= 5:
                raise BattleError("连续截图失败")
            return None
        self.capture_misses = 0
        return frame

    def frame(self, *expected):
        frame = self._capture_frame()
        if frame is None:
            return None
        # 补体确认发出后仅收集证据；普通副本未决开战仅收集证据，允许子类按需在未决态触发失配恢复。
        if self.pending is not None:
            if not self.allow_pending_recovery or self.pending.kind == "补体":
                return frame
            old_state = "OCR_BattleSettlement" if self.pending.target == "OCR_BattleRetry" else self.pending.target
            expected = tuple(node for node in expected if node != old_state)
        self.recovery_status = self.recovery_gate.check(
            self.context, any(self.recognize(node, frame) for node in expected),
            lambda: self._recover(frame),
        )
        if self.recovery_status == RecoveryStatus.RECOVERED_IN_PLACE:
            return None
        if self.recovery_status == RecoveryStatus.RETURNED_HOME:
            raise BattleReturnedHome("网络恢复后已回到主页，当前流程中断")
        if self.recovery_status == RecoveryStatus.FAILED:
            raise BattleError("网络恢复失败")
        self.check_stopping()
        return frame

    def _recover(self, frame):
        status = RecoveryStatus.FAILED
        try:
            status = recover_battle_network(self.context, frame.image)
            return status
        finally:
            if status != RecoveryStatus.OK:
                self.recovery_status = status
                self.screen.invalidate()

    def frames(self, seconds, interval=0.6, *, expected=(), allow_overrun=False):
        deadline = self.clock() + seconds
        while self.clock() < deadline:
            self.check_stopping()
            image = self.frame(*expected)
            if image is not None and (allow_overrun or self.clock() < deadline):
                yield image
            remaining = deadline - self.clock()
            if remaining > 0:
                self.sleep(min(interval, remaining))

    def return_home(self):
        if not self.can_return_home:
            return self.recovery_status == RecoveryStatus.RETURNED_HOME and self.pending is None
        try:
            return self._return_home()
        except BattleReturnedHome:
            return True

    def _return_home(self):
        actions = 0
        last_action = float("-inf")
        recover_after = float("inf")
        deadline = self.clock() + 30
        while not self.context.tasker.stopping and self.clock() < deadline:
            # 正常返回的前三次操作只轮询主页，仍未到达时启用弱网恢复。
            if self.clock() >= recover_after:
                image = self.frame("HomeFlag")
            else:
                image = self._capture_frame()
            if image is not None:
                if self.recognize("HomeFlag", image):
                    return True
                if image.captured_at - last_action >= 1.2:
                    if actions >= 7:
                        return False
                    outcome = self._dismiss_on_exit(image)
                    if outcome is None:
                        outcome = self.screen.dispatch_key(
                            image, "post_click_key", KEY_BACK,
                            reverify=lambda check: not self.recognize("HomeFlag", check)
                            and self._exit_dialog(check) is None,
                        )
                    if self.sent(outcome):
                        actions += 1
                        last_action = self.clock()
                        if actions == 3:
                            recover_after = last_action + 1.2
            self.sleep(0.25)
        return False

    EXIT_DIALOGS = (
        ("OCR_BattleSpendDialog", "OCR_BattlePopupCancel"),
        ("OCR_BattleStaminaPopup", "OCR_BattlePopupCancel"),
        ("OCR_BattleBagFull", "OCR_BattleBagDismiss"),
        ("OCR_BattlePetFinished", "OCR_BattlePetFinishConfirm"),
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
            dialog, button = popup
            return self.dispatch_click(button, image, allowed=lambda check: self.recognize(dialog, check))
        return None


class RepeatedBattle:
    """调用方负责确认关卡和队伍准备页，底座负责开战、计数与结算。"""

    pet_toggle_blockers = (
        "OCR_BattleSpendDialog", "OCR_BattleStaminaPopup", "OCR_BattleBagFull",
        "OCR_BattleExitPopup", "OCR_BattlePetFinished",
        "OCR_NetSystemErrorPopup", "OCR_NetInGameDisconnect",
    )

    def __init__(self, session: BattleSession, options: BattleOptions):
        self.ui = session
        self.options = options
        self.completed = 0
        self._start_node = None
        self._reverify_start = None
        self._retry_prepare_nodes = ()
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
            if self.ui.pending is not None:
                print(self.ui.pending.log())

    def _run(self, prepare, start_node, returned_node, retry_prepare_nodes=()):
        self._start_node = start_node
        self._retry_prepare_nodes = tuple(retry_prepare_nodes)
        retry_intent = None
        retry_returns = 0
        deferred_until = None
        while self.completed < self.options.max_runs:
            if self.ui.context.tasker.stopping:
                raise BattleError("任务已停止")
            if retry_intent is None:
                image = prepare()
                pet_limit, image = self._configure_pet(image, self.options.max_runs - self.completed)
                launch_node = start_node
            else:
                launch_node, image = retry_intent
                pet_limit = 0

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
                count, result_image = self._wait_round(launch_node, pet_limit, returned_node)
            except BattleStopped as stopped:
                if stopped.completed > 0:
                    self.completed += stopped.completed
                    print(f"[Battle] 中断前已确认结算 {self.completed}/{self.options.max_runs} 场")
                raise
            if count is None:
                retry_returns += 1
                if retry_returns >= 3:
                    raise BattleError("连续多次点击重新进行后均返回准备战斗页，停止连刷")
                retry_intent = None
                continue
            self.completed += count
            print(f"[Battle] 已确认结算 {self.completed}/{self.options.max_runs} 场")
            if count == 0:
                raise BattleStopped("宠物重复战斗结束，本批次未完成战斗")

            # 重新开战后再次战败，仍可能延续同一串回退。
            if self._round_won or launch_node == "OCR_BattleRetry":
                retry_returns = 0
            retry_intent = None
            if self._round_returned:
                retry_returns = 0
                continue
            if not pet_limit and self.completed < self.options.max_runs:
                if self.ui.recognize("OCR_BattleRetry", result_image):
                    # 保存分辨本轮按钮所用的帧，实际发送前仍需通过帧门禁。
                    retry_intent = "OCR_BattleRetry", result_image
                    continue
            retry_returns = 0
            self._finish_settlement(returned_node)

    def _launch(self, node, image):
        if self.ui.pending is not None:
            raise BattleError("上一次开战结果未核实")
        refresh = node == "OCR_BattleRetry" and not self.ui.screen.is_current(image)
        stamina = self._read_stamina(image) if not refresh and node != "OCR_RiftResume" else None
        operation = PendingOperation("开战", target=node, before=stamina, phase="等待战斗")
        allowed = self._reverify_start if node == self._start_node else None
        outcome = self.ui.dispatch_click(node, image, refresh=refresh, allowed=allowed)
        if outcome is ActionOutcome.DEFERRED:
            return outcome
        self.ui.pending = operation
        self._next_debit_check = self.ui.clock()
        if outcome is ActionOutcome.DISPATCHED:
            operation.evidence["发送成功"] = True
        else:
            operation.evidence["发送失败"] = "开战发送结果未知"
        return outcome

    def _resolve_pending(self, status, evidence):
        if self.ui.pending is not None:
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

    def _battle_ocr(self, image, roi, expected):
        node = "OCR_BattleStaminaPopup"
        result = self.ui.recognize(node, image, {
            node: {"recognition": {"type": "OCR", "param": {"roi": roi, "expected": expected}}},
        })
        return getattr(result.best_result, "text", "").strip() if result else ""

    def _configure_pet(self, image, remaining):
        on = self.ui.recognize("OCR_BattlePetOn", image)
        off = self.ui.recognize("OCR_BattlePetOff", image)
        if not self.options.pet_repeat:
            if on and not off:
                image = self._toggle_pet("OCR_BattlePetOn", "OCR_BattlePetOff", image)
            return 0, image
        if not on and not off:
            print("[Battle] 当前界面未检测到常驻宠物连刷开关，由脚本逐场结算")
            return 0, image
        if bool(on) == bool(off):
            print("[Battle] 无法唯一确认宠物连刷开关状态，由脚本逐场结算")
            return 0, image
        if off:
            image = self._toggle_pet("OCR_BattlePetOff", "OCR_BattlePetOn", image)
        limit = self._read_pet_count("OCR_BattlePetLimit", image)
        if limit is not None and 1 <= limit <= min(30, remaining):
            return limit, image
        print("[Battle] 宠物批次上限无法验证或超过剩余场次，由脚本逐场结算")
        image = self._toggle_pet("OCR_BattlePetOn", "OCR_BattlePetOff", image)
        return 0, image

    def _toggle_pet(self, current, target, image):
        def allowed(check):
            return not any(self.ui.recognize(node, check) for node in self.pet_toggle_blockers)

        def toggle(check):
            return self.ui.sent(self.ui.dispatch_click(current, check, allowed=allowed))

        sent = int(toggle(image))
        last_click = self.ui.clock() if sent else float("-inf")
        for check in self.ui.frames(10, expected=(target,)):
            self.ui.check_stopping()
            if self.ui.recognize(target, check):
                return check
            if (sent < 3 and check.captured_at - last_click >= 1.2
                    and self.ui.recognize(current, check)
                    and allowed(check) and toggle(check)):
                sent += 1
                last_click = self.ui.clock()
        raise BattleError(f"等待界面超时：{target}")

    def _read_pet_count(self, node, image):
        result = self.ui.recognize(node, image)
        if result:
            text = getattr(result.best_result, "text", "")
            match = re.search(r"\d+", text)
            if match:
                return int(match.group())
        return None

    def _click_round_prompt(self, image, button, clicks, *, scene=None):
        count, last_click = clicks.get(button, (0, float("-inf")))
        if count >= 3 or image.captured_at - last_click < 0.6:
            return False
        allowed = (lambda check: self.ui.recognize(scene, check)) if scene else None
        if self.ui.sent(self.ui.dispatch_click(button, image, allowed=allowed)):
            clicks[button] = count + 1, self.ui.clock()
            return True
        return False

    def _click_rank_up(self, image, clicks):
        count, last_click = clicks.get("OCR_AccountRankUp", (0, float("-inf")))
        if count < 10 and image.captured_at - last_click >= 0.8 and self.ui.click("OCR_AccountRankUp", image):
            clicks["OCR_AccountRankUp"] = count + 1, self.ui.clock()
            return True
        return False

    def _close_round_popup(self, image, popup_node, button):
        clicks = {}
        self._click_round_prompt(image, button, clicks, scene=popup_node)
        clear_frames = 0
        for check in self.ui.frames(3.5, interval=0.5, expected=(popup_node,)):
            self.ui.check_stopping()
            if not self.ui.recognize(popup_node, check):
                clear_frames += 1
                if clear_frames >= 2:
                    return True
            else:
                clear_frames = 0
                self._click_round_prompt(check, button, clicks, scene=popup_node)
        return False

    def _collect_pet_stop_count(self, pet_limit, reason):
        """宠物批刷被弹窗中断后，短时等待宠物汇总弹窗以保留已完成场次。"""
        for check in self.ui.frames(12, interval=0.8, expected=("OCR_BattlePetFinished", "HomeFlag")):
            self.ui.check_stopping()
            if self.ui.recognize("OCR_BattlePetFinished", check):
                count = self._read_pet_count("OCR_BattlePetCompletedCount", check)
                self._close_round_popup(check, "OCR_BattlePetFinished", "OCR_BattlePetFinishConfirm")
                if count is not None and 0 <= count <= pet_limit:
                    raise BattleStopped(reason, completed=count)
                raise BattleError(f"{reason}，但宠物已完成场次无法核对")
            if self.ui.recognize("HomeFlag", check):
                break
        raise BattleStopped(reason, completed=0)

    def _wait_round(self, launch_node, pet_limit, returned_node):
        in_battle = False
        settlement_seen = False
        auto_battle = AutoBattleGuard()
        refilled = False
        bag_dismissed = False
        resume_launch = False
        resume_frames = 0
        retry_prepare_frames = 0
        retry_prepare_nodes = (
            (self._start_node, *self._retry_prepare_nodes)
            if launch_node == "OCR_BattleRetry" and not pet_limit
            else ()
        )
        prompt_clicks = {}
        launch_deadline = time.monotonic() + 45
        expected = [
            "Find_BattlePauseIcon", "Find_BattleInProgress", "OCR_BattlePetProgress",
            "OCR_BattlePetFinished", "OCR_BattleSettlement", "OCR_BattleStaminaPopup",
            "OCR_BattleBagFull", "OCR_BattleClearBanner", "OCR_AccountRankUp",
        ]
        expected.extend(retry_prepare_nodes)
        for image in self.ui.frames(45 + 300 * max(1, pet_limit), interval=1.0, expected=expected):
            if self.ui.context.tasker.stopping:
                raise BattleError("任务已停止")
            now = time.monotonic()
            if not in_battle and now >= launch_deadline:
                self._check_launch_debit(image)
                raise BattleError("开战后未看到新战斗或结算")
            if self.ui.recognize("HomeFlag", image):
                raise BattleError("战斗中已返回主页，场次无法核对")

            if self.ui.recognize("OCR_BattleBagFull", image):
                retry_prepare_frames = 0
                auto_battle.interrupt()
                self._launch_blocked(image, "背包已满")
                dismissed = not bag_dismissed and self._close_round_popup(
                    image, "OCR_BattleBagFull", "OCR_BattleBagDismiss",
                )
                if self.options.stop_on_full_bag or not dismissed:
                    if pet_limit and in_battle:
                        self._collect_pet_stop_count(pet_limit, "装备或英雄背包已满")
                    raise BattleStopped("装备或英雄背包已满")
                bag_dismissed = True
                resume_launch = not in_battle
                continue

            if self.ui.recognize("OCR_BattleSpendDialog", image):
                raise BattleError("出现未经当前补体流程确认的消费弹窗")
            if self.ui.recognize("OCR_BattleStaminaPopup", image):
                retry_prepare_frames = 0
                auto_battle.interrupt()
                before_stamina = self._launch_blocked(image, "体力不足")
                if in_battle or refilled or self.options.refill_mode == "none":
                    self._close_round_popup(image, "OCR_BattleStaminaPopup", "OCR_BattlePopupCancel")
                    if pet_limit and in_battle:
                        self._collect_pet_stop_count(pet_limit, "体力不足，停止连刷")
                    raise BattleStopped("体力不足，停止连刷")
                entered_battle = self._refill(image, launch_node, before_stamina)
                if entered_battle is None:
                    continue
                refilled = True
                resume_launch = not entered_battle
                if entered_battle:
                    in_battle = True
                launch_deadline = time.monotonic() + 45
                continue

            if self.ui.recognize("OCR_BattlePetFinished", image):
                count = self._read_pet_count("OCR_BattlePetCompletedCount", image)
                if not pet_limit or count is None or not 0 <= count <= pet_limit:
                    raise BattleError("宠物结算场次无法核对")
                self._resolve_pending(OperationStatus.CONFIRMED, "宠物批次结算")
                return count, None

            if not in_battle and not pet_limit and self.ui.pending is not None:
                if (self.ui.recognize("OCR_BattleResultTitle", image)
                        and not (self.ui.recognize("OCR_BattleRetry", image)
                                 or self.ui.recognize("OCR_BattleGoLobby", image))
                        and self.ui.recognize("OCR_BattleResultConfirm", image)):
                    self._resolve_pending(OperationStatus.CONFIRMED, "已进入新一轮奖励结算")
                    in_battle = True

            if in_battle and not pet_limit:
                prompt = None
                banner = self.ui.recognize("OCR_BattleClearBanner", image)
                if banner:
                    label = getattr(banner.best_result, "text", "").upper().split()
                    self._round_won |= "".join(label) in ("CLEAR", "VICTORY", "胜利")
                    auto_battle.interrupt()
                    prompt = "OCR_BattleClearBanner"
                elif self.ui.recognize("OCR_BattleRetry", image) or self.ui.recognize("OCR_BattleGoLobby", image):
                    return 1, image
                elif (self.ui.recognize("OCR_BattleResultTitle", image)
                      and self.ui.recognize("OCR_BattleResultConfirm", image)):
                    prompt = "OCR_BattleResultConfirm"
                if prompt:
                    if not settlement_seen:
                        # 看到结算后才将回流页加入后续帧的弱网判定。
                        settlement_seen = True
                        expected.append(returned_node)
                    scene = "OCR_BattleResultTitle" if prompt == "OCR_BattleResultConfirm" else None
                    self._click_round_prompt(image, prompt, prompt_clicks, scene=scene)
                    continue

            settled = self.ui.recognize("OCR_BattleSettlement", image)
            if (in_battle and not pet_limit and settlement_seen and not settled
                    and not self.ui.battle_visible(image) and self.ui.recognize(returned_node, image)):
                self._round_returned = True
                return 1, image
            field = (not settled and not (self.ui.pending and self.ui.recognize(launch_node, image))
                     and self.ui.battle_visible(image))
            if field or (pet_limit and self.ui.recognize("OCR_BattlePetProgress", image)):
                self._resolve_pending(OperationStatus.CONFIRMED, "已进入战斗")
                in_battle = True
                resume_launch = False
                self._step_auto_battle(auto_battle, image, battle_ready=field, battle_ending=settled)
                continue
            if in_battle and self.ui.recognize("OCR_AccountRankUp", image):
                auto_battle.interrupt()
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
                if resume_frames < 2:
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
        recoveries = self.ui.recovery_gate.recoveries
        if recoveries != self._auto_recovery_count:
            guard.interrupt()
            self._auto_recovery_count = recoveries
        if guard.confirmed_on:
            return

        def off_box(check):
            result = self.ui.recognize("Find_BattleAutoOff", check)
            return result.box if result is not None else None

        guard.step(
            frame.image, battle_ready=battle_ready, battle_ending=battle_ending,
            find_off_box=lambda _: off_box(frame),
            click_box=lambda box: self.ui.screen.dispatch_box(frame, box, reverify=off_box),
            is_stopping=lambda: self.ui.context.tasker.stopping,
            captured_at=frame.captured_at, clock=self.ui.clock,
        )

    def _refill(self, image, launch_node, before_stamina=None):
        suffix = "Leif" if self.options.refill_mode == "leif" else "Skystone"
        other = "Skystone" if suffix == "Leif" else "Leif"
        before_stamina = self._read_stamina(image) or before_stamina
        currency_label = "生命之叶|叶子" if suffix == "Leif" else "天空石"
        balance_pattern = rf"^(?:持有|剩余)\s*(?:{currency_label})\s*[:：]?\s*\d{{1,7}}$"
        entry_node = f"OCR_BattleRefill{suffix}"
        entry = self.ui.recognize(entry_node, image)
        if entry is None or entry.box is None:
            self.ui.click("OCR_BattlePopupCancel", image)
            raise BattleStopped("找不到指定货币的补体入口")
        def recheck_entry(frame):
            if (not self.ui.recognize("OCR_BattleStaminaPopup", frame)
                    or self.ui.recognize("OCR_BattleSpendDialog", frame)):
                return None
            result = self.ui.recognize(entry_node, frame)
            if result and self._refill_label(result) == self._refill_label(entry):
                return result.box

        outcome = self.ui.screen.dispatch_box(image, entry.box, reverify=recheck_entry)
        if outcome is ActionOutcome.DEFERRED:
            return None
        operation = PendingOperation("补体", currency=self.options.refill_mode,
                                     before={"体力": before_stamina}, phase="等待补体确认弹窗")
        if outcome is ActionOutcome.UNCERTAIN:
            self.ui.pending = operation
            operation.evidence["入口发送结果"] = "未知"

        self.ui.sleep(0.8)
        for check in self.ui.frames(12):
            if not self.ui.recognize("OCR_BattleSpendDialog", check):
                continue
            self.ui.pending = None
            if self.ui.recognize(f"OCR_BattleMention{other}", check):
                raise BattleError("补体确认弹窗含有其他货币")
            spend = self.ui.recognize(f"OCR_BattleSpend{suffix}", check)
            if not spend:
                continue
            button = self.ui.recognize("OCR_BattlePopupConfirm", check)
            if button is None or button.box is None:
                continue
            balance = self._battle_ocr(check, [485, 350, 950, 435], balance_pattern)
            operation.before = {"体力": self._read_stamina(check) or before_stamina, "余额": balance}
            def recheck_confirm(frame):
                if (not self.ui.recognize("OCR_BattleSpendDialog", frame)
                        or self.ui.recognize(f"OCR_BattleMention{other}", frame)):
                    return None
                latest = self.ui.recognize(f"OCR_BattleSpend{suffix}", frame)
                if not latest or self._refill_label(latest) != self._refill_label(spend):
                    return None
                confirm = self.ui.recognize("OCR_BattlePopupConfirm", frame)
                return confirm.box if confirm else None

            outcome = self.ui.screen.dispatch_box(check, button.box, reverify=recheck_confirm)
            if outcome is ActionOutcome.DEFERRED:
                return None
            operation.phase = "等待补体结果"
            self.ui.pending = operation
            if outcome is ActionOutcome.UNCERTAIN:
                operation.evidence["发送失败"] = "补体确认发送结果未知"
            return self._verify_refill(launch_node, operation, balance_pattern)
        raise BattleError("未能同时核实授权币种与补体确认按钮")

    @staticmethod
    def _refill_label(result):
        return re.sub(r"\s+", "", getattr(result.best_result, "text", ""))

    def _verify_refill(self, launch_node, operation, balance_pattern):
        clear_frames = 0
        for image in self.ui.frames(12):
            if (self.ui.recognize("OCR_BattleSpendDialog", image)
                    or self.ui.recognize("OCR_BattleStaminaPopup", image)):
                clear_frames = 0
                continue
            clear_frames += 1
            ready = self._refill_launch_ready(image, launch_node)
            entered = (not ready
                       and not self.ui.recognize("OCR_BattleSettlement", image)
                       and self.ui.recognize("Find_BattlePauseIcon", image))
            stamina = self._read_stamina(image)
            before = operation.before["体力"]
            balance = self._battle_ocr(image, [485, 350, 950, 435], balance_pattern)
            prior_balance = operation.before["余额"]
            stamina_increased = stamina and before and stamina[1] == before[1] and stamina[0] > before[0]
            if stamina_increased:
                operation.evidence["补体后体力"] = stamina
            balance_decreased = (balance and prior_balance
                                 and int(re.search(r"\d+", balance).group()) < int(re.search(r"\d+", prior_balance).group()))
            if balance_decreased:
                operation.evidence["补体后余额"] = balance
            if entered:
                self._resolve_pending(OperationStatus.CONFIRMED, "补体后已进入战斗")
                return True
            success = ready and self._battle_ocr(
                image, [480, 180, 960, 620], r"^(?:体力(?:恢复|补充)成功|(?:已成功|成功)(?:恢复|补充)体力)[！!。]?$",
            )
            if success or (clear_frames >= 2 and ready and (stamina_increased or balance_decreased)):
                self._resolve_pending(OperationStatus.CONFIRMED, success or "资源发生变化并回到开战入口")
                return False
        raise BattleError("补体后缺少可核实的资源或战斗变化，交易未决")

    def _refill_launch_ready(self, image, launch_node):
        return self.ui.recognize(launch_node, image)

    def _finish_settlement(self, returned_node):
        # 宠物汇总、奖励确认与返回大厅各有独立的补点预算。
        sent = {}
        for image in self.ui.frames(20, interval=0.5, expected=(
            "OCR_BattleSettlement", "OCR_BattlePetFinished", returned_node, "HomeFlag", "OCR_AccountRankUp",
        )):
            self.ui.check_stopping()
            scene = None
            if self.ui.recognize("OCR_BattlePetFinished", image):
                scene = "OCR_BattlePetFinished"
                button = "OCR_BattlePetFinishConfirm"
            elif self.ui.recognize("OCR_BattleGoLobby", image):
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
                allowed = (lambda check: self.ui.recognize(scene, check)) if scene else None
                if self.ui.sent(self.ui.dispatch_click(button, image, allowed=allowed)):
                    sent[button] = clicks + 1, self.ui.clock()
        raise BattleError("结算后未回到可识别页面")
