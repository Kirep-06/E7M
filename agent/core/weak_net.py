import copy
from dataclasses import dataclass, field
from enum import Enum
import json
import re
import time

import cv2
import numpy as np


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


@dataclass(frozen=True)
class RecoveryResult:
    status: RecoveryStatus
    verified: bool
    kind: str
    elapsed: float


class FrameBlocked(RuntimeError):
    """输入所依据的帧被网络横幅遮挡。"""


_BLOCKED_TYPES = {}


def _blocked_error(base):
    """让遮挡异常同时属于会话的动作异常，未适配模块按原有异常分支干净退出。"""
    message = "画面被网络横幅遮挡，已拦截输入"
    if not (isinstance(base, type) and issubclass(base, Exception)) or issubclass(FrameBlocked, base):
        return FrameBlocked(message)
    if base not in _BLOCKED_TYPES:
        _BLOCKED_TYPES[base] = type(f"FrameBlocked{base.__name__}", (FrameBlocked, base), {})
    return _BLOCKED_TYPES[base](message)


@dataclass
class NetBudget:
    failures: int = 0
    unproductive: int = 0
    recovery_seq: int = 0
    last_blocked: bool = False
    verify_by: float | None = None
    relogin_seq: int = 0
    uncertain_actions: int = 0

    @property
    def recoveries(self):
        return self.recovery_seq

    @property
    def exhausted(self):
        return self.short_recovery_exhausted or self.unproductive >= 6

    @property
    def short_recovery_exhausted(self):
        return self.failures >= 3

    def expire(self, now):
        if self.verify_by is not None and now >= self.verify_by:
            self.failures += 1
            self.verify_by = None

    def on_episode(self, result, now):
        self.expire(now)
        if result.status == RecoveryStatus.FAILED:
            self.failures += 1
        elif result.status in (RecoveryStatus.RECOVERED_IN_PLACE, RecoveryStatus.RETURNED_HOME):
            self.recovery_seq += 1
            if result.status == RecoveryStatus.RETURNED_HOME and result.kind == "title":
                self.relogin_seq += 1
            self.unproductive += 1
            if result.verified:
                self.failures = 0
                self.verify_by = None
            elif self.verify_by is None:
                self.verify_by = now + 6

    def mark_progress(self):
        if not self.last_blocked:
            self.uncertain_actions = 0
            self.failures = self.unproductive = 0
            self.verify_by = None


def fingerprint(image):
    if not isinstance(image, np.ndarray):
        return None
    small = cv2.resize(image, (16, 9), interpolation=cv2.INTER_AREA)
    return cv2.cvtColor(small, cv2.COLOR_BGR2GRAY).astype(np.int16)


def changed(previous, current):
    return previous is None or current is None or np.abs(previous - current).mean() > 2


class BannerDetector:
    def __init__(self):
        self.rules = None
        self.negative = None
        self.negative_until = 0

    def tinted(self, context, image):
        if not isinstance(image, np.ndarray) or image.shape != (1080, 1920, 3):
            return False
        if self.rules is None:
            self.rules = []
            for node in ("Find_NetBannerLeft", "Find_NetBannerRight"):
                getter = getattr(context, "get_node_data", None)
                data = getter(node) if getter else None
                if not isinstance(data, dict) or "recognition" not in data:
                    self.rules = []
                    break
                param = data["recognition"]["param"]
                self.rules.append((param["roi"], param["method"],
                                   np.array(param["lower"], np.uint8).reshape(3),
                                   np.array(param["upper"], np.uint8).reshape(3), param["count"]))
        for (x, y, w, h), method, lower, upper, count in self.rules:
            hsv = cv2.cvtColor(image[y:y+h, x:x+w], method)
            if cv2.countNonZero(cv2.inRange(hsv, lower, upper)) < count:
                return False
        return bool(self.rules)

    def blocked(self, context, image, clock):
        if not self.tinted(context, image):
            return False
        sample = fingerprint(image)
        if clock() < self.negative_until and not changed(self.negative, sample):
            return False
        result = context.run_recognition("OCR_NetReconnectBanner", image)
        if result and result.hit:
            self.negative = None
            return True
        self.negative, self.negative_until = sample, clock() + 3
        return False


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
    baseline: dict = field(default_factory=dict)

    @property
    def resolution(self):
        return {OperationStatus.CONFIRMED: "EXECUTED", OperationStatus.NOT_EXECUTED: "NOT_EXECUTED",
                OperationStatus.UNCERTAIN: "UNRESOLVED"}[self.status]

    def log(self):
        tag = "交易裁决" if self.baseline and self.status is not OperationStatus.UNCERTAIN else "待核查未决交易"
        verdict = f" 裁决={self.resolution}" if self.baseline else ""
        return (f"[{tag}] 类型={self.kind} 目标={self.target} "
                f"币种={self.currency} 数量={self.quantity} 价格={self.price} "
                f"操作前={self.before} 阶段={self.phase}{verdict} 证据={self.evidence}")


@dataclass(frozen=True)
class Frame:
    image: object
    captured_at: float
    generation: int
    seq: int = 0
    blocked: bool = False
    input_epoch: int = 0


class Session:
    def __init__(self, context, *, clock=None, net=None):
        self.context = context
        self.clock = _monotonic if clock is None else clock
        if net is None:
            from agent.core.network_recovery import task_recovery_guard
            net = task_recovery_guard(context, clock=self.clock)
        self.net = net
        self.expected_node = None
        self.paused = 0.0
        self.net_event = None
        self.generation = 0
        self._seq = 0

    def _new_frame(self, image, *, classify=True):
        self._seq += 1
        captured_at = self.clock()
        blocked = classify and self.net.classify(self.context, image)
        return Frame(image, captured_at, self.generation, self._seq, blocked, self.net.input_epoch)

    def invalidate(self):
        self.generation += 1

    def capture(self):
        job = self.context.tasker.controller.post_screencap().wait()
        # 截图失败时 Maa 的 get() 仍可能返回上一次缓存图像。
        image = job.get() if job.succeeded else None
        return self._new_frame(image)

    def _act(self, frame, method, *args):
        if frame.blocked:
            raise FrameBlocked()
        if (self.context.tasker.stopping or frame.generation != self.generation
                or not self.net.input_allowed(frame.input_epoch)):
            return False
        return self._post(method, *args)

    def _post(self, method, *args):
        try:
            result = getattr(self.context.tasker.controller, method)(*args).wait()
            if result.succeeded:
                self.net.budget.uncertain_actions = 0
                return not self.context.tasker.stopping
            return False
        finally:
            self.invalidate()

    def click(self, frame, x, y):
        return self._act(frame, "post_click", x, y)

    def swipe(self, frame, x1, y1, x2, y2, duration):
        return self._act(frame, "post_swipe", x1, y1, x2, y2, duration)


def crop_thumb(image, roi, size):
    """按 (x, y, w, h) 裁剪，缩放到给定的 (宽, 高)。"""
    x, y, width, height = roi
    return cv2.resize(image[y:y + height, x:x + width], size, interpolation=cv2.INTER_AREA)


class MotionSettler:
    """以静止区间首帧为基准，按采集时间判定是否落稳。"""

    def __init__(self, threshold, seconds):
        self.threshold = threshold
        self.seconds = seconds
        self.reset()

    def reset(self):
        self.anchor = None
        self.since = None

    def observe(self, sample, captured_at):
        if (self.anchor is None or self.anchor.shape != sample.shape
                or cv2.absdiff(self.anchor, sample).mean() > self.threshold):
            self.anchor = sample.copy()
            self.since = captured_at
            return False
        return captured_at - self.since >= self.seconds


class FrameView:
    """单帧只读视图，所有识别结果由会话缓存和失效。"""

    __slots__ = ("screen", "frame")

    def __init__(self, screen, frame):
        self.screen = screen
        self.frame = frame

    @property
    def captured_at(self):
        return self.frame.captured_at

    @property
    def image(self):
        return self.frame.image

    @staticmethod
    def ocr_override(node, roi, kind="OCR"):
        if roi is None:
            return None
        recognition = {"param": {"roi": list(roi)}}
        if kind is not None:
            recognition["type"] = kind
        return {node: {"recognition": recognition}}

    def result(self, node, roi=None, kind="OCR"):
        return self.screen.recognize(self.frame, node, self.ocr_override(node, roi, kind))

    def visible(self, node, roi=None, kind="OCR"):
        result = self.result(node, roi, kind)
        return bool(result and result.hit)

    def boxes(self, node, roi=None, kind="OCR"):
        result = self.result(node, roi, kind)
        if not result or not result.hit:
            return []
        return [m.box for m in result.filtered_results if getattr(m, "box", None) is not None]

    def box(self, node, roi=None, kind="OCR"):
        result = self.result(node, roi, kind)
        if result and result.hit:
            if getattr(result, "box", None) is not None:
                return result.box
            for match in getattr(result, "filtered_results", ()):
                if getattr(match, "box", None) is not None:
                    return match.box
        return None

    def text(self, node):
        result = self.result(node)
        return str(getattr(result.best_result, "text", "")).strip() if result and result.hit else ""

    def words_with_boxes(self, node, roi=None):
        result = self.result(node, roi)
        if not result or not result.hit:
            return []
        return [(re.sub(r"\s+", "", m.text), m.box) for m in result.filtered_results]

    def words(self, node, roi=None):
        return [word for word, _ in self.words_with_boxes(node, roi)]

    @staticmethod
    def parse_int(words, *, strict=True):
        if isinstance(words, str):
            text = words
        elif len(words) == 1:
            text = words[0]
        else:
            return None
        text = text.replace(",", "").replace("，", "")
        if strict:
            return int(text) if text.isdecimal() else None
        match = re.search(r"\d+", text)
        return int(match.group()) if match else None


_DEFAULT_AGE = object()


class FrameSession(Session):
    def view(self, frame):
        return FrameView(self, frame)

    def __init__(self, context, action_error, *, clock=None, on_capture=None, net=None, cache_misses=False):
        super().__init__(context, clock=clock, net=net)
        self._frame = None
        self._results = {}
        self._roi_cache = {}
        self._action_error = action_error
        self._on_capture = on_capture
        self._cache_misses = cache_misses

    def invalidate(self):
        self._results.clear()
        super().invalidate()

    @property
    def current_frame(self):
        return self._frame

    def adopt(self, image, *, classify=True):
        self._results.clear()
        self._frame = self._new_frame(image, classify=classify)
        return self._frame

    def capture(self):
        self._results.clear()
        self._frame = None
        if self._on_capture is not None:
            self._on_capture()
        try:
            self._frame = super().capture()
        except RuntimeError:
            self._frame = self._new_frame(None)
        frame = self._frame
        if (self.net.budget.verify_by is not None and self.expected_node and not frame.blocked
                and self.visible(frame, self.expected_node)):
            self.net.mark_progress()
        return frame

    def recover_blocked(self, frame, expected_node=None):
        if not self.is_current(frame):
            raise _blocked_error(self._action_error)
        try:
            return self.net.resolve_blocked(self.context, frame.image, expected_node)
        finally:
            self.invalidate()

    def take_home(self):
        event, self.net_event = self.net_event, None
        return event == RecoveryStatus.RETURNED_HOME

    def poll_frames(self, timeout, interval, *, accept=None, stop_error=None,
                    check_stop_after_capture=False, clip_interval=False, slow_capture=False, can_recover=None):
        """在截止时间前开始截屏，交帧后在迭代继续时等待下一轮。

        check_stop_after_capture 同时在交帧前和休眠前检查停止状态。
        slow_capture 允许慢截图延长轮询，但不交付达到六秒上限的帧。
        can_recover 在检测到重连遮挡时决定是否熔断本轮轮询。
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
            if self.net_event is not None:
                return
            before = self.clock()
            frame = self.capture()
            if frame.blocked:
                if can_recover is not None and (self.context.tasker.stopping or not can_recover()):
                    return
                status = self.recover_blocked(frame, self.expected_node)
                if status == RecoveryStatus.RETURNED_HOME:
                    self.net_event = status
                    return
                paused = self.clock() - before
                self.paused += paused
                started += paused
                deadline += paused
                continue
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
                and frame.generation == self.generation and frame.image is not None
                and frame.input_epoch == self.net.input_epoch)

    def accepts_input(self, frame):
        return (self.is_current(frame) and not frame.blocked and not self.context.tasker.stopping
                and self.net.input_allowed(frame.input_epoch))

    def frame_age(self, frame):
        return self.clock() - frame.captured_at

    def is_fresh(self, frame, max_age=0.8):
        return self.is_current(frame) and (max_age is None or self.frame_age(frame) <= max_age)

    def _dispatch_frame(self, frame, target, max_age, reverify, refresh=False):
        if frame is not None and frame.blocked:
            return None, None
        if self.context.tasker.stopping or (not refresh and not self.is_current(frame)):
            return None, None
        if refresh or not self.is_fresh(frame, max_age):
            frame = self.capture()
            if frame.blocked or reverify is None or not self.is_current(frame) or self.context.tasker.stopping:
                return None, None
            # 本次输入以重截帧的复核结果为准，避免慢设备反复重截。
            target = reverify(frame)
        return frame, target

    def _dispatch(self, frame, method, *args):
        if frame.blocked:
            raise _blocked_error(self._action_error)
        if not self.accepts_input(frame):
            return ActionOutcome.DEFERRED
        try:
            if self._post(method, *args):
                return ActionOutcome.DISPATCHED
        except Exception:
            pass
        return ActionOutcome.UNCERTAIN

    def _send_action(self, frame, method, *args, max_age):
        outcome = self._dispatch(frame, method, *args)
        if max_age is None and outcome is ActionOutcome.UNCERTAIN:
            if self.context.tasker.stopping:
                return ActionOutcome.DEFERRED
            self.net.budget.uncertain_actions += 1
            if self.net.budget.uncertain_actions >= 3:
                raise self._action_error(f"连续三次控制器动作结果不明：{method}")
        return outcome

    def dispatch_box(self, frame, box, *, max_age=0.8, reverify=None, refresh=False, dy=0, min_y=0):
        """refresh 用于跨帧保留的操作意图，复核结果提供新的点击框。"""
        frame, box = self._dispatch_frame(frame, box, max_age, reverify, refresh)
        if box is None or box is False:
            return ActionOutcome.DEFERRED
        return self._send_action(frame, "post_click", *self._box_center(box, dy, min_y), max_age=max_age)

    def dispatch_node(self, frame, node, *, allowed=None, max_age=_DEFAULT_AGE, reverify=None, dy=0, min_y=0):
        if frame.blocked:
            return ActionOutcome.DEFERRED
        def find_box(check):
            result = self.recognize(check, node)
            return result.box if result and result.hit else None

        if max_age is _DEFAULT_AGE:
            max_age = 0.8 if allowed or reverify else None

        def check_node(check):
            if allowed is None or allowed(check):
                return find_box(check)

        box = find_box(frame)
        if box is None:
            return ActionOutcome.DEFERRED
        return self.dispatch_box(frame, box, max_age=max_age, reverify=reverify or check_node, dy=dy, min_y=min_y)

    def dispatch_key(self, frame, method, key, *, max_age=_DEFAULT_AGE, reverify=None):
        if max_age is _DEFAULT_AGE:
            max_age = 0.8 if reverify else None
        frame, confirmed = self._dispatch_frame(frame, True, max_age, reverify)
        if not confirmed:
            return ActionOutcome.DEFERRED
        return self._send_action(frame, method, key, max_age=max_age)

    def clear(self):
        self._frame = None
        self.invalidate()

    def _act(self, frame, method, *args):
        if frame.blocked:
            raise _blocked_error(self._action_error)
        if not self.is_current(frame):
            return False
        try:
            return super()._act(frame, method, *args)
        except FrameBlocked:
            raise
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
            if self.context.tasker.stopping or not self.is_current(frame):
                return None
            if result is None and not self._cache_misses:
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


def observe_after(screen, inspect, *, window, net, frames=None):
    """等待入口回包，返回 inspect 的命中结果和最近一次核验的帧。"""
    if frames is None:
        def frames(session, timeout, interval=0.03):
            return session.poll_frames(timeout, interval, clip_interval=True)

    started = screen.clock() - screen.paused
    probed = False
    previous = last = None
    rounds = 0

    def interval():
        if after_probe:
            return 0.0
        if screen.clock() - screen.paused - started < 2.5:
            return 0.03
        return (0.3, 0.6, 1.0)[min(max(rounds - 1, 0), 2)]

    after_probe = False
    for last in frames(screen, timeout=window, interval=interval):
        slow = screen.clock() - screen.paused - started >= 2.5
        if after_probe:
            after_probe = False
        elif slow and not probed:
            probed = after_probe = True
            screen.recover(last, net.check_or_raise, expected_node=screen.expected_node, blocked=False)
            continue
        elif slow:
            rounds += 1
            sample = fingerprint(last.image)
            different = changed(previous, sample)
            if not different and rounds % 2:
                continue
            previous = sample
        result = inspect(last)
        if result is not None:
            return result, last

    # 慢识别可能已跨过截止时间；对窗口末尾的新帧作最后一次核验。
    final = next(frames(screen, timeout=0.6), None)
    return (inspect(final), final) if final is not None else (None, None)


class RecoveryGate:
    def __init__(self, threshold=3, cooldown=2.5, clock=None, *,
                 miss_seconds=0, net=None):
        self.threshold = max(1, threshold)
        self.cooldown = max(0, cooldown)
        self.clock = _monotonic if clock is None else clock
        self.miss_seconds = miss_seconds
        self.budget = net.budget if net is not None else NetBudget()
        self.mark_progress = net.mark_progress if net is not None else self.budget.mark_progress
        self.misses = 0
        self.first_miss = None
        self.last_probe = float("-inf")

    @property
    def recovery_seq(self):
        return self.budget.recovery_seq

    recoveries = recovery_seq

    def check(self, context, matched, recover):
        if context.tasker.stopping:
            return RecoveryStatus.STOPPED
        if matched and not self.budget.last_blocked:
            # 连续命中同一页面不能证明上一次控制器输入已生效。
            if not self.budget.uncertain_actions or self.misses or self.budget.verify_by is not None:
                self.mark_progress()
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
        if self.budget.exhausted:
            return RecoveryStatus.FAILED
        self.last_probe = now
        result = recover()
        if context.tasker.stopping:
            return RecoveryStatus.STOPPED
        if result != RecoveryStatus.OK:
            self.misses = 0
            self.first_miss = None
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
