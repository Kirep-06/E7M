import re
import time
from functools import cached_property
from itertools import chain

import cv2
from maa.agent.agent_server import AgentServer
from maa.context import Context
from maa.custom_action import CustomAction

from agent_common import _ControllerActionFailed, _parse_param
from network_recovery import _NeedReenterHome, _NetGuard, _NetRecoveryFailed
from weak_net import ActionOutcome, FrameSession, OperationStatus, PendingOperation

POLL_INTERVAL = 0.12
ENERGY = "40点行动力"
FLAG = "5面旗帜"
DAILY_FREE = "普琳每日免费商品"
SHOP_SECTIONS = (
    ("友情点", "商店", "一般", "General", "Friendship", (
        ("buy_daily_free", DAILY_FREE, 260, 1, 0),
        ("buy_friendship_energy", ENERGY, 626, 1, 100),
        ("buy_friendship_flag", FLAG, 626, 1, 100),
    )),
    ("征服点数", "交易所", "竞技场", "Arena", "Conquest", (("buy_conquest_energy", ENERGY, 260, 3, 30),)),
)

def _digits(word):
    return word.replace(",", "").replace("，", "")

def _has_positive_price(words):
    return any(value.isdecimal() and int(value) > 0 for value in map(_digits, (word for word, _ in words)))

class _ShopFrame:
    def __init__(self, screen, frame):
        self.screen = screen
        self.frame = frame
        self._results = {}

    def _recognize(self, node, roi=None):
        key = (node, roi)
        if key not in self._results:
            override = {} if roi is None else {node: {"recognition": {"type": "OCR", "param": {"roi": roi}}}}
            self._results[key] = self.screen.recognize(self.frame, node, override)
        return self._results[key]
    def visible(self, node):
        return bool((result := self._recognize(node)) and result.hit)
    def box(self, node, roi=None):
        if roi is None:
            result = self._recognize(node)
        else:
            override = {node: {"recognition": {"param": {"roi": roi}}}}
            result = self.screen.recognize(self.frame, node, override)
        return result.box if result and result.hit else None

    def words(self, name, roi=None):
        result = self._recognize(f"OCR_DailyShop{name}", roi)
        matches = result.filtered_results if result and result.hit else ()
        return [(re.sub(r"\s+", "", match.text).replace("／", "/"), match.box) for match in matches]
    def word_box(self, name, *texts, roi=None):
        boxes = [box for word, box in self.words(name, roi) if word in texts]
        return boxes[0] if len(boxes) == 1 else None
    def number(self, name, roi, *, max_x=float("inf")):
        words = [word for word, box in self.words(name, roi) if box[0] <= max_x]
        return int(_digits(words[0])) if len(words) == 1 else None
    def balance(self, currency):
        # 顶栏位置随余额位数与已解锁币种变化。
        icon = self.box(f"Find_DailyShop{currency}BalanceIcon")
        if icon:
            x = icon[0] + icon[2]
            return self.number("Balance", (x - 3, 24, 115, 51), max_x=x + 25)

    @cached_property
    def back(self):
        box = self.box("Find_DailyShopBack")
        # 购买窗背后也能匹配箭头形状，只接受未被遮罩的白色箭头。
        if box is not None:
            x, y, w, h = box
            if (self.frame.image[y:y + h, x:x + w].min(axis=2) >= 215).mean() >= 0.15:
                return box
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
        if box is None or self.screen.context.tasker.stopping:
            return False
        self.screen.click_box(self.frame, box)
        return True
    def list_image(self):
        return cv2.resize(self.frame.image[220:970, 460:1900], (144, 75), interpolation=cv2.INTER_AREA)

def _frames(screen, timeout):
    for frame in screen.poll_frames(timeout, POLL_INTERVAL, check_stop_after_capture=True):
        yield _ShopFrame(screen, frame)

def _card(frame, name, row, limit, price_limit=None):
    # 售罄商品移到列表末尾，可能换行。
    title = frame.word_box("Item", name, roi=(462, row - 24, 1458, 48))
    if title is None:
        row = 626 if row == 260 else 260
        title = frame.word_box("Item", name, roi=(462, row - 24, 1458, 48))
    if title is None:
        return None
    x = title[0] + title[2] // 2
    if x - 83 < 455 or x + 104 > 1920:
        return None
    quota = frame.words("Quota", (x + 44, row + 24, min(87, 1920 - x - 44), 44))
    remaining = None
    if len(quota) == 1:
        count, total = map(int, quota[0][0].split("/"))
        remaining = count if count <= total == limit else None
    if remaining is not None and (remaining == 0 or price_limit is None):
        return remaining, None, None
    footer = frame.words("CardFooter", (x - 83, row + 210, min(222, 1920 - x + 83), 95))
    unavailable = r"售[罄磬]|后可购买|^已购买$" if price_limit is None else r"不足|售|后可购买|上限|^已购买$"
    if any(re.search(unavailable, word) for word, _ in footer):
        return 0, None, None
    if remaining is None or not any(word == "每日购买" for word, _ in footer):
        return None
    buttons = [(word, box) for word, box in footer if box[1] > row + 252]
    if price_limit == 0:
        free = [box for word, box in buttons if word == "免费"]
        return (1, 0, free[0]) if remaining == limit == 1 and len(free) == 1 and not _has_positive_price(footer) else None
    prices = [(int(word), box) for word, box in buttons if word.isdecimal()]
    return (remaining, *prices[0]) if len(prices) == 1 else None

@AgentServer.custom_action("daily_shop_core")
class DailyShopCore(CustomAction):
    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        return _DailyShopRun(context).run(_parse_param(argv.custom_action_param))

class _DailyShopRun:
    def __init__(self, context):
        self.context = context
        self.screen = FrameSession(context, _ControllerActionFailed)
        self.net_guard = _NetGuard()
        self.pending = None

    def run(self, params):
        try:
            completed = self._shop(params)
            if self.pending is not None or self.context.tasker.stopping:
                return False
            home = self._back_to_home()
            if not home and not self.context.tasker.stopping:
                print("[DailyShop] 未能确认已返回大厅")
            return completed and home and not self.context.tasker.stopping
        except (_ControllerActionFailed, _NeedReenterHome, _NetRecoveryFailed) as exc:
            print(f"[DailyShop] 动作或网络恢复失败：{exc}")
            return False
        finally:
            if self.pending is not None:
                print(self.pending.log())
    def _recover(self, frame):
        if self.pending is None and not self.context.tasker.stopping:
            return self.screen.recover(frame.frame, self.net_guard.check_or_raise)
    def _shop(self, params):
        for label, section, tab_label, tab, currency, items in SHOP_SECTIONS:
            if self.context.tasker.stopping:
                return False
            selected = [item[1:] for item in items if params.get(item[0], True) is True]
            if not selected:
                continue
            frame = self._switch_section(section, tab_label, tab)
            if frame is None:
                print(f"[DailyShop] 未能进入{section}／{tab_label}")
                return False
            print(f"[DailyShop] {label} → {section}／{tab_label}")
            for index, (name, row, limit, price_limit) in enumerate(selected):
                if self.context.tasker.stopping:
                    return False
                frame = self._buy_item(frame, label, tab, currency, name, row, limit, price_limit,
                                       rewind=index + 1 < len(selected))
                if frame is None or self.context.tasker.stopping:
                    return False
        return True
    def _switch_section(self, section, tab_label, tab):
        step = 0
        targets = (("Section", section), ("Tab", tab_label))
        clicks = [0, 0]
        last_click_at = float("-inf")
        for frame in _frames(self.screen, 4.0):
            if frame.active(tab):
                self.net_guard.mark_progress()
                return frame
            if frame.back is None:
                if self._recover(frame):
                    step = 0
                    clicks = [0, 0]
                    last_click_at = float("-inf")
                continue
            now = frame.frame.captured_at
            if step < len(targets):
                box = frame.word_box(*targets[step])
                if box is not None and clicks[step] < 3 and (not clicks[step] or now - last_click_at >= 1.0):
                    if frame.click(box):
                        clicks[step] += 1
                        last_click_at = self.screen.clock()
                        step += 1
                elif step == 1 and box is None and clicks[0] < 3 and now - last_click_at >= 1.0:
                    sec_box = frame.word_box(*targets[0])
                    if sec_box is not None and frame.click(sec_box):
                        clicks[0] += 1
                        last_click_at = self.screen.clock()
            elif clicks[1] < 3 and now - last_click_at >= 1.0:
                tab_box = frame.word_box(*targets[1])
                if tab_box is not None and frame.click(tab_box):
                    clicks[1] += 1
                    last_click_at = self.screen.clock()
    def _find_card(self, frame, tab, name, row, limit, price_limit=None, *, deadline=float("inf")):
        # 先等当前页稳定，再向右翻页查找售罄商品。
        first = (frame,) if self.screen.is_current(frame.frame) else ()
        for frame in chain(first, _frames(self.screen, min(0.65, deadline - time.monotonic()))):
            if self.context.tasker.stopping or not frame.active(tab):
                self._recover(frame)
                return None, None, 0
            self.net_guard.mark_progress()
            if (card := _card(frame, name, row, limit, price_limit)) is not None:
                return frame, card, 0
        for page in range(1, 4):
            timeout = min(3.0, deadline - time.monotonic())
            if self.context.tasker.stopping or timeout <= 0 or not self.screen.is_current(frame.frame):
                break
            frame = self._scroll(frame, tab, timeout=timeout)
            if frame is None:
                break
            self.net_guard.mark_progress()
            if (card := _card(frame, name, row, limit, price_limit)) is not None:
                return frame, card, page
        return None, None, 0

    def _scroll(self, frame, tab, *, timeout=3.0, reverse=False):
        if self.context.tasker.stopping:
            return None
        before = frame.list_image()
        start, end = (540, 1730) if reverse else (1730, 540)
        if not self.screen.swipe(frame.frame, start, 684, end, 684, 450):
            raise _ControllerActionFailed("商店滑动未确认发送成功")
        stable = None
        for current in _frames(self.screen, timeout):
            if not current.active(tab):
                stable = None
                if self._recover(current):
                    return None
                continue
            sample = current.list_image()
            if cv2.absdiff(before, sample).mean() < 4.0:
                stable = None
            elif stable is None or cv2.absdiff(stable, sample).mean() > 1.0:
                stable, stable_since = sample, current.frame.captured_at
            elif current.frame.captured_at - stable_since >= 0.36:
                return current
    def _rewind(self, frame, tab, pages):
        for _ in range(pages):
            if self.context.tasker.stopping:
                return None
            frame = self._scroll(frame, tab, reverse=True)
            if frame is None:
                # 列表已到左端时反向滑动没有位移，重新确认当前标签再查下一件。
                return next((fresh for fresh in _frames(self.screen, 1.2)
                             if fresh.active(tab) and not fresh.purchase_dialog
                             and fresh.cancel is None and not fresh.network_popup
                             and not fresh.visible("OCR_DailyShopRewardTitle")), None)
        return frame

    def _buy_item(self, frame, label, tab, currency, name, row, limit, price_limit, *, rewind=True):
        current, card, pages = self._find_card(frame, tab, name, row, limit, price_limit)
        item = f"{label}·{name}"
        if card is None:
            print(f"[DailyShop] {item}无法核对商品与每日次数")
            return None
        remaining, unit_price, box = card
        if remaining == 0:
            print(f"[DailyShop] {item}已售罄、达限或暂不可购")
            return self._rewind(current, tab, pages) if rewind and price_limit == 0 else current
        if price_limit == 0:
            return self._claim_free(current, box, tab, row, limit, pages, rewind)
        balance = current.balance(currency)
        if balance is None:
            for fresh in _frames(self.screen, 1.2):
                if not fresh.active(tab):
                    if self._recover(fresh):
                        return None
                    continue
                current = fresh
                if (balance := fresh.balance(currency)) is None:
                    continue
                card = _card(current, name, row, limit, price_limit)
                if card is None or card[0] == 0:
                    return current if card is not None else None
                remaining, unit_price, box = card
                break
        if balance is None or unit_price is None or not 0 < unit_price <= price_limit:
            print(f"[DailyShop] {item}无法核对余额或单价（余额={balance}，单价={unit_price}）")
            return None
        quantity = min(remaining, balance // unit_price)
        if not quantity:
            print(f"[DailyShop] {item}点数不足（余额 {balance}，单价 {unit_price}）")
            return current
        def reverify(fresh):
            return self._card_entry(_ShopFrame(self.screen, fresh), tab, name, row, limit,
                                    price_limit, remaining, unit_price, currency, balance)

        entry = self.screen.dispatch_box(current.frame, box, refresh=True, reverify=reverify)
        if entry is ActionOutcome.DEFERRED:
            # 尚未发出输入。换帧核对滚动后的卡片，允许商品在此期间变为售罄。
            for fresh in _frames(self.screen, 3.0):
                if not fresh.active(tab) or fresh.purchase_dialog or fresh.cancel is not None or fresh.network_popup:
                    continue
                if fresh.visible("OCR_DailyShopRewardTitle"):
                    continue
                latest = _card(fresh, name, row, limit, price_limit)
                if latest is not None and latest[0] == 0:
                    return fresh
                box = self._card_entry(fresh, tab, name, row, limit, price_limit, remaining,
                                       unit_price, currency, balance)
                if box is not None:
                    entry = self.screen.dispatch_box(fresh.frame, box, reverify=reverify)
                    if entry is not ActionOutcome.DEFERRED:
                        break
            else:
                print(f"[DailyShop] {item}未能复核商品入口")
                return None
        result = self._confirm_purchase(currency, name, remaining, quantity, unit_price, balance,
                                        retry_entry=reverify)
        if result is None:
            print(f"[DailyShop] {item}购买确认失败")
            return None
        cost = quantity * unit_price
        outcome, expected = (remaining - quantity, balance - cost) if result else (remaining, None)
        fresh = self._wait_paid_result(tab, currency, expected, row, limit, outcome)
        if fresh is None:
            print(f"[DailyShop] {item}未能核对购买后的余额与限购次数")
        elif result:
            self.pending = None
            suffix = f"，剩余 {outcome} 份因点数不足跳过" if outcome else ""
            print(f"[DailyShop] {item}购买 {quantity} 份，花费 {cost} 点{suffix}")
        else:
            print(f"[DailyShop] {item}已达上限或点数不足")
        return fresh
    @staticmethod
    def _card_entry(frame, tab, name, row, limit, price_limit, remaining, price,
                    currency=None, balance=None):
        if (not frame.active(tab) or frame.purchase_dialog or frame.cancel is not None
                or frame.network_popup or frame.visible("OCR_DailyShopRewardTitle")):
            return None
        card = _card(frame, name, row, limit, price_limit)
        if card is None or card[:2] != (remaining, price) or card[2] is None:
            return None
        box = card[2]
        if currency is not None:
            x, y, _, h = box
            left, top = max(0, x - 100), max(0, y - 16)
            roi = (left, top, x - left, h + 32)
            other = "Conquest" if currency == "Friendship" else "Friendship"
            def currency_icon(kind):
                return (frame.box(f"Find_DailyShop{kind}Currency", roi)
                        or frame.box(f"Find_DailyShop{kind}BalanceIcon", roi))

            if not currency_icon(currency) or currency_icon(other) or frame.balance(currency) != balance:
                return None
        return box

    def _claim_free(self, frame, box, tab, row, limit, pages, rewind):
        outcome = self.screen.dispatch_box(
            frame.frame, box,
            reverify=lambda fresh: self._card_entry(
                _ShopFrame(self.screen, fresh), tab, DAILY_FREE, row, limit, 0, 1, 0),
        )
        if outcome is ActionOutcome.DEFERRED:
            return None
        # 免费按钮可能直接发放奖励，仍需核对限购与奖励。
        self.pending = PendingOperation("日常商店领取", DAILY_FREE, quantity=1,
                                        before={"剩余次数": 1}, phase="等待免费商品反馈")
        result = self._wait_free_result(tab, row, limit)
        if result is None:
            print(f"[DailyShop] {DAILY_FREE}未能核对领取结果")
            return None
        message = "领取成功" if self.pending.status is OperationStatus.CONFIRMED else "已售罄或达限"
        print(f"[DailyShop] {DAILY_FREE}{message}")
        self.pending = None
        fresh, result_pages = result
        return self._rewind(fresh, tab, pages + result_pages) if rewind else fresh
    def _confirm_button(self, frame, name, remaining):
        free = name == DAILY_FREE
        texts = ("免费", "购买") if free else ("购买",)
        confirm, cancel = frame.word_box("Buttons", *texts), frame.cancel
        if confirm is None or cancel is None or abs(confirm[1] - cancel[1]) > 12:
            return None
        words = [word for word, _ in frame.words("DialogItem")]
        if words.count(name) != 1 or not any(re.fullmatch(rf"剩余可购买次数[:：]?{remaining}次", w) for w in words):
            return None
        if not free:
            return confirm
        x, y = cancel[0] + cancel[2], confirm[1] + confirm[3] // 2
        if x < confirm[0] and not _has_positive_price(frame.words("Price", (x, y - 24, 1311 - x, 49))):
            return confirm

    def _close_reward(self, frame):
        evidence = self.pending.evidence if self.pending is not None else {}
        if evidence.get("奖励弹窗") or not frame.visible("OCR_DailyShopRewardTitle"):
            return False
        if frame.click(frame.box("OCR_DailyShopRewardClose")):
            evidence["奖励弹窗"] = True
        return True
    def _close_notice(self, frame, *, sold_out_only=False):
        words = frame.words("Notice")
        if sold_out_only:
            words = [match for match in words if re.search(r"已达(到)?购买上限|已售[罄磬]", match[0])]
        return bool(words) and frame.click(frame.cancel or frame.box("OCR_DailyShopNoticeClose"))

    def _paid_selection(self, frame, confirm, currency, remaining, unit_price, quantity):
        y = confirm[1] + confirm[3] // 2
        price = frame.number("Price", (980, y - 24, 118, 49))
        icon = frame.box(f"Find_DailyShop{currency}Currency")
        if icon is None or abs(icon[1] + icon[3] // 2 - y) > 12:
            return None
        if remaining > 1 and y > 818:
            quantities = frame.words("Quantity")
            if len(quantities) == 1:
                selected, total = map(int, quantities[0][0].split("/"))
                if total in (remaining, quantity) and price == selected * unit_price:
                    return selected, total
        elif quantity == 1 and y <= 818 and price == unit_price:
            return 1, 1
        return None

    def _recheck_purchase(self, raw, name, remaining, *, currency=None, unit_price=0, quantity=1,
                          adjust=None):
        frame = _ShopFrame(self.screen, raw)
        if (not frame.purchase_dialog or frame.network_popup
                or frame.visible("OCR_DailyShopRewardTitle") or frame.words("Notice")):
            return None
        confirm = self._confirm_button(frame, name, remaining)
        if confirm is None:
            return None
        if currency is None:
            node = "OCR_DailyShopNotice"
            cost = self.screen.recognize(raw, node, {node: {"recognition": {"param": {
                "roi": [650, 350, 681, 570],
                "expected": r"天空石|生命之叶|友情点数|征服点数|金币|(?:消耗|支付)\s*[1-9１-９]",
            }}}})
            if (cost and cost.hit) or any(frame.box(f"Find_DailyShop{other}Currency") is not None
                                         for other in ("Friendship", "Conquest")):
                return None
            return confirm
        other = "Conquest" if currency == "Friendship" else "Friendship"
        if frame.box(f"Find_DailyShop{other}Currency") is not None:
            return None
        selection = self._paid_selection(frame, confirm, currency, remaining, unit_price, quantity)
        if selection is None:
            return None
        selected, total = selection
        if adjust is not None:
            if selected == 1 and selected != quantity and adjust == ("最多" if quantity == total else "+1"):
                return frame.word_box("QuantityControls", adjust)
            return None
        return confirm if selected == quantity else None

    def _confirm_purchase(self, currency, name, remaining, quantity, unit_price, balance, *, retry_entry=None):
        adjusted = False
        missing_since = None
        stalled_since = None
        last_net_check = float("-inf")
        retry_after = time.monotonic() + 2.5
        for frame in _frames(self.screen, 8):
            now = frame.frame.captured_at
            if not frame.purchase_dialog:
                stalled_since = None
                if self._close_notice(frame):
                    return False
                if retry_entry is not None and now >= retry_after:
                    box = retry_entry(frame.frame)
                    if box is not None:
                        self.screen.dispatch_box(
                            frame.frame,
                            box,
                            reverify=lambda fresh: (
                                None if _ShopFrame(self.screen, fresh).purchase_dialog else retry_entry(fresh)
                            ),
                            refresh=True,
                        )
                        retry_entry = None
                        continue
                if missing_since is None:
                    missing_since = now
                elif now - missing_since >= 1.0 and now - last_net_check >= 1.5:
                    last_net_check = now
                    if frame.network_popup:
                        self._recover(frame)
                        return None
                    if self._recover(frame):
                        break
                continue
            retry_entry = None
            missing_since = None
            if (confirm := self._confirm_button(frame, name, remaining)) is None:
                if stalled_since is None:
                    stalled_since = now
                elif now - stalled_since >= 1.5 and now - last_net_check >= 1.5:
                    last_net_check = now
                    if frame.network_popup:
                        self._recover(frame)
                        return None
                continue
            selection = self._paid_selection(frame, confirm, currency, remaining, unit_price, quantity)
            if selection is None:
                continue
            selected, total = selection
            def reverify(raw, adjust=None):
                return self._recheck_purchase(raw, name, remaining, currency=currency,
                                              unit_price=unit_price, quantity=quantity, adjust=adjust)

            if selected != quantity:
                if not adjusted and selected == 1:
                    control = "最多" if quantity == total else "+1"
                    box = frame.word_box("QuantityControls", control)
                    if box is not None:
                        outcome = self.screen.dispatch_box(
                            frame.frame, box, reverify=lambda raw: reverify(raw, control),
                        )
                        if outcome is ActionOutcome.DEFERRED:
                            return None
                        adjusted = True
                        stalled_since = None
                continue
            outcome = self.screen.dispatch_box(frame.frame, confirm, reverify=reverify)
            if outcome is ActionOutcome.DEFERRED:
                return None
            self.pending = PendingOperation(
                "日常商店购买", name, currency, quantity, quantity * unit_price,
                before={"余额": balance, "剩余次数": remaining}, phase="等待余额与限购核对",
            )
            return True
    def _check_quota_outcome(self, frame, tab, row, limit, outcome, deadline):
        name = self.pending.target
        if outcome == 0:
            frame, card, pages = self._find_card(frame, tab, name, row, limit, deadline=deadline)
        else:
            card, pages = _card(frame, name, row, limit), 0
        if card is None:
            return frame, False, pages
        self.pending.evidence["最新剩余次数"] = card[0]
        return frame, card[0] == outcome, pages

    def _wait_free_result(self, tab, row, limit):
        pending = self.pending
        missing_card = False
        missing_since = None
        stalled_since = None
        last_net_check = float("-inf")
        deadline = time.monotonic() + 8.0
        for frame in _frames(self.screen, 8.0):
            now = frame.frame.captured_at
            feedback_seen = pending.status is not OperationStatus.UNCERTAIN or pending.evidence.get("奖励弹窗")
            if frame.purchase_dialog:
                missing_card = False
                missing_since = None
                if not feedback_seen and pending.phase == "等待免费商品反馈":
                    # 已看到购买窗，入口仅打开弹窗，尚无未决领取。
                    self.pending = None
                    confirm = self._confirm_button(frame, DAILY_FREE, 1)
                    if confirm is not None:
                        outcome = self.screen.dispatch_box(
                            frame.frame, confirm,
                            reverify=lambda raw: self._recheck_purchase(raw, DAILY_FREE, 1),
                        )
                        if outcome is not ActionOutcome.DEFERRED:
                            self.pending = pending
                            pending.phase = "等待免费商品限购核对"
                            stalled_since = None
                        else:
                            return None
                        continue
                if stalled_since is None:
                    stalled_since = now
                elif now - stalled_since >= 1.5 and now - last_net_check >= 1.5:
                    last_net_check = now
                    if frame.network_popup:
                        return None
            elif self._close_reward(frame):
                missing_card = False
                missing_since = None
                stalled_since = None
                continue
            elif frame.active(tab):
                self.net_guard.mark_progress()
                missing_since = None
                card = _card(frame, DAILY_FREE, row, limit)
                pages = 0
                if card is None and missing_card:
                    frame, card, pages = self._find_card(frame, tab, DAILY_FREE, row, limit, deadline=deadline)
                    if frame is None:
                        missing_card = False
                        continue
                missing_card = card is None
                if card is not None:
                    pending.evidence["最新剩余次数"] = card[0]
                    if card[0] == 0 and self.pending is not None:
                        if pending.status is OperationStatus.UNCERTAIN:
                            pending.status = OperationStatus.CONFIRMED
                        return frame, pages
                if stalled_since is None:
                    stalled_since = now
                elif now - stalled_since >= 2.0 and now - last_net_check >= 1.5:
                    last_net_check = now
                    if frame.network_popup:
                        return None
            elif not feedback_seen and self._close_notice(frame, sold_out_only=True):
                missing_since = None
                stalled_since = None
                pending.status = OperationStatus.NOT_EXECUTED
            else:
                stalled_since = None
                if missing_since is None:
                    missing_since = now
                elif now - missing_since >= 1.0 and now - last_net_check >= 1.5:
                    last_net_check = now
                    if frame.network_popup:
                        return None
    def _wait_paid_result(self, tab, currency, expected, row, limit, outcome):
        deadline = time.monotonic() + 8.0
        missing_since = None
        last_net_check = float("-inf")
        for frame in _frames(self.screen, 8.0):
            now = frame.frame.captured_at
            if frame.purchase_dialog or not frame.active(tab):
                if not frame.purchase_dialog and self._close_reward(frame):
                    missing_since = None
                    continue
                if missing_since is None:
                    missing_since = now
                elif now - missing_since >= 1.0 and now - last_net_check >= 1.5:
                    last_net_check = now
                    if frame.network_popup:
                        break
                continue
            missing_since = None
            if expected is None:
                return frame
            balance = frame.balance(currency)
            if balance is not None:
                self.pending.evidence["最新余额"] = balance
            if balance == expected:
                frame, matched, _ = self._check_quota_outcome(frame, tab, row, limit, outcome, deadline)
                if frame is None or frame.balance(currency) != expected:
                    break
                if matched:
                    return frame
    def _back_to_home(self):
        back_clicks = 0
        last_back_at = float("-inf")
        for frame in _frames(self.screen, 8.0):
            if back_clicks and frame.visible("Find_DailyHome") and not frame.visible("OCR_DailyHomeOverlay"):
                return True
            if frame.back is not None and frame.visible("DailyShopRun"):
                now = frame.frame.captured_at
                if back_clicks < 3 and (not back_clicks or now - last_back_at >= 1.0):
                    if frame.click(frame.back):
                        back_clicks += 1
                        last_back_at = self.screen.clock()
            elif not back_clicks and frame.visible("Find_DailyHome") and not frame.visible("OCR_DailyHomeOverlay"):
                return True
            elif back_clicks and frame.frame.captured_at - last_back_at < 1.0:
                continue
            elif not (frame.click(frame.cancel) or self._close_reward(frame) or self._close_notice(frame)):
                if self._recover(frame):
                    back_clicks = 0
                    last_back_at = float("-inf")
        return False
