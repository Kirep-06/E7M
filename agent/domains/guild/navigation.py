import time

from maa.context import Context

from agent.core.agent_common import KEY_BACK, _ControllerActionFailed, _recognition_box, _sent
from agent.core.network_recovery import _NeedReenterHome, _NetRecoveryFailed
from agent.core.weak_net import ActionOutcome


class _GuildNavigation:
    ENTRY_LOAD_TIMEOUT = 12
    ENTRY_SUPPORT_CLOSE = "OCR_GuildEntrySupportClose"

    def _main_blocked(self, frame):
        return self._loading_frame(frame) or any(self._frames.visible(frame, node) for node in (
            self.ENTRY_SUPPORT_CLOSE, "OCR_GuildSigninPopup", "OCR_GuildActivityModal",
        ))

    def _visible(self, frame, node, *, entry_popups_checked=False):
        if node != "OCR_GuildMain":
            return self._frames.visible(frame, node)
        if entry_popups_checked:
            if self._frames.visible(frame, "OCR_GuildActivityModal"):
                return False
        elif self._main_blocked(frame):
            return False
        return self._frames.visible(frame, "OCR_GuildActivityEntry")

    def _enter_guild(self, context: Context) -> bool:
        menu_opened = False
        last_menu_click = float("-inf")
        entry_clicked_at = None
        entry_attempts = 0
        next_close = float("-inf")
        deadline = time.monotonic() + 18
        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return False
            frame = self._frames.capture()
            now = frame.captured_at
            if self._loading_frame(frame):
                time.sleep(0.2)
                continue
            if self._frames.visible(frame, self.ENTRY_SUPPORT_CLOSE):
                if now >= next_close and self._frames.dispatch_node(
                    frame, self.ENTRY_SUPPORT_CLOSE,
                ) is not ActionOutcome.DEFERRED:
                    next_close = time.monotonic() + 0.5
                time.sleep(0.2)
                continue
            on_home = self._frames.visible(frame, "HomeFlag")
            if not on_home and (
                self._frames.visible(frame, "OCR_GuildSigninPopup")
                or self._visible(frame, "OCR_GuildMain", entry_popups_checked=True)
            ):
                self._net_guard.mark_progress()
                return True
            if on_home:
                self._net_guard.mark_progress()
            if entry_clicked_at is None or (on_home and entry_attempts < 2 and now - entry_clicked_at >= 2.5):
                result = self._frames.recognize(frame, "OCR_GuildLobbyEntry")
                box = _recognition_box(result)
                if box is not None and self._frames.dispatch_box(
                    frame, box, max_age=None, dy=-45, min_y=120,
                ) is not ActionOutcome.DEFERRED:
                    entry_attempts += 1
                    entry_clicked_at = time.monotonic()
                    deadline = entry_clicked_at + self.ENTRY_LOAD_TIMEOUT
                    continue
            if entry_clicked_at is None and on_home and (not menu_opened or now - last_menu_click >= 2.0):
                # 大厅总菜单只有图标，确认 HomeFlag 后才使用固定坐标；未展开时允许重试。
                if _sent(self._frames.dispatch_box(frame, (1860, 52, 0, 0), max_age=None)):
                    menu_opened = True
                    last_menu_click = time.monotonic()
                    continue
            last_action = entry_clicked_at if entry_clicked_at is not None else last_menu_click
            if not on_home and frame.captured_at - last_action >= 1.5:
                if self._frames.recover(frame, self._net_guard.check_or_raise, expected_node="OCR_GuildMain"):
                    menu_opened = False
                    continue
            time.sleep(0.2)
        print("[Guild] 未找到骑士团入口或未确认进入骑士团")
        return False

    @staticmethod
    def _loading_frame(frame):
        image = frame.image
        return image is None or (hasattr(image, "size") and (not image.size or image[::32, ::32].max() < 12))

    def _cleanup_failed_entry(self, context) -> bool:
        """处理迟到的进场弹窗，返回是否遇到控制器故障。"""
        if context.tasker.stopping:
            return False
        controller_failed = False
        try:
            if self._back_until(context, "HomeFlag", 3, entry_cleanup=True):
                return False
        except _NeedReenterHome:
            return False
        except (_NetRecoveryFailed, _ControllerActionFailed) as exc:
            controller_failed = isinstance(exc, _ControllerActionFailed)
        print("[Guild] 进场失败后未能确认返回大厅")
        return controller_failed

    def _open_activity_modal(self, context: Context, frame=None):
        """打开新版骑士团「骑士团活动」弹窗（内含资源支援与每周任务）。"""
        if frame is None:
            frame = self._frames.capture()
        if self._frames.visible(frame, "OCR_GuildActivityModal"):
            return frame
        if _sent(self._frames.dispatch_node(
            frame, "OCR_GuildActivityEntry", dy=-35, min_y=120,
        )):
            return self._wait_visible(
                context, "OCR_GuildActivityModal", 5,
                retry_entry="OCR_GuildActivityEntry", retry_dy=-35, retry_min_y=120,
            )
        return None

    def _open_page(self, context: Context, entry: str, page: str, frame, *, wait_for_page=None):
        if context.tasker.stopping:
            return None
        if not _sent(self._frames.dispatch_node(frame, entry)):
            return None
        if wait_for_page is not None:
            return wait_for_page(context, timeout=5, retry_entry=entry)
        return self._wait_visible(context, page, 5, retry_entry=entry)

    def _wait_visible(
        self, context: Context, node: str, timeout: float, *,
        retry_entry: str | None = None, retry_dy: int = 0, retry_min_y: int = 0,
        retry_interval: float = 1.2, max_retries: int = 2, retry_if=None,
        hidden_node: str | None = None,
    ):
        deadline = time.monotonic() + timeout
        last_entry_at = time.monotonic()
        retries = 0
        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return None
            frame = self._frames.capture()
            if self._visible(frame, node) and (
                hidden_node is None or not self._frames.visible(frame, hidden_node)
            ):
                self._net_guard.mark_progress()
                return frame
            if self._frames.recover(frame, self._net_guard.check_or_raise, expected_node=node):
                last_entry_at = time.monotonic()
                continue
            if (retry_entry and retries < max_retries and frame.captured_at - last_entry_at >= retry_interval
                    and (retry_if is None or retry_if(frame))):
                outcome = self._frames.dispatch_node(
                    frame, retry_entry, dy=retry_dy, min_y=retry_min_y,
                )
                if outcome is not ActionOutcome.DEFERRED:
                    last_entry_at = time.monotonic()
                    retries += 1
                    continue
            time.sleep(0.4)
        return None

    def _back_until(self, context: Context, target: str, max_presses: int, *, entry_cleanup=False) -> bool:
        presses = 0
        deadline = time.monotonic() + 3.5 * (max_presses + 1)
        next_back = time.monotonic() + 1.5 if target == "OCR_GuildMain" else float("-inf")
        modal = "OCR_GuildActivityModal"
        close = "OCR_GuildActivityClose"
        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return False
            frame = self._frames.capture()
            if self._loading_frame(frame):
                time.sleep(0.25)
                continue
            if entry_cleanup and self._frames.visible(frame, self.ENTRY_SUPPORT_CLOSE):
                if frame.captured_at >= next_back and _sent(self._frames.dispatch_node(
                    frame, self.ENTRY_SUPPORT_CLOSE,
                )):
                    next_back = self._frames.clock() + 0.5
                time.sleep(0.25)
                continue
            activity_open = target == "OCR_GuildMain" and self._frames.visible(frame, modal)
            if not activity_open and self._visible(frame, target):
                self._net_guard.mark_progress()
                return True
            if not entry_cleanup and self._frames.recover(frame, self._net_guard.check_or_raise, expected_node=target):
                continue
            if target != "HomeFlag" and self._frames.visible(frame, "HomeFlag"):
                self._net_guard.budget.unproductive += 1
                raise _NeedReenterHome()
            if presses >= max_presses:
                return False
            if frame.image is None or frame.captured_at < next_back:
                time.sleep(0.25)
                continue
            close_box = _recognition_box(self._frames.recognize(frame, close))
            if activity_open or close_box is not None:
                outcome = self._frames.dispatch_box(frame, close_box, max_age=None)
            elif target == "HomeFlag" and self._frames.visible(frame, "OCR_GuildHeader"):
                outcome = self._frames.dispatch_box(frame, (55, 50, 0, 0), max_age=None)
            else:
                outcome = self._frames.dispatch_key(frame, "post_click_key", KEY_BACK)
            if not _sent(outcome):
                time.sleep(0.25)
                continue
            presses += 1
            next_back = self._frames.clock() + 0.5
            if entry_cleanup:
                continue
            time.sleep(0.5)
            found = self._wait_visible(context, target, 2.5)
            if found is not None and not (
                target == "OCR_GuildMain" and self._frames.visible(found, "OCR_GuildActivityModal")
            ):
                return True
        return False
