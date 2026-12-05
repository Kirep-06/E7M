import time

import cv2
import numpy as np


class AutoBattleGuard:
    """在战斗帧之间确认自动战斗状态，并限制重复点击。"""

    ICON_BOX = (1660, 22, 58, 52)

    def __init__(self, cooldown=1.0, max_attempts=4):
        self.cooldown = cooldown
        self.max_attempts = max_attempts
        self.reset()

    def reset(self):
        self.confirmed_on = False
        self._attempts = 0
        self._retry_at = float("-inf")
        self._clear_observation()
        self._icon_box = self.ICON_BOX

    def _clear_observation(self):
        self._misses = 0
        self._previous_off = None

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

    def step(self, image, *, battle_ready, battle_ending, find_off_box, click_box,
             is_stopping=None, now=None):
        if battle_ending or (is_stopping is not None and is_stopping()):
            self._clear_observation()
            return
        if self.confirmed_on:
            return
        if not battle_ready:
            self._clear_observation()
            return

        box = find_off_box(image)
        if box is None:
            self._previous_off = None
            self._misses += 1
            self.confirmed_on = (self._attempts > 0 and self._misses >= 2
                                 or self._has_glow(self._crop(image, self._icon_box)))
            return

        self._misses = 0
        self._icon_box = box
        icon = self._crop(image, box)
        previous = self._previous_off
        self._previous_off = icon.copy() if icon is not None else None
        if (previous is None or icon is None or previous.shape != icon.shape
                or cv2.absdiff(previous, icon).mean() >= 4.0):
            return

        timestamp = time.monotonic() if now is None else now
        if self._attempts >= self.max_attempts or timestamp < self._retry_at:
            return
        if is_stopping is not None and is_stopping():
            return
        click_box(box)
        self._attempts += 1
        self._retry_at = (time.monotonic() if now is None else now) + self.cooldown
        self._previous_off = None
