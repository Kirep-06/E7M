import re

import cv2
import numpy as np

from agent.core.agent_common import KEY_BACK, _find_box, _ocr_text
from agent.core.click_budget import ClickBudget
from agent.core.network_recovery import _NeedReenterHome
from agent.core.weak_net import crop_thumb

from .config import _BUY_CONFIRM, _DISPATCH, _KINDS, _REFRESH, _REFRESH_CONFIRM, _ShopStop


_ICON_Y, _ICON_X = 50, 810
_ICON_STRIP = np.s_[50:1065, 810:995]
_RED_Y = 85
_RED_ICON_STRIP = np.s_[85:1035, 830:985]
_RED_LABEL_STRIP = np.s_[85:1035, 1025:1130]
_RED_LABEL_CLOSE = cv2.getStructuringElement(cv2.MORPH_RECT, (25, 9))


def _digits(text):
    digits = re.sub(r"[^0-9]", "", text)
    return int(digits) if digits else None


def _shelf(image):
    crop = crop_thumb(image, (810, 80, 510, 960), (64, 64))
    return cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)


def _delta(first, second):
    return float(cv2.absdiff(first, second).mean())


def _button_light(image, box):
    x, y, w, h = box
    return image[y + h // 4:y + 3 * h // 4:4, x + w // 4:x + 3 * w // 4:4].mean()


def _button_patch(image, box):
    crop = crop_thumb(image, box, (16, 8))
    return cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)


class _ShopShelf:
    """货架就绪、滚动稳态、弱网恢复与同帧商品识别。"""

    @staticmethod
    def _frames(screen, timeout=2.5, interval=0.03, *, slow_capture=False):
        yield from screen.poll_frames(
            timeout, interval,
            accept=lambda frame: frame.image is not None and frame.image.shape[:2] == (1080, 1920),
            stop_error=lambda: _ShopStop("手动停止"),
            clip_interval=True,
            slow_capture=slow_capture,
        )

    def _frames_with_final_check(self, screen, timeout=2.5, interval=0.03):
        last = None
        for last in self._frames(screen, timeout=timeout, interval=interval):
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
        cancel_budget = ClickBudget(3, 0.6)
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
                if cancel_residual and cancel_budget.ready(frame):
                    screen.key(frame, "post_press_key", KEY_BACK)
                    cancelled_confirm = confirm
                    cancel_budget.record_sent(screen.clock)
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

    def _present(self, context, frame, kind, cy):
        return any(abs(y - cy) <= 20 for _, y in self._targets(context, frame.image, (kind,)))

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
        height = image.shape[0]
        for cy in cls._red_candidates(image, exclude_ys=exclude_ys):
            if context.tasker.stopping:
                raise _ShopStop("手动停止")
            top = max(0, cy - 85)
            result = context.run_recognition("OCR_ShopEquipRedPrice", image[top:min(height, cy + 85), 1420:1890])
            best = result.best_result if result and result.hit else None
            if best is None or _digits(getattr(best, "text", "")) != 1_400_000:
                continue
            box = getattr(best, "box", None)
            if box is not None:
                price_y = top + box[1]
                # 价格靠近底边时购买/售罄按钮被屏幕截断，留给下屏完整露出后再判定。
                if price_y + 125 > height:
                    continue
                status_crop = image[price_y + 50:min(height, price_y + 145), 1450:1870]
            else:
                if cy >= height - 150:
                    continue
                status_crop = image[max(0, cy - 45):min(height, cy + 95), 1450:1870]
            status = context.run_recognition("OCR_ShopRowStatus", status_crop)
            if not (status and status.hit):
                return True
        return False
