import time

from maa.context import Context

from agent.core.agent_common import _sent
from agent.core.weak_net import ActionOutcome

from .navigation import _GuildNavigation


class _GuildRewards(_GuildNavigation):
    def _check_in(self, context: Context):
        deadline = time.monotonic() + 3
        clean_main_frames = 0
        clean_main_since = None
        next_close = float("-inf")
        while time.monotonic() < deadline:
            if context.tasker.stopping:
                return None
            frame = self._frames.capture()
            if self._loading_frame(frame):
                clean_main_frames = 0
                clean_main_since = None
                time.sleep(0.2)
                continue
            if self._frames.visible(frame, self.ENTRY_SUPPORT_CLOSE):
                if frame.captured_at >= next_close and self._frames.dispatch_node(
                    frame, self.ENTRY_SUPPORT_CLOSE,
                ) is not ActionOutcome.DEFERRED:
                    next_close = time.monotonic() + 0.5
                clean_main_frames = 0
                clean_main_since = None
                time.sleep(0.22)
                continue
            if self._frames.visible(frame, "OCR_GuildSigninPopup"):
                self._settle(context, signin=True)
                return None
            if self._visible(frame, "OCR_GuildMain", entry_popups_checked=True):
                self._net_guard.mark_progress()
                clean_main_frames += 1
                now = time.monotonic()
                if clean_main_since is None:
                    clean_main_since = now
                elif clean_main_frames >= 2 and now - clean_main_since >= 0.4:
                    return frame
                time.sleep(0.22)
                continue
            clean_main_frames = 0
            clean_main_since = None
            if self._frames.recover(frame, self._net_guard.check_or_raise, expected_node="OCR_GuildMain"):
                continue
            time.sleep(0.3)
        return None

    def _weekly(self, context: Context, frame=None):
        if frame is None:
            frame = self._frames.capture()
        if self._frames.visible(frame, "OCR_GuildWeeklyPage"):
            pass
        else:
            frame = self._open_activity_modal(context, frame=frame)
            if frame is not None and not self._frames.visible(frame, "OCR_GuildWeeklyPage"):
                frame = self._open_page(context, "OCR_GuildWeeklyEntry", "OCR_GuildWeeklyPage", frame)
        if frame is None:
            print("[Guild] 未确认每周任务页面，跳过")
            return
        if _sent(self._frames.dispatch_node(frame, "OCR_GuildWeeklyClaimAll")):
            self._settle(context)
        self._click_rows(context, "OCR_GuildWeeklyPage", "OCR_GuildWeeklyClaim")

    def _click_rows(self, context: Context, page: str, button: str):
        attempted = []
        for _ in range(24):
            if context.tasker.stopping:
                return
            frame = self._wait_visible(context, page, 2.5)
            if frame is None:
                return
            if frame.blocked:
                self._frames.recover_blocked(frame, page)
                continue
            result = self._frames.recognize(frame, button)
            if not result or not result.hit:
                return
            for match in result.filtered_results:
                if context.tasker.stopping:
                    return
                x, y, w, h = match.box
                cx, cy = x + w // 2, y + h // 2
                if any(abs(cx - px) < 30 and abs(cy - py) < 24 for px, py in attempted):
                    continue
                outcome = self._frames.dispatch_box(frame, match.box, max_age=None)
                if outcome is ActionOutcome.DEFERRED:
                    return
                attempted.append((cx, cy))
                break
            else:
                return
            if self._settle(context):
                # 领取后列表可能重排，当前坐标可能已是下一条。
                attempted.clear()

    def _settle(self, context: Context, signin: bool = False) -> bool:
        rewarded = False
        deadline = time.monotonic() + 7
        quiet_until = time.monotonic() + 2.2
        while time.monotonic() < min(deadline, quiet_until):
            if context.tasker.stopping:
                return rewarded
            time.sleep(0.35)
            if context.tasker.stopping:
                return rewarded
            frame = self._frames.capture()
            if self._frames.visible(frame, "OCR_GuildRewardPopup") or (
                signin and self._frames.visible(frame, "OCR_GuildSigninPopup")
            ):
                if _sent(self._frames.dispatch_node(frame, "OCR_GuildPopupConfirm")):
                    rewarded = True
                    quiet_until = time.monotonic() + 2.2
            else:
                if self._frames.recover(frame, self._net_guard.check_or_raise):
                    quiet_until = time.monotonic() + 2.2
                    continue
            time.sleep(0.15)
        return rewarded
