import copy
from dataclasses import dataclass, field
from enum import Enum
import json
import time


_monotonic = lambda: time.monotonic()


NAVIGATION_MAX_AGE = 2.0


class ActionOutcome(Enum):
    DISPATCHED = "dispatched"
    DEFERRED = "deferred"
    UNCERTAIN = "uncertain"


class RecoveryStatus(Enum):
    OK = "ok"
    RECOVERED_IN_PLACE = "recovered_in_place"
    RETURNED_HOME = "returned_home"
    FAILED = "failed"
    STOPPED = "stopped"


class OperationStatus(Enum):
    CONFIRMED = "confirmed"
    NOT_EXECUTED = "not_executed"
    UNCERTAIN = "uncertain"


@dataclass
class PendingOperation:
    kind: str
    target: object = None
    currency: str = ""
    quantity: int = 0
    price: int = 0
    before: object = None
    phase: str = "pending"
    evidence: dict = field(default_factory=dict)
    status: OperationStatus = OperationStatus.UNCERTAIN

    def log(self):
        return (f"[待核查未决交易] 类型={self.kind} 目标={self.target} "
                f"币种={self.currency} 数量={self.quantity} 价格={self.price} "
                f"操作前={self.before} 阶段={self.phase} 证据={self.evidence}")


@dataclass(frozen=True)
class Frame:
    image: object
    captured_at: float
    generation: int
    seq: int = 0


class Session:
    def __init__(self, context, *, clock=None):
        self.context = context
        self.clock = _monotonic if clock is None else clock
        self.generation = 0
        self._seq = 0

    def _new_frame(self, image):
        self._seq += 1
        return Frame(image, self.clock(), self.generation, self._seq)

    def invalidate(self):
        self.generation += 1

    def capture(self):
        job = self.context.tasker.controller.post_screencap().wait()
        # 截图失败时 Maa 的 get() 仍可能返回上一次缓存图像。
        image = job.get() if job.succeeded else None
        return self._new_frame(image)

    def _act(self, frame, method, *args):
        if self.context.tasker.stopping or frame.generation != self.generation:
            return False
        return self._post(method, *args)

    def _post(self, method, *args):
        try:
            result = getattr(self.context.tasker.controller, method)(*args).wait()
            return bool(result.succeeded) and not self.context.tasker.stopping
        finally:
            self.invalidate()

    def click(self, frame, x, y):
        return self._act(frame, "post_click", x, y)

    def swipe(self, frame, x1, y1, x2, y2, duration):
        return self._act(frame, "post_swipe", x1, y1, x2, y2, duration)


class FrameSession(Session):
    def __init__(self, context, action_error, *, clock=None, on_capture=None):
        super().__init__(context, clock=clock)
        self._frame = None
        self._results = {}
        self._roi_cache = {}
        self._action_error = action_error
        self._on_capture = on_capture

    def invalidate(self):
        self._results.clear()
        super().invalidate()

    def capture(self):
        self._results.clear()
        self._frame = None
        if self._on_capture is not None:
            self._on_capture()
        try:
            self._frame = super().capture()
        except RuntimeError:
            self._frame = self._new_frame(None)
        return self._frame

    def poll_frames(self, timeout, interval, *, accept=None, stop_error=None,
                    check_stop_after_capture=False, clip_interval=False, slow_capture=False):
        """在截止时间前开始截屏，交帧后在迭代继续时等待下一轮。

        check_stop_after_capture 同时在交帧前和休眠前检查停止状态。
        slow_capture 允许慢截图延长轮询，但不交付达到六秒上限的帧。
        """
        if accept is None:
            accept = self.is_current
        started = self.clock()
        deadline = started + timeout
        while self.clock() < deadline:
            if self.context.tasker.stopping:
                if stop_error is not None:
                    raise stop_error()
                return
            if slow_capture:
                before = self.clock()
            frame = self.capture()
            if slow_capture:
                now = self.clock()
                if now >= started + 6.0:
                    return
                if now - before >= 0.5:
                    deadline = min(started + 6.0, max(deadline, now + 1.0))
            if accept(frame) and (not check_stop_after_capture or not self.context.tasker.stopping):
                yield frame
            if not check_stop_after_capture or not self.context.tasker.stopping:
                delay = interval() if callable(interval) else interval
                if clip_interval:
                    delay = max(0.0, min(delay, deadline - self.clock()))
                time.sleep(delay)

    def is_current(self, frame):
        return (frame is not None and frame is self._frame
                and frame.generation == self.generation and frame.image is not None)

    def frame_age(self, frame):
        return self.clock() - frame.captured_at

    def is_fresh(self, frame, max_age=0.8):
        return self.is_current(frame) and self.frame_age(frame) <= max_age

    def _dispatch_frame(self, frame, target, max_age, reverify, refresh=False):
        if self.context.tasker.stopping or (not refresh and not self.is_current(frame)):
            return None, None
        if refresh or not self.is_fresh(frame, max_age):
            frame = self.capture()
            if reverify is None or not self.is_current(frame) or self.context.tasker.stopping:
                return None, None
            # 本次输入以重截帧的复核结果为准，避免慢设备反复重截。
            target = reverify(frame)
        return frame, target

    def _dispatch(self, frame, method, *args):
        if not self.is_current(frame) or self.context.tasker.stopping:
            return ActionOutcome.DEFERRED
        try:
            if self._post(method, *args):
                return ActionOutcome.DISPATCHED
        except Exception:
            pass
        return ActionOutcome.UNCERTAIN

    def dispatch_box(self, frame, box, *, max_age=0.8, reverify=None, refresh=False, dy=0, min_y=0):
        """refresh 用于跨帧保留的操作意图，复核结果提供新的点击框。"""
        frame, box = self._dispatch_frame(frame, box, max_age, reverify, refresh)
        if box is None or box is False:
            return ActionOutcome.DEFERRED
        return self._dispatch(frame, "post_click", *self._box_center(box, dy, min_y))

    def dispatch_node(self, frame, node, *, allowed=None, dy=0, min_y=0):
        def find_box(check):
            result = self.recognize(check, node)
            return result.box if result and result.hit else None

        def reverify(check):
            if allowed is None or allowed(check):
                return find_box(check)

        box = find_box(frame)
        if box is None:
            return ActionOutcome.DEFERRED
        return self.dispatch_box(frame, box, reverify=reverify, dy=dy, min_y=min_y)

    def dispatch_key(self, frame, method, key, *, max_age=0.8, reverify=None):
        frame, confirmed = self._dispatch_frame(frame, True, max_age, reverify)
        if not confirmed:
            return ActionOutcome.DEFERRED
        return self._dispatch(frame, method, key)

    def clear(self):
        self._frame = None
        self.invalidate()

    def _act(self, frame, method, *args):
        if not self.is_current(frame):
            return False
        try:
            return super()._act(frame, method, *args)
        except Exception as exc:
            raise self._action_error(f"控制器动作结果不明：{method}") from exc

    @staticmethod
    def _shift_box(box, dx: int, dy: int):
        if box is None:
            return None
        if hasattr(box, "x") and hasattr(box, "y") and hasattr(box, "w") and hasattr(box, "h"):
            return type(box)(box.x + dx, box.y + dy, box.w, box.h)
        if isinstance(box, list) and len(box) == 4:
            return [box[0] + dx, box[1] + dy, box[2], box[3]]
        if isinstance(box, tuple) and len(box) == 4:
            return (box[0] + dx, box[1] + dy, box[2], box[3])
        return box

    @classmethod
    def _shift_item(cls, item, dx: int, dy: int):
        if item is None or getattr(item, "box", None) is None:
            return item
        cloned = copy.copy(item)
        cloned.box = cls._shift_box(item.box, dx, dy)
        return cloned

    @classmethod
    def _shift_recognition(cls, result, dx: int, dy: int):
        if result is None or (dx == 0 and dy == 0):
            return result
        shifted = copy.copy(result)
        if getattr(shifted, "box", None) is not None:
            shifted.box = cls._shift_box(shifted.box, dx, dy)
        if getattr(shifted, "best_result", None) is not None:
            shifted.best_result = cls._shift_item(shifted.best_result, dx, dy)
        for attr in ("all_results", "filtered_results"):
            items = getattr(shifted, attr, None)
            if isinstance(items, list):
                setattr(shifted, attr, [cls._shift_item(item, dx, dy) for item in items])
            elif isinstance(items, tuple):
                setattr(shifted, attr, tuple(cls._shift_item(item, dx, dy) for item in items))
        return shifted

    def _crop_roi(self, node, recognition):
        getter = getattr(self.context, "get_node_data", None)
        try:
            data = getter(node) if callable(getter) else None
        except Exception:
            return None
        if data is None:
            data = {}
        if not isinstance(data, dict) or data.get("inverse"):
            return None
        base = data.get("recognition", {})
        if not isinstance(base, dict):
            return None
        update = recognition or {}
        if update.get("type", base.get("type")) not in ("OCR", "TemplateMatch"):
            return None
        param = base.get("param", {})
        changed = update.get("param", {})
        # MaaFramework 会为固定 ROI 序列化默认的零偏移。
        if (not isinstance(param, dict) or not isinstance(changed, dict)
                or param.get("roi_offset", [0, 0, 0, 0]) != [0, 0, 0, 0]
                or "roi_offset" in changed):
            return None
        roi = changed.get("roi", param.get("roi"))
        if not (isinstance(roi, (list, tuple)) and len(roi) == 4
                and all(type(v) is int for v in roi)):
            return None
        return tuple(roi)

    def _crop_recognition(self, node, image, override):
        shape = getattr(image, "shape", None)
        if shape is None or len(shape) < 2:
            return None
        recognition = None
        if override is not None:
            if not isinstance(override, dict) or override.keys() != {node}:
                return None
            update = override[node]
            if not isinstance(update, dict) or update.keys() != {"recognition"}:
                return None
            recognition = update["recognition"]
            if not isinstance(recognition, dict):
                return None
        if recognition is None:
            if node not in self._roi_cache:
                self._roi_cache[node] = self._crop_roi(node, None)
            roi = self._roi_cache[node]
        else:
            roi = self._crop_roi(node, recognition)
        if roi is None:
            return None
        x, y, w, h = roi
        img_h, img_w = shape[:2]
        if (x < 0 or y < 0 or w <= 0 or h <= 0 or x + w > img_w or y + h > img_h
                or w * h * 10 >= img_w * img_h * 9):
            return None
        local = copy.deepcopy(recognition) if recognition is not None else {}
        local.setdefault("param", {})["roi"] = [0, 0, w, h]
        return image[y:y+h, x:x+w].copy(), {node: {"recognition": local}}, (x, y)

    def recognize(self, frame, node, override=None):
        if self.context.tasker.stopping or not self.is_current(frame):
            return None
        key = (frame.seq, node, json.dumps(override, sort_keys=True, separators=(",", ":"))
               if override is not None else None)
        if key not in self._results:
            image = frame.image
            crop_offset = None
            args = () if override is None else (override,)
            cropped = self._crop_recognition(node, image, override)
            if cropped is not None:
                image, local_override, crop_offset = cropped
                args = (local_override,)
            result = self.context.run_recognition(node, image, *args)
            if result is None or self.context.tasker.stopping or not self.is_current(frame):
                return None
            if crop_offset is not None:
                result = self._shift_recognition(result, *crop_offset)
            self._results[key] = result
        return self._results[key]

    def visible(self, frame, node):
        result = self.recognize(frame, node)
        return result is not None and result.hit

    def find_box(self, frame, node):
        result = self.recognize(frame, node)
        if result and result.hit and result.box is not None:
            return tuple(result.box)
        return None

    def click_at(self, frame, x, y):
        if not self.click(frame, x, y):
            raise self._action_error("控制器点击失败、画面已失效或任务已停止")

    @staticmethod
    def _box_center(box, dy=0, min_y=0):
        x, y, w, h = box
        return x + w // 2, max(min_y, y + h // 2 + dy)

    def click_box(self, frame, box, dy=0, min_y=0):
        self.click_at(frame, *self._box_center(box, dy, min_y))

    def click_node(self, frame, node):
        result = self.recognize(frame, node)
        if result is not None and result.hit and result.box is not None:
            self.click_box(frame, result.box)
            return True
        return False

    def key(self, frame, method, key):
        if not self._act(frame, method, key):
            raise self._action_error("控制器按键失败、画面已失效或任务已停止")

    def recover(self, frame, check, **kwargs):
        if not self.is_current(frame):
            return False
        recovered = True
        try:
            recovered = check(self.context, frame.image, **kwargs)
            return recovered
        finally:
            self._results.clear()
            if recovered:
                self.invalidate()


class RecoveryGate:
    def __init__(self, threshold=3, cooldown=2.5, clock=None, *,
                 miss_seconds=0, max_recoveries=3):
        self.threshold = max(1, threshold)
        self.cooldown = max(0, cooldown)
        self.clock = _monotonic if clock is None else clock
        self.miss_seconds = miss_seconds
        self.max_recoveries = max_recoveries
        self.recoveries = 0
        self.misses = 0
        self.first_miss = None
        self.last_probe = float("-inf")

    def check(self, context, matched, recover):
        if context.tasker.stopping:
            return RecoveryStatus.STOPPED
        if matched:
            self.misses = 0
            self.first_miss = None
            return RecoveryStatus.OK
        self.misses += 1
        now = self.clock()
        if self.first_miss is None:
            self.first_miss = now
        if (self.misses < self.threshold or now < self.first_miss + self.miss_seconds
                or now - self.last_probe < self.cooldown):
            return RecoveryStatus.OK
        if self.recoveries >= self.max_recoveries:
            return RecoveryStatus.FAILED
        self.last_probe = now
        result = recover()
        if context.tasker.stopping:
            return RecoveryStatus.STOPPED
        if result != RecoveryStatus.OK:
            self.misses = 0
            self.first_miss = None
            self.recoveries += 1
        return result


def wait_until(context, predicate, timeout, interval=0.05, clock=_monotonic, sleep=time.sleep):
    deadline = clock() + max(0, timeout)
    while not context.tasker.stopping:
        if predicate():
            return True
        remaining = deadline - clock()
        if remaining <= 0:
            break
        sleep(min(max(0.001, interval), remaining))
    return False
