import re
import time

from maa.agent.agent_server import AgentServer
from maa.context import Context
from maa.custom_action import CustomAction

from my_action import (
    KEY_BACK,
    _ControllerActionFailed,
    _NeedReenterHome,
    _NetGuard,
    _NetRecoveryFailed,
    _dismiss_daily_reward,
    _parse_param,
)
from weak_net import FrameSession, OperationStatus, PendingOperation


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


class _PaidOption(RuntimeError):
    pass


@AgentServer.custom_action("pet_daily_core")
class PetDailyCore(CustomAction):
    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        return _PetDailyRun(context).run(_parse_param(argv.custom_action_param))


class _PetDailyRun:
    def __init__(self, context):
        self.screen = FrameSession(context, _ControllerActionFailed)
        self.net_guard = _NetGuard(min_interval=2.5)
        self.pending = None

    def run(self, options):
        context = self.screen.context
        try:
            return self._run_daily(context, options)
        except (_ControllerActionFailed, _NeedReenterHome, _NetRecoveryFailed, _PaidOption) as exc:
            print(f"[PetDaily] 宠物日常中止：{exc}")
            return False
        finally:
            if self.pending is not None:
                print(self.pending.log())

    def _send_free(self, frame, box, target):
        if self._pending_disconnect(frame):
            raise _NetRecoveryFailed("免费确认前出现断线提示")
        self.pending = PendingOperation(target, target=tuple(box), currency="免费次数", quantity=1, phase="免费确认")
        self.screen.click_box(frame, box)
        self.pending.phase = "等待画面核对"

    def _confirm(self):
        self.pending.status = OperationStatus.CONFIRMED
        self.pending = None

    def _text_result(self, frame, node, expected):
        override = {node: {"recognition": {"type": "OCR", "param": {"expected": expected}}}}
        result = self.screen.recognize(frame, node, override)
        return result if result and result.hit else None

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
                ok, msg = self._do_free_care(context)
                print(f"[PetDaily] 好感度照顾：{msg}")
                if not ok:
                    complete = False

        if context.tasker.stopping or self.pending is not None:
            return False
        home = self._return_to(context)
        if not home and not context.tasker.stopping:
            print("[PetDaily] 未能确认返回大厅")
        return complete and home and not context.tasker.stopping

    def _capture(self):
        frame = self.screen.capture()
        if not self.screen.is_current(frame):
            return None
        if self.screen.visible(frame, COST):
            raise _PaidOption("检测到付费提示，保留现场")
        return frame

    def _check_network_on_miss(self, frame):
        if self.pending is None:
            return self.screen.recover(frame, self.net_guard.check_or_raise)
        return False

    def _in_house(self, frame) -> bool:
        return self.screen.visible(frame, HOUSE) and not self._on_subpage(frame)

    def _on_subpage(self, frame) -> bool:
        return any(self.screen.visible(frame, node) for node in (ADOPT_PAGE, PET_DETAIL, CARE_MODAL, FULL))

    def _open_quick_menu(self, context: Context):
        deadline = time.monotonic() + 6.0
        tapped = False
        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return None
            image = self._capture()
            if image is None:
                time.sleep(0.25)
                continue
            if self.screen.visible(image, MENU_ENTRY):
                return image
            if self._in_house(image) or self._on_subpage(image):
                return None
            if not tapped and self.screen.visible(image, HOME):
                self.screen.click_at(image, *QUICK_MENU_BTN)
                tapped = True
                continue
            self._check_network_on_miss(image)
            time.sleep(0.25)
        return None

    def _claim_lobby_gift(self, context: Context) -> tuple[bool, str]:
        frame = self._open_quick_menu(context)
        if context.tasker.stopping:
            return False, "已停止"
        if frame is None:
            return True, "未打开快捷菜单，跳过大厅礼物检查"

        if self.screen.click_node(frame, MENU_GIFT_BUBBLE):
            return self._finish_lobby_gift(context)
        # 礼物气泡可能比快捷菜单文字晚出现。
        time.sleep(0.15)
        if context.tasker.stopping:
            return False, "已停止"
        frame = self._capture()
        if self.screen.visible(frame, MENU_ENTRY) and self.screen.click_node(frame, MENU_GIFT_BUBBLE):
            return self._finish_lobby_gift(context)
        return True, "当前无待领大厅宠物礼物，跳过"

    def _finish_lobby_gift(self, context: Context) -> tuple[bool, str]:
        miss_since = time.monotonic()
        deadline = miss_since + 4.5
        claim_clicked = False
        reward_dismissed = False
        previous_page = None
        while time.monotonic() < deadline and not context.tasker.stopping:
            frame = self._capture()
            page = None
            if self.screen.visible(frame, "OCR_DailyPetGift"):
                if not claim_clicked:
                    claim_clicked = self.screen.click_node(frame, "OCR_DailyPetClaim")
                miss_since = time.monotonic()
            else:
                popup = _dismiss_daily_reward(self.screen, frame)
                if popup is not None:
                    reward_dismissed = reward_dismissed or popup
                    miss_since = time.monotonic()
                else:
                    if self.screen.visible(frame, MENU_ENTRY):
                        if not self.screen.visible(frame, MENU_GIFT_BUBBLE):
                            page = MENU_ENTRY
                    elif (claim_clicked or reward_dismissed) and self.screen.visible(frame, HOME):
                        page = HOME
                    if page is not None:
                        # 弹窗过渡时可能短暂露出背景，连续两帧确认后再进入小屋。
                        if page == previous_page:
                            return True, "已确认大厅宠物礼物领取"
                        miss_since = time.monotonic()
                    elif time.monotonic() - miss_since >= 1.2 and self._check_network_on_miss(frame):
                        miss_since = time.monotonic()
            previous_page = page
            time.sleep(0.15)
        return False, "已停止" if context.tasker.stopping else "未能确认大厅宠物礼物领取并返回"

    def _enter_house(self, context: Context, *, target_page: str | None = None) -> bool:
        deadline = time.monotonic() + 9.0
        clicked_menu_open = False
        clicked_house = False
        next_back = 0.0

        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return False
            image = self._capture()
            if image is None:
                time.sleep(0.25)
                continue

            if target_page and self.screen.visible(image, target_page):
                return True
            if self._in_house(image):
                return True
            menu_entry = self.screen.recognize(image, MENU_ENTRY)
            if menu_entry and menu_entry.hit:
                if not clicked_house and menu_entry.box is not None:
                    self.screen.click_box(image, menu_entry.box, dy=-40)
                    clicked_house = True
                    continue
            elif self._on_subpage(image) and time.monotonic() >= next_back:
                if context.tasker.stopping:
                    return False
                self.screen.key(image, "post_click_key", KEY_BACK)
                next_back = time.monotonic() + 1.1
            elif not clicked_menu_open and self.screen.visible(image, HOME):
                self.screen.click_at(image, *QUICK_MENU_BTN)
                clicked_menu_open = True
                continue
            else:
                self._check_network_on_miss(image)
            time.sleep(0.25)
        return False

    def _do_free_adopt(self, context: Context) -> tuple[bool, str]:
        deadline = time.monotonic() + 7.0
        entered = False
        missed_free_frames = 0
        while time.monotonic() < deadline and not context.tasker.stopping:
            frame = self._capture()
            if self.screen.visible(frame, FULL):
                return self._dismiss_full(frame)
            if self.screen.visible(frame, ADOPT_PAGE):
                if self.screen.visible(frame, ADOPT_USED):
                    return True, "今日免费领养次数已用尽，跳过"
                if self._text_result(frame, FREE_ADOPT, _PAID_TEXT_RE.pattern):
                    raise _PaidOption("领养按钮显示付费文案，保留现场")
                result = self.screen.recognize(frame, FREE_ADOPT)
                if result and result.hit and result.box is not None:
                    label = str(getattr(result.best_result, "text", "") or "").strip()
                    if _PAID_TEXT_RE.search(label):
                        raise _PaidOption("领养按钮显示付费文案，保留现场")
                    if "免费" in label and not _ZERO_COUNT_RE.search(label):
                        self._send_free(frame, result.box, "免费领养")
                        return self._finish_adopt(context)
                missed_free_frames += 1
                if missed_free_frames >= 2 and not self.screen.visible(frame, FREE_ADOPT_BUBBLE):
                    return True, "未识别到可用的免费领养按钮，跳过"
            elif not entered and self._in_house(frame):
                entered = self.screen.click_node(frame, ADOPT_ENTRY)
            elif self._check_network_on_miss(frame):
                entered = False
            time.sleep(0.25)
        return False, "未能确认免费领养选项"

    def _finish_adopt(self, context: Context) -> tuple[bool, str]:
        deadline = time.monotonic() + 18.0
        while time.monotonic() < deadline and not context.tasker.stopping:
            frame = self._capture()
            if self._pending_disconnect(frame) or self.screen.visible(frame, FULL):
                break
            if self.screen.visible(frame, ADOPT_PAGE) and self.screen.visible(frame, ADOPT_USED):
                self._confirm()
                return True, "免费领养完成"
            if self._text_result(frame, ADOPT_RESULT, r"宠物领养结果|领养结果|领养成功|获得(了)?(新)?宠物"):
                self._confirm()
                self.screen.click_node(frame, CLOSE)
                return True, "免费领养完成"
            time.sleep(0.25)
        return False, "未能确认免费领养结果"

    def _pending_disconnect(self, frame):
        return any(self.screen.visible(frame, node) for node in (
            "OCR_NetSystemErrorPopup", "OCR_NetInGameDisconnect", "OCR_NetTitleScreen",
        ))

    def _open_care(self, context):
        frame = self._capture()
        for point in PET_CARD_POINTS:
            if self.screen.visible(frame, CARE_MODAL):
                return frame
            if context.tasker.stopping or not self.screen.is_current(frame):
                return None
            if not (self._in_house(frame) or self.screen.visible(frame, PET_DETAIL)):
                return None
            self.screen.click_at(frame, *point)
            deadline = time.monotonic() + 1.2
            while time.monotonic() < deadline and not context.tasker.stopping:
                time.sleep(0.15)
                frame = self._capture()
                if self.screen.visible(frame, PET_DETAIL):
                    break
            if self.screen.visible(frame, PET_DETAIL) and not self.screen.visible(frame, AFFINITY_MAX):
                if self.screen.click_node(frame, CARE_ENTRY):
                    deadline = time.monotonic() + 3.0
                    while time.monotonic() < deadline and not context.tasker.stopping:
                        frame = self._capture()
                        if self.screen.visible(frame, CARE_MODAL):
                            return frame
                        self._check_network_on_miss(frame)
                        time.sleep(0.2)
                    return None
        return None

    def _do_free_care(self, context: Context) -> tuple[bool, str]:
        frame = self._open_care(context)
        if frame is None:
            return not context.tasker.stopping, "未找到可照顾的未满好感宠物，跳过"

        deadline = time.monotonic() + 4.0
        while time.monotonic() < deadline and not context.tasker.stopping:
            if self.screen.visible(frame, CARE_MODAL):
                if (
                    self.screen.visible(frame, CARE_STIGMA_COST)
                    or self._text_result(frame, CARE_STIGMA_COST, r"^\s*[1-9１-９][0-9０-９]*\s*$")
                    or self._text_result(frame, CARE_CONFIRM, r"天空石|宠物玩具|雌蕊圣叶|消耗|购买")
                ):
                    raise _PaidOption("照顾弹窗显示消耗，保留现场")
                if self.screen.visible(frame, CARE_USED):
                    self.screen.click_node(frame, CANCEL)
                    return True, "今日照顾次数已用尽，跳过"
                free = self._text_result(frame, CARE_CONFIRM, r"^(免费|免费\s*照顾|照顾\s*[（(]?免费[）)]?)$")
                if free is not None and free.box is not None:
                    self._send_free(frame, free.box, "免费照顾")
                    return self._finish_care(context)
            time.sleep(0.25)
            frame = self._capture()
        return False, "未能确认免费照顾按钮"

    def _finish_care(self, context):
        deadline = time.monotonic() + 7.0
        while time.monotonic() < deadline and not context.tasker.stopping:
            frame = self._capture()
            if self._pending_disconnect(frame):
                break
            used = self.screen.visible(frame, CARE_MODAL) and self.screen.visible(frame, CARE_USED)
            if used or self._text_result(frame, ADOPT_RESULT, r"照顾成功|好感度(增加|提升)"):
                self._confirm()
                if used:
                    self.screen.click_node(frame, CANCEL)
                return True, "免费照顾完成"
            time.sleep(0.25)
        return False, "未能确认免费照顾结果"

    def _dismiss_full(self, frame) -> tuple[bool, str]:
        for node in (CLOSE, CANCEL, CONFIRM):
            if self.screen.click_node(frame, node):
                break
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
            image = self._capture()
            if image is None:
                time.sleep(0.25)
                continue

            if presses > 0 and self.screen.visible(image, EXIT_PROMPT):
                saw_exit_prompt = True
                if time.monotonic() >= next_cancel and self.screen.click_node(image, CANCEL):
                    next_cancel = time.monotonic() + 1.0
                    next_press = time.monotonic() + 2.0
            elif self.screen.visible(image, MENU_ENTRY):
                if time.monotonic() >= next_press:
                    if context.tasker.stopping:
                        return False
                    self.screen.key(image, "post_click_key", KEY_BACK)
                    presses += 1
                    next_press = time.monotonic() + 1.0
            elif self.screen.visible(image, HOME):
                return True
            elif (
                allow_house
                and self._in_house(image)
                and not self.screen.visible(image, FULL)
                and not self.screen.visible(image, COST)
            ):
                return True
            elif not saw_exit_prompt and presses < 7 and time.monotonic() >= next_press:
                if context.tasker.stopping:
                    return False
                self.screen.key(image, "post_click_key", KEY_BACK)
                presses += 1
                next_press = time.monotonic() + 1.15
            else:
                self._check_network_on_miss(image)
            time.sleep(0.25)
        return False
