import gc
import re
import time

from maa.agent.agent_server import AgentServer
from maa.context import Context
from maa.custom_action import CustomAction

from agent_common import (
    KEY_BACK, _ControllerActionFailed, _dispatch_node, _dispatch_point, _parse_param, _recognition_box, _sent,
    safe_return_home,
)
from network_recovery import _NeedReenterHome, _NetGuard, _NetRecoveryFailed
from weak_net import ActionOutcome, PendingOperation


@AgentServer.custom_action("guild_core")
class GuildCore(CustomAction):
    """骑士团签到、援助和每周任务。"""

    ENTRY_LOAD_TIMEOUT = 12
    ENTRY_SUPPORT_CLOSE = "OCR_GuildEntrySupportClose"

    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        param = _parse_param(argv.custom_action_param)
        from weak_net import FrameSession

        self._frames = FrameSession(context, _ControllerActionFailed)
        self._net_guard = _NetGuard(min_interval=2.5)
        self._request_attempted = False
        self._aid_pending = None
        self._next_scan = 0
        reentries = 0
        max_reentries = 2
        succeeded = controller_failed = False

        try:
            while True:
                if context.tasker.stopping:
                    return False
                try:
                    try:
                        entered = self._enter_guild(context)
                    except _NetRecoveryFailed:
                        controller_failed = self._cleanup_failed_entry(context)
                        raise
                    if not entered:
                        controller_failed = self._cleanup_failed_entry(context)
                        return False

                    main_frame = self._check_in(context)

                    for enabled, name, step in (
                        (param.get("do_aid", True), "援助", lambda f: self._aid(context, param.get("do_request_aid", False), frame=f)),
                        (param.get("do_weekly_task", True), "每周任务", lambda f: self._weekly(context, frame=f)),
                    ):
                        if context.tasker.stopping:
                            return False
                        if enabled:
                            if name == "每周任务":
                                frame = main_frame or self._frames.capture()
                                main_frame = None
                                if self._frames.visible(frame, "OCR_GuildAidPage"):
                                    weekly = self._open_page(
                                        context, "OCR_GuildWeeklyEntry", "OCR_GuildWeeklyPage", frame
                                    )
                                    if weekly is not None:
                                        self._weekly(context, weekly)
                                        continue
                                if self._visible(frame, "OCR_GuildMain"):
                                    step(frame)
                                    continue
                            elif main_frame is not None:
                                frame = main_frame
                                main_frame = None
                                step(frame)
                                continue
                            if self._back_until(context, "OCR_GuildMain", 3):
                                step(None)
                            else:
                                print(f"[Guild] 未确认骑士团主界面，跳过{name}")

                    if param.get("back_to_home", True):
                        succeeded = self._back_until(context, "HomeFlag", 6)
                    else:
                        succeeded = self._back_until(context, "OCR_GuildMain", 3)
                    return succeeded
                except _NeedReenterHome:
                    reentries += 1
                    if reentries > max_reentries:
                        print(f"[Guild] 断线重进骑士团超过上限({max_reentries})，中止任务")
                        return False
                    print(
                        f"[Guild] 断线重连已回大厅，重新检查签到、支援和奖励，"
                        f"重新进入骑士团({reentries}/{max_reentries})..."
                    )
                    continue
        except (_NetRecoveryFailed, _ControllerActionFailed) as exc:
            controller_failed = controller_failed or isinstance(exc, _ControllerActionFailed)
            if self._aid_pending is not None:
                print(self._aid_pending.log())
            else:
                print(f"[Guild] 页面恢复或操作失败：{exc}")
            return False
        finally:
            if not succeeded and not controller_failed and not context.tasker.stopping:
                safe_return_home(context)
            if getattr(self, "_frames", None) is not None:
                self._frames.clear()
            self._frames = None
            self._net_guard = None
            gc.collect()

    def _main_blocked(self, frame):
        return self._loading_frame(frame) or any(self._frames.visible(frame, node) for node in (
            self.ENTRY_SUPPORT_CLOSE, "OCR_GuildSigninPopup", "OCR_GuildActivityModal",
        ))

    def _members_box(self, frame):
        result = self._frames.recognize(frame, "OCR_GuildLegacyMainRows")
        if not result or not result.hit:
            return None
        members = []
        menu = False
        for item in result.filtered_results or ():
            if re.fullmatch(r"骑士团团员|团员|骑士团成员|成员", item.text):
                members.append(item.box)
            elif re.fullmatch(r"援助|团员援助|每周任务|骑士团任务|骑士团商店|骑士团战", item.text):
                menu = True
        return members[0] if menu and len(members) == 1 else None

    def _visible(self, frame, node, *, entry_popups_checked=False):
        if node != "OCR_GuildMain":
            return self._frames.visible(frame, node)
        if entry_popups_checked:
            if self._frames.visible(frame, "OCR_GuildActivityModal"):
                return False
        elif self._main_blocked(frame):
            return False
        if self._frames.visible(frame, "OCR_GuildActivityEntry"):
            return True
        now = frame.captured_at
        if now < self._next_scan:
            return False
        if not self._frames.visible(frame, "OCR_GuildHeader"):
            return False
        if self._members_box(frame) is not None:
            return True
        self._next_scan = now + 0.8
        return False

    def _enter_guild(self, context: Context) -> bool:
        menu_opened = False
        misses = 0
        fallback_used = False
        last_menu_click = float("-inf")
        entry_clicked_at = None
        entry_attempts = 0
        entry_node = "OCR_GuildLobbyEntry"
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
                node = entry_node
                result = self._frames.recognize(frame, node)
                if not (result and result.hit) and entry_clicked_at is None and now - last_menu_click >= 0.5:
                    misses = misses + 1 if menu_opened else 0
                    if misses >= 2 and menu_opened and not fallback_used:
                        node = "OCR_GuildLobbyEntryFallback"
                        result = self._frames.recognize(frame, node)
                        fallback_used = True
                box = _recognition_box(result)

                def entry_box(check):
                    if (entry_clicked_at is None or self._frames.visible(check, "HomeFlag")) and not self._main_blocked(check):
                        return _recognition_box(self._frames.recognize(check, node))

                if box is not None and self._frames.dispatch_box(
                    frame, box, reverify=entry_box, dy=-45, min_y=120,
                ) is not ActionOutcome.DEFERRED:
                    entry_attempts += 1
                    entry_node = node
                    entry_clicked_at = time.monotonic()
                    deadline = entry_clicked_at + self.ENTRY_LOAD_TIMEOUT
                    continue
            if entry_clicked_at is None and on_home and (not menu_opened or now - last_menu_click >= 2.0):
                # 大厅总菜单只有图标，确认 HomeFlag 后才使用固定坐标；未展开时允许重试。
                if _sent(_dispatch_point(self._frames, frame, (1860, 52), lambda check: (
                    self._frames.visible(check, "HomeFlag")
                    and not self._main_blocked(check)
                    and not self._frames.visible(check, "OCR_GuildLobbyEntry")
                ))):
                    if not menu_opened:
                        misses = 0
                        fallback_used = False
                    menu_opened = True
                    last_menu_click = time.monotonic()
                    continue
            last_action = entry_clicked_at if entry_clicked_at is not None else last_menu_click
            if not on_home and frame.captured_at - last_action >= 1.5:
                if self._frames.recover(frame, self._net_guard.check_or_raise, expected_node="OCR_GuildMain"):
                    menu_opened = False
                    misses = 0
                    fallback_used = False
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
                if _sent(self._frames.dispatch_node(frame, "OCR_GuildSignin")):
                    self._settle(context, signin=True)
                    return None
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

    def _open_activity_modal(self, context: Context, frame=None):
        """打开新版骑士团「骑士团活动」弹窗（内含资源支援与每周任务）。"""
        if frame is None:
            frame = self._frames.capture()
        if self._frames.visible(frame, "OCR_GuildActivityModal"):
            return frame
        if _sent(self._frames.dispatch_node(
            frame, "OCR_GuildActivityEntry", dy=-35, min_y=120,
            allowed=lambda check: not self._frames.visible(check, "OCR_GuildActivityModal"),
        )):
            return self._wait_visible(
                context, "OCR_GuildActivityModal", 5,
                retry_entry="OCR_GuildActivityEntry", retry_dy=-35, retry_min_y=120,
            )
        return None

    def _aid(self, context: Context, do_request: bool = False, frame=None):
        if self._aid_pending is not None:
            raise _NetRecoveryFailed("上次支援结果未确认")
        if frame is None:
            frame = self._frames.capture()
        if self._frames.visible(frame, "OCR_GuildAidPage"):
            frame = self._wait_aid_page(context)
        elif self._frames.visible(frame, "OCR_GuildActivityEntry") or self._frames.visible(frame, "OCR_GuildActivityModal"):
            frame = self._open_activity_modal(context, frame=frame)
            if frame is not None and not self._frames.visible(frame, "OCR_GuildAidPage"):
                frame = self._open_page(context, "OCR_GuildAidEntry", "OCR_GuildAidPage", frame)
        else:
            if not self._frames.visible(frame, "OCR_GuildAidEntry"):
                frame = self._open_page(context, "OCR_GuildMembersEntry", "OCR_GuildMembersPage", frame)
            if frame is not None:
                frame = self._open_page(context, "OCR_GuildAidEntry", "OCR_GuildAidPage", frame)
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
                    raise _NetRecoveryFailed("请求后未确认返回资源支援页面")
                self._aid_pending = None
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
                if self._aid_pending is not None:
                    raise _NetRecoveryFailed("支援确认未通过复核")
                return
            if outcome in ("dimmed", "quota_exceeded"):
                settled.append((box, label))
            elif outcome == "confirmed":
                # 支援成功会重排列表，原位置可能已经是另一位团员。
                settled.clear()
            frame = self._wait_aid_page(
                context,
                timeout=4.5 if outcome in ("confirmed", "limit") else 3,
                stable=outcome in ("confirmed", "limit"),
                dismissed_at=dismissed_at,
            )
            if frame is None:
                raise _NetRecoveryFailed("支援后未确认返回资源支援页面")
            if outcome == "limit":
                break

    def _aid_buttons(self, frame):
        result = self._frames.recognize(frame, "OCR_GuildAidSupport")
        if not result or not result.hit:
            return []
        matches = [(item.box, item.text) for item in (result.filtered_results or ()) if item.box]
        if not matches and result.box:
            matches = [(result.box, getattr(result.best_result, "text", ""))]
        return [
            (tuple(box), label, self._aid_button_chroma(frame, box))
            for box, label in matches if box[2] > 0 and box[3] > 0
        ]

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
                        and _sent(self._frames.dispatch_box(
                            frame, close.box, reverify=lambda check: _recognition_box(
                                self._frames.recognize(check, "OCR_GuildAidRewardClose")
                            ),
                        ))):
                    last_dismiss_at = time.monotonic()
                    dismiss_retries += 1
                time.sleep(0.11)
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
                        ) and self._close_guild_popup(frame, dismiss, ("OCR_GuildAidSuccess", "OCR_GuildLimit")):
                            last_dismiss_at = time.monotonic()
                            dismiss_retries += 1
                else:
                    if retry_entry and entry_retries < 2 and frame.captured_at - last_entry_at >= 1.2:
                        if not self._aid_entry_blocked(frame) and _sent(self._frames.dispatch_node(
                            frame, retry_entry, allowed=lambda check: not self._aid_entry_blocked(check),
                        )):
                            last_entry_at = time.monotonic()
                            entry_retries += 1
                            missing_since = None
                            time.sleep(0.11)
                            continue
                    if missing_since is None:
                        missing_since = frame.captured_at
                    elif frame.captured_at - missing_since >= 1.2 and self._frames.recover(
                        frame, self._net_guard.check_or_raise, expected_node=page,
                    ):
                        missing_since = None
                        continue
            time.sleep(0.11)
        return None

    _AID_LIMIT_PATTERNS = (
        re.compile(r"(?:捐[赠献]|支援|援助).{0,16}(?:已达.{0,6}上限|次数已用完|次数不足)"),
        re.compile(r"(?:已达.{0,4}|达到)(?:今日|每日)?.{0,12}(?:捐[赠献]|支援|援助).{0,8}上限"),
        re.compile(r"^(?:已达(?:到)?(?:今日|每日)|(?:今日|每日)已达(?:到)?)(?:次数)?上限[。！!]?$"),
    )
    _AID_SUCCESS_PATTERNS = (
        re.compile(r"^(资源)?(支援|援助|捐[赠献])(已)?(成功|完成)[。！!]?$"),
        re.compile(r"^成功支援[，,]\s*已获得"),
    )

    def _aid_center_visible(self, frame, node: str) -> bool:
        """同帧复用 OCR_GuildAidConfirm（[430,175,1060,470]）的全文本结果分类上限与成功弹窗。"""
        confirm = self._frames.recognize(frame, "OCR_GuildAidConfirm")
        if node == "OCR_GuildAidConfirm":
            return bool(confirm and confirm.hit)
        items = getattr(confirm, "all_results", None) if confirm is not None else None
        if items:
            patterns = self._AID_LIMIT_PATTERNS if node == "OCR_GuildLimit" else self._AID_SUCCESS_PATTERNS
            for item in items:
                text = getattr(item, "text", "")
                if not text:
                    continue
                if node == "OCR_GuildAidSuccess":
                    box = getattr(item, "box", None)
                    if box is not None and len(box) == 4:
                        cx = box[0] + box[2] / 2
                        if not (490 <= cx <= 1430):
                            continue
                if any(pat.search(text) for pat in patterns):
                    return True
            return False
        return self._frames.visible(frame, node)

    def _aid_entry_blocked(self, frame):
        return any(self._frames.visible(frame, node) for node in (
            "OCR_GuildRequestTitle", "OCR_GuildRewardPopup", "OCR_GuildSigninPopup",
            "OCR_NetSystemErrorPopup", "OCR_NetInGameDisconnect",
        ))

    def _close_guild_popup(self, frame, button, pages):
        label = getattr(button.best_result, "text", "")

        def reverify(check):
            if any(self._frames.visible(check, node) for node in pages):
                result = self._frames.recognize(check, "OCR_GuildPopupConfirm")
                if result and result.hit and getattr(result.best_result, "text", "") == label:
                    return result.box

        return _sent(self._frames.dispatch_box(frame, button.box, reverify=reverify))

    def _guild_spend_prompt(self, frame):
        node = "OCR_GuildAidConfirm"
        result = self._frames.recognize(frame, node, {node: {"recognition": {"param": {
            "roi": [430, 175, 1060, 765], "expected": r"天空石|金币不足|金币购买|购买|付费|消耗",
        }}}})
        return bool(result and result.hit)

    def _recheck_aid_row(self, frame, box, label, chroma, quota):
        if (self._aid_entry_blocked(frame) or self._guild_spend_prompt(frame)
                or self._aid_center_visible(frame, "OCR_GuildAidConfirm")
                or self._frames.visible(frame, "OCR_GuildAidRewardClose")
                or self._aid_center_visible(frame, "OCR_GuildAidSuccess")
                or self._aid_center_visible(frame, "OCR_GuildLimit")):
            return None
        page = self._frames.recognize(frame, "OCR_GuildAidPage")
        if not page or not page.hit or self._aid_quota(page) != quota or (quota and quota[0] >= quota[1]):
            return None
        matches = [current for current, text, color in self._aid_buttons(frame)
                   if text == label and self._same_aid_position(box, current)
                   and (chroma is None or (color is not None and color >= chroma * 0.75))]
        return matches[0] if len(matches) == 1 else None

    def _recheck_aid_confirm(self, frame, expected, quota):
        confirm = self._frames.recognize(frame, "OCR_GuildAidConfirm")
        if (not confirm or not confirm.hit or getattr(confirm.best_result, "text", "") != expected
                or self._aid_entry_blocked(frame) or self._guild_spend_prompt(frame)
                or self._aid_center_visible(frame, "OCR_GuildLimit")
                or self._aid_center_visible(frame, "OCR_GuildAidSuccess")
                or self._frames.visible(frame, "OCR_GuildAidRewardClose")):
            return None
        current_quota = self._aid_quota(self._frames.recognize(frame, "OCR_GuildAidPage"))
        if current_quota is not None and (current_quota != quota or current_quota[0] >= current_quota[1]):
            return None
        submit = self._frames.recognize(frame, "OCR_GuildAidSubmit")
        if submit and submit.hit and len(submit.filtered_results or ()) == 1:
            return submit.filtered_results[0].box
        return None

    @staticmethod
    def _aid_button_chroma(frame, box):
        image = frame.image
        if getattr(image, "ndim", 0) != 3:
            return None
        x, y, w, h = box
        crop = image[y:y + h, max(0, x - 16):x + w + 16, :3]
        if not crop.size:
            return None
        return round(float((crop.max(axis=2) - crop.min(axis=2)).mean()))

    @staticmethod
    def _same_aid_position(first, second):
        x, y, w, h = first
        nx, ny, nw, nh = second
        return abs(2 * x + w - 2 * nx - nw) < 60 and abs(2 * y + h - 2 * ny - nh) < 48

    _MAX_SINGLE_AID_POINTS = 30

    @staticmethod
    def _aid_quota(result) -> tuple[int, int] | None:
        if not result or not result.hit:
            return None
        texts = [
            getattr(item, "text", "")
            for item in (getattr(result, "all_results", None) or ())
            if getattr(item, "text", "")
        ]
        best_text = getattr(getattr(result, "best_result", None), "text", "")
        if best_text and best_text not in texts:
            texts.append(best_text)
        if not texts:
            return None
        joined = " ".join(texts)
        match = re.search(r"(?:今日|每日)\s*支援\s*上限\s*[:：]?\s*(\d+)\s*[/／]\s*(\d+)", joined)
        if match:
            cur, cap = int(match[1]), int(match[2])
            return (cur, cap) if cap > 0 else None
        if re.search(r"支援\s*上限", joined):
            for text in texts:
                pair = re.fullmatch(r"\s*(\d+)\s*[/／]\s*(\d+)\s*", text)
                if pair:
                    cur, cap = int(pair[1]), int(pair[2])
                    if cap > 0:
                        return cur, cap
        return None

    def _send_aid(self, context: Context, frame, box, label: str, chroma, *, quota=None):
        def reverify(fresh):
            return self._recheck_aid_row(fresh, box, label, chroma, quota)

        outcome = self._frames.dispatch_box(frame, reverify(frame), reverify=reverify)
        if outcome is ActionOutcome.DEFERRED:
            return "deferred", None
        operation = PendingOperation(
            kind="骑士团捐赠/支援", target=box, before={"按钮": label, "色度": chroma},
            phase="等待支援结果",
        )
        self._aid_pending = operation

        deadline = time.monotonic() + 6
        last_change = None
        confirmed_dialog = False
        missing_since = None
        unchanged_since = None
        last_probe = float("-inf")
        while time.monotonic() < deadline and not context.tasker.stopping:
            frame = self._frames.capture()
            close_node = "OCR_GuildAidRewardClose"
            close = self._frames.recognize(frame, close_node)
            reward = self._frames.recognize(frame, "OCR_GuildAidSuccess")
            dialog = None
            confirm = None
            if reward and reward.hit and not (close and close.hit):
                dialog = self._frames.recognize(frame, "OCR_GuildAidConfirm")
                confirm = bool(dialog and dialog.hit)
                if not confirm:
                    legacy = self._frames.recognize(frame, "OCR_GuildPopupConfirm")
                    if legacy and legacy.hit and re.fullmatch(
                        r"(?:点击\s*(?:任意处|空白处|画面)?\s*)?关闭",
                        getattr(legacy.best_result, "text", ""),
                    ):
                        close = legacy
                        close_node = "OCR_GuildPopupConfirm"
            if close and close.hit and close.box is not None:
                reward_quota = self._aid_quota(reward)
                self._aid_pending = None
                if close_node == "OCR_GuildPopupConfirm":
                    sent = self._close_guild_popup(frame, close, ("OCR_GuildAidSuccess",))
                else:
                    sent = _sent(self._frames.dispatch_box(
                        frame, close.box,
                        reverify=lambda check: _recognition_box(self._frames.recognize(check, close_node)),
                    ))
                outcome = "limit" if reward_quota and reward_quota[0] >= reward_quota[1] else "confirmed"
                return outcome, self._frames.clock() if sent else None

            limit = self._frames.visible(frame, "OCR_GuildLimit")
            if confirm is None:
                dialog = self._frames.recognize(frame, "OCR_GuildAidConfirm")
                confirm = bool(dialog and dialog.hit)
            if limit and not confirm:
                self._aid_pending = None
                dismissed_at = None
                dismiss = self._frames.recognize(frame, "OCR_GuildPopupConfirm")
                if dismiss and dismiss.hit and dismiss.box is not None and re.fullmatch(
                    r"确认|确定|好的|关闭", getattr(dismiss.best_result, "text", ""),
                ) and self._close_guild_popup(frame, dismiss, ("OCR_GuildLimit",)):
                    dismissed_at = self._frames.clock()
                return "limit", dismissed_at
            if confirm or limit or (reward and reward.hit):
                last_change = None
                missing_since = None
                unchanged_since = None
                if confirm and not (limit or (reward and reward.hit)) and not confirmed_dialog:
                    expected = getattr(dialog.best_result, "text", "")
                    submit = self._recheck_aid_confirm(frame, expected, quota)
                    if submit is not None:
                        outcome = self._frames.dispatch_box(
                            frame, submit, reverify=lambda fresh: self._recheck_aid_confirm(fresh, expected, quota),
                        )
                        if outcome is ActionOutcome.DEFERRED:
                            return "deferred", None
                        confirmed_dialog = True
                        self._aid_pending = operation
                        continue
                    return "deferred", None
                time.sleep(0.11)
                continue
            if self._aid_pending is None:
                return "deferred", None
            page_res = self._frames.recognize(frame, "OCR_GuildAidPage")
            if not (page_res and page_res.hit):
                last_change = None
                unchanged_since = None
                if missing_since is None:
                    missing_since = frame.captured_at
                if (frame.image is not None and frame.captured_at - missing_since >= 1.2
                        and frame.captured_at - last_probe >= 2.5):
                    last_probe = frame.captured_at
                    # 支援结果待确认，保留现场，避免网络弹窗重放支援请求。
                    if any(self._frames.visible(frame, node) for node in (
                        "OCR_NetSystemErrorPopup", "OCR_NetInGameDisconnect", "OCR_NetTitleScreen",
                    )):
                        self._aid_pending.evidence["界面"] = "出现断线或登录提示"
                time.sleep(0.11)
                continue

            missing_since = None
            current_quota = self._aid_quota(page_res) or quota
            if current_quota and current_quota[0] >= current_quota[1]:
                self._aid_pending = None
                print(f"[Guild] 今日支援已达上限({current_quota[0]}/{current_quota[1]})，结束支援")
                return "limit", None
            rows = self._aid_buttons(frame)
            current = next((row for row in rows if self._same_aid_position(box, row[0])), None)
            current_chroma = self._aid_button_chroma(frame, box)
            dimmed = (
                chroma is not None and current_chroma is not None
                and chroma >= 24 and current_chroma <= chroma * 0.45
            )
            count_before = re.search(r"\d+", label)
            count_after = re.search(r"\d+", current[1]) if current else None
            decremented = count_before and count_after and int(count_after[0]) < int(count_before[0])
            self._aid_pending.evidence = {
                "按钮": current[1] if current else None, "色度": current_chroma,
            }
            change = None
            if current is None or decremented:
                change = "changed"
            elif dimmed:
                change = "dimmed"
            if change is not None and change == last_change:
                self._aid_pending = None
                return change, None
            last_change = change
            if (
                change is None
                and outcome is ActionOutcome.DISPATCHED
                and not confirmed_dialog
                and current_quota is not None
                and 0 < current_quota[1] - current_quota[0] < self._MAX_SINGLE_AID_POINTS
            ):
                if unchanged_since is None:
                    unchanged_since = frame.captured_at
                elif frame.captured_at - unchanged_since >= 2.5:
                    self._aid_pending = None
                    print(
                        f"[Guild] 今日剩余支援上限({current_quota[0]}/{current_quota[1]})"
                        f"不足以支援该项，跳过"
                    )
                    return "quota_exceeded", None
            else:
                unchanged_since = None
            time.sleep(0.11)
        if self._aid_pending is None:
            return "deferred", None
        raise _NetRecoveryFailed("支援点击后未能确认结果")

    def _request_aid(self, context: Context, frame):
        if self._request_attempted or context.tasker.stopping:
            return frame
        page = "OCR_GuildAidPage"
        title = "OCR_GuildRequestTitle"
        entry = "OCR_GuildRequestEntry"
        penguin = "Find_GuildInitialPenguin"
        close = "OCR_GuildActivityClose"

        def request_retry_allowed(frame, source):
            return (
                self._frames.visible(frame, source)
                and not self._aid_center_visible(frame, "OCR_GuildAidConfirm")
                and not self._aid_center_visible(frame, "OCR_GuildAidSuccess")
                and not self._aid_center_visible(frame, "OCR_GuildLimit")
                and not any(
                    self._frames.visible(frame, node) for node in (
                        "OCR_GuildAidRewardClose", "OCR_GuildRewardPopup",
                        "OCR_NetSystemErrorPopup", "OCR_NetInGameDisconnect",
                    )
                )
            )

        def entry_allowed(frame):
            return (request_retry_allowed(frame, page) and not self._frames.visible(frame, title)
                    and not self._guild_spend_prompt(frame))

        def select_allowed(frame):
            return request_retry_allowed(frame, title) and not self._guild_spend_prompt(frame)

        if _dispatch_node(self._frames, frame, entry, entry_allowed) is ActionOutcome.DEFERRED:
            return frame if self._frames.is_current(frame) else None
        frame = self._wait_visible(
            context, title, 2.5, retry_entry=entry, retry_interval=1.0,
            retry_if=lambda frame: request_retry_allowed(frame, page), retry_guard=entry_allowed,
        )
        if frame is None:
            print("[Guild] 请求支援入口不可用或未打开，跳过")
        elif _dispatch_node(self._frames, frame, penguin, select_allowed) is ActionOutcome.DEFERRED:
            print("[Guild] 未找到初始企鹅，跳过请求")
        else:
            frame = self._wait_visible(
                context, "OCR_GuildSelectedPenguin", 2.5, retry_entry=penguin,
                retry_interval=1.0, retry_if=lambda frame: request_retry_allowed(frame, title),
                retry_guard=select_allowed,
            )

            def submit_allowed(fresh):
                return select_allowed(fresh) and self._frames.visible(fresh, "OCR_GuildSelectedPenguin")

            if frame is not None and submit_allowed(frame):
                outcome = _dispatch_node(self._frames, frame, "OCR_GuildRequestSubmit", submit_allowed)
                if outcome is not ActionOutcome.DEFERRED:
                    self._request_attempted = True
                    self._aid_pending = PendingOperation(
                        "骑士团请求支援", "初始企鹅", phase="等待返回资源支援页面",
                    )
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

    def _weekly(self, context: Context, frame=None):
        if frame is None:
            frame = self._frames.capture()
        if self._frames.visible(frame, "OCR_GuildWeeklyPage"):
            pass
        elif self._frames.visible(frame, "OCR_GuildActivityEntry") or self._frames.visible(frame, "OCR_GuildActivityModal"):
            frame = self._open_activity_modal(context, frame=frame)
            if frame is not None and not self._frames.visible(frame, "OCR_GuildWeeklyPage"):
                frame = self._open_page(context, "OCR_GuildWeeklyEntry", "OCR_GuildWeeklyPage", frame)
        else:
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
                attempted.append((cx, cy))
                self._frames.click_at(frame, cx, cy)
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

    def _open_page(self, context: Context, entry: str, page: str, frame):
        if context.tasker.stopping:
            return None
        if entry == "OCR_GuildMembersEntry":
            def member_box(check):
                if not self._main_blocked(check):
                    return self._members_box(check)
            if not _sent(self._frames.dispatch_box(frame, member_box(frame), reverify=member_box)):
                return None
            return self._wait_visible(context, page, 5)
        if not _sent(self._frames.dispatch_node(frame, entry)):
            return None
        if page == "OCR_GuildAidPage":
            return self._wait_aid_page(context, timeout=5, retry_entry=entry)
        return self._wait_visible(context, page, 5, retry_entry=entry)

    def _wait_visible(
        self, context: Context, node: str, timeout: float, *,
        retry_entry: str | None = None, retry_dy: int = 0, retry_min_y: int = 0,
        retry_interval: float = 1.2, max_retries: int = 2, retry_if=None,
        retry_guard=None,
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
                def allowed(check):
                    return ((retry_guard is None or retry_guard(check))
                            and (retry_if is None or retry_if(check))
                            and (not self._frames.visible(check, node)
                                 or (hidden_node is not None and self._frames.visible(check, hidden_node))))

                outcome = self._frames.dispatch_node(
                    frame, retry_entry, allowed=allowed, dy=retry_dy, min_y=retry_min_y,
                )
                sent = outcome is not ActionOutcome.DEFERRED if retry_guard else _sent(outcome)
                if sent:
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
                raise _NeedReenterHome()
            if presses >= max_presses:
                return False
            if frame.image is None or frame.captured_at < next_back:
                time.sleep(0.25)
                continue
            close_box = _recognition_box(self._frames.recognize(frame, close))
            if activity_open or close_box is not None:
                outcome = self._frames.dispatch_box(
                    frame, close_box, reverify=lambda check: _recognition_box(self._frames.recognize(check, close)),
                ) if close_box is not None else ActionOutcome.DEFERRED
            elif target == "HomeFlag" and self._frames.visible(frame, "OCR_GuildHeader"):
                outcome = _dispatch_point(self._frames, frame, (55, 50), lambda check: (
                    self._frames.visible(check, "OCR_GuildHeader")
                    and not self._frames.visible(check, target) and not self._frames.visible(check, modal)
                    and not (entry_cleanup and self._frames.visible(check, self.ENTRY_SUPPORT_CLOSE))
                ))
            else:
                outcome = self._frames.dispatch_key(
                    frame, "post_click_key", KEY_BACK,
                    reverify=lambda check: not (
                        entry_cleanup and (self._loading_frame(check)
                                           or self._frames.visible(check, self.ENTRY_SUPPORT_CLOSE))
                    ) and not any(self._visible(check, node) for node in (target, modal, "HomeFlag")),
                )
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
