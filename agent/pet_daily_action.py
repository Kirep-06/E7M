import re
import time

from maa.agent.agent_server import AgentServer
from maa.context import Context
from maa.custom_action import CustomAction

from my_action import (
    KEY_BACK,
    NET_FAILED,
    NET_OK,
    _NetRecoveryFailed,
    _check_visible,
    _click_box,
    _find_and_click,
    _find_box,
    _parse_param,
    _recover_network,
    _screencap,
)


HOUSE = "OCR_PetDailyHouse"
ADOPT_PAGE = "OCR_PetDailyAdoptPage"
INTERACT_PAGE = "OCR_PetDailyInteractPage"
FULL = "OCR_PetDailyFull"
COST = "OCR_PetDailyCostPrompt"
ACTION_PAID_HINT = "OCR_PetDailyActionPaidHint"
CLOSE = "OCR_PetDailyClose"
CANCEL = "OCR_PetDailyCancel"
CONFIRM = "OCR_PetDailyConfirm"
EXIT_PROMPT = "OCR_PetDailyExitPrompt"
INTERACT_USED = "OCR_PetDailyInteractUsed"

_ZERO_COUNT_RE = re.compile(r"(剩余\s*[0０]|[0０]\s*[/／次）)])")
_PAID_TEXT_RE = re.compile(r"(领养券|天空石|宠物零食|消耗|购买)")


def _safe_find_and_click(context: Context, node_name: str, image) -> bool:
    if context.tasker.stopping:
        return False
    return _find_and_click(context, node_name, image)


def _find_match(context: Context, node_name: str, image) -> tuple[tuple[int, int, int, int], str] | None:
    result = context.run_recognition(node_name, image)
    if result and result.hit and result.box is not None:
        text = str(getattr(result.best_result, "text", "") or "").strip()
        return tuple(result.box), text
    return None


def _boxes_close(a: tuple[int, int, int, int], b: tuple[int, int, int, int], pad_x: int = 180, pad_y: int = 90) -> bool:
    ax1, ay1, aw, ah = a
    bx1, by1, bw, bh = b
    ax2, ay2 = ax1 + aw, ay1 + ah
    bx2, by2 = bx1 + bw, by1 + bh
    return not (ax2 + pad_x < bx1 or bx2 + pad_x < ax1 or ay2 + pad_y < by1 or by2 + pad_y < ay1)


@AgentServer.custom_action("pet_daily_core")
class PetDailyCore(CustomAction):
    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        options = _parse_param(argv.custom_action_param)
        if context.tasker.stopping:
            return False

        try:
            return self._run_daily(context, options)
        except _NetRecoveryFailed:
            if not context.tasker.stopping:
                print("[PetDaily] 网络恢复失败，宠物日常中止")
            return False

    def _run_daily(self, context: Context, options: dict) -> bool:
        if options.get("claim_lobby_gift", True) is True:
            self._claim_lobby_gift()

        complete = True
        for option, operation, label in (
            ("free_adopt", "Adopt", "免费领养"),
            ("pet_interact", "Interact", "免费互动"),
        ):
            if context.tasker.stopping:
                return False
            if options.get(option, True) is not True:
                continue
            target_page = f"OCR_PetDaily{operation}Page"
            if not self._enter_house(context, target_page=target_page):
                print("[PetDaily] 未能确认进入宠物小屋")
                complete = False
                break
            complete, message = self._perform(context, operation)
            print(f"[PetDaily] {label}：{message}")
            if not complete:
                break
            if operation == "Adopt" and options.get("pet_interact", True) is True:
                if not self._return_to(context, allow_house=True):
                    print("[PetDaily] 领养后未能回到宠物小屋或大厅")
                    complete = False
                    break

        if context.tasker.stopping:
            return False
        home = self._return_to(context)
        if not home and not context.tasker.stopping:
            print("[PetDaily] 未能确认返回大厅")
        return complete and home and not context.tasker.stopping

    @staticmethod
    def _claim_lobby_gift():
        # 补齐礼物气泡模板和弹窗识别后，在这里接入领取流程。
        print("[PetDaily] 大厅礼物：当前资源未配置宠物礼物气泡模板，跳过领取")

    @staticmethod
    def _capture(context: Context):
        image = _screencap(context)
        if image is None:
            return None
        network = _recover_network(context, image)
        if network == NET_FAILED:
            raise _NetRecoveryFailed()
        # 重连或关闭弹窗后的画面需要重新截图。
        return image if network == NET_OK else None

    @staticmethod
    def _in_house(context: Context, image) -> bool:
        return (
            _check_visible(context, HOUSE, image)
            and not _check_visible(context, ADOPT_PAGE, image)
            and not _check_visible(context, INTERACT_PAGE, image)
        )

    @staticmethod
    def _on_subpage(context: Context, image) -> bool:
        return (
            _check_visible(context, ADOPT_PAGE, image)
            or _check_visible(context, INTERACT_PAGE, image)
            or _check_visible(context, FULL, image)
            or _check_visible(context, COST, image)
            or _check_visible(context, "OCR_PetDailyAdoptResult", image)
            or _check_visible(context, "OCR_PetDailyInteractResult", image)
        )

    def _enter_house(self, context: Context, *, target_page: str | None = None) -> bool:
        deadline = time.monotonic() + 8.0
        opened = False
        next_back = 0.0
        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return False
            image = self._capture(context)
            if image is not None:
                if target_page and _check_visible(context, target_page, image):
                    return True
                if self._in_house(context, image):
                    return True
                if _check_visible(context, COST, image):
                    _safe_find_and_click(context, CANCEL, image)
                    time.sleep(0.35)
                    continue
                if self._on_subpage(context, image) and time.monotonic() >= next_back:
                    if context.tasker.stopping:
                        return False
                    context.tasker.controller.post_click_key(KEY_BACK).wait()
                    next_back = time.monotonic() + 1.8
                elif not opened and _check_visible(context, "HomeFlag", image):
                    box = _find_box(context, "OCR_PetDailyLobbyEntry", image)
                    if box is not None and not context.tasker.stopping:
                        action = context.run_action("PetDailyClickLobbyIcon", box)
                        opened = action is not None and action.success
            time.sleep(0.35)
        return False

    def _perform(self, context: Context, operation: str) -> tuple[bool, str]:
        page = f"OCR_PetDaily{operation}Page"
        entry = f"OCR_PetDaily{operation}Entry"
        free = f"OCR_PetDailyFree{operation}"
        deadline = time.monotonic() + 7.0
        entered = False
        seen_page = False

        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return False, "已停止"
            image = self._capture(context)
            if image is None:
                time.sleep(0.35)
                continue
            if _check_visible(context, COST, image):
                _safe_find_and_click(context, CANCEL, image)
                return True, "检测到消耗提示，跳过"
            if operation == "Adopt" and _check_visible(context, FULL, image):
                return self._dismiss_full(context, image)

            if _check_visible(context, page, image):
                seen_page = True
                if operation == "Adopt" and _check_visible(context, "OCR_PetDailyAdoptUsed", image):
                    return True, "免费领养次数已用尽，跳过"
                if operation == "Interact" and _check_visible(context, INTERACT_USED, image):
                    return True, "互动次数已用尽，跳过"
                free_match = _find_match(context, free, image)
                if free_match is not None:
                    free_box, free_text = free_match
                    if (
                        "免费" not in free_text
                        or _ZERO_COUNT_RE.search(free_text)
                        or _PAID_TEXT_RE.search(free_text)
                    ):
                        return True, "未确认可用的免费按钮文案，跳过"
                    paid_box = _find_box(context, ACTION_PAID_HINT, image)
                    if paid_box is not None and _boxes_close(free_box, paid_box):
                        return True, "免费标识邻近消耗提示，跳过"
                    if context.tasker.stopping:
                        return False, "已停止"
                    _click_box(context, free_box)
                    return self._finish(context, operation)
            elif not entered and not seen_page and self._in_house(context, image):
                entered = _safe_find_and_click(context, entry, image)
            time.sleep(0.35)

        if seen_page:
            return True, "未识别到可用的免费选项，跳过"
        return False, "未能确认功能界面"

    @staticmethod
    def _dismiss_full(context: Context, image) -> tuple[bool, str]:
        if _check_visible(context, COST, image):
            _safe_find_and_click(context, CANCEL, image)
            time.sleep(0.35)
            return True, "检测到消耗提示，跳过"
        if not _safe_find_and_click(context, CLOSE, image):
            if not _safe_find_and_click(context, CANCEL, image):
                _safe_find_and_click(context, CONFIRM, image)
        time.sleep(0.35)
        return True, "宠物空间不足，跳过"

    def _finish(self, context: Context, operation: str) -> tuple[bool, str]:
        prompt = f"OCR_PetDailyFree{operation}Prompt"
        result = f"OCR_PetDaily{operation}Result"
        deadline = time.monotonic() + 17.0
        confirmed = False
        time.sleep(0.5)

        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return False, "已停止"
            image = self._capture(context)
            if image is None:
                time.sleep(0.35)
                continue
            if _check_visible(context, COST, image):
                _safe_find_and_click(context, CANCEL, image)
                return True, "检测到消耗提示，已结束本次操作"
            if operation == "Adopt" and _check_visible(context, FULL, image):
                return self._dismiss_full(context, image)
            if _check_visible(context, result, image):
                if _safe_find_and_click(context, CLOSE, image) or _safe_find_and_click(context, CONFIRM, image):
                    time.sleep(0.35)
                    return True, "已确认并关闭结果"
                if operation == "Interact":
                    return True, "已识别到互动成功"
            else:
                prompt_match = _find_match(context, prompt, image)
                if prompt_match is not None:
                    prompt_box, prompt_text = prompt_match
                    if (
                        not confirmed
                        and "免费" in prompt_text
                        and not _PAID_TEXT_RE.search(prompt_text)
                    ):
                        confirm_box = _find_box(context, CONFIRM, image)
                        if confirm_box is not None and confirm_box[1] > prompt_box[1]:
                            if context.tasker.stopping:
                                return False, "已停止"
                            _click_box(context, confirm_box)
                            confirmed = True
                elif operation == "Interact" and _check_visible(context, INTERACT_USED, image):
                    return True, "互动后已无可用次数"
            time.sleep(0.35)
        return False, "未能确认操作结果"

    def _return_to(self, context: Context, *, allow_house: bool = False) -> bool:
        presses = 0
        now = time.monotonic()
        next_press = now + 0.7
        next_cancel = 0.0
        deadline = now + 19.0
        saw_exit_prompt = False

        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return False
            image = self._capture(context)
            if image is None:
                time.sleep(0.35)
                continue

            if _check_visible(context, EXIT_PROMPT, image):
                saw_exit_prompt = True
                if time.monotonic() >= next_cancel and _safe_find_and_click(context, CANCEL, image):
                    next_cancel = time.monotonic() + 1.2
                    next_press = time.monotonic() + 2.4
            elif _check_visible(context, "HomeFlag", image):
                return True
            elif (
                allow_house
                and self._in_house(context, image)
                and not _check_visible(context, FULL, image)
                and not _check_visible(context, COST, image)
                and not _check_visible(context, "OCR_PetDailyAdoptResult", image)
            ):
                return True
            elif (
                not saw_exit_prompt
                and presses < 6
                and time.monotonic() >= next_press
                and (self._in_house(context, image) or self._on_subpage(context, image) or presses == 0)
            ):
                if context.tasker.stopping:
                    return False
                context.tasker.controller.post_click_key(KEY_BACK).wait()
                presses += 1
                next_press = time.monotonic() + 2.4
            time.sleep(0.35)
        return False
