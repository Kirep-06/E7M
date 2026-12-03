import time

from maa.agent.agent_server import AgentServer
from maa.context import Context
from maa.custom_action import CustomAction

from my_action import KEY_BACK, _check_visible, _click_box, _find_box, _parse_param, _screencap


ENERGY = "OCR_DailyShopEnergy"
FLAG = "OCR_DailyShopFlag"
UNAVAILABLE = "OCR_DailyShopUnavailable"
UNAVAILABLE_TITLE = "OCR_DailyShopUnavailableTitle"
PURCHASE_TITLE = "OCR_DailyShopPurchaseTitle"
CANCEL = "OCR_DailyShopCancel"
REWARD_TITLE = "OCR_DailyShopRewardTitle"

SHOP_TABS = (
    ("友情", "Friendship", (
        ("buy_friendship_energy", "体力", ENERGY),
        ("buy_friendship_flag", "旗帜", FLAG),
    )),
    ("征服点数", "Conquest", (
        ("buy_conquest_energy", "体力", ENERGY),
    )),
)


def _boxes(context, node, image, roi=None):
    override = {}
    if roi is not None:
        override[node] = {"recognition": {"type": "OCR", "param": {"roi": roi}}}
    result = context.run_recognition(node, image, override)
    boxes = []
    if result and result.hit:
        for match in result.filtered_results:
            if context.tasker.stopping:
                return []
            boxes.append(match.box)
    return boxes


def _any_dialog_visible(context, image):
    return (
        _check_visible(context, PURCHASE_TITLE, image)
        or _check_visible(context, CANCEL, image)
        or _check_visible(context, REWARD_TITLE, image)
        or _check_visible(context, UNAVAILABLE_TITLE, image)
    )


def _list_visible(context, image):
    return (
        image is not None
        and _check_visible(context, "OCR_DailyShopList", image)
        and not _any_dialog_visible(context, image)
        and not _check_visible(context, "OCR_NetSystemErrorPopup", image)
        and not _check_visible(context, "OCR_NetInGameDisconnect", image)
    )


def _is_home_clean(context, image):
    return (
        image is not None
        and _check_visible(context, "Find_DailyHome", image)
        and not _check_visible(context, "OCR_DailyHomeOverlay", image)
        and not _check_visible(context, "OCR_DailyShopList", image)
        and not _any_dialog_visible(context, image)
    )


def _card_status_roi(card_box, all_card_boxes):
    x, y, width, height = card_box
    center_x = x + width // 2
    left = max(430, center_x - 125)
    right = min(1900, center_x + 125)
    top = y + height
    bottom = min(1030, top + 155)
    for other_x, other_y, other_w, _ in all_card_boxes:
        if (other_x, other_y) == (x, y):
            continue
        other_cx = other_x + other_w // 2
        if abs(other_cx - center_x) <= 220 and other_y > top:
            bottom = min(bottom, other_y - 6)
    return [left, top, max(1, right - left), max(1, bottom - top)]


def _box_inside(box, bounds):
    bx, by, bw, bh = box
    left, top, right, bottom = bounds
    return bx >= left and by >= top and (bx + bw) <= right and (by + bh) <= bottom


@AgentServer.custom_action("daily_shop_core")
class DailyShopCore(CustomAction):
    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        params = _parse_param(argv.custom_action_param)
        enabled = {
            "buy_friendship_energy": True,
            "buy_friendship_flag": True,
            "buy_conquest_energy": True,
        }
        for key in enabled:
            if context.tasker.stopping:
                return False
            # 非布尔真值默认视为关闭，避免异常配置触发误买。
            enabled[key] = params.get(key, True) is True

        completed = False
        try:
            completed = self._shop(context, enabled)
        finally:
            home = self._back_to_home(context)
            if not home and not context.tasker.stopping:
                print("[DailyShop] 未能确认已返回主页")
        return completed and home and not context.tasker.stopping

    def _shop(self, context, enabled):
        if not any(enabled.values()):
            return True
        all_resolved = True
        for tab_name, currency, items in SHOP_TABS:
            if context.tasker.stopping:
                return False
            selected = []
            for item in items:
                if context.tasker.stopping:
                    return False
                if enabled[item[0]]:
                    selected.append(item)
            if not selected:
                continue

            if not self._switch_tab(context, tab_name, currency):
                return False

            for _, item_name, item_node in selected:
                if context.tasker.stopping:
                    return False
                result = self._buy_item(context, currency, item_node)
                if result == "unsafe":
                    print(f"[DailyShop] {tab_name}·{item_name}购买状态无法确认，结束购买")
                    return False
                if result == "unverified":
                    all_resolved = False
                    print(f"[DailyShop] {tab_name}·{item_name}未识别到唯一商品或每日剩余次数")
                elif result == "unavailable":
                    print(f"[DailyShop] {tab_name}·{item_name}已售罄、达限或点数不足")
                else:
                    print(f"[DailyShop] {tab_name}·{item_name}购买完成")
        return all_resolved

    def _switch_tab(self, context, tab_name, currency):
        for _ in range(2):
            if context.tasker.stopping:
                return False
            detail = context.run_task("DailyShopWaitForList")
            if detail is None or not detail.status.succeeded or context.tasker.stopping:
                return False
            image = _screencap(context)
            if not _list_visible(context, image):
                return False
            tabs = _boxes(context, f"OCR_DailyShop{currency}Tab", image)
            if len(tabs) != 1 or context.tasker.stopping:
                print(f"[DailyShop] 无法确认{tab_name}页签")
                return False
            _click_box(context, tabs[0])
            time.sleep(0.65)
            if context.tasker.stopping:
                return False
            detail = context.run_task("DailyShopWaitForList")
            if detail is None or not detail.status.succeeded or context.tasker.stopping:
                return False
            image = _screencap(context)
            if _list_visible(context, image) and self._is_tab_active(context, currency, image):
                return True
        print(f"[DailyShop] 切换{tab_name}页签后未能确认当前页签已激活")
        return False

    @staticmethod
    def _is_tab_active(context, currency, image):
        if currency == "Friendship":
            return (
                _check_visible(context, "OCR_DailyShopFriendshipHeader", image)
                or _check_visible(context, FLAG, image)
            )
        if _check_visible(context, "OCR_DailyShopConquestHeader", image):
            return True
        return (
            _check_visible(context, ENERGY, image)
            and not _check_visible(context, FLAG, image)
            and not _check_visible(context, "OCR_DailyShopFriendshipHeader", image)
        )

    def _buy_item(self, context, currency, item_node):
        image = _screencap(context)
        if not _list_visible(context, image):
            return "unsafe"
        cards = _boxes(context, item_node, image)
        if len(cards) != 1:
            return "unverified"

        other_cards = _boxes(context, FLAG if item_node == ENERGY else ENERGY, image)
        status_roi = _card_status_roi(cards[0], cards + other_cards)
        if _boxes(context, UNAVAILABLE, image, status_roi):
            return "unavailable"
        if len(_boxes(context, "OCR_DailyShopDailyRemaining", image, status_roi)) != 1:
            return "unverified"
        if context.tasker.stopping:
            return "unsafe"

        _click_box(context, cards[0])
        result = self._confirm_purchase(context, currency, item_node)
        if result == "unsafe":
            self._dismiss_dialog(context)
            return "unsafe"
        if not self._wait_for_result(context, item_node, result):
            self._dismiss_dialog(context)
            return "unsafe"
        return result

    def _confirm_purchase(self, context, currency, item_node):
        other_currency = "Conquest" if currency == "Friendship" else "Friendship"
        deadline = time.monotonic() + 4.5
        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return "unsafe"
            image = _screencap(context)
            if image is None:
                time.sleep(0.25)
                continue
            if (
                _check_visible(context, "OCR_NetSystemErrorPopup", image)
                or _check_visible(context, "OCR_NetInGameDisconnect", image)
            ):
                return "unsafe"
            # 最高优先级拦截天空石等非预期货币，避免被“不足”分支放行继续购买。
            if _check_visible(context, "OCR_DailyShopOtherCurrency", image):
                print("[DailyShop] 检测到非预期货币文案，拒绝购买并取消弹窗")
                return "unsafe"

            title_box = _find_box(context, PURCHASE_TITLE, image)
            if _check_visible(context, UNAVAILABLE_TITLE, image) or (
                title_box is not None and _boxes(context, UNAVAILABLE, image, [590, 400, 740, 310])
            ):
                if context.tasker.stopping:
                    return "unsafe"
                if self._dismiss_dialog(context):
                    return "unavailable"
                return "unsafe"

            if title_box is not None:
                cancel = _find_box(context, CANCEL, image)
                confirm = _find_box(context, "OCR_DailyShopConfirm", image)
                if (
                    cancel is not None
                    and confirm is not None
                    and cancel[0] + cancel[2] < confirm[0]
                    and abs(cancel[1] - confirm[1]) <= 35
                    and title_box[1] + title_box[3] < min(cancel[1], confirm[1])
                ):
                    dialog_left = max(510, min(title_box[0], cancel[0]) - 90)
                    dialog_right = min(1410, max(title_box[0] + title_box[2], confirm[0] + confirm[2]) + 90)
                    body_top = title_box[1] + title_box[3]
                    body_bottom = min(cancel[1], confirm[1])
                    if body_bottom - body_top >= 80 and dialog_right - dialog_left >= 300:
                        body_roi = [
                            dialog_left,
                            body_top,
                            dialog_right - dialog_left,
                            body_bottom - body_top,
                        ]
                        body_bounds = (dialog_left, body_top, dialog_right, body_bottom)
                        item_boxes = _boxes(context, item_node, image, body_roi)
                        cost_boxes = _boxes(context, f"OCR_DailyShop{currency}Cost", image, body_roi)
                        other_boxes = _boxes(
                            context,
                            f"OCR_DailyShop{other_currency}Currency",
                            image,
                            body_roi,
                        )
                        if (
                            len(item_boxes) == 1
                            and len(cost_boxes) == 1
                            and not other_boxes
                            and _box_inside(item_boxes[0], body_bounds)
                            and _box_inside(cost_boxes[0], body_bounds)
                        ):
                            if context.tasker.stopping:
                                return "unsafe"
                            _click_box(context, confirm)
                            return "bought"
            time.sleep(0.25)
        return "unsafe"

    def _dismiss_dialog(self, context):
        for _ in range(3):
            if context.tasker.stopping:
                return False
            image = _screencap(context)
            if image is None:
                time.sleep(0.25)
                continue
            if not _any_dialog_visible(context, image):
                return True
            cancel = _find_box(context, CANCEL, image)
            if cancel is not None:
                _click_box(context, cancel)
            else:
                context.tasker.controller.post_click_key(KEY_BACK).wait()
            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline:
                if context.tasker.stopping:
                    return False
                time.sleep(0.25)
                check_img = _screencap(context)
                if check_img is not None and not _any_dialog_visible(context, check_img):
                    return True
        return False

    def _wait_for_result(self, context, item_node, result):
        deadline = time.monotonic() + 5.0
        reward_closed = False
        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return False
            image = _screencap(context)
            if image is None:
                time.sleep(0.25)
                continue
            if _list_visible(context, image):
                if result == "unavailable":
                    return True
                cards = _boxes(context, item_node, image)
                if len(cards) == 1:
                    other_cards = _boxes(context, FLAG if item_node == ENERGY else ENERGY, image)
                    fresh_roi = _card_status_roi(cards[0], cards + other_cards)
                    if _boxes(context, "OCR_DailyShopPurchased", image, fresh_roi):
                        return True
                elif not cards and reward_closed:
                    return True
            elif result == "bought" and not reward_closed and _check_visible(context, REWARD_TITLE, image):
                close = _find_box(context, "OCR_DailyShopRewardClose", image)
                if close is not None and not _check_visible(context, PURCHASE_TITLE, image):
                    if context.tasker.stopping:
                        return False
                    _click_box(context, close)
                    reward_closed = True
            time.sleep(0.25)
        return False

    def _back_to_home(self, context):
        self._dismiss_dialog(context)
        for _ in range(5):
            if context.tasker.stopping:
                return False
            image = _screencap(context)
            if image is None:
                return False
            if _is_home_clean(context, image):
                return True
            if context.tasker.stopping:
                return False
            context.tasker.controller.post_click_key(KEY_BACK).wait()
            deadline = time.monotonic() + 2.5
            while time.monotonic() < deadline:
                if context.tasker.stopping:
                    return False
                time.sleep(0.35)
                image = _screencap(context)
                if _is_home_clean(context, image):
                    return True
        return False
