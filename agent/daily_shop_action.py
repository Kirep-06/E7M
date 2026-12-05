import re
import time
from functools import cached_property

from maa.agent.agent_server import AgentServer
from maa.context import Context
from maa.custom_action import CustomAction

from my_action import _click_box, _parse_param, _screencap


POLL_INTERVAL = 0.12
ENERGY = "40点行动力"
FLAG = "5面旗帜"
SHOP_SECTIONS = (
    ("友情点", "商店", "一般", "General", "Friendship", (656, 28, 75, 45), (
        ("buy_friendship_energy", ENERGY, 626, 1, 100),
        ("buy_friendship_flag", FLAG, 626, 1, 100),
    )),
    ("征服点数", "交易所", "竞技场", "Arena", "Conquest", None, (
        ("buy_conquest_energy", ENERGY, 260, 3, 30),
    )),
)


def _clean(text):
    return re.sub(r"\s+", "", text).replace("／", "/")


class _ShopFrame:
    def __init__(self, context, image):
        self.context = context
        self.image = image
        self._results = {}

    def _recognize(self, node, roi=None):
        key = (node, roi)
        if key not in self._results:
            override = {}
            if roi is not None:
                override[node] = {"recognition": {"type": "OCR", "param": {"roi": roi}}}
            self._results[key] = self.context.run_recognition(node, self.image, override)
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
        return self.number("Balance", (x, 25, 943 - x, 50))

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
        if self.visible("OCR_NetSystemErrorPopup"):
            return "NetHandleSystemPopup"
        if self.visible("OCR_NetInGameDisconnect"):
            return "NetHandleInGamePopup"
        return None


def _frames(context, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and not context.tasker.stopping:
        image = _screencap(context)
        if image is not None and not context.tasker.stopping:
            yield _ShopFrame(context, image)
        time.sleep(POLL_INTERVAL)


def _card(frame, name, row, limit):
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
    footer = frame.words("CardFooter", (x - 83, row + 210, min(222, 1920 - x + 83), 95))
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
    prices = [(int(word), box) for word, box in footer if word.isdecimal() and box[1] > row + 252]
    if len(prices) == 1:
        price, box = prices[0]
        return remaining, price, box
    return None


@AgentServer.custom_action("daily_shop_core")
class DailyShopCore(CustomAction):
    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        params = _parse_param(argv.custom_action_param)
        try:
            completed = self._shop(context, params)
        finally:
            home = self._back_to_home(context)
            if not home and not context.tasker.stopping:
                print("[DailyShop] 未能确认已返回大厅")
        return completed and home and not context.tasker.stopping

    def _shop(self, context, params):
        for label, section, tab_label, tab, currency, balance_roi, items in SHOP_SECTIONS:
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
        network_handled = False
        for frame in _frames(context, 4.0):
            if frame.active(tab):
                return frame
            if frame.back is None:
                if frame.network_popup and not network_handled and not context.tasker.stopping:
                    context.run_task(frame.network_popup)
                    network_handled = True
                continue
            if not section_clicked:
                box = frame.word_box("Section", section)
                if box is not None and not context.tasker.stopping:
                    _click_box(context, box)
                    section_clicked = True
            elif not tab_clicked:
                box = frame.word_box("Tab", tab_label)
                if box is not None and not context.tasker.stopping:
                    _click_box(context, box)
                    tab_clicked = True
        return None

    def _find_card(self, context, frame, tab, name, row, limit):
        # 当前页找不到时向右查看售罄区，每次滑动保留前一屏的一列。
        for page in range(4):
            if frame is not None and frame.active(tab):
                card = _card(frame, name, row, limit)
                if card is not None:
                    return frame, card
            for frame in _frames(context, 0.65):
                if frame.active(tab):
                    card = _card(frame, name, row, limit)
                    if card is not None:
                        return frame, card
            if page == 3 or context.tasker.stopping or frame is None or not frame.active(tab):
                break
            if not context.tasker.controller.post_swipe(1730, 684, 540, 684, 450).wait().succeeded:
                break
            frame = None
        return None, None

    def _buy_item(self, context, label, tab, currency, balance_roi, name, row, limit, price_limit, frame):
        current, card = self._find_card(context, frame, tab, name, row, limit)
        if card is None or context.tasker.stopping:
            print(f"[DailyShop] {label}·{name}无法核对商品与每日次数")
            return None

        remaining, unit_price, box = card
        if remaining == 0:
            print(f"[DailyShop] {label}·{name}已售罄、达限或暂不可购")
            return current
        balance = current.balance(balance_roi)
        if balance is None or not 0 < unit_price <= price_limit:
            print(f"[DailyShop] {label}·{name}无法核对余额或单价（余额={balance}，单价={unit_price}）")
            return None
        quantity = min(remaining, balance // unit_price)
        if quantity == 0:
            print(f"[DailyShop] {label}·{name}点数不足（余额 {balance}，单价 {unit_price}）")
            return current

        if context.tasker.stopping:
            return None
        _click_box(context, box)
        result = self._confirm_purchase(context, currency, name, remaining, quantity, unit_price)
        if result is None:
            print(f"[DailyShop] {label}·{name}购买确认失败")
            return None
        outcome = remaining - quantity if result else remaining
        expected_balance = balance - quantity * unit_price if result else None
        fresh = self._wait_for_result(context, tab, balance_roi, expected_balance)
        if fresh is None:
            print(f"[DailyShop] {label}·{name}未能核对购买后的余额")
            return None
        if result:
            print(f"[DailyShop] {label}·{name}购买 {quantity} 份，花费 {quantity * unit_price} 点")
            if outcome:
                print(f"[DailyShop] {label}·{name}剩余 {outcome} 份因点数不足跳过")
        else:
            print(f"[DailyShop] {label}·{name}已达上限或点数不足")
        return fresh

    def _confirm_purchase(self, context, currency, name, remaining, quantity, unit_price):
        adjusted = False
        for frame in _frames(context, 3.5):
            if not frame.purchase_dialog:
                if frame.network_popup:
                    return None
                if frame.words("Notice"):
                    close = frame.cancel or frame.box("OCR_DailyShopNoticeClose")
                    if close is not None and not context.tasker.stopping:
                        _click_box(context, close)
                        return False
                continue
            confirm = frame.word_box("Buttons", "购买")
            cancel = frame.cancel
            if confirm is None or cancel is None or abs(confirm[1] - cancel[1]) > 12:
                continue
            item_words = [word for word, _ in frame.words("DialogItem")]
            if item_words.count(name) != 1 or not any(
                re.fullmatch(rf"剩余可购买次数[:：]?{remaining}次", word) for word in item_words
            ):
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
                        _click_box(context, control)
                        adjusted = True
                    continue
            elif quantity != 1 or y > 818:
                continue
            if price == quantity * unit_price and not context.tasker.stopping:
                _click_box(context, confirm)
                return True
        return None

    def _wait_for_result(self, context, tab, balance_roi, expected_balance):
        reward_closed = False
        for frame in _frames(context, 4.0):
            if frame.active(tab):
                if expected_balance is None or frame.balance(balance_roi) == expected_balance:
                    return frame
            elif not reward_closed and frame.visible("OCR_DailyShopRewardTitle"):
                close = frame.box("OCR_DailyShopRewardClose")
                if close is not None and not context.tasker.stopping:
                    _click_box(context, close)
                    reward_closed = True
            elif frame.network_popup:
                return None
        return None

    def _back_to_home(self, context):
        back_clicked = False
        network_handled = False
        for frame in _frames(context, 5.0):
            if context.tasker.stopping:
                return False
            if frame.back is not None and frame.visible("DailyShopRun"):
                if not back_clicked:
                    _click_box(context, frame.back)
                    back_clicked = True
                continue
            if frame.visible("HomeFlag") and not frame.visible("OCR_DailyHomeOverlay"):
                return True
            if frame.network_popup and not network_handled:
                context.run_task(frame.network_popup)
                network_handled = True
            elif frame.cancel is not None:
                _click_box(context, frame.cancel)
            elif frame.visible("OCR_DailyShopRewardTitle"):
                close = frame.box("OCR_DailyShopRewardClose")
                if close is not None:
                    _click_box(context, close)
            elif frame.words("Notice"):
                close = frame.box("OCR_DailyShopNoticeClose")
                if close is not None:
                    _click_box(context, close)
        return False
