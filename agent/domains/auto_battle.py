import time

import cv2
import numpy as np

from agent.core.weak_net import ActionOutcome


class AutoBattleGuard:
    """在战斗帧之间确认自动战斗状态，并限制重复点击。"""

    ICON_BOX = (1660, 22, 58, 52)

    def __init__(self, cooldown=1.0, max_attempts=4, *, stability_box=None, confirm_on_motion=False):
        self.cooldown = cooldown
        self.max_attempts = max_attempts
        self.stability_box = stability_box
        self.confirm_on_motion = confirm_on_motion
        self.reset()

    def reset(self):
        self.confirmed_on = False
        self._attempts = 0
        self._retry_at = float("-inf")
        self.interrupt()
        self._icon_box = self.ICON_BOX

    def interrupt(self):
        self._misses = 0
        self._previous_off = None

    @property
    def observing_off(self):
        return self._previous_off is not None and self._attempts < self.max_attempts

    @staticmethod
    def _crop(image, box):
        if not isinstance(image, np.ndarray) or image.ndim != 3 or image.shape[2] < 3:
            return None
        x, y, width, height = box
        if (min(x, y) < 0 or min(width, height) <= 0
                or x + width > image.shape[1] or y + height > image.shape[0]):
            return None
        return image[y:y + height, x:x + width, :3]

    @staticmethod
    def _has_glow(icon):
        if icon is None:
            return False
        hsv = cv2.cvtColor(icon, cv2.COLOR_BGR2HSV)
        glow = cv2.inRange(hsv, (35, 80, 0), (105, 255, 255))
        return cv2.countNonZero(glow) / glow.size >= 0.12

    def step_frame(self, screen, frame, *, battle_ready, battle_ending, find_off_box, click_box):
        return self.step(
            frame.image if frame is not None else None,
            battle_ready=battle_ready, battle_ending=battle_ending,
            find_off_box=lambda _: find_off_box(frame), click_box=click_box,
            is_stopping=lambda: screen.context.tasker.stopping,
            captured_at=frame.captured_at if frame is not None else None, clock=screen.clock,
        )

    def step(self, image, *, battle_ready, battle_ending, find_off_box, click_box,
             is_stopping=None, now=None, captured_at=None, clock=None):
        if battle_ending or (is_stopping is not None and is_stopping()):
            self.interrupt()
            return False
        if self.confirmed_on:
            return False
        if not battle_ready:
            self.interrupt()
            return False

        box = find_off_box(image)
        clock = time.monotonic if clock is None else clock
        timestamp = captured_at if captured_at is not None else (clock() if now is None else now)
        if box is None:
            self._misses += 1
            if self._has_glow(self._crop(image, self._icon_box)):
                self._previous_off = None
                self.confirmed_on = True
            elif self._misses >= 2 or (self._previous_off is not None and timestamp - self._previous_off[2] > 1.5):
                self._previous_off = None
            return False

        self._misses = 0
        self._icon_box = tuple(box)
        icon = self._crop(image, self.stability_box or self._icon_box)
        previous = self._previous_off
        if icon is None:
            self._previous_off = None
            return False
        if previous is None or previous[0] != self._icon_box or previous[1].shape != icon.shape:
            self._previous_off = (self._icon_box, icon.copy(), timestamp)
            return False
        if timestamp < previous[2] + 0.16:
            return False
        if cv2.absdiff(previous[1], icon).mean() >= 4.0:
            self._previous_off = (self._icon_box, icon.copy(), timestamp)
            self.confirmed_on = self.confirm_on_motion
            return False
        if self._attempts >= self.max_attempts or timestamp < self._retry_at:
            return False
        if is_stopping is not None and is_stopping():
            self.interrupt()
            return False
        self._previous_off = None
        try:
            clicked = click_box(box)
        except Exception:
            self._record_attempt(clock() if now is None else now)
            raise
        if clicked is ActionOutcome.DEFERRED:
            return False
        self._record_attempt(clock() if now is None else now)
        if clicked is False:
            self._attempts = self.max_attempts
            return False
        return True

    def _record_attempt(self, now):
        self._attempts += 1
        self._retry_at = now + self.cooldown
