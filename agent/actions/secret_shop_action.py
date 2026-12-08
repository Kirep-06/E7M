import re
from contextlib import contextmanager
from dataclasses import dataclass, field

import cv2
import numpy as np
from maa.agent.agent_server import AgentServer
from maa.custom_action import CustomAction

from agent.core.agent_common import KEY_BACK, _ControllerActionFailed, _check_visible, _find_box, _ocr_text, _parse_param
from agent.core.network_recovery import _NeedReenterHome, _NetGuard, _NetRecoveryFailed
from agent.core.weak_net import ActionOutcome, FrameSession, OperationStatus, PendingOperation, observe_after


_KINDS = {
    "covenant": ("Find_ShopCovenant", "圣约书签", 184_000, 5),
    "mystic": ("Find_ShopMystic", "神秘奖牌", 280_000, 50),
}
_ICON_Y, _ICON_X = 50, 810
_ICON_STRIP = np.s_[50:1065, 810:995]
_RED_Y = 85
_RED_ICON_STRIP = np.s_[85:1035, 830:985]
_RED_LABEL_STRIP = np.s_[85:1035, 1025:1130]
_REFRESH = "Find_ShopRefreshBtn"
_REFRESH_CONFIRM = "Find_ShopRefreshConfirm"
_REFRESH_DETAILS = "OCR_ShopRefreshDetails"
_REFRESH_DETAIL_NODES = ("OCR_ShopRefreshDetailsNarrow", "OCR_ShopRefreshDetailsWide")
_BUY_CONFIRM = "OCR_ShopBuyConfirm"
_DISPATCH = "Find_ShopDispatchRestart"
_STONE_COST = 3
_STAGES = ("上屏扫描", "下滑稳态", "下屏扫描", "购买", "刷新")
_PRICE = re.compile(r"(?<![0-9])[0-9]{1,3}(?:[,，.\s]?[0-9]{3}){1,3}(?![0-9])")
_RED_LABEL_CLOSE = cv2.getStructuringElement(cv2.MORPH_RECT, (25, 9))


class _ShopStop(RuntimeError):
    pass


class _ReserveReached(_ShopStop):
    pass


@dataclass
class _Run:
    targets: tuple[str, ...]
    reserve: int = 0
    dispatch: bool = True
    offset_x: int = 800
    offset_y: int = 30
    net: _NetGuard = field(default_factory=_NetGuard)
    stones: int | None = None
    gold: int | None = None
    gold_seq: int = 0
    last_verdict: str = ""
    refreshes: int = 0
    purchases: dict[str, int] = field(default_factory=lambda: dict.fromkeys(_KINDS, 0))
    pending: PendingOperation | None = None
    button_light: float | None = None
    button_box: tuple[int, int, int, int] | None = None
    button_patch: np.ndarray | None = None
    refresh_detail_nodes: tuple[str, ...] = (_REFRESH_DETAILS,)
    last_target_ys: tuple[int, ...] = ()
    deferred_buy_confirms: int = 0


@contextmanager
def _measure(times, stage, clock):
    start, buying = clock(), times["购买"]
    try:
        yield
    finally:
        elapsed = clock() - start
        if stage in ("上屏扫描", "下屏扫描"):
            elapsed -= times["购买"] - buying
        times[stage] += elapsed


def _digits(text):
    digits = re.sub(r"[^0-9]", "", text)
    return int(digits) if digits else None


def _shelf(image):
    crop = cv2.resize(image[80:1040, 810:1320], (64, 64), interpolation=cv2.INTER_AREA)
    return cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)


def _delta(first, second):
    return float(cv2.absdiff(first, second).mean())


class _RefreshShelf:
    def __init__(self, top, bottom):
        self.top, self.bottom = top, bottom
        self.light = min(float(top.mean()), float(bottom.mean()))
        self.reset()

    def reset(self):
        self.previous = None
        self.transition = False

    def observe(self, image):
        current = _shelf(image)
        step = _delta(self.previous, current) if self.previous is not None else None
        light = current.mean()
        if light < self.light * 0.75 or (step is not None and step >= 12.0):
            self.transition = True
        stable = step is not None and step <= 2.5 and light >= self.light * 0.85
        self.previous = current
        jumped = stable and self.transition and min(_delta(self.top, current), _delta(self.bottom, current)) >= 4.0
        return stable, jumped


def _button_light(image, box):
    x, y, w, h = box
    return image[y + h // 4:y + 3 * h // 4:4, x + w // 4:x + 3 * w // 4:4].mean()


def _button_patch(image, box):
    x, y, w, h = box
    crop = cv2.resize(image[y:y + h, x:x + w], (16, 8), interpolation=cv2.INTER_AREA)
    return cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)


def _option(context, param, node, key, default):
    if key in param:
        return param[key]
    data = context.get_node_data(node)
    attach = data.get("attach") if isinstance(data, dict) else None
    return attach.get(key, default) if isinstance(attach, dict) else default


def _bool(value, default=True):
    if isinstance(value, (bool, int, float)):
        return bool(value)
    if isinstance(value, str):
        value = value.strip().lower()
        if value in ("true", "1", "yes", "y", "on"):
            return True
        if value in ("false", "0", "no", "n", "off"):
            return False
    return default


def _refresh_detail_nodes(context):
    try:
        data = context.get_node_data(_REFRESH_DETAILS)
    except Exception:
        return (_REFRESH_DETAILS,)
    if (isinstance(data, dict) and data.get("enabled", True) and not data.get("inverse")
            and data.get("recognition") == {
                "type": "Or", "param": {"any_of": list(_REFRESH_DETAIL_NODES)},
            }):
        return _REFRESH_DETAIL_NODES
    return (_REFRESH_DETAILS,)


def _targets_from_options(context, param):
    if _bool(_option(context, param, "SecretShopPurchaseModeConfig", "mystic_only", False), False):
        return ("mystic",)
    return tuple(kind for kind in _KINDS if _bool(param.get(f"buy_{kind}", True)))


def _notify(context, message, color="#16803c"):
    print(f"[SecretShop] {message}")
    if context.tasker.stopping:
        return
    try:
        context.clone().run_task("SecretShopNotify", {
            "SecretShopNotify": {"focus": {
                "Node.Action.Starting": f'<span style="color:{color};">{message}</span>',
            }},
        })
    except Exception as exc:
        print(f"[SecretShop] 日志面板播报失败 {exc}")


@AgentServer.custom_action("secret_shop_core")
class SecretShopCore(CustomAction):
    @staticmethod
    def _frames(screen, timeout=2.5, interval=0.03, *, slow_capture=False):
        yield from screen.poll_frames(
            timeout, interval,
            accept=lambda frame: frame.image is not None and frame.image.shape[:2] == (1080, 1920),
            stop_error=lambda: _ShopStop("手动停止"),
            clip_interval=True,
            slow_capture=slow_capture,
        )

    def _frames_with_final_check(self, screen):
        last = None
        for last in self._frames(screen):
            yield last
        # 行状态或余额 OCR 可能耗尽轮询窗口，再给最新画面一次核验机会。
        if last is not None and not screen.is_fresh(last):
            fresh = next(self._frames(screen, timeout=0.6), None)
            if fresh is not None:
                yield fresh

    @staticmethod
    def _shop_button(screen, state, frame):
        box = screen.find_box(frame, _REFRESH)
        if box is None:
            return None
        # 确认弹窗的蒙层有时仍能匹配到刷新模板，用按钮亮度排除暗帧。
        light = _button_light(frame.image, box)
        if state.button_light is None or light >= state.button_light * 0.85:
            if state.button_light is None or state.button_patch is None or state.button_box != box:
                state.button_patch = _button_patch(frame.image, box)
                state.button_box = box
                state.button_light = light
            return box
        return None

    def _shop_clear(self, screen, state, frame):
        box = state.button_box
        if box is not None and state.button_light is not None and state.button_patch is not None:
            if (_button_light(frame.image, box) >= state.button_light * 0.85
                    and _delta(state.button_patch, _button_patch(frame.image, box)) <= 12.0):
                return True
        return self._shop_button(screen, state, frame) is not None

    def _sync_gold(self, screen, state, frame, *, force=False):
        if force or state.gold_seq != state.net.recovery_seq:
            state.gold = self._gold(screen.context, frame.image)
            state.gold_seq = state.net.recovery_seq

    def _ready(self, screen, state, *, enter=False, cancel_residual=False, timeout=3.0):
        context = screen.context
        last_entry = float("-inf")
        cancelled_confirm = None
        cancel_clicks = 0
        last_cancel = float("-inf")
        for frame in self._frames(screen, timeout):
            if context.tasker.stopping:
                raise _ShopStop("手动停止")
            if self._dispatch(screen, state, frame):
                if cancelled_confirm is not None:
                    cancel_residual = False
                continue
            confirm = None
            if screen.visible(frame, _REFRESH_CONFIRM):
                confirm = _REFRESH_CONFIRM
            elif screen.visible(frame, _BUY_CONFIRM):
                confirm = _BUY_CONFIRM
            if cancelled_confirm is not None and confirm != cancelled_confirm:
                cancel_residual = False
            if confirm is not None:
                if cancel_residual and cancel_clicks < 3 and frame.captured_at - last_cancel >= 0.6:
                    screen.key(frame, "post_press_key", KEY_BACK)
                    cancelled_confirm = confirm
                    cancel_clicks += 1
                    last_cancel = screen.clock()
                continue
            if self._shop_button(screen, state, frame):
                self._sync_gold(screen, state, frame)
                return frame
            if enter and frame.captured_at - last_entry >= 1.0:
                entry = _find_box(context, "OCR_ShopHomeEntry", frame.image)
                if entry is not None:
                    screen.click_box(frame, entry, dy=-35, min_y=20)
                    last_entry = screen.clock()
        if screen.take_home() and not enter:
            return self._ready(screen, state, enter=True, timeout=16.0)
        raise _ShopStop("未确认秘密商店货架已就绪")

    @staticmethod
    def _dispatch(screen, state, frame):
        box = screen.find_box(frame, _DISPATCH)
        if box is None:
            return False
        if not state.dispatch:
            raise _ShopStop("派遣弹窗遮挡货架，自动续派已关闭")
        screen.click_box(frame, box)
        print("[SecretShop] 已处理派遣弹窗")
        return True

    def _recover(self, screen, state, frame):
        seq = state.net.recovery_seq
        if screen.take_home():
            return self._ready(screen, state, enter=True, timeout=16.0), True
        if not screen.is_fresh(frame):
            frame = next(self._frames(screen, timeout=0.6), None)
        if screen.take_home():
            return self._ready(screen, state, enter=True, timeout=16.0), True
        if frame is None:
            return None, False
        if not frame.blocked and self._dispatch(screen, state, frame):
            return self._ready(screen, state), False
        if not frame.blocked and self._shop_button(screen, state, frame):
            return (frame if seq != state.net.recovery_seq else None), False
        try:
            recovered = screen.recover(frame, state.net.check_or_raise, force=True, blocked=frame.blocked, expected_node=_REFRESH)
        except _NeedReenterHome:
            return self._ready(screen, state, enter=True, timeout=16.0), True
        return (self._ready(screen, state, cancel_residual=True), False) if recovered else (None, False)

    def _scroll(self, screen, state, frame, *, to_bottom):
        context = screen.context
        old = _shelf(frame.image)
        for _ in range(3):
            if context.tasker.stopping:
                raise _ShopStop("手动停止")
            start, end = (880, 260) if to_bottom else (260, 880)
            if not screen.swipe(frame, 1250, start, 1250, end, 280):
                raise _ShopStop("货架滑动动作未完成")
            swiped_at = screen.clock()
            last, previous, anchor, stable = None, None, None, 0
            for last in self._frames(screen, interval=0.03, slow_capture=True):
                if context.tasker.stopping:
                    raise _ShopStop("手动停止")
                if not self._shop_clear(screen, state, last):
                    self._dispatch(screen, state, last)
                    previous, anchor, stable = None, None, 0
                    continue
                current = _shelf(last.image)
                if previous is not None and _delta(previous, current) <= 2.5:
                    if _delta(old, current) >= 6.0:
                        if anchor is not None and _delta(anchor, current) <= 2.5:
                            stable += 1
                            if stable >= 2:
                                return last
                        else:
                            anchor, stable = previous, 1
                        previous = current
                        continue
                    if screen.clock() - swiped_at < 0.20:
                        previous, anchor, stable = current, None, 0
                        continue
                    if not to_bottom:
                        return last
                    frame = last
                    break
                previous, anchor, stable = current, None, 0
            else:
                frame, _ = self._recover(screen, state, last)
                if frame is None:
                    raise _ShopStop("货架滑动后未停稳")
        raise _ShopStop("下滑三次后货架仍未移动")

    @staticmethod
    def _targets(context, image, kinds):
        strip = image[_ICON_STRIP]
        targets = {}
        for kind in kinds:
            if context.tasker.stopping:
                raise _ShopStop("手动停止")
            node = _KINDS[kind][0]
            result = context.run_recognition(node, strip)
            if result is None:
                raise _ShopStop(f"商品模板识别未执行 {node}")
            if not result.hit:
                continue
            for match in result.filtered_results or (result,):
                if context.tasker.stopping:
                    raise _ShopStop("手动停止")
                if match.box is None:
                    raise _ShopStop(f"商品模板缺少匹配坐标 {node}")
                x, y, w, h = match.box
                cx, cy = _ICON_X + x + w // 2, _ICON_Y + y + h // 2
                # 货架图标中心对齐在 x≈900（圣约 898 / 神秘 901），过滤购入顶部 Toast（x≈881~885）的误命中。
                if w > 0 and h > 0 and 890 <= cx <= 910:
                    targets[(kind, cy)] = cx
        return targets

    @staticmethod
    def _sold(context, image, cy, *, reconcile=False):
        crop = image[max(0, cy - 45):cy + 65, 1450:1870]
        result = context.run_recognition("OCR_ShopRowStatus", crop)
        if result is None and reconcile:
            return None
        return bool(result and result.hit)

    @staticmethod
    def _gold(context, image):
        coin = _find_box(context, "Find_ShopGoldIcon", image)
        crystal = _find_box(context, "Find_ShopSkystoneIcon", image)
        if coin is None or crystal is None:
            return None
        x, y, w, _ = coin
        left, right = x + w, crystal[0] - 8
        if 24 <= right - left <= 260:
            return _digits(_ocr_text(context, "OCR_ShopGoldBalance", image[max(0, y - 12):y + 34, left:right]))
        return None

    @staticmethod
    def _stones(context, image):
        node = "OCR_ShopSkystoneBalance"
        crystal = _find_box(context, "Find_ShopSkystoneIcon", image)
        left, top, width, height = 1070, 26, 382, 48
        if crystal is not None:
            x, y, w, h = crystal
            left, top, width, height = x + w, max(0, y - 13), 190, h + 13
        crop = image[top:top + height, left:left + width]
        result = context.run_recognition(node, crop, {
            node: {"recognition": {"param": {"roi": [0, 0, width, height]}}},
        })
        if result is None or not result.hit:
            return None
        candidates = set()
        for match in result.filtered_results or (result.best_result,):
            if context.tasker.stopping:
                raise _ShopStop("手动停止")
            if match is not None and match.box is not None:
                offset = match.box[0]
                if crystal is not None and not 0 <= offset <= 28:
                    continue
                if crystal is None:
                    number_x = left + offset
                    patch = image[39:72, number_x - 42:number_x - 11]
                    if not patch.size or cv2.countNonZero(cv2.inRange(
                        cv2.cvtColor(patch, cv2.COLOR_BGR2HSV), (87, 105, 115), (133, 255, 255)
                    )) < 75:
                        continue
                candidates.add(_digits(match.text))
        return candidates.pop() if len(candidates) == 1 else None

    @staticmethod
    def _has_gold_icon(context, image, price_box):
        x, y, _, h = price_box
        left, top = max(0, x - 90), max(0, y - 24)
        # 金币模板右侧的留白可能跨过价格文字的起点。
        right, bottom = x + 16, y + h + 24
        shape = getattr(image, "shape", None)
        if isinstance(shape, (tuple, list)) and len(shape) >= 2:
            right, bottom = min(right, shape[1]), min(bottom, shape[0])
        if right <= left or bottom <= top:
            return False
        roi = [left, top, right - left, bottom - top]
        for node in ("Find_ShopGoldIcon", "Find_LabRowGold"):
            result = context.run_recognition(node, image, {node: {"recognition": {"param": {"roi": roi}}}})
            if result and result.hit:
                return True
        return False

    @staticmethod
    def _conflicting_text(result, pattern):
        # 复用同一识别区域的完整 OCR 结果，同时排除货币、其他交易和断线弹窗。
        return any(re.search(pattern, getattr(match, "text", ""))
                   for match in (getattr(result, "all_results", None) or result.filtered_results))

    def _refresh_details(self, screen, state, frame):
        for node in state.refresh_detail_nodes:
            if screen.context.tasker.stopping:
                raise _ShopStop("手动停止")
            result = screen.recognize(frame, node)
            if result and result.hit:
                return not self._conflicting_text(result, r"金币|购买|圣约书签|神秘奖牌|网络|连接|重试")
        return False

    @staticmethod
    def _buy_details(context, image, kind, *, strict=False):
        node = "OCR_ShopBuyDetails"
        if strict:
            result = context.run_recognition(node, image, {node: {"recognition": {"param": {
                "expected": r"圣约书签|神秘奖牌|\d{1,3}(?:[,，.\s]?\d{3})+|金币|天空石|生命之叶|友情点|征服点",
            }}}})
        else:
            result = context.run_recognition(node, image)
        if result is None or not result.hit:
            return False
        if SecretShopCore._conflicting_text(result, r"天空石|生命之叶|友情点|征服点|刷新|更新|网络|连接|重试"):
            return False
        _, name, price, _ = _KINDS[kind]
        details = []
        for match in result.filtered_results:
            if context.tasker.stopping:
                raise _ShopStop("手动停止")
            details.append(match.text)
        names = "\n".join(details)
        amounts = {_digits(value) for text in details for value in _PRICE.findall(text)}
        if not (name in names and amounts == {price} and all(
            other_name == name or other_name not in names for _, other_name, _, _ in _KINDS.values()
        )):
            return False
        return not strict or "金币" in names or any(
            match.box is not None and _digits(match.text) == price
            and SecretShopCore._has_gold_icon(context, image, match.box)
            for match in result.filtered_results
        )

    def _dialog(self, screen, state, frame, point, kind, *, on_relocate=None):
        context = screen.context
        node = _BUY_CONFIRM if kind else _REFRESH_CONFIRM
        cy = point[1] - state.offset_y

        def recheck_entry(fresh):
            nonlocal cy
            if (screen.visible(fresh, _BUY_CONFIRM) or screen.visible(fresh, _REFRESH_CONFIRM)
                    or screen.visible(fresh, _DISPATCH)
                    or screen.visible(fresh, "OCR_NetSystemErrorPopup")
                    or screen.visible(fresh, "OCR_NetInGameDisconnect")):
                return None
            if kind is None:
                box = self._shop_button(screen, state, fresh)
                return box if box is not None and self._stones(context, fresh.image) == state.stones else None
            if not self._shop_button(screen, state, fresh):
                return None
            self._sync_gold(screen, state, fresh)
            target = self._buy_row(screen, state, fresh, kind, cy)
            if target is not None:
                cy = target[1] - state.offset_y
                if on_relocate is not None:
                    on_relocate(cy)
                return (*target, 0, 0)

        for attempt in range(2 if kind else 1):
            if context.tasker.stopping:
                raise _ShopStop("手动停止")
            sent = screen.dispatch_box(frame, (*point, 0, 0), reverify=recheck_entry)
            if sent is ActionOutcome.DEFERRED:
                raise _ShopStop("当前画面无法复核秘密商店入口")
            clicked_at = screen.clock()
            last, saw_confirm = None, False

            def inspect(last):
                nonlocal saw_confirm
                if context.tasker.stopping:
                    raise _ShopStop("手动停止")
                image = last.image
                box = screen.find_box(last, node)
                if box is not None:
                    saw_confirm = True
                    if screen.visible(last, _DISPATCH) or (kind and screen.visible(last, _REFRESH_CONFIRM)):
                        return None
                    valid = (self._buy_details(context, image, kind) if kind
                             else self._refresh_details(screen, state, last))
                    if valid:
                        return last, box, False
                elif self._dispatch(screen, state, last):
                    return self._ready(screen, state), None, False

            try:
                result, last = observe_after(screen, inspect, window=10.0, net=state.net, frames=self._frames)
            except _NeedReenterHome:
                return self._ready(screen, state, enter=True, timeout=16.0), None, True
            if result is not None:
                return result
            if screen.take_home():
                return self._ready(screen, state, enter=True, timeout=16.0), None, True
            if last is None or saw_confirm:
                raise _ShopStop("确认弹窗未通过商品或价格核验")
            if kind and (_check_visible(context, "OCR_ShopGoldShortage", last.image[300:705, 620:1380])
                         or _check_visible(context, "OCR_ShopGoldShortage", last.image[100:270, 600:1450])):
                raise _ShopStop("金币不足，已停止购买")
            if kind and not attempt and sent is ActionOutcome.DISPATCHED and screen.clock() - clicked_at >= 10:
                # 补点必须从当前货架重新定位，并复核价格和弹窗。
                frame = next(self._frames(screen, timeout=0.6), None)
                if frame is None:
                    if screen.take_home():
                        return self._ready(screen, state, enter=True, timeout=16.0), None, True
                    raise _ShopStop("未取得可复核入口的新画面")
                result = inspect(frame)
                if result is not None:
                    return result
                target = None if saw_confirm else recheck_entry(frame)
                if target is None:
                    raise _ShopStop("无法重新核验秘密商店入口")
                point = target[:2]
            else:
                break
        raise _ShopStop("点击后未出现可核验的确认弹窗")

    def _buy_row(self, screen, state, frame, kind, cy, *, verify_price=True):
        context = screen.context
        candidates = [(cx, y) for (_, y), cx in self._targets(context, frame.image, (kind,)).items()]
        matches = [(cx, y) for cx, y in candidates if abs(y - cy) <= 20]
        if not matches and len(candidates) == 1:
            matches = candidates
        if len(matches) != 1:
            return None
        cx, y = matches[0]
        x, tap_y = cx + state.offset_x, y + state.offset_y
        if not (1450 <= x < 1870 and 90 <= tap_y < 1065) or self._sold(context, frame.image, y):
            return None
        if not verify_price:
            return x, tap_y
        price = _KINDS[kind][2]
        top = max(0, y - 78)
        crop = frame.image[top:y + 65, 1420:1890]
        result = context.run_recognition("OCR_ShopRowPrice", crop)
        match = result.best_result if result and result.hit else None
        if match is None or match.box is None or _digits(match.text) != price:
            return None
        px, py, w, h = match.box
        if not self._has_gold_icon(context, frame.image, (1420 + px, top + py, w, h)):
            return None
        if state.reserve:
            balance = state.gold
            if balance is None or balance - price < state.reserve:
                return None
        return x, tap_y

    def _present(self, context, frame, kind, cy):
        return any(abs(y - cy) <= 20 for _, y in self._targets(context, frame.image, (kind,)))

    def _recheck_confirm(self, screen, state, frame, kind):
        context, image = screen.context, frame.image
        if any(screen.visible(frame, node) for node in (
            _DISPATCH, "OCR_NetSystemErrorPopup", "OCR_NetInGameDisconnect",
            _REFRESH_CONFIRM if kind else _BUY_CONFIRM,
        )):
            return None
        box = screen.find_box(frame, _BUY_CONFIRM if kind else _REFRESH_CONFIRM)
        if box is None:
            return None
        if kind:
            return box if self._buy_details(context, image, kind, strict=True) else None
        if not any(screen.visible(frame, detail) for detail in state.refresh_detail_nodes):
            return None
        node = "OCR_ShopRefreshDetailsWide"
        result = screen.recognize(frame, node, {node: {"recognition": {"param": {
            "roi": [640, 405, 660, 375],
            "expected": r"天空石|金币|生命之叶|叶子|圣约书签|神秘奖牌|^\s*\d+\s*$",
        }}}})
        words = [match.text.strip() for match in result.filtered_results] if result and result.hit else []
        if (not any("天空石" in word for word in words)
                or any(re.search(r"金币|生命之叶|叶子|圣约书签|神秘奖牌", word) for word in words)):
            return None
        amounts = {int(amount) for word in words for amount in re.findall(r"\d+", word)}
        if amounts:
            return box if amounts == {_STONE_COST} else None
        # 刷新弹窗可只显示消费文案，金额位于同帧左下角的刷新按钮。
        if not any(re.fullmatch(r"要消耗天空石立即更新吗[？?]", word) for word in words):
            return None
        refresh = screen.recognize(frame, _REFRESH)
        if not refresh or not refresh.hit or refresh.box is None:
            return None
        x, y, w, h = refresh.box
        cost = screen.recognize(frame, node, {node: {"recognition": {"param": {
            "roi": [x + w // 8, y + 4, w * 3 // 10, h - 8],
            "expected": r"^\s*[0-9]+\s*$",
        }}}})
        prices = {_digits(match.text) for match in cost.filtered_results} if cost and cost.hit else set()
        return box if prices == {_STONE_COST} else None

    @staticmethod
    def _resolve(state, status, reason):
        operation = state.pending
        operation.status = status
        operation.evidence["依据"] = reason
        operation.phase = "裁决结束"
        state.last_verdict = operation.log()
        print(f"[SecretShop] {state.last_verdict}")
        if status is OperationStatus.UNCERTAIN:
            raise _ShopStop(reason)
        state.pending = None

    def _send_confirm(self, screen, state, frame, box, label, kind=None, *, baseline=None):
        if state.pending is not None:
            raise _ShopStop("上一笔交易仍待核查")
        if kind:
            _, name, price, units = _KINDS[kind]
            operation = PendingOperation("秘密商店购买", name, "金币", units, price, state.gold,
                                         baseline={"gold": state.gold})
        else:
            operation = PendingOperation("秘密商店刷新", label, "天空石", 1, _STONE_COST,
                                         state.stones, baseline=baseline or {"stones": state.stones})
        operation.phase = "等待货架核对"
        state.pending = operation
        outcome = ActionOutcome.DEFERRED if frame.blocked else screen.dispatch_box(
            frame, box, reverify=lambda latest: self._recheck_confirm(screen, state, latest, kind),
        )
        if outcome is ActionOutcome.DEFERRED:
            self._resolve(state, OperationStatus.NOT_EXECUTED, "确认点击未发出")
        elif outcome is ActionOutcome.UNCERTAIN:
            operation.evidence["确认发送"] = "结果未知"
        return outcome

    def _buy(self, screen, state, frame, kind, cx, cy, *, bottom):
        context = screen.context
        _, name, price, unit = _KINDS[kind]
        seq = state.net.recovery_seq
        point = (cx + state.offset_x, cy + state.offset_y)
        def sync_cy(new_cy):
            nonlocal cy
            cy = new_cy
        confirmation, box, reentered = self._dialog(screen, state, frame, point, kind, on_relocate=sync_cy)
        if box is None:
            return self._scroll(screen, state, confirmation, to_bottom=True) if reentered and bottom else confirmation
        if seq != state.net.recovery_seq:
            return self._ready(screen, state, cancel_residual=True)
        outcome = self._send_confirm(screen, state, confirmation, box, name, kind)
        if outcome is ActionOutcome.DEFERRED:
            state.deferred_buy_confirms += 1
            if state.deferred_buy_confirms >= 3:
                raise _ShopStop("购买确认弹窗连续复核失败，已停止购买")
            home = screen.take_home()
            ready = self._ready(screen, state, enter=home, cancel_residual=True, timeout=16.0 if home else 3.0)
            return self._scroll(screen, state, ready, to_bottom=True) if home and bottom else ready

        state.deferred_buy_confirms = 0
        last = None
        recovered = None
        reason = None
        for last in self._frames_with_final_check(screen):
            if context.tasker.stopping:
                raise _ShopStop("手动停止")
            if screen.visible(last, _BUY_CONFIRM) or not self._shop_button(screen, state, last):
                continue
            if screen.visible(last, _DISPATCH):
                break
            if state.net.recovery_seq != seq:
                recovered = last
                break
            if self._sold(context, last.image, cy) or not self._present(context, last, kind, cy):
                reason = "购买回执显示原商品行已售罄或消失"
                break

        before = state.pending.baseline["gold"]
        if reason is None:
            if recovered is None:
                recovered, reentered = self._recover(screen, state, last)
            if recovered is None:
                self._resolve(state, OperationStatus.UNCERTAIN, f"{name}购买结果无法确认")
            self._sync_gold(screen, state, recovered, force=state.gold_seq == seq)
            last = self._scroll(screen, state, recovered, to_bottom=True) if reentered and bottom else recovered
            self._sync_gold(screen, state, last)
            rows = list(self._targets(context, last.image, (kind,)))
            sold = self._sold(context, last.image, rows[0][1], reconcile=True) if len(rows) == 1 else None
            if sold:
                if before is not None and state.gold in (None, before):
                    state.gold = before - price
                reason = "重新定位的商品行已售罄"
            elif before is not None and state.gold == before - price:
                reason = f"金币由 {before} 扣至 {state.gold}"
            elif sold is False and before is not None and state.gold == before:
                self._resolve(state, OperationStatus.NOT_EXECUTED, "商品未售罄且金币未变")
                return last
            else:
                self._resolve(state, OperationStatus.UNCERTAIN,
                              f"无法核对{name}购买，匹配行数 {len(rows)}，当前金币 {state.gold}")
        elif before is not None:
            state.gold = before - price
        self._resolve(state, OperationStatus.CONFIRMED, reason)
        state.purchases[kind] += 1
        state.net.mark_progress()
        _notify(context, f"购入 {name} ×{unit}，金币 {price:,}")
        return last

    def _scan(self, screen, state, frame, times, *, bottom=False):
        context = screen.context
        state.deferred_buy_confirms = 0
        for _ in range(12):
            if context.tasker.stopping:
                raise _ShopStop("手动停止")
            if self._dispatch(screen, state, frame):
                frame = self._ready(screen, state)
            targets = self._targets(context, frame.image, state.targets)
            self._sync_gold(screen, state, frame)
            balance = state.gold
            for (kind, cy), cx in sorted(targets.items(), key=lambda item: item[0][1]):
                if context.tasker.stopping:
                    raise _ShopStop("手动停止")
                if not (1450 <= cx + state.offset_x < 1870 and 90 <= cy + state.offset_y < 1065):
                    continue
                if self._sold(context, frame.image, cy):
                    continue
                if state.reserve:
                    if balance is None:
                        raise _ShopStop("无法核验金币余额，已停止购买")
                    if balance < state.reserve + min(_KINDS[item][2] for item in state.targets):
                        raise _ReserveReached(f"当前金币 {balance:,}，继续购买将低于保留额 {state.reserve:,}")
                    if balance - _KINDS[kind][2] < state.reserve:
                        continue
                with _measure(times, "购买", screen.clock):
                    frame = self._buy(screen, state, frame, kind, cx, cy, bottom=bottom)
                break
            else:
                state.last_target_ys = tuple(cy for _, cy in targets)
                return frame
        raise _ShopStop("同屏购买重扫超过上限")

    @staticmethod
    def _red_mask(region, s_min, v_min):
        hsv = cv2.cvtColor(region, cv2.COLOR_BGR2HSV)
        mask = cv2.inRange(hsv, (0, s_min, v_min), (10, 255, 255))
        mask |= cv2.inRange(hsv, (170, s_min, v_min), (179, 255, 255))
        return mask

    @classmethod
    def _red_candidates(cls, image, exclude_ys=()):
        candidates = []
        icon_mask = cls._red_mask(image[_RED_ICON_STRIP], 115, 95)
        ys = np.flatnonzero(icon_mask.any(axis=1))
        if ys.size:
            splits = np.flatnonzero(np.diff(ys) > 45) + 1
            for band in np.split(ys, splits):
                y1, y2 = int(band[0]), int(band[-1])
                patch = icon_mask[y1:y2 + 1]
                if cv2.countNonZero(patch) < 140:
                    continue
                xs = np.flatnonzero(patch.any(axis=0))
                span_x = int(xs[-1] - xs[0] + 1)
                span_y = y2 - y1 + 1
                if (span_x >= 55 or span_y >= 55) and span_y <= 190:
                    candidates.append(_RED_Y + (y1 + y2) // 2)
        label_mask = cls._red_mask(image[_RED_LABEL_STRIP], 120, 100)
        if cv2.countNonZero(label_mask) >= 40:
            closed = cv2.morphologyEx(label_mask, cv2.MORPH_CLOSE, _RED_LABEL_CLOSE)
            _, _, stats, _ = cv2.connectedComponentsWithStats(closed, connectivity=8)
            for x, y, w, h, _ in stats[1:]:
                if w >= 20 and h >= 14 and cv2.countNonZero(label_mask[y:y + h, x:x + w]) >= 40:
                    candidates.append(_RED_Y + int(y + h // 2) + 45)
        merged = []
        for cy in sorted(candidates):
            if not merged or cy - merged[-1] > 90:
                merged.append(cy)
        return [cy for cy in merged if all(abs(cy - ey) > 75 for ey in exclude_ys)]

    @classmethod
    def _red(cls, context, image, exclude_ys=()):
        for cy in cls._red_candidates(image, exclude_ys=exclude_ys):
            if context.tasker.stopping:
                raise _ShopStop("手动停止")
            price = _ocr_text(context, "OCR_ShopEquipRedPrice", image[max(0, cy - 85):min(1080, cy + 85), 1420:1890])
            if _digits(price) == 1_400_000:
                return True
        return False

    def _refresh_receipt(self, screen, state, old_top, old_bottom, before):
        clear_since = None
        last = None
        shelf = _RefreshShelf(old_top, old_bottom)
        seq = state.net.recovery_seq
        fast_until = screen.clock() + 4.0
        for last in self._frames(screen, timeout=10.0,
                                 interval=lambda: 0.03 if screen.clock() < fast_until else 0.15):
            if screen.context.tasker.stopping:
                raise _ShopStop("手动停止")
            clear = self._shop_clear(screen, state, last)
            if not clear or screen.visible(last, _REFRESH_CONFIRM):
                if not clear and screen.visible(last, _DISPATCH):
                    break
                clear_since = None
                shelf.reset()
                continue
            if state.net.recovery_seq != seq:
                self._sync_gold(screen, state, last)
                return self._reconcile_refresh(screen, state, last, old_top, old_bottom, before)
            now = screen.clock()
            if clear_since is None:
                clear_since = now
            stable, jumped = shelf.observe(last.image)
            if not stable:
                continue
            if jumped:
                return self._refresh_paid(state, last, "货架刷新跳变后已停稳")
            if now - clear_since >= 1.5 and self._stones(screen.context, last.image) == before - _STONE_COST:
                return self._refresh_paid(state, last, "天空石已扣 3")
        recovered, reentered = self._recover(screen, state, last)
        if recovered is None:
            self._resolve(state, OperationStatus.UNCERTAIN, "刷新结果无法确认")
        self._sync_gold(screen, state, recovered)
        return self._reconcile_refresh(screen, state, recovered, old_top, old_bottom, before, reentered)

    def _refresh_paid(self, state, frame, reason):
        if state.pending is not None:
            state.stones = state.pending.baseline["stones"] - _STONE_COST
            state.refreshes += 1
            self._resolve(state, OperationStatus.CONFIRMED, reason)
            state.net.mark_progress()
        return frame, True

    def _settle_paid_refresh(self, screen, state, shelf):
        for frame in self._frames(screen, timeout=10.0, interval=0.15):
            if screen.context.tasker.stopping:
                raise _ShopStop("手动停止")
            if (not self._shop_clear(screen, state, frame) or screen.visible(frame, _REFRESH_CONFIRM)
                    or screen.visible(frame, _DISPATCH)):
                shelf.reset()
                continue
            if shelf.observe(frame.image)[0]:
                self._sync_gold(screen, state, frame)
                return frame, True
        if screen.take_home():
            return self._ready(screen, state, enter=True, timeout=16.0), True
        raise _ShopStop("刷新扣款已核实，货架未停稳")

    def _reconcile_refresh(self, screen, state, frame, old_top, old_bottom, before, reentered=False):
        shelf = _RefreshShelf(old_top, old_bottom)
        consistent = True
        expected = old_top if reentered else old_bottom
        start = screen.clock() - screen.paused

        def observations():
            yield frame
            yield from self._frames(screen, timeout=10.0, interval=0.25)
            # poll_frames 在截止时结束，必须重新采集窗口末帧。
            yield from self._frames(screen, timeout=0.6, interval=0.15)

        for last in observations():
            if screen.context.tasker.stopping:
                raise _ShopStop("手动停止")
            if (last.blocked or not self._shop_clear(screen, state, last)
                    or screen.visible(last, _REFRESH_CONFIRM) or screen.visible(last, _DISPATCH)):
                self._resolve(state, OperationStatus.UNCERTAIN, "恢复后无法核对无遮挡货架")
            self._sync_gold(screen, state, last)
            stable, jumped = shelf.observe(last.image)
            balance = self._stones(screen.context, last.image)
            if balance == before - _STONE_COST:
                self._refresh_paid(state, last, "恢复后天空石已扣 3")
                if stable:
                    return last, True
                return self._settle_paid_refresh(screen, state, shelf)
            if jumped:
                return self._refresh_paid(state, last, "恢复后货架刷新跳变且已停稳")
            if balance != before:
                self._resolve(state, OperationStatus.UNCERTAIN, f"恢复后无法核对天空石余额 {balance}")
            unchanged = _delta(expected, shelf.previous) <= 2.5
            consistent = consistent and unchanged
            if not unchanged and (stable or not shelf.transition):
                self._resolve(state, OperationStatus.UNCERTAIN, "恢复后无法核对货架，余额未变且货架不一致")
            relogin = state.net.budget.relogin_seq > state.pending.baseline["relogin_seq"]
            if consistent and stable and (relogin or last.captured_at - screen.paused - start >= 10.0):
                reason = "标题页重登后" if relogin else "无遮挡有效观察满 10 秒后"
                self._resolve(state, OperationStatus.NOT_EXECUTED, reason + "天空石及货架均与基线一致")
                return last, False
        if screen.take_home():
            fresh = self._ready(screen, state, enter=True, timeout=16.0)
            return self._reconcile_refresh(screen, state, fresh, old_top, old_bottom, before, True)
        self._resolve(state, OperationStatus.UNCERTAIN, "恢复后无法核对刷新的货架和天空石余额")

    def _refresh(self, screen, state, top, frame):
        context = screen.context
        if state.stones is None or state.stones < _STONE_COST:
            state.stones = self._stones(context, frame.image)
        before = state.stones
        if before is None or before < _STONE_COST:
            raise _ShopStop("天空石余额不可读或不足 3")
        old_top = _shelf(top.image)
        for attempt in range(2):
            if context.tasker.stopping:
                raise _ShopStop("手动停止")
            old_bottom = _shelf(frame.image)
            button = self._shop_button(screen, state, frame) if state.button_box is None else (
                state.button_box if self._shop_clear(screen, state, frame) else None)
            if button is None:
                frame, _ = self._recover(screen, state, frame)
                if frame is None:
                    raise _ShopStop("未找到刷新按钮")
                continue
            x, y, w, h = button
            frame, box, _ = self._dialog(screen, state, frame, (x + w // 2, y + h // 2), None)
            if box is None:
                continue
            baseline = {"stones": before, "top": old_top, "bottom": old_bottom,
                        "relogin_seq": state.net.budget.relogin_seq}
            outcome = self._send_confirm(screen, state, frame, box, "刷新", baseline=baseline)
            if outcome is ActionOutcome.DEFERRED:
                if not attempt:
                    frame = self._ready(screen, state, cancel_residual=True)
                continue
            frame, completed = self._refresh_receipt(screen, state, old_top, old_bottom, before)
            if completed:
                return frame
        raise _ShopStop("恢复后补刷一次仍未成功")

    def _home(self, screen, state):
        context = screen.context
        clicked_at = float("-inf")
        for frame in self._frames(screen, timeout=6.0):
            if context.tasker.stopping:
                return
            if screen.visible(frame, "HomeFlag"):
                return
            if frame.captured_at - clicked_at < 0.8:
                continue
            if state.button_box is not None and self._shop_clear(screen, state, frame):
                screen.click_at(frame, 60, 48)
                clicked_at = screen.clock()
            elif screen.visible(frame, _BUY_CONFIRM):
                screen.click_at(frame, 720, 760)
                clicked_at = screen.clock()
            elif screen.visible(frame, _REFRESH_CONFIRM):
                screen.click_at(frame, 750, 690)
                clicked_at = screen.clock()
            elif self._shop_button(screen, state, frame):
                screen.click_at(frame, 60, 48)
                clicked_at = screen.clock()
        print("[SecretShop] 未识别到主页标记")

    def run(self, context, argv):
        param = _parse_param(argv.custom_action_param)
        limit = max(0, int(param.get("max_refresh", 1)))
        interval = 1 if limit <= 10 else max(1, int(param.get("progress_interval", 5)))
        reserve = _option(context, param, "SecretShopGoldReserveConfig", "min_gold_reserve", 0)
        if not re.fullmatch(r"[0-9]{1,12}", str(reserve)):
            _notify(context, "金币保留额设置无效，秘密商店已停止", "crimson")
            return False
        state = _Run(_targets_from_options(context, param), int(reserve),
                     _bool(param.get("auto_restart_dispatch", True)),
                     int(param.get("buy_offset_x", 800)), int(param.get("buy_offset_y", 30)))
        red_enabled = _bool(_option(context, param, "SecretShopRedEquipConfig", "stop_on_85_red_equip", True))
        state.refresh_detail_nodes = _refresh_detail_nodes(context)
        state.gold_seq = -1
        screen = FrameSession(context, _ControllerActionFailed, net=state.net)
        screen.expected_node = _REFRESH
        started = screen.clock()
        totals = dict.fromkeys(_STAGES, 0.0)
        times = totals.copy()
        found_red = success = network_failed = False
        status = "手动停止"
        _notify(context, f"秘密商店开始，目标刷新 {limit} 次，金币保留额 {state.reserve:,}")
        try:
            frame = self._ready(screen, state)
            self._sync_gold(screen, state, frame)
            state.stones = self._stones(context, frame.image)
            frame = self._scroll(screen, state, frame, to_bottom=False)
            while True:
                if context.tasker.stopping:
                    break
                times = dict.fromkeys(_STAGES, 0.0)
                with _measure(times, "上屏扫描", screen.clock):
                    top = self._scan(screen, state, frame, times)
                    top_red = red_enabled and self._red(context, top.image, exclude_ys=state.last_target_ys)
                with _measure(times, "下滑稳态", screen.clock):
                    frame = self._scroll(screen, state, top, to_bottom=True)
                with _measure(times, "下屏扫描", screen.clock):
                    frame = self._scan(screen, state, frame, times, bottom=True)
                    bottom_red = red_enabled and self._red(context, frame.image, exclude_ys=state.last_target_ys)
                if top_red or bottom_red:
                    found_red = success = True
                    status = "发现 85 级传说红装，已停刷并留在商店"
                    if not bottom_red:
                        frame = self._scroll(screen, state, frame, to_bottom=False)
                    break
                if state.refreshes >= limit:
                    success, status = True, "已完成全部刷新和末轮货架扫描"
                    break
                with _measure(times, "刷新", screen.clock):
                    frame = self._refresh(screen, state, top, frame)
                self._log_round(context, state.refreshes, times, totals)
                times = dict.fromkeys(_STAGES, 0.0)
                if state.refreshes % interval == 0 or state.refreshes == limit:
                    _notify(context, f"进度 {state.refreshes}/{limit}，圣约 {state.purchases['covenant']} 次，"
                            f"神秘 {state.purchases['mystic']} 次")
        except _ReserveReached as exc:
            success, status = True, str(exc)
        except (_ShopStop, _ControllerActionFailed) as exc:
            success, status = False, str(exc)
        except _NetRecoveryFailed as exc:
            network_failed, status = True, str(exc) or "网络恢复失败"
        if context.tasker.stopping:
            status = "手动停止"
        self._log_round(context, state.refreshes + 1, times, totals)
        elapsed = screen.clock() - started
        print("[SecretShop] 阶段汇总 " + self._format_times(totals)
              + f" / 平均单轮 {sum(totals.values()) / (state.refreshes + 1):.2f}s（含末轮扫描）")
        covenant, mystic = state.purchases["covenant"], state.purchases["mystic"]
        gold = covenant * _KINDS["covenant"][2] + mystic * _KINDS["mystic"][2]
        if state.pending is not None:
            state.pending.evidence.setdefault("依据", status)
        verdict = state.pending.log() if state.pending else state.last_verdict
        pending = f" | {verdict}" if verdict else ""
        _notify(context, f"{status} | 用时 {elapsed:.2f}s | 已核实刷新 {state.refreshes}/{limit} 次，"
                f"耗石 {state.refreshes * _STONE_COST} | 圣约 {covenant} 笔 / {covenant * 5} 个，"
                f"神秘 {mystic} 笔 / {mystic * 50} 个 | 已入账金币 {gold:,}{pending}",
                "#16803c" if success else "crimson")
        if not network_failed and not state.pending and not context.tasker.stopping:
            if not found_red and _bool(param.get("back_to_home", True)):
                try:
                    self._home(screen, state)
                except (_ControllerActionFailed, _NetRecoveryFailed) as exc:
                    print(f"[SecretShop] 返回主页动作失败 {exc}")
        return (success or context.tasker.stopping) and not state.pending

    @staticmethod
    def _format_times(times):
        return " / ".join(f"{stage} {seconds:.2f}s" for stage, seconds in times.items())

    def _log_round(self, context, number, times, totals):
        for stage, seconds in times.items():
            if context.tasker.stopping:
                break
            totals[stage] += seconds
        print(f"[SecretShop] 第 {number} 轮 {sum(times.values()):.2f}s，{self._format_times(times)}")
