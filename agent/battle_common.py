import json
import re
import time
from dataclasses import dataclass

from maa.context import Context

from my_action import KEY_BACK, _is_login_or_title_state, _relogin_to_home, _screencap


class BattleError(RuntimeError):
    pass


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
        if not isinstance(parsed, dict):
            raise ValueError("custom_action_param 必须为 JSON 对象")
        return parsed
    raise ValueError("custom_action_param 必须为 JSON 对象")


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

    def __init__(self, context: Context):
        self.context = context
        self.net_hits = 0
        self.capture_misses = 0

    def check_stopping(self):
        if self.context.tasker.stopping:
            raise BattleError("任务已停止")

    def sleep(self, seconds: float):
        deadline = time.monotonic() + seconds
        while True:
            self.check_stopping()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            time.sleep(min(0.2, remaining))

    def recognize(self, node, image, override=None):
        self.check_stopping()
        result = self.context.run_recognition(node, image, override)
        return result if result and result.hit else None

    def run_action(self, node, box=(0, 0, 0, 0)):
        self.check_stopping()
        detail = self.context.run_action(node, box)
        if not detail or not detail.success:
            raise BattleError(f"动作执行失败：{node}")

    def click(self, node, image):
        result = self.recognize(node, image)
        if result is None or result.box is None:
            return False
        x, y, width, height = result.box
        self.check_stopping()
        job = self.context.tasker.controller.post_click(x + width // 2, y + height // 2)
        if not job.wait().succeeded:
            raise BattleError(f"点击失败：{node}")
        return True

    def frame(self):
        self.check_stopping()
        image = _screencap(self.context)
        if image is None:
            self.capture_misses += 1
            if self.capture_misses >= 5:
                raise BattleError("连续截图失败")
            return None
        self.capture_misses = 0

        for handler in ("NetHandleSystemPopup", "NetHandleInGamePopup"):
            if self.context.tasker.stopping:
                raise BattleError("任务已停止")
            result = self.recognize(handler, image)
            if result is not None and result.box is not None:
                self._record_network_issue()
                self.run_action(handler, result.box)
                self.sleep(1.2)
                return None

        if self.recognize("OCR_BattleNetworkPopup", image):
            self._record_network_issue()
            return None
        if _is_login_or_title_state(self.context, image):
            self.check_stopping()
            self._record_network_issue()
            if not _relogin_to_home(self.context):
                raise BattleError("重连后未能返回主页")
            self.check_stopping()
            return None
        self.net_hits = 0
        return image

    def _record_network_issue(self):
        self.net_hits += 1
        if self.net_hits > 5:
            raise BattleError("网络弹窗或登录界面持续出现")

    def frames(self, seconds, interval=0.6):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            self.check_stopping()
            image = self.frame()
            if image is not None:
                yield image
            self.sleep(interval)

    def return_home(self):
        # 每次按键后先等待上一层载入，再按下一次。
        for _ in range(7):
            if self.context.tasker.stopping:
                return False
            image = next(self.frames(4), None)
            if image is None:
                continue
            if self.recognize("HomeFlag", image):
                return True
            if not self._dismiss_on_exit(image):
                self.check_stopping()
                if not self.context.tasker.controller.post_click_key(KEY_BACK).wait().succeeded:
                    raise BattleError("安卓返回键执行失败")
            self.sleep(0.6)
            for check in self.frames(2.5):
                if self.context.tasker.stopping:
                    return False
                if self.recognize("HomeFlag", check):
                    return True
        return False

    def _dismiss_on_exit(self, image):
        for dialog, button in (
            ("OCR_BattleSpendDialog", "OCR_BattlePopupCancel"),
            ("OCR_BattleStaminaPopup", "OCR_BattlePopupCancel"),
            ("OCR_BattleBagFull", "OCR_BattleBagDismiss"),
            ("OCR_BattlePetFinished", "OCR_BattlePetFinishConfirm"),
            ("OCR_BattleClearBanner", "OCR_BattleClearBanner"),
            ("OCR_BattleGoLobby", "OCR_BattleGoLobby"),
            ("OCR_BattleSettlement", "OCR_BattleResultConfirm"),
            ("OCR_BattleExitPopup", "OCR_BattleExitConfirm"),
        ):
            if self.context.tasker.stopping:
                raise BattleError("任务已停止")
            if self.recognize(dialog, image):
                return self.click(button, image)
        return False


class RepeatedBattle:
    """调用方负责确认关卡和队伍准备页，底座负责开战、计数与结算。"""

    def __init__(self, session: BattleSession, options: BattleOptions):
        self.ui = session
        self.options = options
        self.completed = 0

    def run(self, prepare, start_node, returned_node):
        """prepare 返回已验证的准备页截图，returned_node 识别离开结算后的页面。"""
        retry_image = None
        while self.completed < self.options.max_runs:
            if self.ui.context.tasker.stopping:
                raise BattleError("任务已停止")
            if retry_image is None:
                image = prepare()
                pet_limit, image = self._configure_pet(image, self.options.max_runs - self.completed)
                launch_node = start_node
            else:
                image = retry_image
                pet_limit = 0
                launch_node = "OCR_BattleRetry"

            if not self.ui.click(launch_node, image):
                raise BattleError("未能识别开战按钮")
            try:
                count, result_image = self._wait_round(launch_node, pet_limit)
            except BattleStopped as stopped:
                if stopped.completed > 0:
                    self.completed += stopped.completed
                    print(f"[Battle] 中断前已确认结算 {self.completed}/{self.options.max_runs} 场")
                raise
            self.completed += count
            print(f"[Battle] 已确认结算 {self.completed}/{self.options.max_runs} 场")
            if count == 0:
                raise BattleStopped("宠物重复战斗结束，本批次未完成战斗")

            retry_image = None
            if not pet_limit and self.completed < self.options.max_runs:
                if self.ui.recognize("OCR_BattleRetry", result_image):
                    retry_image = result_image
                    continue
            self._finish_settlement(returned_node)

    def _wait_for(self, node):
        for image in self.ui.frames(10):
            if self.ui.context.tasker.stopping:
                raise BattleError("任务已停止")
            if self.ui.recognize(node, image):
                return image
        raise BattleError(f"等待界面超时：{node}")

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
        if not self.ui.click(current, image):
            raise BattleError("未能点击宠物重复战斗开关")
        self.ui.sleep(0.6)
        return self._wait_for(target)

    def _read_pet_count(self, node, image):
        result = self.ui.recognize(node, image)
        if result:
            text = getattr(result.best_result, "text", "")
            match = re.search(r"\d+", text)
            if match:
                return int(match.group())
        return None

    def _wait_popup_dismissed(self, popup_node, timeout=3.5):
        clear_frames = 0
        self.ui.sleep(0.6)
        for check in self.ui.frames(timeout, interval=0.5):
            if not self.ui.recognize(popup_node, check):
                clear_frames += 1
                if clear_frames >= 2:
                    return True
            else:
                clear_frames = 0
        return False

    def _collect_pet_stop_count(self, pet_limit, reason):
        """宠物批刷被弹窗中断后，短时等待宠物汇总弹窗以保留已完成场次。"""
        self.ui.sleep(0.8)
        for check in self.ui.frames(12, interval=0.8):
            if self.ui.recognize("OCR_BattlePetFinished", check):
                count = self._read_pet_count("OCR_BattlePetCompletedCount", check)
                self.ui.click("OCR_BattlePetFinishConfirm", check)
                if count is not None and 0 <= count <= pet_limit:
                    raise BattleStopped(reason, completed=count)
                raise BattleError(f"{reason}，但宠物已完成场次无法核对")
            if self.ui.recognize("HomeFlag", check):
                break
        raise BattleStopped(reason, completed=0)

    def _wait_round(self, launch_node, pet_limit):
        in_battle = False
        auto_clicked = False
        refilled = False
        bag_dismissed = False
        resume_launch = False
        resume_frames = 0
        clear_click_at = 0.0
        reward_confirm_at = 0.0
        launch_deadline = time.monotonic() + 45
        self.ui.sleep(0.8)
        for image in self.ui.frames(45 + 300 * max(1, pet_limit), interval=1.0):
            if self.ui.context.tasker.stopping:
                raise BattleError("任务已停止")
            now = time.monotonic()
            if not in_battle and now >= launch_deadline:
                raise BattleError("开战后未看到新战斗或结算")
            if self.ui.recognize("HomeFlag", image):
                raise BattleError("战斗中已返回主页，场次无法核对")

            if self.ui.recognize("OCR_BattleBagFull", image):
                dismissed = not bag_dismissed and self.ui.click("OCR_BattleBagDismiss", image)
                if self.options.stop_on_full_bag:
                    if pet_limit and in_battle:
                        self._collect_pet_stop_count(pet_limit, "装备或英雄背包已满")
                    raise BattleStopped("装备或英雄背包已满")
                if not dismissed or not self._wait_popup_dismissed("OCR_BattleBagFull"):
                    if pet_limit and in_battle:
                        self._collect_pet_stop_count(pet_limit, "装备或英雄背包已满")
                    raise BattleStopped("装备或英雄背包已满")
                bag_dismissed = True
                resume_launch = not in_battle
                continue

            if self.ui.recognize("OCR_BattleSpendDialog", image):
                raise BattleError("出现未经当前补体流程确认的消费弹窗")
            if self.ui.recognize("OCR_BattleStaminaPopup", image):
                if in_battle or refilled or self.options.refill_mode == "none":
                    self.ui.click("OCR_BattlePopupCancel", image)
                    if pet_limit and in_battle:
                        self._collect_pet_stop_count(pet_limit, "体力不足，停止连刷")
                    raise BattleStopped("体力不足，停止连刷")
                self._refill(image)
                refilled = True
                resume_launch = True
                launch_deadline = time.monotonic() + 45
                continue

            if self.ui.recognize("OCR_BattlePetFinished", image):
                count = self._read_pet_count("OCR_BattlePetCompletedCount", image)
                if not pet_limit or count is None or not 0 <= count <= pet_limit:
                    raise BattleError("宠物结算场次无法核对")
                if not self.ui.click("OCR_BattlePetFinishConfirm", image):
                    continue
                return count, None

            # 战斗结束过场 CLEAR 画面需点击推进至结算页。
            if in_battle and not pet_limit and self.ui.recognize("OCR_BattleClearBanner", image):
                if now - clear_click_at >= 2.0:
                    self.ui.click("OCR_BattleClearBanner", image)
                    clear_click_at = now
                continue

            # 结算第二屏（含「重新进行」或「大厅」）：确认本场完成并返回。
            if in_battle and not pet_limit:
                if self.ui.recognize("OCR_BattleRetry", image) or self.ui.recognize("OCR_BattleGoLobby", image):
                    return 1, image
                # 结算第一屏（获得的道具 + 确认）：点击确认推进到操作选择页。
                if self.ui.recognize("OCR_BattleResultTitle", image) and self.ui.recognize("OCR_BattleResultConfirm", image):
                    if now - reward_confirm_at >= 2.0:
                        self.ui.click("OCR_BattleResultConfirm", image)
                        reward_confirm_at = now
                    continue

            settled = self.ui.recognize("OCR_BattleSettlement", image)
            field = not settled and self.ui.recognize("Find_BattleInProgress", image)
            if field or (pet_limit and self.ui.recognize("OCR_BattlePetProgress", image)):
                in_battle = True
                resume_launch = False
                if field and not auto_clicked:
                    auto_clicked = self.ui.click("OCR_BattleAutoOff", image)

            if resume_launch and self.ui.recognize(launch_node, image):
                resume_frames += 1
                if resume_frames < 2:
                    continue
                if not self.ui.click(launch_node, image):
                    raise BattleError("弹窗关闭后未能重新开战")
                resume_launch = False
                resume_frames = 0
                launch_deadline = time.monotonic() + 45
                continue
            resume_frames = 0
        raise BattleError("等待战斗结算超时")

    def _refill(self, image):
        suffix = "Leif" if self.options.refill_mode == "leif" else "Skystone"
        if not self.ui.click(f"OCR_BattleRefill{suffix}", image):
            self.ui.click("OCR_BattlePopupCancel", image)
            raise BattleStopped("找不到指定货币的补体入口")

        confirmed = False
        clear_frames = 0
        self.ui.sleep(0.8)
        for check in self.ui.frames(12, interval=0.6):
            if self.ui.context.tasker.stopping:
                raise BattleError("任务已停止")
            if self.ui.recognize("OCR_BattleSpendDialog", check):
                clear_frames = 0
                other = "Skystone" if suffix == "Leif" else "Leif"
                if self.ui.recognize(f"OCR_BattleMention{other}", check):
                    raise BattleError("补体确认弹窗含有其他货币")
                if not confirmed and self.ui.recognize(f"OCR_BattleSpend{suffix}", check):
                    confirmed = self.ui.click("OCR_BattlePopupConfirm", check)
                continue
            if self.ui.recognize("OCR_BattleStaminaPopup", check):
                clear_frames = 0
                continue
            # 连续两帧确认补体与消费弹窗均已消失，避免单帧漏检误判。
            clear_frames += 1
            if clear_frames >= 2:
                return
        raise BattleStopped("未能确认指定货币补体完成")

    def _finish_settlement(self, returned_node):
        clicks = 0
        last_click_at = 0.0
        self.ui.sleep(0.8)
        for image in self.ui.frames(20, interval=0.8):
            if self.ui.context.tasker.stopping:
                raise BattleError("任务已停止")
            now = time.monotonic()
            if self.ui.recognize("OCR_BattlePetFinished", image):
                if clicks < 3 and now - last_click_at >= 2.5:
                    if self.ui.click("OCR_BattlePetFinishConfirm", image):
                        clicks += 1
                        last_click_at = now
                continue
            if self.ui.recognize("OCR_BattleGoLobby", image):
                if clicks < 3 and now - last_click_at >= 2.5:
                    if self.ui.click("OCR_BattleGoLobby", image):
                        clicks += 1
                        last_click_at = now
                continue
            if self.ui.recognize("OCR_BattleSettlement", image):
                if clicks < 3 and now - last_click_at >= 2.5:
                    if self.ui.click("OCR_BattleResultConfirm", image):
                        clicks += 1
                        last_click_at = now
                continue
            if self.ui.recognize(returned_node, image) or self.ui.recognize("HomeFlag", image):
                return
        raise BattleError("结算后未回到可识别页面")
