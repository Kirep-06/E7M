import re
import time

from maa.context import Context

from agent.core.agent_common import _sent
from agent.core.polling import recover_after_miss, reenter_from_home
from agent.core.weak_net import ActionOutcome

from .donation import _GuildDonation
from .navigation import _GuildNavigation


class _GuildAid(_GuildNavigation, _GuildDonation):
    def _aid(self, context: Context, do_request: bool = False, frame=None):
        if frame is None:
            frame = self._frames.capture()
        if self._frames.visible(frame, "OCR_GuildAidPage"):
            frame = self._wait_aid_page(context)
        else:
            frame = self._open_activity_modal(context, frame=frame)
            if frame is not None and not self._frames.visible(frame, "OCR_GuildAidPage"):
                frame = self._open_page(
                    context, "OCR_GuildAidEntry", "OCR_GuildAidPage", frame,
                    wait_for_page=self._wait_aid_page,
                )
        if frame is None:
            print("[Guild] 未确认援助页面，跳过")
            return
        if do_request and not context.tasker.stopping:
            frame = self._request_aid(context, frame)
            if self._request_attempted or frame is None:
                frame = self._wait_aid_page(context, hidden_node="OCR_GuildRequestTitle")
                if context.tasker.stopping:
                    return
                if frame is None:
                    return
        settled = []
        for _ in range(24):
            if context.tasker.stopping:
                return
            page_res = self._frames.recognize(frame, "OCR_GuildAidPage")
            quota = self._aid_quota(page_res)
            if quota and quota[0] >= quota[1]:
                print(f"[Guild] 今日支援已达上限({quota[0]}/{quota[1]})，结束支援")
                break
            rows = self._aid_buttons(frame)
            next_row = next((row for row in rows if not any(
                self._same_aid_position(row[0], old_box) and row[1] == old_label
                for old_box, old_label in settled
            )), None)
            if next_row is None:
                break

            box, label, chroma = next_row
            outcome, dismissed_at = self._send_aid(context, frame, box, label, chroma, quota=quota)
            if outcome == "deferred":
                return
            if outcome == "quota_exceeded":
                print("[Guild] 当前团员反馈当日无法支援，结束资源支援")
                break
            if outcome == "dimmed":
                settled.append((box, label))
            elif outcome == "confirmed":
                # 支援成功会重排列表，原位置可能已经是另一位团员。
                settled.clear()
            frame = self._wait_aid_page(
                context,
                timeout=9 if outcome in ("confirmed", "limit") else 3,
                stable=outcome in ("confirmed", "limit"),
                dismissed_at=dismissed_at,
            )
            if frame is None:
                return
            if outcome == "limit":
                break

    def _wait_aid_page(
        self, context: Context, *, timeout=3, stable=False,
        retry_entry: str | None = None, dismissed_at: float | None = None,
        hidden_node: str | None = None,
    ):
        page = "OCR_GuildAidPage"
        deadline = time.monotonic() + timeout
        missing_since = None
        clear_frame = False
        last_dismiss_at = dismissed_at if dismissed_at is not None else float("-inf")
        max_dismiss_retries = 2 if dismissed_at is not None else 3
        dismiss_retries = 0
        last_entry_at = time.monotonic()
        entry_retries = 0
        while time.monotonic() < deadline and not context.tasker.stopping:
            frame = self._frames.capture()
            confirm = self._frames.visible(frame, "OCR_GuildAidConfirm")
            close = self._frames.recognize(frame, "OCR_GuildAidRewardClose")
            if close and close.hit:
                self._net_guard.mark_progress()
                clear_frame = False
                missing_since = None
                if (close.box is not None and dismiss_retries < max_dismiss_retries
                        and frame.captured_at - last_dismiss_at >= 0.6
                        and _sent(self._frames.dispatch_box(frame, close.box, max_age=None))):
                    last_dismiss_at = time.monotonic()
                    dismiss_retries += 1
                time.sleep(self.AID_POLL_INTERVAL)
                continue
            reward_or_limit = (
                self._aid_center_visible(frame, "OCR_GuildAidSuccess")
                or self._aid_center_visible(frame, "OCR_GuildLimit")
            )
            popup = confirm or reward_or_limit
            if (not popup and self._frames.visible(frame, page)
                    and (hidden_node is None or not self._frames.visible(frame, hidden_node))):
                self._net_guard.mark_progress()
                if clear_frame or not stable:
                    return frame
                clear_frame = True
                missing_since = None
            else:
                clear_frame = False
                if popup:
                    self._net_guard.mark_progress()
                    missing_since = None
                    if (not confirm and reward_or_limit and dismiss_retries < max_dismiss_retries
                            and frame.captured_at - last_dismiss_at >= 0.6):
                        dismiss = self._frames.recognize(frame, "OCR_GuildPopupConfirm")
                        if (
                            dismiss and dismiss.hit and dismiss.box is not None
                            and re.fullmatch(
                                r"(?:确认|确定|好的|(?:点击\s*(?:任意处|空白处|画面)?\s*)?关闭)",
                                getattr(dismiss.best_result, "text", ""),
                            )
                        ) and _sent(self._frames.dispatch_box(frame, dismiss.box, max_age=None)):
                            last_dismiss_at = time.monotonic()
                            dismiss_retries += 1
                else:
                    if retry_entry and entry_retries < 2 and frame.captured_at - last_entry_at >= 1.2:
                        if not self._aid_entry_blocked(frame) and _sent(self._frames.dispatch_node(frame, retry_entry)):
                            last_entry_at = time.monotonic()
                            entry_retries += 1
                            missing_since = None
                            time.sleep(self.AID_POLL_INTERVAL)
                            continue
                    if missing_since is None:
                        missing_since = frame.captured_at
                    elif recover_after_miss(
                        self._frames, frame, elapsed=frame.captured_at - missing_since, miss_threshold=1.2,
                        can_recover=lambda: True, on_returned_home=reenter_from_home, expected_node=page,
                    ):
                        missing_since = None
                        continue
            time.sleep(self.AID_POLL_INTERVAL)
        return None

    def _request_aid(self, context: Context, frame):
        if self._request_attempted or context.tasker.stopping:
            return frame
        page = "OCR_GuildAidPage"
        title = "OCR_GuildRequestTitle"
        entry = "OCR_GuildRequestEntry"
        penguin = "Find_GuildInitialPenguin"
        close = "OCR_GuildActivityClose"

        def request_retry_allowed(frame, source, *, check_spend: bool = False):
            return (
                self._frames.visible(frame, source)
                and not self._frames.visible(frame, "OCR_GuildAidRewardClose")
                and not self._aid_overlay_blocked(
                    frame,
                    check_spend_from_center=check_spend,
                    check_request_title=(source != title),
                )
                and not self._aid_center_visible(frame, "OCR_GuildAidConfirm")
                and not self._aid_center_visible(frame, "OCR_GuildAidSuccess")
                and not self._aid_center_visible(frame, "OCR_GuildLimit")
            )

        def entry_allowed(frame):
            return request_retry_allowed(frame, page, check_spend=True)

        def select_allowed(frame):
            return request_retry_allowed(frame, title, check_spend=True)

        entry_res = self._frames.recognize(frame, entry)
        if entry_res and entry_res.hit and entry_res.box is not None:
            entry_chroma = self._aid_button_chroma(frame, entry_res.box)
            if entry_chroma is not None and entry_chroma < 18:
                print("[Guild] 请求支援按钮已置灰，跳过请求")
                return frame
        if not entry_allowed(frame) or self._frames.dispatch_node(frame, entry) is ActionOutcome.DEFERRED:
            return frame if self._frames.is_current(frame) else None
        frame = self._wait_visible(
            context, title, 2.5, retry_entry=entry, retry_interval=1.0,
            retry_if=entry_allowed,
        )
        if frame is None:
            print("[Guild] 请求支援入口不可用或未打开，跳过")
        elif not select_allowed(frame) or self._frames.dispatch_node(frame, penguin) is ActionOutcome.DEFERRED:
            print("[Guild] 未找到初始企鹅，跳过请求")
        else:
            frame = self._wait_visible(
                context, "OCR_GuildSelectedPenguin", 2.5, retry_entry=penguin,
                retry_interval=1.0, retry_if=select_allowed,
            )

            def submit_allowed(fresh):
                return select_allowed(fresh) and self._frames.visible(fresh, "OCR_GuildSelectedPenguin")

            if frame is not None and submit_allowed(frame):
                outcome = self._frames.dispatch_node(frame, "OCR_GuildRequestSubmit", allowed=submit_allowed)
                if outcome is not ActionOutcome.DEFERRED:
                    self._request_attempted = True
                    print("[Guild] 已点击请求支援，等待返回资源支援页面")
                    return
            print("[Guild] 未确认所选资源为初始企鹅，跳过请求")
        if context.tasker.stopping:
            return
        if not self._frames.is_current(frame):
            frame = self._frames.capture()
        if self._frames.visible(frame, title):
            if _sent(self._frames.dispatch_node(frame, close)):
                return self._wait_visible(
                    context, page, 2.5, hidden_node=title, retry_entry=close, retry_interval=0.6,
                    retry_if=lambda frame: request_retry_allowed(frame, title),
                )
        elif self._frames.visible(frame, page):
            return frame
