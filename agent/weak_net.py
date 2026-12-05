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
        image = self.context.tasker.controller.post_screencap().wait().get()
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


class RecoveryGate:
    def __init__(self, threshold=3, cooldown=2.5, clock=time.monotonic):
        self.threshold = max(1, threshold)
        self.cooldown = max(0, cooldown)
        self.clock = clock
        self.misses = 0
        self.last_probe = float("-inf")

    def check(self, context, matched, recover):
        if context.tasker.stopping:
            return RecoveryStatus.STOPPED
        if matched:
            self.misses = 0
            return RecoveryStatus.OK
        self.misses += 1
        now = self.clock()
        if self.misses < self.threshold or now - self.last_probe < self.cooldown:
            return RecoveryStatus.OK
        self.last_probe = now
        result = recover()
        if context.tasker.stopping:
            return RecoveryStatus.STOPPED
        if result != RecoveryStatus.OK:
            self.misses = 0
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
