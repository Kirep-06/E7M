import re
import time

from maa.context import Context

from agent.core.agent_common import _sent
from agent.core.network_recovery import _node_roi, has_network_popup
from agent.core.weak_net import ActionOutcome


class _GuildDonation:
    AID_POLL_INTERVAL = 0.28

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


    _AID_LIMIT_PATTERNS = (
        re.compile(r"(?:捐[赠献]|支援|援助).{0,16}(?:已达.{0,6}上限|次数已用完|次数不足)"),
        re.compile(r"(?:已达.{0,4}|达到|超过)(?:今日|每日)?.{0,12}(?:捐[赠献]|支援|援助).{0,8}上限"),
        re.compile(r"(?:今日|每日)无法(?:再)?(?:捐[赠献]|支援|援助)"),
        re.compile(r"^(?:已达(?:到)?(?:今日|每日)|(?:今日|每日)已达(?:到)?)(?:次数)?上限[。！!]?$"),
    )
    _AID_SUCCESS_PATTERNS = (
        re.compile(r"^(资源)?(支援|援助|捐[赠献])(已)?(成功|完成)[。！!]?$"),
        re.compile(r"^成功支援[，,]\s*已获得"),
    )
    _AID_SPEND_PATTERN = re.compile(r"天空石|金币不足|金币购买|购买|付费|消耗")
    _AID_OVERLAY_BLOCK_PATTERN = re.compile(
        r"获得奖励|奖励获得|领取奖励|奖励领取成功|签到奖励|已获得奖励|骑士团签到"
        r"|无法连接|连接已中断|连接失败|网络错误|重新连接|伺服器|服务器|系统错误"
    )

    def _aid_center_items(self, frame):
        confirm = self._frames.recognize(frame, "OCR_GuildAidConfirm")
        items = getattr(confirm, "all_results", None) if confirm is not None else None
        return confirm, items

    def _aid_center_visible(self, frame, node: str) -> bool:
        """同帧复用 OCR_GuildAidConfirm（[430,175,1060,470]）的全文本结果分类上限与成功弹窗。"""
        confirm, items = self._aid_center_items(frame)
        if node == "OCR_GuildAidConfirm":
            return bool(confirm and confirm.hit)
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

    def _aid_net_popup_visible(self, frame) -> bool:
        """按钮先行短路检查断线弹窗，仅小 ROI 按钮命中时才扫断线正文。"""
        if _node_roi(getattr(self._frames, "context", None), "OCR_NetNavigationButton") is not None:
            return has_network_popup(self._frames, frame)
        if (self._frames.visible(frame, "OCR_NetSystemConfirmBtn")
                and self._frames.visible(frame, "OCR_NetSystemErrorPopup")):
            return True
        if (self._frames.visible(frame, "OCR_NetPopupActionBtn")
                and self._frames.visible(frame, "OCR_NetInGameDisconnect")):
            return True
        return False

    def _aid_overlay_blocked(
        self, frame, *, check_spend_from_center: bool = False, check_request_title: bool = True,
    ) -> bool:
        """基于同帧中心区 OCR（[430,140,1060,505]）+ 下半区消费/按钮合并检测拦截弹窗。"""
        if check_request_title and self._frames.visible(frame, "OCR_GuildRequestTitle"):
            return True
        _, items = self._aid_center_items(frame)
        if items:
            for item in items:
                text = getattr(item, "text", "")
                if not text:
                    continue
                if self._AID_OVERLAY_BLOCK_PATTERN.search(text):
                    return True
                if check_spend_from_center and self._AID_SPEND_PATTERN.search(text):
                    return True
            if check_spend_from_center and self._frames.visible(frame, "OCR_GuildSpendBottom"):
                return True
            return self._aid_net_popup_visible(frame)
        if check_spend_from_center and self._guild_spend_prompt(frame):
            return True
        return self._aid_entry_blocked(frame, check_request_title=check_request_title)

    def _aid_entry_blocked(self, frame, *, check_request_title: bool = True):
        nodes = (
            ("OCR_GuildRequestTitle",) if check_request_title else ()
        ) + (
            "OCR_GuildRewardPopup", "OCR_GuildSigninPopup",
        )
        return any(self._frames.visible(frame, node) for node in nodes) or has_network_popup(self._frames, frame)

    def _guild_spend_prompt(self, frame):
        node = "OCR_GuildAidConfirm"
        result = self._frames.recognize(frame, node, {node: {"recognition": {"param": {
            "roi": [430, 175, 1060, 765], "expected": r"天空石|金币不足|金币购买|购买|付费|消耗",
        }}}})
        return bool(result and result.hit)

    def _recheck_aid_row(self, frame, box, label, chroma, quota):
        page = self._frames.recognize(frame, "OCR_GuildAidPage")
        if not page or not page.hit or self._aid_quota(page) != quota or (quota and quota[0] >= quota[1]):
            return None
        matches = [current for current, text, color in self._aid_buttons(frame)
                   if text == label and self._same_aid_position(box, current)
                   and (chroma is None or (color is not None and color >= chroma * 0.75))]
        if len(matches) != 1:
            return None
        if (self._frames.visible(frame, "OCR_GuildAidRewardClose")
                or self._aid_overlay_blocked(frame, check_spend_from_center=True)
                or self._aid_center_visible(frame, "OCR_GuildAidConfirm")
                or self._aid_center_visible(frame, "OCR_GuildAidSuccess")
                or self._aid_center_visible(frame, "OCR_GuildLimit")):
            return None
        return matches[0]

    def _recheck_aid_confirm(self, frame, expected, quota):
        confirm = self._frames.recognize(frame, "OCR_GuildAidConfirm")
        if (not confirm or not confirm.hit or getattr(confirm.best_result, "text", "") != expected
                or self._aid_overlay_blocked(frame) or self._guild_spend_prompt(frame)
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

        outcome = self._frames.dispatch_box(frame, box, refresh=True, reverify=reverify)
        if outcome is ActionOutcome.DEFERRED:
            return "deferred", None
        deadline = time.monotonic() + 6
        last_change = None
        confirmed_dialog = False
        unchanged_since = None
        unchanged_frames = 0
        while time.monotonic() < deadline and not context.tasker.stopping:
            frame = self._frames.capture()
            close = self._frames.recognize(frame, "OCR_GuildAidRewardClose")
            if close and close.hit and close.box is not None:
                dialog, _ = self._aid_center_items(frame)
                reward_quota = self._aid_quota(dialog) or self._aid_quota(
                    self._frames.recognize(frame, "OCR_GuildAidSuccess")
                )
                sent = _sent(self._frames.dispatch_box(frame, close.box, max_age=None))
                outcome = "limit" if reward_quota and reward_quota[0] >= reward_quota[1] else "confirmed"
                return outcome, self._frames.clock() if sent else None

            dialog, _ = self._aid_center_items(frame)
            confirm = bool(dialog and dialog.hit)
            reward_hit = self._aid_center_visible(frame, "OCR_GuildAidSuccess")
            limit = self._aid_center_visible(frame, "OCR_GuildLimit")
            if limit and not confirm:
                dismissed_at = None
                dismiss = self._frames.recognize(frame, "OCR_GuildPopupConfirm")
                if dismiss and dismiss.hit and dismiss.box is not None and re.fullmatch(
                    r"确认|确定|好的|关闭", getattr(dismiss.best_result, "text", ""),
                ) and _sent(self._frames.dispatch_box(frame, dismiss.box, max_age=None)):
                    dismissed_at = self._frames.clock()
                return "limit", dismissed_at
            if confirm or limit or reward_hit:
                last_change = None
                unchanged_since = None
                unchanged_frames = 0
                if confirm and not (limit or reward_hit) and not confirmed_dialog:
                    expected = getattr(dialog.best_result, "text", "")
                    submit = self._recheck_aid_confirm(frame, expected, quota)
                    if submit is not None:
                        outcome = self._frames.dispatch_box(
                            frame, submit,
                            reverify=lambda fresh: self._recheck_aid_confirm(fresh, expected, quota),
                        )
                        if outcome is ActionOutcome.DEFERRED:
                            return "deferred", None
                        confirmed_dialog = True
                        continue
                    return "deferred", None
                time.sleep(self.AID_POLL_INTERVAL)
                continue
            page_res = self._frames.recognize(frame, "OCR_GuildAidPage")
            if not (page_res and page_res.hit):
                last_change = None
                unchanged_since = None
                unchanged_frames = 0
                time.sleep(self.AID_POLL_INTERVAL)
                continue

            current_quota = self._aid_quota(page_res) or quota
            if current_quota and current_quota[0] >= current_quota[1]:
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
            change = None
            if current is None or decremented:
                change = "changed"
            elif dimmed:
                change = "dimmed"
            if change is not None and change == last_change:
                return change, None
            last_change = change
            if (
                change is None
                and outcome is ActionOutcome.DISPATCHED
                and not confirmed_dialog
                and current_quota is not None
                and 0 < current_quota[1] - current_quota[0] < self._MAX_SINGLE_AID_POINTS
            ):
                unchanged_frames += 1
                if unchanged_since is None:
                    unchanged_since = frame.captured_at
                elif unchanged_frames >= 2 and frame.captured_at - unchanged_since >= 2.5:
                    print(
                        f"[Guild] 今日剩余支援上限({current_quota[0]}/{current_quota[1]})"
                        f"不足以支援该项，跳过"
                    )
                    return "quota_exceeded", None
            else:
                unchanged_since = None
                unchanged_frames = 0
            time.sleep(self.AID_POLL_INTERVAL)
        return "deferred", None
