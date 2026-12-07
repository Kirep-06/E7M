import re
import time

import cv2
from maa.agent.agent_server import AgentServer
from maa.context import Context
from maa.custom_action import CustomAction

from agent_common import (
    KEY_BACK,
    _ControllerActionFailed,
    _dismiss_daily_reward,
    _dispatch_point,
    _parse_param,
    _sent,
    safe_return_home,
)
from network_recovery import _NeedReenterHome, _NetGuard, _NetRecoveryFailed
from weak_net import ActionOutcome, FrameSession, OperationStatus, PendingOperation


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
QUICK_MENU_BOX = (1848, 40, 24, 24)
_ENTRY_COOLDOWN = 0.8
_CLOSE_COOLDOWN = 0.5
_BACK_COOLDOWN = 0.65
_POLL_INTERVAL = 0.12
_NET_MISS_THRESHOLD = 1.2
_CLICK_LIMIT = 3
_ADOPT_RESULT_RE = r"宠物领养结果|领养结果|领养成功|获得(了)?(新)?宠物"
# 宠物小屋右侧宠物列表卡片坐标（从上到下依次点选查找未满好感度的宠物）
PET_CARD_POINTS = (
    (1680, 415),
    (1680, 515),
    (1680, 600),
    (1680, 685),
    (1680, 770),
    (1680, 855),
)

_FREE_ADOPT_RE = re.compile(r"免费(?:\s*领养)?(?:\s*[（(]?\s*(?:剩余\s*)?[1-9１-９]\d*(?:\s*[/／]\s*\d+)?\s*次?\s*[）)]?)?")
_PAID_TEXT_RE = re.compile(r"(领养券|天空石|宠物玩具|消耗|购买)")


class _PaidOption(RuntimeError):
    pass


def _find_patch(image, box, patch, margin):
    x, y, w, h = box
    left, top = max(0, x - margin), max(0, y - margin)
    region = image[top:y + h + margin, left:x + w + margin]
    ph, pw = patch.shape[:2]
    if not ph or not pw or region.shape[0] < ph or region.shape[1] < pw:
        return None
    scores = cv2.matchTemplate(region, patch, cv2.TM_SQDIFF_NORMED)
    score, _, (dx, dy), _ = cv2.minMaxLoc(scores)
    if score <= 0.08:
        return left + dx, top + dy, pw, ph
    return None


@AgentServer.custom_action("pet_daily_core")
class PetDailyCore(CustomAction):
    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        return _PetDailyRun(context).run(_parse_param(argv.custom_action_param))


class _PetDailyRun:
    def __init__(self, context):
        self.screen = FrameSession(context, _ControllerActionFailed)
        self.net_guard = _NetGuard(min_interval=2.5)
        self.pending = None
        self._handover_frame = None

    def run(self, options):
        context = self.screen.context
        succeeded = controller_failed = False
        try:
            succeeded = self._run_daily(context, options)
            return succeeded
        except (_ControllerActionFailed, _NeedReenterHome, _NetRecoveryFailed, _PaidOption) as exc:
            controller_failed = isinstance(exc, _ControllerActionFailed)
            print(f"[PetDaily] 宠物日常中止：{exc}")
            return False
        finally:
            if self.pending is not None:
                print(self.pending.log())
            if not succeeded and not controller_failed and not context.tasker.stopping:
                safe_return_home(context)

    def _send_free(self, frame, box, target, reverify):
        if self._pending_disconnect(frame):
            raise _NetRecoveryFailed("免费确认前出现断线提示")
        outcome = self.screen.dispatch_box(frame, box, reverify=reverify)
        if outcome is ActionOutcome.DEFERRED:
            return False
        self.pending = PendingOperation(
            target, target=tuple(box), currency="免费次数", quantity=1, phase="等待画面核对",
        )
        return True

    def _free_adopt_result(self, frame):
        result = self.screen.recognize(frame, FREE_ADOPT)
        if result and result.hit and result.box is not None:
            label = str(getattr(result.best_result, "text", "") or "").strip()
            if (_FREE_ADOPT_RE.fullmatch(label)
                    and not self._text_result(frame, FREE_ADOPT, _PAID_TEXT_RE.pattern)):
                return result

    def _care_has_cost(self, frame):
        return (
            self.screen.visible(frame, CARE_STIGMA_COST)
            or self._text_result(
                frame,
                CARE_STIGMA_COST,
                r"^\s*(?:[1-9]|１|２|３|４|５|６|７|８|９)(?:[0-9]|０|１|２|３|４|５|６|７|８|９)*\s*$",
            )
            or self._text_result(frame, CARE_CONFIRM, r"天空石|宠物玩具|雌蕊圣叶|消耗|购买")
        )

    def _care_free_result(self, frame):
        return self._text_result(frame, CARE_CONFIRM, r"^(免费|免费\s*照顾|照顾\s*(?:（|\()?免费(?:）|\))?)$")

    def _recheck_free(self, frame, *, care):
        if (self.screen.visible(frame, COST) or self._pending_disconnect(frame)
                or self.screen.visible(frame, FULL)
                or self._text_result(frame, COST, r"天空石|领养券|宠物玩具|雌蕊圣叶|消耗|付费")):
            return None
        if care:
            if (not self.screen.visible(frame, CARE_MODAL) or self.screen.visible(frame, CARE_USED)
                    or self._care_has_cost(frame)):
                return None
            result = self._care_free_result(frame)
        else:
            if (not self.screen.visible(frame, ADOPT_PAGE) or self.screen.visible(frame, ADOPT_USED)
                    or self.screen.visible(frame, CARE_MODAL)):
                return None
            result = self._free_adopt_result(frame)
        return result.box if result else None

    def _dispatch_entry(self, frame, source, node):
        def recheck(fresh):
            if (self.screen.visible(fresh, COST) or self._pending_disconnect(fresh)
                    or self.screen.visible(fresh, FULL) or self.screen.visible(fresh, CARE_MODAL)
                    or not self.screen.visible(fresh, source)
                    or (node == CARE_ENTRY and self.screen.visible(fresh, AFFINITY_MAX))):
                return None
            result = self.screen.recognize(fresh, node)
            return result.box if result and result.hit else None

        result = self.screen.recognize(frame, node)
        if not result or not result.hit or result.box is None:
            return False
        return self.screen.dispatch_box(frame, result.box, reverify=recheck) is not ActionOutcome.DEFERRED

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

    def _capture(self, *, check_cost: bool = True):
        frame = self.screen.capture()
        if not self.screen.is_current(frame):
            return None
        if check_cost and self.screen.visible(frame, COST):
            raise _PaidOption("检测到付费提示，保留现场")
        return frame

    def _take_handover(self, *, check_cost: bool = False):
        frame = self._handover_frame
        self._handover_frame = None
        if not self.screen.is_fresh(frame):
            return None
        if check_cost and self.screen.visible(frame, COST):
            raise _PaidOption("检测到付费提示，保留现场")
        return frame

    def _check_network_on_miss(self, frame, miss_since: float | None = None):
        if self.pending is not None:
            return False
        if miss_since is not None and time.monotonic() - miss_since < _NET_MISS_THRESHOLD:
            return False
        return self.screen.recover(frame, self.net_guard.check_or_raise)

    def _in_house(self, frame) -> bool:
        return self.screen.visible(frame, HOUSE) and not self._on_subpage(frame)

    def _on_subpage(self, frame) -> bool:
        return any(self.screen.visible(frame, node) for node in (ADOPT_PAGE, PET_DETAIL, CARE_MODAL, FULL))

    def _tap_quick_menu(self, frame, icon):
        first_tap = icon is None
        if icon is None:
            x, y, w, h = QUICK_MENU_BOX
            icon = frame.image[y:y + h, x:x + w].copy()
            box = (*QUICK_MENU_BTN, 0, 0)
        elif self.screen.visible(frame, "OCR_DailyHomeOverlay"):
            return None
        else:
            box = _find_patch(frame.image, QUICK_MENU_BOX, icon, margin=10)
        if box is None:
            return None

        def reverify(check):
            if (self.screen.visible(check, HOME) and not self.screen.visible(check, MENU_ENTRY)
                    and not self.screen.visible(check, "OCR_DailyHomeOverlay")):
                return box if first_tap else _find_patch(check.image, QUICK_MENU_BOX, icon, margin=10)

        return icon if _sent(self.screen.dispatch_box(frame, box, reverify=reverify)) else None

    def _open_quick_menu(self, context: Context):
        now = time.monotonic()
        deadline = now + 6.0
        miss_since = now
        icon = None
        clicks = 0
        next_tap = 0.0
        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return None
            image = self._capture(check_cost=False)
            if image is None:
                time.sleep(_POLL_INTERVAL)
                continue
            if self.screen.visible(image, MENU_ENTRY):
                self.net_guard.mark_progress()
                return image
            if clicks == 0:
                if self.screen.visible(image, HOME):
                    matched_icon = self._tap_quick_menu(image, icon)
                    if matched_icon is not None:
                        icon = matched_icon
                        clicks += 1
                        now = time.monotonic()
                        next_tap = now + _ENTRY_COOLDOWN
                        miss_since = now
                        time.sleep(_POLL_INTERVAL)
                        continue
                elif self._in_house(image) or self._on_subpage(image):
                    self._handover_frame = image
                    return None
            elif clicks < _CLICK_LIMIT and image.captured_at >= next_tap and self.screen.visible(image, HOME):
                matched_icon = self._tap_quick_menu(image, icon)
                if matched_icon is not None:
                    icon = matched_icon
                    clicks += 1
                    now = time.monotonic()
                    next_tap = now + _ENTRY_COOLDOWN
                    miss_since = now
                    time.sleep(_POLL_INTERVAL)
                    continue
            if self._check_network_on_miss(image, miss_since):
                miss_since = time.monotonic()
            time.sleep(_POLL_INTERVAL)
        return None

    def _claim_lobby_gift(self, context: Context) -> tuple[bool, str]:
        frame = self._open_quick_menu(context)
        if context.tasker.stopping:
            return False, "已停止"
        if frame is None:
            return True, "未打开快捷菜单，跳过大厅礼物检查"

        if _sent(self.screen.dispatch_node(frame, MENU_GIFT_BUBBLE, allowed=lambda check: self.screen.visible(check, MENU_ENTRY))):
            return self._finish_lobby_gift(context)
        # 礼物气泡可能比快捷菜单文字晚出现。
        time.sleep(_POLL_INTERVAL)
        if context.tasker.stopping:
            return False, "已停止"
        frame = self._capture(check_cost=False)
        if frame is not None and self.screen.visible(frame, MENU_ENTRY):
            if _sent(self.screen.dispatch_node(frame, MENU_GIFT_BUBBLE, allowed=lambda check: self.screen.visible(check, MENU_ENTRY))):
                return self._finish_lobby_gift(context)
            self._handover_frame = frame
        return True, "当前无待领大厅宠物礼物，跳过"

    def _finish_lobby_gift(self, context: Context) -> tuple[bool, str]:
        miss_since = time.monotonic()
        deadline = miss_since + 4.5
        claim_clicked = False
        reward_dismissed = False
        previous_page = None
        while time.monotonic() < deadline and not context.tasker.stopping:
            frame = self._capture(check_cost=False)
            if frame is None:
                time.sleep(_POLL_INTERVAL)
                continue
            page = None
            if self.screen.visible(frame, "OCR_DailyPetGift"):
                if not claim_clicked:
                    claim_clicked = _sent(self.screen.dispatch_node(
                        frame, "OCR_DailyPetClaim", allowed=lambda check: self.screen.visible(check, "OCR_DailyPetGift"),
                    ))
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
                            self._handover_frame = frame
                            return True, "已确认大厅宠物礼物领取"
                        miss_since = time.monotonic()
                    elif self._check_network_on_miss(frame, miss_since):
                        miss_since = time.monotonic()
            previous_page = page
            time.sleep(_POLL_INTERVAL)
        return False, "已停止" if context.tasker.stopping else "未能确认大厅宠物礼物领取并返回"

    def _enter_house(self, context: Context, *, target_page: str | None = None) -> bool:
        now = time.monotonic()
        deadline = now + 9.0
        miss_since = now
        icon = None
        menu_clicks = house_clicks = 0
        next_menu = next_house = 0.0
        next_back = 0.0

        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return False
            image = self._take_handover(check_cost=False)
            if image is None:
                image = self._capture(check_cost=False)
            if image is None:
                time.sleep(_POLL_INTERVAL)
                continue

            if target_page and self.screen.visible(image, target_page):
                self._handover_frame = image
                return True
            if self._in_house(image):
                self._handover_frame = image
                return True
            menu_entry = self.screen.recognize(image, MENU_ENTRY)
            if menu_entry and menu_entry.hit:
                if (house_clicks < _CLICK_LIMIT and image.captured_at >= next_house
                        and menu_entry.box is not None and (not house_clicks or not self._on_subpage(image))):
                    def reverify(check):
                        if not (self._in_house(check) or self._on_subpage(check)):
                            entry = self.screen.recognize(check, MENU_ENTRY)
                            if entry and entry.hit:
                                return entry.box

                    if _sent(self.screen.dispatch_box(image, menu_entry.box, reverify=reverify, dy=-40)):
                        house_clicks += 1
                        now = self.screen.clock()
                        next_house = now + _ENTRY_COOLDOWN
                        miss_since = now
                    time.sleep(_POLL_INTERVAL)
                    continue
            elif self._on_subpage(image) and image.captured_at >= next_back:
                if context.tasker.stopping:
                    return False
                if _sent(self.screen.dispatch_key(
                    image, "post_click_key", KEY_BACK, reverify=lambda check: self._on_subpage(check)
                    and not self.screen.visible(check, EXIT_PROMPT)
                    and not (target_page and self.screen.visible(check, target_page)),
                )):
                    now = self.screen.clock()
                    next_back = now + _BACK_COOLDOWN
                    miss_since = now
            elif (not house_clicks and menu_clicks < _CLICK_LIMIT and image.captured_at >= next_menu
                    and self.screen.visible(image, HOME)):
                matched_icon = self._tap_quick_menu(image, icon)
                if matched_icon is not None:
                    icon = matched_icon
                    menu_clicks += 1
                    now = time.monotonic()
                    next_menu = now + _ENTRY_COOLDOWN
                    miss_since = now
                    time.sleep(_POLL_INTERVAL)
                    continue
            elif self._check_network_on_miss(image, miss_since):
                miss_since = time.monotonic()
            time.sleep(_POLL_INTERVAL)
        return False

    def _do_free_adopt(self, context: Context) -> tuple[bool, str]:
        now = time.monotonic()
        deadline = now + 7.0
        miss_since = now
        entry_clicks = 0
        reached_page = False
        missed_free_frames = 0
        last_entry = float("-inf")
        while time.monotonic() < deadline and not context.tasker.stopping:
            frame = self._take_handover(check_cost=True)
            if frame is None:
                frame = self._capture(check_cost=True)
            if frame is None:
                missed_free_frames = 0
                time.sleep(_POLL_INTERVAL)
                continue
            if self.screen.visible(frame, FULL):
                return self._dismiss_full(frame)
            if self.screen.visible(frame, ADOPT_PAGE):
                self.net_guard.mark_progress()
                reached_page = True
                miss_since = time.monotonic()
                if self.screen.visible(frame, CARE_MODAL) or self._pending_disconnect(frame):
                    return False, "领养页被其他弹窗遮挡"
                if self.screen.visible(frame, ADOPT_USED):
                    return True, "今日免费领养次数已用尽，跳过"
                result = self._free_adopt_result(frame)
                if result:
                    missed_free_frames = 0
                    if (not self._text_result(frame, COST, r"天空石|领养券|宠物玩具|雌蕊圣叶|消耗|付费")
                            and self._send_free(frame, result.box, "免费领养",
                                                lambda fresh: self._recheck_free(fresh, care=False))):
                        return self._finish_adopt(context)
                else:
                    missed_free_frames += 1
                if missed_free_frames >= 2 and not self.screen.visible(frame, FREE_ADOPT_BUBBLE):
                    return True, "未识别到可用的免费领养按钮，跳过"
            else:
                missed_free_frames = 0
                if (not reached_page and entry_clicks < _CLICK_LIMIT
                        and frame.captured_at - last_entry >= _ENTRY_COOLDOWN
                        and self.screen.visible(frame, HOUSE)
                        and self._dispatch_entry(frame, HOUSE, ADOPT_ENTRY)):
                    entry_clicks += 1
                    last_entry = self.screen.clock()
                    miss_since = last_entry
                elif self._check_network_on_miss(frame, miss_since):
                    miss_since = time.monotonic()
            time.sleep(_POLL_INTERVAL)
        if context.tasker.stopping:
            return False, "已停止"
        return False, "未能确认免费领养选项" if reached_page else "未能进入宠物领养界面"

    def _finish_adopt(self, context: Context) -> tuple[bool, str]:
        deadline = time.monotonic() + 18.0
        result_seen = False
        result_box = None
        result_patch = None
        close_clicks = 0
        last_close = float("-inf")

        def can_close(check):
            return not self.screen.visible(check, COST) and self._text_result(check, ADOPT_RESULT, _ADOPT_RESULT_RE)

        while time.monotonic() < deadline and not context.tasker.stopping:
            if not result_seen:
                frame = self._capture()
                if self._pending_disconnect(frame) or self.screen.visible(frame, FULL):
                    break
                if self.screen.visible(frame, ADOPT_PAGE) and self.screen.visible(frame, ADOPT_USED):
                    self._confirm()
                    return True, "免费领养完成"
                result = self._text_result(frame, ADOPT_RESULT, _ADOPT_RESULT_RE)
                if result:
                    self._confirm()
                    result_seen = True
                    deadline = time.monotonic() + 3.0
                    if result.box is not None:
                        x, y, w, h = result.box
                        result_patch = frame.image[y:y + h, x:x + w].copy()
                        result_box = result.box
                    if _sent(self.screen.dispatch_node(frame, CLOSE, allowed=can_close)):
                        close_clicks = 1
                        last_close = self.screen.clock()
                        continue
            else:
                frame = self.screen.capture()
                if self.screen.is_current(frame):
                    if (result_patch is not None and result_patch.size
                            and _find_patch(frame.image, result_box, result_patch, margin=24) is None):
                        return True, "免费领养完成"
                    if frame.captured_at - last_close >= _CLOSE_COOLDOWN:
                        if self.screen.visible(frame, COST):
                            raise _PaidOption("检测到付费提示，保留现场")
                        if self._pending_disconnect(frame) or self.screen.visible(frame, FULL):
                            break
                        if not self._text_result(frame, ADOPT_RESULT, _ADOPT_RESULT_RE):
                            return True, "免费领养完成"
                        if close_clicks >= _CLICK_LIMIT:
                            break
                        if _sent(self.screen.dispatch_node(frame, CLOSE, allowed=can_close)):
                            close_clicks += 1
                            last_close = self.screen.clock()
                            continue
            time.sleep(_POLL_INTERVAL)
        if result_seen:
            return False, "免费领养已确认，未能关闭结果弹窗"
        return False, "未能确认免费领养结果"

    def _pending_disconnect(self, frame):
        return any(self.screen.visible(frame, node) for node in (
            "OCR_NetSystemErrorPopup", "OCR_NetInGameDisconnect", "OCR_NetTitleScreen",
        ))

    def _open_care(self, context):
        frame = self._take_handover(check_cost=True)
        if frame is None:
            frame = self._capture(check_cost=True)
        for point in PET_CARD_POINTS:
            if context.tasker.stopping or not self.screen.is_current(frame):
                return None
            if self.screen.visible(frame, CARE_MODAL):
                return frame
            if not (self._in_house(frame) or self.screen.visible(frame, PET_DETAIL)):
                return None
            if not _sent(_dispatch_point(self.screen, frame, point, lambda check: (
                not self.screen.visible(check, COST)
                and (self._in_house(check) or self.screen.visible(check, PET_DETAIL))
            ))):
                return None
            deadline = time.monotonic() + 1.2
            while time.monotonic() < deadline and not context.tasker.stopping:
                time.sleep(_POLL_INTERVAL)
                if context.tasker.stopping:
                    return None
                frame = self._capture(check_cost=True)
                if frame is not None and self.screen.visible(frame, PET_DETAIL):
                    break
            if frame is not None and self.screen.visible(frame, PET_DETAIL) and not self.screen.visible(frame, AFFINITY_MAX):
                if self._dispatch_entry(frame, PET_DETAIL, CARE_ENTRY):
                    last_care = self.screen.clock()
                    miss_since = last_care
                    deadline = last_care + _ENTRY_COOLDOWN + 2.0
                    care_clicks = 1
                    while time.monotonic() < deadline and not context.tasker.stopping:
                        frame = self._capture(check_cost=True)
                        if frame is None:
                            time.sleep(_POLL_INTERVAL)
                            continue
                        if self.screen.visible(frame, CARE_MODAL):
                            return frame
                        if (care_clicks < _CLICK_LIMIT and frame.captured_at - last_care >= _ENTRY_COOLDOWN
                                and self.screen.visible(frame, PET_DETAIL)
                                and not self.screen.visible(frame, AFFINITY_MAX)
                                and self._dispatch_entry(frame, PET_DETAIL, CARE_ENTRY)):
                            care_clicks += 1
                            last_care = self.screen.clock()
                            miss_since = last_care
                            continue
                        if self._check_network_on_miss(frame, miss_since):
                            miss_since = time.monotonic()
                        time.sleep(_POLL_INTERVAL)
                    return None
        return None

    def _do_free_care(self, context: Context) -> tuple[bool, str]:
        frame = self._open_care(context)
        if frame is None:
            return not context.tasker.stopping, "未找到可照顾的未满好感宠物，跳过"

        deadline = time.monotonic() + 4.0
        while time.monotonic() < deadline and not context.tasker.stopping:
            if frame is not None and self.screen.visible(frame, CARE_MODAL):
                if self._care_has_cost(frame):
                    raise _PaidOption("照顾弹窗显示消耗，保留现场")
                if self.screen.visible(frame, CARE_USED):
                    _sent(self.screen.dispatch_node(frame, CANCEL, allowed=lambda check: self.screen.visible(check, CARE_USED)))
                    return True, "今日照顾次数已用尽，跳过"
                free = self._care_free_result(frame)
                if free is not None and free.box is not None:
                    if self._send_free(frame, free.box, "免费照顾",
                                       lambda fresh: self._recheck_free(fresh, care=True)):
                        return self._finish_care(context)
                    return False, "当前画面无法复核免费照顾"
            time.sleep(_POLL_INTERVAL)
            frame = self._capture(check_cost=True)
        return False, "未能确认免费照顾按钮"

    def _finish_care(self, context):
        deadline = time.monotonic() + 7.0
        while time.monotonic() < deadline and not context.tasker.stopping:
            frame = self._capture(check_cost=True)
            if frame is None:
                time.sleep(_POLL_INTERVAL)
                continue
            if self._pending_disconnect(frame):
                break
            used = self.screen.visible(frame, CARE_MODAL) and self.screen.visible(frame, CARE_USED)
            if used or self._text_result(frame, ADOPT_RESULT, r"照顾成功|好感度(增加|提升)"):
                self._confirm()
                if used:
                    _sent(self.screen.dispatch_node(frame, CANCEL, allowed=lambda check: self.screen.visible(check, CARE_USED)))
                return True, "免费照顾完成"
            time.sleep(_POLL_INTERVAL)
        return False, "未能确认免费照顾结果"

    def _dismiss_full(self, frame) -> tuple[bool, str]:
        for node in (CLOSE, CANCEL, CONFIRM):
            if _sent(self.screen.dispatch_node(frame, node, allowed=lambda check: self.screen.visible(check, FULL))):
                break
            if not self.screen.is_current(frame):
                break
        return True, "宠物空间不足，跳过"

    def _return_to(self, context: Context, *, allow_house: bool = False) -> bool:
        presses = 0
        now = time.monotonic()
        next_press = now
        miss_since = now
        next_cancel = 0.0
        deadline = now + 18.0
        saw_exit_prompt = False

        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return False
            image = self._capture(check_cost=False)
            if image is None:
                time.sleep(_POLL_INTERVAL)
                continue

            if self.screen.visible(image, EXIT_PROMPT):
                saw_exit_prompt = True
                if image.captured_at >= next_cancel and _sent(self.screen.dispatch_node(
                    image, CANCEL, allowed=lambda check: self.screen.visible(check, EXIT_PROMPT),
                )):
                    now = self.screen.clock()
                    next_cancel = now + 1.0
                    next_press = now + 2.0
                    miss_since = now
                time.sleep(_POLL_INTERVAL)
                continue
            menu = self.screen.visible(image, MENU_ENTRY)
            if not menu and self.screen.visible(image, HOME):
                return True
            if not menu and allow_house and self._in_house(image):
                self._handover_frame = image
                return True
            if (menu or not saw_exit_prompt) and presses < 7 and image.captured_at >= next_press:
                def can_back(check):
                    if self.screen.visible(check, EXIT_PROMPT) or self.screen.visible(check, COST):
                        return False
                    if menu:
                        return self.screen.visible(check, MENU_ENTRY)
                    return not (self.screen.visible(check, HOME) or self.screen.visible(check, MENU_ENTRY)
                                or (allow_house and self._in_house(check)))

                if _sent(self.screen.dispatch_key(image, "post_click_key", KEY_BACK, reverify=can_back)):
                    presses += 1
                    now = self.screen.clock()
                    next_press = now + _BACK_COOLDOWN
                    miss_since = now
            elif self._check_network_on_miss(image, miss_since):
                miss_since = time.monotonic()
            time.sleep(_POLL_INTERVAL)
        return False
