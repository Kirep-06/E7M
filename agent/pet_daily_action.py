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


HOME = "PetDailyHome"
MENU_ENTRY = "OCR_PetDailyMenuEntry"
MENU_GIFT_BUBBLE = "Find_PetDailyMenuGiftBubble"
HOUSE = "OCR_PetDailyHouse"
ADOPT_ENTRY = "OCR_PetDailyAdoptEntry"
ADOPT_PAGE = "OCR_PetDailyAdoptPage"
FREE_ADOPT = "OCR_PetDailyFreeAdopt"
FREE_ADOPT_BUBBLE = "OCR_PetDailyFreeAdoptBubble"
ADOPT_USED = "OCR_PetDailyAdoptUsed"
ADOPT_RESULT = "OCR_PetDailyAdoptResult"
PET_DETAIL = "OCR_PetDailyPetDetail"
AFFINITY_MAX = "OCR_PetDailyAffinityMax"
CARE_ENTRY = "OCR_PetDailyCareEntry"
CARE_MODAL = "OCR_PetDailyCareModal"
CARE_STIGMA = "OCR_PetDailyCareStigma"
CARE_ONCE_HINT = "OCR_PetDailyCareOnceHint"
CARE_STIGMA_COST = "OCR_PetDailyCareStigmaCost"
CARE_CONFIRM = "OCR_PetDailyCareConfirm"
CARE_USED = "OCR_PetDailyCareUsed"
FULL = "OCR_PetDailyFull"
COST = "OCR_PetDailyCostPrompt"
CLOSE = "OCR_PetDailyClose"
CANCEL = "OCR_PetDailyCancel"
CONFIRM = "OCR_PetDailyConfirm"
EXIT_PROMPT = "OCR_PetDailyExitPrompt"

# 大厅右上角四格快捷菜单按钮（1920×1080）
QUICK_MENU_BTN = (1860, 52)
# 宠物小屋右侧宠物列表卡片坐标（从上到下依次点选查找未满好感度的宠物）
PET_CARD_POINTS = (
    (1680, 415),
    (1680, 515),
    (1680, 600),
    (1680, 685),
    (1680, 770),
    (1680, 855),
)

_ZERO_COUNT_RE = re.compile(r"(剩余\s*[0０]|[0０]\s*[/／次）)])")
_PAID_TEXT_RE = re.compile(r"(领养券|天空石|宠物玩具|消耗|购买)")


def _safe_find_and_click(context: Context, node_name: str, image) -> bool:
    if context.tasker.stopping:
        return False
    return _find_and_click(context, node_name, image)


def _safe_click(context: Context, x: int, y: int) -> bool:
    if context.tasker.stopping:
        return False
    context.tasker.controller.post_click(x, y).wait()
    return True


def _find_match(context: Context, node_name: str, image) -> tuple[tuple[int, int, int, int], str] | None:
    result = context.run_recognition(node_name, image)
    if result and result.hit and result.box is not None:
        text = str(getattr(result.best_result, "text", "") or "").strip()
        return tuple(result.box), text
    return None


@AgentServer.custom_action("pet_daily_core")
class PetDailyCore(CustomAction):
    def __init__(self):
        super().__init__()
        self._last_net_check = 0.0

    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        options = _parse_param(argv.custom_action_param)
        self._last_net_check = 0.0
        if context.tasker.stopping:
            return False

        try:
            return self._run_daily(context, options)
        except _NetRecoveryFailed:
            if not context.tasker.stopping:
                print("[PetDaily] 网络恢复失败，宠物日常中止")
            return False

    def _run_daily(self, context: Context, options: dict) -> bool:
        want_gift = options.get("claim_lobby_gift", True) is True
        want_adopt = options.get("free_adopt", True) is True
        want_interact = options.get("pet_interact", True) is True

        complete = True

        if want_gift and not context.tasker.stopping:
            ok, msg = self._claim_lobby_gift(context)
            print(f"[PetDaily] 大厅礼物：{msg}")
            if not ok:
                complete = False

        if complete and want_adopt and not context.tasker.stopping:
            if not self._enter_house(context, target_page=ADOPT_PAGE):
                print("[PetDaily] 未能确认进入宠物小屋")
                complete = False
            else:
                ok, msg = self._do_free_adopt(context)
                print(f"[PetDaily] 免费领养：{msg}")
                if not ok:
                    complete = False
                elif want_interact and not self._return_to(context, allow_house=True):
                    print("[PetDaily] 领养后未能回到宠物小屋")
                    complete = False

        if complete and want_interact and not context.tasker.stopping:
            if not self._enter_house(context, target_page=CARE_MODAL):
                print("[PetDaily] 未能确认进入宠物小屋")
                complete = False
            else:
                ok, msg = self._do_stigma_care(context)
                print(f"[PetDaily] 好感度照顾：{msg}")
                if not ok:
                    complete = False

        if context.tasker.stopping:
            return False
        home = self._return_to(context)
        if not home and not context.tasker.stopping:
            print("[PetDaily] 未能确认返回大厅")
        return complete and home and not context.tasker.stopping

    def _capture(self, context: Context, *, check_network: bool = False):
        image = _screencap(context)
        if image is None:
            return None
        now = time.monotonic()
        if check_network or (now - self._last_net_check >= 3.0):
            self._last_net_check = now
            network = _recover_network(context, image)
            if network == NET_FAILED:
                raise _NetRecoveryFailed()
            return image if network == NET_OK else None
        return image

    def _check_network_on_miss(self, context: Context, image) -> bool:
        """当前帧未命中预期业务界面时，立即补充一次网络弹窗恢复检测。"""
        now = time.monotonic()
        if now - self._last_net_check < 1.2:
            return False
        self._last_net_check = now
        network = _recover_network(context, image)
        if network == NET_FAILED:
            raise _NetRecoveryFailed()
        return network != NET_OK

    @staticmethod
    def _in_house(context: Context, image) -> bool:
        return (
            _check_visible(context, HOUSE, image)
            and not _check_visible(context, ADOPT_PAGE, image)
            and not _check_visible(context, CARE_MODAL, image)
            and not _check_visible(context, PET_DETAIL, image)
        )

    @staticmethod
    def _on_subpage(context: Context, image) -> bool:
        return (
            _check_visible(context, ADOPT_PAGE, image)
            or _check_visible(context, PET_DETAIL, image)
            or _check_visible(context, CARE_MODAL, image)
            or _check_visible(context, FULL, image)
            or _check_visible(context, COST, image)
        )

    def _open_quick_menu(self, context: Context) -> bool:
        deadline = time.monotonic() + 6.0
        tapped = False
        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return False
            image = self._capture(context)
            if image is None:
                time.sleep(0.25)
                continue
            if _check_visible(context, MENU_ENTRY, image):
                return True
            if self._in_house(context, image) or self._on_subpage(context, image):
                return False
            if not tapped and _check_visible(context, HOME, image):
                tapped = _safe_click(context, *QUICK_MENU_BTN)
                time.sleep(0.55)
                continue
            self._check_network_on_miss(context, image)
            time.sleep(0.25)
        return False

    def _claim_lobby_gift(self, context: Context) -> tuple[bool, str]:
        image = self._capture(context)
        if image is not None and (self._in_house(context, image) or self._on_subpage(context, image)):
            return True, "当前已在宠物小屋内，跳过大厅礼物检查"

        if not self._open_quick_menu(context):
            return True, "未打开快捷菜单，跳过大厅礼物检查"

        # 快捷菜单已展开，检测 2 帧礼物气泡即可（无气泡立即放行）
        for attempt in range(2):
            if context.tasker.stopping:
                return False, "已停止"
            image = self._capture(context)
            if image is not None and _safe_find_and_click(context, MENU_GIFT_BUBBLE, image):
                time.sleep(1.0)
                return True, "已点击快捷菜单宠物礼物气泡领取"
            if attempt == 0:
                time.sleep(0.2)
        return True, "当前无待领大厅宠物礼物，跳过"

    def _enter_house(self, context: Context, *, target_page: str | None = None) -> bool:
        deadline = time.monotonic() + 9.0
        clicked_menu_open = False
        clicked_house = False
        next_back = 0.0

        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return False
            image = self._capture(context)
            if image is None:
                time.sleep(0.25)
                continue

            if target_page and _check_visible(context, target_page, image):
                return True
            if self._in_house(context, image):
                return True
            if _check_visible(context, MENU_ENTRY, image):
                if not clicked_house:
                    box = _find_box(context, MENU_ENTRY, image)
                    if box is not None and not context.tasker.stopping:
                        action = context.run_action("PetDailyClickMenuIcon", box)
                        clicked_house = action is not None and action.success
                        time.sleep(0.75)
                        continue
            elif _check_visible(context, COST, image):
                _safe_find_and_click(context, CANCEL, image)
                time.sleep(0.25)
                continue
            elif self._on_subpage(context, image) and time.monotonic() >= next_back:
                if context.tasker.stopping:
                    return False
                context.tasker.controller.post_click_key(KEY_BACK).wait()
                next_back = time.monotonic() + 1.1
            elif not clicked_menu_open and _check_visible(context, HOME, image):
                clicked_menu_open = _safe_click(context, *QUICK_MENU_BTN)
                time.sleep(0.55)
                continue
            else:
                self._check_network_on_miss(context, image)
            time.sleep(0.25)
        return False

    def _do_free_adopt(self, context: Context) -> tuple[bool, str]:
        deadline = time.monotonic() + 7.0
        entered = False
        seen_page = False
        missed_free_frames = 0

        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return False, "已停止"
            image = self._capture(context)
            if image is None:
                time.sleep(0.25)
                continue

            if _check_visible(context, ADOPT_PAGE, image):
                seen_page = True
                if _check_visible(context, FULL, image):
                    return self._dismiss_full(context, image)
                if _check_visible(context, ADOPT_USED, image):
                    return True, "今日免费领养次数已用尽，跳过"
                free_match = _find_match(context, FREE_ADOPT, image)
                if free_match is not None:
                    free_box, free_text = free_match
                    if (
                        "免费" not in free_text
                        or _ZERO_COUNT_RE.search(free_text)
                        or _PAID_TEXT_RE.search(free_text)
                    ):
                        return True, "未确认可用的免费领养按钮文案，跳过"
                    if context.tasker.stopping:
                        return False, "已停止"
                    _click_box(context, free_box)
                    return self._finish_adopt(context)
                missed_free_frames += 1
                if missed_free_frames >= 2 and not _check_visible(context, FREE_ADOPT_BUBBLE, image):
                    return True, "未识别到「免费」领养标识，跳过"
            elif _check_visible(context, COST, image):
                _safe_find_and_click(context, CANCEL, image)
                return True, "检测到消耗提示，跳过"
            elif _check_visible(context, FULL, image):
                return self._dismiss_full(context, image)
            elif not entered and not seen_page and self._in_house(context, image):
                entered = _safe_find_and_click(context, ADOPT_ENTRY, image)
                time.sleep(0.65)
                continue
            else:
                self._check_network_on_miss(context, image)
            time.sleep(0.25)

        if seen_page:
            return True, "未识别到可用的免费领养选项，跳过"
        return False, "未能确认领养宠物界面"

    def _finish_adopt(self, context: Context) -> tuple[bool, str]:
        deadline = time.monotonic() + 18.0
        saw_left_adopt_page = False
        time.sleep(0.7)

        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return False, "已停止"
            image = self._capture(context)
            if image is None:
                time.sleep(0.25)
                continue
            if _check_visible(context, COST, image):
                _safe_find_and_click(context, CANCEL, image)
                return True, "检测到消耗提示，已取消"
            if _check_visible(context, FULL, image):
                return self._dismiss_full(context, image)

            if _check_visible(context, ADOPT_PAGE, image):
                if saw_left_adopt_page:
                    return True, "免费领养完成"
                if _check_visible(context, ADOPT_USED, image) or not _check_visible(context, FREE_ADOPT, image):
                    return True, "免费领养完成"
            else:
                saw_left_adopt_page = True
                if _safe_find_and_click(context, CLOSE, image):
                    time.sleep(0.5)
                    continue
                if _safe_find_and_click(context, CONFIRM, image):
                    time.sleep(0.5)
                    continue
                if _check_visible(context, ADOPT_RESULT, image):
                    _safe_click(context, 960, 1020)
                    time.sleep(0.5)
                    continue
                if time.monotonic() > deadline - 13.5:
                    _safe_click(context, 960, 1035)
                    time.sleep(0.5)
                    continue
            time.sleep(0.3)
        return saw_left_adopt_page, "免费领养流程已结束" if saw_left_adopt_page else "未能确认免费领养结果"

    def _do_stigma_care(self, context: Context) -> tuple[bool, str]:
        # 1. 若已在照顾弹窗，直接进入确认；否则从宠物小屋点选未满好感度的宠物
        image = self._capture(context)
        if image is None or not _check_visible(context, CARE_MODAL, image):
            opened_modal = False
            for idx, (px, py) in enumerate(PET_CARD_POINTS):
                if context.tasker.stopping:
                    return False, "已停止"
                _safe_click(context, px, py)
                time.sleep(0.45 if idx > 0 else 0.7)
                img = self._capture(context)
                if img is None:
                    continue
                if not _check_visible(context, PET_DETAIL, img):
                    continue
                if _check_visible(context, AFFINITY_MAX, img):
                    continue
                if _safe_find_and_click(context, CARE_ENTRY, img):
                    time.sleep(0.65)
                    check_img = self._capture(context)
                    if check_img is not None and _check_visible(context, CARE_MODAL, check_img):
                        opened_modal = True
                        break
                    if idx >= 1:
                        break
            if not opened_modal:
                return True, "未找到可照顾的未满好感宠物或今日已照顾，跳过"

        # 2. 在「照顾宠物」弹窗严格校验 50 雌蕊圣叶（优先校验 50 消耗数字，快速拦截宠物玩具）
        deadline = time.monotonic() + 7.0
        clicked_care = False
        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return False, "已停止"
            image = self._capture(context)
            if image is None:
                time.sleep(0.25)
                continue

            if not _check_visible(context, CARE_MODAL, image):
                if clicked_care:
                    return True, "已完成每日 50 雌蕊圣叶照顾"
                return True, "照顾宠物弹窗已关闭，跳过"

            if not clicked_care:
                if (
                    _check_visible(context, CARE_STIGMA_COST, image)
                    and _check_visible(context, CARE_STIGMA, image)
                    and _check_visible(context, CARE_ONCE_HINT, image)
                ):
                    if _check_visible(context, CARE_USED, image):
                        _safe_find_and_click(context, CANCEL, image)
                        time.sleep(0.3)
                        return True, "今日雌蕊圣叶照顾次数已用尽，跳过"
                    if _safe_find_and_click(context, CARE_CONFIRM, image):
                        clicked_care = True
                        time.sleep(0.8)
                        continue
                else:
                    _safe_find_and_click(context, CANCEL, image)
                    time.sleep(0.3)
                    return True, "未确认 50 雌蕊圣叶照顾选项，已取消并跳过"
            else:
                if _check_visible(context, COST, image):
                    _safe_find_and_click(context, CANCEL, image)
                    return True, "检测到异常消耗提示，已取消"
                if time.monotonic() > deadline - 3.5:
                    _safe_find_and_click(context, CANCEL, image)
                    time.sleep(0.3)
                    return True, "点击照顾后弹窗未关闭（可能今日已照顾），已取消"
            time.sleep(0.25)

        return True, "好感度照顾已结束"

    @staticmethod
    def _dismiss_full(context: Context, image) -> tuple[bool, str]:
        if _check_visible(context, COST, image):
            _safe_find_and_click(context, CANCEL, image)
            time.sleep(0.3)
            return True, "检测到消耗提示，跳过"
        if not _safe_find_and_click(context, CLOSE, image):
            if not _safe_find_and_click(context, CANCEL, image):
                _safe_find_and_click(context, CONFIRM, image)
        time.sleep(0.3)
        return True, "宠物空间不足，跳过"

    def _return_to(self, context: Context, *, allow_house: bool = False) -> bool:
        presses = 0
        now = time.monotonic()
        next_press = now + 0.25
        next_cancel = 0.0
        deadline = now + 18.0
        saw_exit_prompt = False

        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return False
            image = self._capture(context)
            if image is None:
                time.sleep(0.25)
                continue

            if presses > 0 and _check_visible(context, EXIT_PROMPT, image):
                saw_exit_prompt = True
                if time.monotonic() >= next_cancel and _safe_find_and_click(context, CANCEL, image):
                    next_cancel = time.monotonic() + 1.0
                    next_press = time.monotonic() + 2.0
            elif _check_visible(context, MENU_ENTRY, image):
                if time.monotonic() >= next_press:
                    if context.tasker.stopping:
                        return False
                    context.tasker.controller.post_click_key(KEY_BACK).wait()
                    presses += 1
                    next_press = time.monotonic() + 1.0
            elif _check_visible(context, HOME, image):
                return True
            elif (
                allow_house
                and self._in_house(context, image)
                and not _check_visible(context, FULL, image)
                and not _check_visible(context, COST, image)
            ):
                return True
            elif not saw_exit_prompt and presses < 7 and time.monotonic() >= next_press:
                if context.tasker.stopping:
                    return False
                context.tasker.controller.post_click_key(KEY_BACK).wait()
                presses += 1
                next_press = time.monotonic() + 1.15
            else:
                self._check_network_on_miss(context, image)
            time.sleep(0.25)
        return False
