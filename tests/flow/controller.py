"""Offline input assertions. No device connection or forwarding to another controller."""

from threading import Lock
from time import monotonic, monotonic_ns

from maa.controller import CustomController
from maa.define import MaaControllerFeatureEnum


def inside(x, y, rect):
    left, top, width, height = rect
    return left <= x < left + width and top <= y < top + height


class ScreenController(CustomController):
    def __init__(self, steps, images):
        self.steps = steps
        self.images = images
        self.index = 0
        self.reads = 0
        self.captures = [0] * len(steps)
        self.boundaries = []
        self.inputs = []
        self.last_input = None
        self.pressed = None
        self.double_tap = None
        self.error = None
        self.lock = Lock()
        super().__init__()

    def connect(self):
        return True

    def request_uuid(self):
        return "e7m-offline"

    def get_features(self):
        # Without touch support MaaFramework falls back to a click for LongPress.
        with self.lock:
            if "longPress" in self.steps[self.index]:
                return MaaControllerFeatureEnum.UseMouseDownAndUpInsteadOfClick
        return 0

    def screencap(self):
        with self.lock:
            if self.double_tap is not None:
                self.error = self.error or "unexpected capture between double taps"
            if self.steps[self.index].get("closed"):
                self.error = self.error or "unexpected capture after final input"
                raise AssertionError(self.error)
            step = self.steps[self.index]
            # Arena retries use a wall-clock window. Four captures can take longer than three seconds.
            elapsed = "holdSeconds" in step and monotonic() - self.last_input >= step["holdSeconds"]
            if elapsed and not self.reads:
                self.error = self.error or f"step {self.index + 1}: missed delayed frame {step['image']}"
            if elapsed or ("hold" in step and self.reads >= step["hold"]):
                self.index += 1
                self.reads = 0
                step = self.steps[self.index]
            self.captures[self.index] += 1
            self.reads += 1
            return self.images[step["image"]].copy()

    def _input(self, kind, *args):
        with self.lock:
            step = self.steps[self.index]
            self.boundaries.append((self.index, monotonic()))
            self.inputs.append((kind, *args))
            if self.error:
                return False
            valid = False
            if self.reads and "longPress" in step:
                expected = step["longPress"]
                if kind == "touch_down" and self.pressed is None and list(args[1:3]) == expected["point"]:
                    self.pressed = (args[0], monotonic_ns())
                    return True
                if kind == "touch_up" and self.pressed is not None:
                    contact, start = self.pressed
                    self.pressed = None
                    elapsed = args[1] - start
                    self.inputs[-1] = ("touch_up", args[0], elapsed, "ns")
                    valid = args[0] == contact and elapsed >= expected["duration"] * 1_000_000
            elif self.reads and kind == "click_key":
                valid = step.get("click_key") == args[0]
            elif self.reads and kind == "click" and "click" in step:
                valid = inside(*args, step["click"])
                if valid and step.get("doubleTap"):
                    if self.double_tap is None:
                        self.double_tap = args
                        return True
                    valid = args == self.double_tap
                    self.double_tap = None
            elif self.reads and kind == "swipe" and "swipe" in step:
                begin, end = step["swipe"]
                valid = inside(*args[:2], begin) and inside(*args[2:4], end)
            elif self.reads and kind in ("start_app", "stop_app"):
                valid = step.get(kind) == args[0]
            now = monotonic()
            if "minDelay" in step and (self.last_input is None or now - self.last_input < step["minDelay"]):
                valid = False
            if not valid:
                self.error = f"step {self.index + 1} {step}: unexpected {self.inputs[-1]}"
                return False
            self.last_input = now
            self.index += 1
            self.reads = 0
            return not step.get("driverError", False)

    def click(self, x, y):
        return self._input("click", x, y)

    def swipe(self, x1, y1, x2, y2, duration):
        return self._input("swipe", x1, y1, x2, y2, duration)

    def touch_down(self, contact, x, y, pressure):
        return self._input("touch_down", contact, x, y, pressure)

    def touch_up(self, contact):
        # The release callback only supplies a contact. All movement is rejected.
        return self._input("touch_up", contact, monotonic_ns())

    def reject(self, *args):
        return self._input("unsupported", *args)

    def start_app(self, intent):
        return self._input("start_app", intent)

    def stop_app(self, intent):
        return self._input("stop_app", intent)

    def click_key(self, key):
        return self._input("click_key", key)

    input_text = key_down = key_up = reject
    touch_move = scroll = relative_move = reject

    def shell(self, *args):
        self.reject(*args)
        return None
