from dataclasses import dataclass, field
from enum import Enum
import time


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


class Session:
    def __init__(self, context):
        self.context = context
        self.generation = 0

    def invalidate(self):
        self.generation += 1

    def capture(self):
        job = self.context.tasker.controller.post_screencap().wait()
        # 截图失败时 Maa 的 get() 仍可能返回上一次缓存图像。
        image = job.get() if job.succeeded else None
        return Frame(image, time.monotonic(), self.generation)

    def _act(self, frame, method, *args):
        if self.context.tasker.stopping or frame.generation != self.generation:
            return False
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
    def __init__(self, context, action_error):
        super().__init__(context)
        self._frame = None
        self._action_error = action_error

    def capture(self):
        self._frame = None
        try:
            self._frame = super().capture()
        except RuntimeError:
            self._frame = Frame(None, time.monotonic(), self.generation)
        return self._frame

    def is_current(self, frame):
        return (frame is not None and frame is self._frame
                and frame.generation == self.generation and frame.image is not None)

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

    def recognize(self, frame, node, override=None):
        if self.is_current(frame):
            if override is not None:
                return self.context.run_recognition(node, frame.image, override)
            return self.context.run_recognition(node, frame.image)
        return None

    def visible(self, frame, node):
        result = self.recognize(frame, node)
        return result is not None and result.hit

    def click_at(self, frame, x, y):
        if not self.click(frame, x, y):
            raise self._action_error("控制器点击失败、画面已失效或任务已停止")

    def click_box(self, frame, box, dy=0, min_y=0):
        x, y, w, h = box
        self.click_at(frame, x + w // 2, max(min_y, y + h // 2 + dy))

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
            if recovered:
                self.invalidate()


class RecoveryGate:
    def __init__(self, threshold=3, cooldown=2.5, clock=time.monotonic, *,
                 miss_seconds=0, max_recoveries=3):
        self.threshold = max(1, threshold)
        self.cooldown = max(0, cooldown)
        self.clock = clock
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


def wait_until(context, predicate, timeout, interval=0.05, clock=time.monotonic, sleep=time.sleep):
    deadline = clock() + max(0, timeout)
    while not context.tasker.stopping:
        if predicate():
            return True
        remaining = deadline - clock()
        if remaining <= 0:
            break
        sleep(min(max(0.001, interval), remaining))
    return False
