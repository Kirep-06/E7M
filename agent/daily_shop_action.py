import re
import time
from functools import cached_property

import cv2
from maa.agent.agent_server import AgentServer
from maa.context import Context
from maa.custom_action import CustomAction

from my_action import _ControllerActionFailed, _NeedReenterHome, _NetGuard, _NetRecoveryFailed, _parse_param
from weak_net import FrameSession, OperationStatus, PendingOperation


POLL_INTERVAL = 0.12
ENERGY = "40点行动力"
FLAG = "5面旗帜"
DAILY_FREE = "普琳每日免费商品"
SHOP_SECTIONS = (
    ("友情点", "商店", "一般", "General", "Friendship", (656, 28, 75, 45), (
        ("buy_daily_free", DAILY_FREE, 260, 1, 0),
        ("buy_friendship_energy", ENERGY, 626, 1, 100),
        ("buy_friendship_flag", FLAG, 626, 1, 100),
    )),
    ("征服点数", "交易所", "竞技场", "Arena", "Conquest", None, (
        ("buy_conquest_energy", ENERGY, 260, 3, 30),
    )),
)


def _clean(text):
    return re.sub(r"\s+", "", text).replace("／", "/")


def _has_positive_price(words):
    for word, _ in words:
        digits = word.replace(",", "").replace("，", "")
        if digits.isdecimal() and int(digits) > 0:
            return True
    return False


class _ShopFrame:
    def __init__(self, screen, frame):
        self.screen = screen
        self.frame = frame
        self.image = frame.image
        self._results = {}

    def _recognize(self, node, roi=None):
        key = (node, roi)
        if key not in self._results:
            override = {}
            if roi is not None:
                override[node] = {"recognition": {"type": "OCR", "param": {"roi": roi}}}
            self._results[key] = self.screen.recognize(self.frame, node, override)
        return self._results[key]

    def visible(self, node):
        result = self._recognize(node)
        return result is not None and result.hit

    def box(self, node):
        result = self._recognize(node)
        return result.box if result and result.hit else None

    def words(self, name, roi=None):
        result = self._recognize(f"OCR_DailyShop{name}", roi)
        return [(_clean(match.text), match.box) for match in result.filtered_results] if result and result.hit else []

    def word_box(self, name, text, roi=None):
        boxes = [box for word, box in self.words(name, roi) if word == text]
        return boxes[0] if len(boxes) == 1 else None

    def number(self, name, roi):
        words = self.words(name, roi)
        return int(words[0][0].replace(",", "").replace("，", "")) if len(words) == 1 else None

    def balance(self, roi):
        if roi is not None:
            return self.number("Balance", roi)
        icon = self.box("Find_DailyShopConquestBalanceIcon")
        if icon is None:
            return None
        x = icon[0] + icon[2]
        # 余额紧邻币种图标，货币栏会随前面的币种余额宽度移动。
        words = self.words("Balance", (x - 3, 24, 115, 51))
        if len(words) != 1 or words[0][1][0] > x + 25:
            return None
        return int(words[0][0].replace(",", "").replace("，", ""))

    @cached_property
    def back(self):
        box = self.box("Find_DailyShopBack")
        if box is None:
            return None
        x, y, w, h = box
        # 购买窗背后也能匹配箭头形状，只接受未被遮罩的白色箭头。
        if (self.image[y : y + h, x : x + w].min(axis=2) >= 215).mean() >= 0.15:
            return box
        return None

    def active(self, tab):
        return self.back is not None and self.visible(f"Find_DailyShop{tab}Active")

    @cached_property
    def cancel(self):
        return self.word_box("Buttons", "取消")

    @cached_property
    def purchase_dialog(self):
        return self.word_box("DialogTitle", "购买商品") is not None

    @cached_property
    def network_popup(self):
        return self.visible("OCR_NetSystemErrorPopup") or self.visible("OCR_NetInGameDisconnect")

    def click(self, box):
        self.screen.click_box(self.frame, box)

    def list_image(self):
        return cv2.resize(self.image[220:970, 460:1900], (144, 75), interpolation=cv2.INTER_AREA)


def _frames(screen, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and not screen.context.tasker.stopping:
        frame = screen.capture()
        if screen.is_current(frame) and not screen.context.tasker.stopping:
            yield _ShopFrame(screen, frame)
        if screen.context.tasker.stopping:
            break
        time.sleep(POLL_INTERVAL)


def _card(frame, name, row, limit, *, price_limit, quota_only=False):
    title = frame.word_box("Item", name, (462, row - 24, 1458, 48))
    if title is None:
        # 售罄后商品排到列表末尾，可能从下一行移到上一行。
        row = 626 if row == 260 else 260
        title = frame.word_box("Item", name, (462, row - 24, 1458, 48))
        if title is None:
            return None
    x = title[0] + title[2] // 2
    if x - 83 < 455 or x + 104 > 1920:
        return None
    quota = frame.words("Quota", (x + 44, row + 24, min(87, 1920 - x - 44), 44))
    if len(quota) == 1 and quota[0][0] == f"0/{limit}":
        return 0, None, None
    if quota_only and len(quota) == 1:
        remaining, total = map(int, quota[0][0].split("/"))
        if total == limit and remaining <= limit:
            return remaining, None, None
    footer = frame.words("CardFooter", (x - 83, row + 210, min(222, 1920 - x + 83), 95))
    if quota_only:
        if any("售罄" in word or "售磬" in word or "后可购买" in word or word == "已购买" for word, _ in footer):
            return 0, None, None
        return None
    if any("不足" in word or "售" in word or "后可购买" in word or "上限" in word or word == "已购买"
           for word, _ in footer):
        return 0, None, None
    if len(quota) != 1:
        return None
    remaining, total = map(int, quota[0][0].split("/"))
    if total != limit or remaining > limit:
        return None
    if not any(word == "每日购买" for word, _ in footer):
        return None
    if price_limit == 0:
        buttons = [box for word, box in footer if word == "免费" and box[1] > row + 252]
        if remaining == limit == 1 and len(buttons) == 1 and not _has_positive_price(footer):
            return remaining, 0, buttons[0]
        return None
    prices = [(int(word), box) for word, box in footer if word.isdecimal() and box[1] > row + 252]
    if len(prices) == 1:
        price, box = prices[0]
        return remaining, price, box
    return None


@AgentServer.custom_action("daily_shop_core")
class DailyShopCore(CustomAction):
    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        return _DailyShopRun(context).run(_parse_param(argv.custom_action_param))


class _DailyShopRun:
    def __init__(self, context):
        self.screen = FrameSession(context, _ControllerActionFailed)
        self.net_guard = _NetGuard()
        self.pending = None

    def run(self, params):
        context = self.screen.context
        try:
            completed = self._shop(context, params)
            if self.pending is not None or context.tasker.stopping:
                return False
            home = self._back_to_home(context)
            if not home and not context.tasker.stopping:
                print("[DailyShop] 未能确认已返回大厅")
            return completed and home and not context.tasker.stopping
        except (_ControllerActionFailed, _NeedReenterHome, _NetRecoveryFailed) as exc:
            print(f"[DailyShop] 动作或网络恢复失败：{exc}")
            return False
        finally:
            if self.pending is not None:
                print(self.pending.log())

    def _recover(self, frame):
        if self.pending is not None:
            return False
        return self.screen.recover(frame.frame, self.net_guard.check_or_raise)

    def _shop(self, context, params):
        for label, section, tab_label, tab, currency, balance_roi, items in SHOP_SECTIONS:
            if context.tasker.stopping:
                return False
            selected = [item[1:] for item in items if params.get(item[0], True) is True]
            if not selected:
                continue
            frame = self._switch_section(context, section, tab_label, tab)
            if frame is None:
                print(f"[DailyShop] 未能进入{section}／{tab_label}")
                return False
            print(f"[DailyShop] {label} → {section}／{tab_label}")
            for name, row, limit, price_limit in selected:
                if context.tasker.stopping:
                    return False
                frame = self._buy_item(context, label, tab, currency, balance_roi, name, row, limit, price_limit, frame)
                if frame is None:
                    return False
        return True

    def _switch_section(self, context, section, tab_label, tab):
        section_clicked = False
        tab_clicked = False
        for frame in _frames(self.screen, 4.0):
            if frame.back is None:
                if self._recover(frame):
                    section_clicked = tab_clicked = False
                continue
            if frame.active(tab):
                return frame
            if not section_clicked:
                box = frame.word_box("Section", section)
                if box is not None and not context.tasker.stopping:
                    frame.click(box)
                    section_clicked = True
            elif not tab_clicked:
                box = frame.word_box("Tab", tab_label)
                if box is not None and not context.tasker.stopping:
                    frame.click(box)
                    tab_clicked = True
        return None

    def _find_card(self, frame, tab, name, row, limit, *, price_limit, quota_only=False, deadline=None):
        # 当前页找不到时向右查看售罄区，每次滑动保留前一屏的一列。
        context = self.screen.context
        if frame is not None and frame.active(tab) and not context.tasker.stopping:
            card = _card(frame, name, row, limit, price_limit=price_limit, quota_only=quota_only)
            if card is not None:
                return frame, card, 0
            timeout = 0.65 if deadline is None else min(0.65, deadline - time.monotonic())
            for current in _frames(self.screen, timeout):
                if not current.active(tab):
                    self._recover(current)
                    return None, None, 0
                frame = current
                card = _card(frame, name, row, limit, price_limit=price_limit, quota_only=quota_only)
                if card is not None:
                    return frame, card, 0
        for page in range(4):
            if context.tasker.stopping or (deadline is not None and time.monotonic() >= deadline):
                break
            if frame is not None and frame.active(tab):
                card = _card(frame, name, row, limit, price_limit=price_limit, quota_only=quota_only)
                if card is not None:
                    return frame, card, page
            if page == 3 or frame is None or not frame.active(tab):
                break
            timeout = 3.0 if deadline is None else min(3.0, deadline - time.monotonic())
            if timeout <= 0:
                break
            frame = self._scroll(frame, tab, timeout=timeout)
        return None, None, 0

    def _scroll(self, frame, tab, *, timeout=3.0, reverse=False):
        if self.screen.context.tasker.stopping:
            return None
        before = frame.list_image()
        start, end = (540, 1730) if reverse else (1730, 540)
        if not self.screen.swipe(frame.frame, start, 684, end, 684, 450):
            raise _ControllerActionFailed("商店滑动未确认发送成功")
        stable = None
        stable_since = None
        for current in _frames(self.screen, timeout):
            if not current.active(tab):
                stable = None
                if self._recover(current):
                    return None
                continue
            sample = current.list_image()
            if self._list_delta(before, sample) < 4.0:
                stable = None
                continue
            if stable is None or self._list_delta(stable, sample) > 1.0:
                stable = sample
                stable_since = current.frame.captured_at
            elif current.frame.captured_at - stable_since >= 0.36:
                return current
        return None

    @staticmethod
    def _list_delta(first, second):
        return float(cv2.absdiff(first, second).mean())

    def _rewind(self, frame, tab, pages):
        # 免费商品排到售罄区后，回到前面的商品列继续处理友情点商品。
        for _ in range(pages):
            if self.screen.context.tasker.stopping:
                return None
            frame = self._scroll(frame, tab, reverse=True)
            if frame is None:
                return None
        return frame

    def _buy_item(self, context, label, tab, currency, balance_roi, name, row, limit, price_limit, frame):
        current, card, pages = self._find_card(frame, tab, name, row, limit, price_limit=price_limit)
        if card is None or context.tasker.stopping:
            print(f"[DailyShop] {label}·{name}无法核对商品与每日次数")
            return None

        remaining, unit_price, box = card
        if remaining == 0:
            print(f"[DailyShop] {label}·{name}已售罄、达限或暂不可购")
            return self._rewind(current, tab, pages) if price_limit == 0 else current
        if price_limit == 0:
            if unit_price != 0:
                return None
            return self._claim_free(context, current, box, tab, name, row, limit, pages)
        balance = current.balance(balance_roi)
        if balance is None:
            for fresh in _frames(self.screen, 0.8):
                if not fresh.active(tab):
                    return None
                current = fresh
                balance = fresh.balance(balance_roi)
                if balance is not None:
                    card = _card(current, name, row, limit, price_limit=price_limit)
                    if card is None:
                        return None
                    remaining, unit_price, box = card
                    if remaining == 0:
                        return current
                    break
        if balance is None or not 0 < unit_price <= price_limit:
            print(f"[DailyShop] {label}·{name}跳过购买，无法核对余额或单价（余额={balance}，单价={unit_price}）")
            return current
        quantity = min(remaining, balance // unit_price)
        if quantity == 0:
            print(f"[DailyShop] {label}·{name}点数不足（余额 {balance}，单价 {unit_price}）")
            return current

        if context.tasker.stopping:
            return None
        current.click(box)
        result = self._confirm_purchase(context, currency, name, remaining, quantity, unit_price, balance)
        if result is None:
            print(f"[DailyShop] {label}·{name}购买确认失败")
            return None
        outcome = remaining - quantity if result else remaining
        expected_balance = balance - quantity * unit_price if result else None
        fresh = self._wait_for_result(
            context, tab, balance_roi, expected_balance, row, limit, outcome, price_limit=price_limit,
        )
        if fresh is None:
            print(f"[DailyShop] {label}·{name}未能核对购买后的余额与限购次数")
            return None
        if result:
            self.pending.status = OperationStatus.CONFIRMED
            self.pending = None
            print(f"[DailyShop] {label}·{name}购买 {quantity} 份，花费 {quantity * unit_price} 点")
            if outcome:
                print(f"[DailyShop] {label}·{name}剩余 {outcome} 份因点数不足跳过")
        else:
            print(f"[DailyShop] {label}·{name}已达上限或点数不足")
        return fresh

    def _claim_free(self, context, frame, box, tab, name, row, limit, pages):
        if context.tasker.stopping:
            return None
        # 免费按钮可能直接发放奖励，点击前即记录未决操作。
        self.pending = PendingOperation("日常商店领取", name, quantity=1,
                                        before={"剩余次数": 1}, phase="等待免费商品反馈")
        frame.click(box)
        fresh = self._wait_for_result(
            context, tab, None, None, row, limit, 0, price_limit=0, verify_quota=True,
        )
        if fresh is None:
            print(f"[DailyShop] {name}未能核对领取结果")
            return None
        if self.pending.status is OperationStatus.CONFIRMED:
            print(f"[DailyShop] {name}领取成功")
        else:
            print(f"[DailyShop] {name}已售罄或达限")
        self.pending = None
        return self._rewind(fresh, tab, pages)

    @staticmethod
    def _matches_dialog_item(frame, name, remaining):
        words = [word for word, _ in frame.words("DialogItem")]
        return words.count(name) == 1 and any(
            re.fullmatch(rf"剩余可购买次数[:：]?{remaining}次", word) for word in words
        )

    def _free_confirm_button(self, frame):
        buttons = [box for word, box in frame.words("Buttons") if word in ("免费", "购买")]
        cancel = frame.cancel
        if len(buttons) != 1 or cancel is None:
            return None
        confirm = buttons[0]
        if abs(confirm[1] - cancel[1]) > 12 or confirm[0] <= cancel[0] + cancel[2]:
            return None
        if not self._matches_dialog_item(frame, DAILY_FREE, 1):
            return None
        y = confirm[1] + confirm[3] // 2
        x = cancel[0] + cancel[2]
        if _has_positive_price(frame.words("Price", (x, y - 24, 1311 - x, 49))):
            return None
        return confirm

    def _confirm_purchase(self, context, currency, name, remaining, quantity, unit_price, balance):
        adjusted = False
        for frame in _frames(self.screen, 3.5):
            if not frame.purchase_dialog:
                if frame.network_popup:
                    self._recover(frame)
                    return None
                if frame.words("Notice"):
                    close = frame.cancel or frame.box("OCR_DailyShopNoticeClose")
                    if close is not None and not context.tasker.stopping:
                        frame.click(close)
                        return False
                if self._recover(frame):
                    return None
                continue
            confirm = frame.word_box("Buttons", "购买")
            cancel = frame.cancel
            if confirm is None or cancel is None or abs(confirm[1] - cancel[1]) > 12:
                continue
            if not self._matches_dialog_item(frame, name, remaining):
                continue
            y = confirm[1] + confirm[3] // 2
            price = frame.number("Price", (980, y - 24, 118, 49))
            icon = frame.box(f"Find_DailyShop{currency}Currency")
            if icon is None or abs(icon[1] + icon[3] // 2 - y) > 12:
                continue
            if remaining > 1 and y > 818:
                quantities = frame.words("Quantity")
                if len(quantities) != 1:
                    continue
                selected, total = map(int, quantities[0][0].split("/"))
                if total not in (remaining, quantity) or price != selected * unit_price:
                    continue
                if selected != quantity:
                    if adjusted or selected != 1:
                        continue
                    control = frame.word_box("QuantityControls", "最多" if quantity == total else "+1")
                    if control is not None and not context.tasker.stopping:
                        frame.click(control)
                        adjusted = True
                    continue
            elif quantity != 1 or y > 818:
                continue
            if price == quantity * unit_price and not context.tasker.stopping:
                if frame.network_popup:
                    self._recover(frame)
                    return None
                self.pending = PendingOperation("日常商店购买", name, currency, quantity, price,
                                                before={"余额": balance, "剩余次数": remaining}, phase="购买确认")
                frame.click(confirm)
                self.pending.phase = "等待余额与限购核对"
                return True
        return None

    def _wait_for_result(self, context, tab, balance_roi, expected_balance, row, limit, outcome, *,
                         price_limit, verify_quota=False):
        reward_closed = False
        notice_closed = False
        free_confirmed = False
        missing_card = False
        deadline = time.monotonic() + 8.0
        for frame in _frames(self.screen, 8.0):
            if verify_quota and frame.network_popup:
                return None
            if frame.purchase_dialog:
                if verify_quota and not (free_confirmed or reward_closed or notice_closed):
                    confirm = self._free_confirm_button(frame)
                    if confirm is not None and not context.tasker.stopping:
                        frame.click(confirm)
                        self.pending.phase = "等待免费商品限购核对"
                        free_confirmed = True
                elif not verify_quota and frame.network_popup:
                    return None
                continue
            active = frame.active(tab)
            if not reward_closed and (verify_quota or not active) and frame.visible("OCR_DailyShopRewardTitle"):
                close = frame.box("OCR_DailyShopRewardClose")
                if close is not None and not context.tasker.stopping:
                    if self.pending is not None:
                        self.pending.evidence["奖励弹窗"] = True
                    frame.click(close)
                    reward_closed = True
                continue
            if active:
                if notice_closed or (expected_balance is None and not verify_quota):
                    return frame
                balance = frame.balance(balance_roi) if expected_balance is not None else None
                if balance is not None and self.pending is not None:
                    self.pending.evidence["最新余额"] = balance
                if balance == expected_balance:
                    card = _card(frame, self.pending.target, row, limit, price_limit=price_limit, quota_only=True)
                    pages = 0
                    if card is None and outcome == 0 and missing_card:
                        # 售罄商品会移到列表末尾，原位置消失不能视为已经售罄。
                        frame, card, pages = self._find_card(
                            frame, tab, self.pending.target, row, limit, price_limit=price_limit,
                            quota_only=True, deadline=deadline,
                        )
                        if card is None or (expected_balance is not None and frame.balance(balance_roi) != expected_balance):
                            return None
                    if card is not None:
                        self.pending.evidence["最新剩余次数"] = card[0]
                        if card[0] == outcome:
                            if verify_quota:
                                self.pending.status = OperationStatus.CONFIRMED
                                return self._rewind(frame, tab, pages)
                            return frame
                    missing_card = card is None
            elif frame.network_popup:
                return None
            elif verify_quota and not (notice_closed or reward_closed):
                if any(re.search(r"已达(到)?购买上限|已售[罄磬]", word) for word, _ in frame.words("Notice")):
                    close = frame.cancel or frame.box("OCR_DailyShopNoticeClose")
                    if close is not None and not context.tasker.stopping:
                        frame.click(close)
                        self.pending.status = OperationStatus.NOT_EXECUTED
                        notice_closed = True
        return None

    def _back_to_home(self, context):
        back_clicked = False
        for frame in _frames(self.screen, 5.0):
            if context.tasker.stopping:
                return False
            if frame.back is not None and frame.visible("DailyShopRun"):
                if not back_clicked:
                    frame.click(frame.back)
                    back_clicked = True
                continue
            if frame.visible("Find_DailyHome") and not frame.visible("OCR_DailyHomeOverlay"):
                return True
            if frame.cancel is not None:
                frame.click(frame.cancel)
            elif frame.visible("OCR_DailyShopRewardTitle"):
                close = frame.box("OCR_DailyShopRewardClose")
                if close is not None:
                    frame.click(close)
            elif frame.words("Notice"):
                close = frame.box("OCR_DailyShopNoticeClose")
                if close is not None:
                    frame.click(close)
            elif self._recover(frame):
                back_clicked = False
        return False
