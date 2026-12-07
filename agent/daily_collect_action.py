import gc
import re
import time

import cv2
from maa.agent.agent_server import AgentServer
from maa.context import Context
from maa.custom_action import CustomAction

from agent_common import (
    KEY_BACK,
    _ControllerActionFailed,
    _dismiss_daily_reward,
    _dispatch_node,
    _dispatch_point,
    _parse_param,
    _recognition_box,
    _sent,
    safe_return_home,
)
from network_recovery import _NeedReenterHome, _NetGuard, _NetRecoveryFailed
from weak_net import ActionOutcome, PendingOperation


@AgentServer.custom_action("daily_collect_core")
class DailyCollectCore(CustomAction):
    QUICK_MENU = (1860, 49)
    MAIL_ICON = (1688, 48)
    REPUTATION_ICON_TABS = (
        (85, 165),
        (85, 285),
        (85, 405),
        (85, 520),
        (85, 640),
    )

    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        param = _parse_param(argv.custom_action_param)
        from weak_net import FrameSession

        self._frames = FrameSession(context, _ControllerActionFailed)
        self._net_guard = _NetGuard(min_interval=2.5)
        self._summon_pending = None
        self._summon_dispatch_uncertain = False
        self._summon_cost_prompt = False
        self._summon_exit_ready_at = 0.0
        steps = (
            ("do_free_summon", "免费圣约召唤", self._free_summon, True),
            ("do_reputation", "声望奖励", self._reputation, False),
            ("do_mail", "邮箱领奖", self._mail, False),
            ("do_pet_gift", "宠物礼物", self._pet_gift, False),
        )
        reentries = 0
        max_reentries = 2
        succeeded = controller_failed = False

        try:
            for option, name, collect, check_summon_back in steps:
                if param.get(option, True) is False:
                    continue

                while not context.tasker.stopping:
                    try:
                        msg, left_home = collect(context)
                        print(f"[DailyCollect] {name}：{msg}")
                        if self._summon_pending is not None:
                            print(self._summon_pending.log())
                            return False
                        if not self._back_to_home(
                            context, back_first=left_home, check_summon_back=check_summon_back,
                        ):
                            print("[DailyCollect] 未能确认返回大厅")
                            return False
                        break
                    except _NeedReenterHome:
                        if self._summon_pending is not None:
                            print(self._summon_pending.log())
                            return False
                        reentries += 1
                        if reentries > max_reentries:
                            print(f"[DailyCollect] 断线重进超过上限({max_reentries})，中止任务")
                            return False
                        print(f"[DailyCollect] 断线重连已回大厅，重新检查{name}({reentries}/{max_reentries})")
            succeeded = not context.tasker.stopping
            return succeeded
        except (_NetRecoveryFailed, _ControllerActionFailed) as exc:
            controller_failed = isinstance(exc, _ControllerActionFailed)
            if self._summon_pending is not None:
                print(self._summon_pending.log())
            print(f"[DailyCollect] 页面恢复或操作失败：{exc}")
            return False
        finally:
            unverified_dispatch = self._summon_pending is not None and self._summon_dispatch_uncertain
            if not succeeded and not (controller_failed or unverified_dispatch) and not context.tasker.stopping:
                if self._summon_cost_prompt:
                    safe_return_home(context, max_steps=0)
                else:
                    safe_return_home(context)
            if getattr(self, "_frames", None) is not None:
                self._frames.clear()
            self._frames = None
            self._net_guard = None
            gc.collect()

    def _wait_for(self, context: Context, node: str, timeout: float, *, click=False):
        recognize = lambda frame, node: _sent(self._frames.dispatch_node(frame, node)) if click else self._frames.visible(frame, node)
        start = time.monotonic()
        deadline = start + timeout
        while time.monotonic() < deadline and not context.tasker.stopping:
            frame = self._frames.capture()
            if recognize(frame, node):
                self._net_guard.mark_progress()
                return frame
            if self._recover_after_miss(frame, start, expected_node=node):
                start = time.monotonic()
                continue
            time.sleep(0.15)
        return None

    def _recover_after_miss(self, frame, since, *, expected_node=None):
        return time.monotonic() - since >= 1.2 and self._frames.recover(
            frame, self._net_guard.check_or_raise, expected_node=expected_node,
        )

    def _free_summon(self, context: Context) -> tuple[str, bool]:
        frame = self._wait_for(context, "Find_DailyHome", 3.5)
        if frame is None or _dispatch_node(
            self._frames, frame, "OCR_DailySummonEntry",
            lambda fresh: self._frames.visible(fresh, "Find_DailyHome") and not self._summon_blocked(fresh),
        ) is ActionOutcome.DEFERRED:
            return "未找到召唤入口", False

        before = self._select_covenant_tab(context)
        if before is None:
            return "未找到圣约召唤页签", True

        tab = "OCR_DailyCovenantTab"
        start = time.monotonic()
        deadline = start + 4.5
        previous = None
        settled = False
        while time.monotonic() < deadline and not context.tasker.stopping:
            frame = self._frames.capture()
            if self._frames.visible(frame, tab):
                if not settled:
                    elapsed = frame.captured_at - start
                    panel = self._summon_panel(frame)
                    changed = cv2.absdiff(before, panel).mean() >= 1.5
                    settled = elapsed >= 0.8 or (
                        elapsed >= 0.35 and changed and previous is not None
                        and cv2.absdiff(previous, panel).mean() < 1
                    )
                    previous = panel if changed else None

                free = self._frames.recognize(frame, "OCR_DailyFreeSingle")
                free_label = free is not None and free.hit
                quota = self._frames.visible(frame, "OCR_DailyFreeQuota")
                if free_label or quota or settled:
                    if self._frames.visible(frame, "OCR_DailySummonCost"):
                        return "出现消耗提示，跳过", True
                    if self._frames.visible(frame, "OCR_DailySingleSummonPrice"):
                        if settled and not (free_label or quota):
                            return "检测到付费单抽，跳过", True
                    elif free_label or quota:
                        box = self._free_summon_box(frame, free, quota)
                        if box is not None:
                            outcome = self._frames.dispatch_box(frame, box, reverify=self._recheck_free_summon)
                            if outcome is ActionOutcome.DEFERRED:
                                return "当前画面无法复核免费单抽，跳过", True
                            self._summon_pending = PendingOperation(
                                kind="免费召唤", target=tuple(box), before="已识别免费单抽",
                                phase="等待召唤结果",
                            )
                            self._summon_dispatch_uncertain = outcome is ActionOutcome.UNCERTAIN
                            return self._finish_summon(context), True
            else:
                previous = None
            if self._recover_after_miss(frame, start, expected_node=tab):
                start = time.monotonic()
                previous = None
                settled = False
                continue
            time.sleep(0.15)
        return "无法核实单抽费用，跳过", True

    def _summon_blocked(self, frame):
        return any(self._frames.visible(frame, node) for node in (
            "OCR_DailySummonCost", "OCR_NetSystemErrorPopup", "OCR_NetInGameDisconnect",
        ))

    def _free_summon_box(self, frame, free, quota):
        free_label = free is not None and free.hit
        if not (free_label or quota):
            return None
        if not free_label or (not quota and free.best_result.text.strip() == "免费"):
            free = self._frames.recognize(frame, "OCR_DailySingleSummonButton")
        return _recognition_box(free)

    def _recheck_free_summon(self, frame):
        if (not self._frames.visible(frame, "OCR_DailyCovenantTab")
                or self._summon_blocked(frame) or any(self._frames.visible(frame, node) for node in (
                    "OCR_DailySingleSummonPrice", "OCR_DailyFreeSummonPrompt",
                    "OCR_DailyDialogConfirm", "OCR_DailySummonResult",
                ))):
            return None
        return self._free_summon_box(
            frame, self._frames.recognize(frame, "OCR_DailyFreeSingle"),
            self._frames.visible(frame, "OCR_DailyFreeQuota"),
        )

    def _free_summon_confirm_allowed(self, frame):
        return (self._frames.visible(frame, "OCR_DailyFreeSummonPrompt")
                and not self._summon_blocked(frame)
                and not self._frames.visible(frame, "OCR_DailySingleSummonPrice")
                and not self._frames.visible(frame, "OCR_DailySummonResult"))

    @staticmethod
    def _summon_panel(frame):
        return cv2.resize(frame.image[120:940, 540:1900], (136, 82), interpolation=cv2.INTER_AREA)

    def _select_covenant_tab(self, context: Context):
        tab = "OCR_DailyCovenantTab"
        miss_since = time.monotonic()
        deadline = miss_since + 5
        next_swipe = miss_since
        swipes = 0
        while time.monotonic() < deadline and not context.tasker.stopping:
            frame = self._frames.capture()
            result = self._frames.recognize(frame, tab)
            if result and result.hit and result.box is not None:
                self._net_guard.mark_progress()
                before = self._summon_panel(frame)
                if context.tasker.stopping:
                    break
                if _sent(self._frames.dispatch_box(
                    frame, result.box, reverify=lambda check: _recognition_box(self._frames.recognize(check, tab)),
                )):
                    return before
                continue
            if self._recover_after_miss(frame, miss_since, expected_node=tab):
                miss_since = time.monotonic()
                continue
            if (swipes < 2 and not frame.blocked and frame.captured_at >= next_swipe
                    and self._frames.visible(frame, "OCR_DailyOtherSummonTab")):
                if context.tasker.stopping:
                    break
                if not self._frames.swipe(frame, 200, 780, 200, 260, 350):
                    if context.tasker.stopping:
                        break
                    raise _ControllerActionFailed("召唤页签上滑失败")
                swipes += 1
                time.sleep(0.45)
                next_swipe = time.monotonic() + 0.35
                continue
            time.sleep(0.15)
        return None

    def _finish_summon(self, context: Context) -> str:
        miss_since = time.monotonic()
        operation = self._summon_pending
        deadline = miss_since + 20
        confirmed = False
        in_anim = False
        while time.monotonic() < deadline and not context.tasker.stopping:
            frame = self._frames.capture()
            awaiting_free = not confirmed and not in_anim
            if awaiting_free and self._frames.visible(frame, "OCR_DailySummonCost"):
                self._summon_cost_prompt = True
                return "出现消耗提示，停止召唤"
            if awaiting_free and self._frames.visible(frame, "OCR_DailyFreeSummonPrompt"):
                self._summon_pending = None
                box = _recognition_box(self._frames.recognize(frame, "OCR_DailyDialogConfirm"))
                if box is not None:
                    def reverify(fresh):
                        if self._free_summon_confirm_allowed(fresh):
                            return _recognition_box(self._frames.recognize(fresh, "OCR_DailyDialogConfirm"))

                    outcome = self._frames.dispatch_box(frame, box, reverify=reverify)
                    if outcome is ActionOutcome.DEFERRED:
                        return "当前画面无法复核免费确认，停止召唤"
                    self._summon_dispatch_uncertain = outcome is ActionOutcome.UNCERTAIN
                    confirmed = True
                    self._summon_pending = operation
                    miss_since = time.monotonic()
                    continue
            elif (_sent(self._frames.dispatch_node(frame, "OCR_DailySummonSkip"))
                    or _sent(self._frames.dispatch_node(frame, "OCR_DailySummonTap"))):
                in_anim = True
                miss_since = time.monotonic()
                continue
            elif self._frames.visible(frame, "OCR_DailySummonResult"):
                if (_sent(self._frames.dispatch_node(frame, "OCR_DailySummonResultConfirm"))
                        or _sent(self._frames.dispatch_node(frame, "OCR_DailyDialogConfirm"))):
                    self._summon_exit_ready_at = time.monotonic() + 0.45
                self._summon_pending = None
                return "已确认召唤结果"
            else:
                back = self._frames.recognize(frame, "OCR_DailySummonBack")
                if (back and back.hit and back.box is not None
                        and not self._frames.visible(frame, "OCR_DailyCovenantTab")
                        and not self._frames.visible(frame, "OCR_DailyDialogConfirm")
                        and not self._frames.visible(frame, "OCR_DailySummonResultConfirm")):
                    def recheck(check):
                        if not any(self._frames.visible(check, node) for node in (
                            "OCR_DailyCovenantTab", "OCR_DailyDialogConfirm", "OCR_DailySummonResultConfirm",
                        )):
                            return _recognition_box(self._frames.recognize(check, "OCR_DailySummonBack"))

                    if _sent(self._frames.dispatch_box(frame, back.box, reverify=recheck)):
                        self._summon_exit_ready_at = time.monotonic() + 0.45
                        self._summon_pending = None
                        return "已确认召唤结果"
                    continue

                if (awaiting_free and self._frames.visible(frame, "OCR_DailySingleSummonPrice")
                        and self._frames.visible(frame, "OCR_DailyCovenantTab")
                        and not self._frames.visible(frame, "OCR_DailyFreeSingle")
                        and not self._frames.visible(frame, "OCR_DailyFreeQuota")):
                    self._summon_pending = None
                    return "免费单抽已用完"
                if self._frames.visible(frame, "Find_DailyHome"):
                    return "已回大厅，未检测到召唤结果"
                if self._recover_after_miss(frame, miss_since):
                    return "召唤后发生网络恢复，结果未确认"
                if awaiting_free and self._frames.visible(frame, "OCR_DailyDialogConfirm"):
                    return "未识别到免费确认，停止召唤"
            time.sleep(0.12)
        return "未确认召唤结果"

    def _reputation(self, context: Context) -> tuple[str, bool]:
        frame = self._wait_for(context, "Find_DailyHome", 3.5)
        if frame is None:
            return "未确认大厅", False
        entry = self._frames.recognize(frame, "OCR_DailyReputationEntry")
        if not entry or not entry.hit:
            if not _sent(_dispatch_point(self._frames, frame, self.QUICK_MENU, lambda check: (
                self._frames.visible(check, "Find_DailyHome")
                and not self._frames.visible(check, "OCR_DailyReputationEntry")
            ))):
                return "未能复核快捷菜单入口", True
            frame = self._wait_for(context, "OCR_DailyReputationEntry", 3)
            if frame is None:
                return "未找到声望/成就入口", True
            entry = self._frames.recognize(frame, "OCR_DailyReputationEntry")
        if not entry or not entry.hit or entry.box is None:
            return "未找到声望/成就入口", True
        if not _sent(self._frames.dispatch_box(
            frame, entry.box, dy=-45, min_y=20,
            reverify=lambda check: _recognition_box(self._frames.recognize(check, "OCR_DailyReputationEntry")),
        )):
            return "未能复核声望/成就入口", True

        page = "OCR_DailyReputationPage"
        frame = self._wait_for(context, page, 4.5)
        if frame is None:
            return "未确认进入声望/成就页面", True
        claimed = False
        for tab in (*self.REPUTATION_ICON_TABS[1:], None):
            frame, collected = self._claim_reputation_page(context, frame)
            claimed = claimed or collected
            if tab is None or context.tasker.stopping:
                break
            before = self._reputation_panel(frame)
            if not _sent(_dispatch_point(self._frames, frame, tab, lambda check: (
                self._frames.visible(check, page) and not self._frames.visible(check, "OCR_DailyRewardPopup")
            ))):
                return "未能复核成就页签", True
            frame = self._wait_reputation_tab(context, before, page)
            if frame is None:
                raise _NetRecoveryFailed(f"未确认切换成就页签 {tab}")
        return ("已领取可领奖励" if claimed else "未确认有可领取的奖励"), True

    @staticmethod
    def _reputation_panel(frame):
        return cv2.resize(frame.image[115:865, 215:1810], (160, 75), interpolation=cv2.INTER_AREA)

    def _wait_reputation_tab(self, context, before, page):
        miss_since = time.monotonic()
        deadline = miss_since + 3
        previous = None
        while time.monotonic() < deadline and not context.tasker.stopping:
            frame = self._frames.capture()
            if frame.image is not None:
                panel = self._reputation_panel(frame)
                if cv2.absdiff(before, panel).mean() >= 1.5:
                    if (previous is not None and cv2.absdiff(previous, panel).mean() < 1
                            and self._frames.visible(frame, page)):
                        return frame
                    previous = panel
                else:
                    previous = None
            if self._recover_after_miss(frame, miss_since, expected_node=page):
                miss_since = time.monotonic()
                previous = None
                continue
            time.sleep(0.12)
        return None

    def _claim_reputation_page(self, context: Context, frame):
        page = "OCR_DailyReputationPage"
        single = "OCR_DailyReputationClaim"
        bulk = "OCR_DailyReputationClaimAll"
        claimed = False
        for attempt in range(10):
            if context.tasker.stopping:
                break
            # 单项「领取」提供可领奖励的正向证据，灰态「全部领取」仍会被 OCR 命中。
            claim = self._frames.recognize(frame, single)
            if not claim or not claim.hit or claim.box is None:
                break
            if attempt or not _sent(self._frames.dispatch_node(frame, bulk, allowed=lambda check: (
                self._frames.visible(check, page) and self._frames.visible(check, single)
            ))):
                if not _sent(self._frames.dispatch_box(
                    frame, claim.box, reverify=lambda check: _recognition_box(self._frames.recognize(check, single))
                    if self._frames.visible(check, page) else None,
                )):
                    break
            frame = self._finish_rewards(context, page, single)
            if frame is None:
                raise _NetRecoveryFailed("声望领取结果未确认")
            claimed = True
        return frame, claimed

    def _mail(self, context: Context) -> tuple[str, bool]:
        frame = self._wait_for(context, "Find_DailyHome", 3.5)
        if frame is None:
            return "未确认大厅", False
        if not _sent(_dispatch_point(
            self._frames, frame, self.MAIL_ICON, lambda check: self._frames.visible(check, "Find_DailyHome"),
        )):
            return "未能复核邮箱入口", True
        frame = self._wait_for(context, "OCR_DailyMailReady", 4.5)
        if frame is None:
            return "未确认进入邮箱", True

        if self._frames.visible(frame, "OCR_DailyMailEmpty"):
            return "暂无可领取邮件", True
        count = self._mail_count(frame)
        if count == 0:
            return "暂无可领取邮件", True
        if context.tasker.stopping:
            return "任务已停止", True
        if not _sent(self._frames.dispatch_node(frame, "OCR_DailyMailClaimAll")):
            return "暂无可批量领取邮件", True
        try:
            return self._finish_mail_claim(context, count), True
        except _NeedReenterHome:
            return "已回大厅，邮件领取结果未确认", False

    def _mail_count(self, frame):
        count = self._frames.recognize(frame, "OCR_DailyMailCount")
        if count and count.hit:
            match = re.search(r"(\d+)\s*[/／]", count.best_result.text)
            if match:
                return int(match[1])
        return None

    def _finish_mail_claim(self, context, count) -> str:
        page = "OCR_DailyMailPage"
        miss_since = time.monotonic()
        deadline = miss_since + 4.5
        confirmed = rewarded = False
        quiet_since = None
        while time.monotonic() < deadline and not context.tasker.stopping:
            frame = self._frames.capture()
            if self._frames.visible(frame, "OCR_DailyMailClaimPrompt"):
                quiet_since = None
                if not confirmed and _sent(self._frames.dispatch_node(frame, "OCR_DailyMailConfirm")):
                    confirmed = True
                    miss_since = time.monotonic()
                    continue
            else:
                popup = _dismiss_daily_reward(self._frames, frame)
                if popup is not None:
                    quiet_since = None
                    if popup:
                        rewarded = True
                        miss_since = time.monotonic()
                        continue
                elif self._frames.visible(frame, page):
                    if rewarded:
                        return "已领取可领邮件"
                    current = self._mail_count(frame)
                    if (current == 0 or (count is not None and current is not None and current < count)
                            or self._frames.visible(frame, "OCR_DailyMailEmpty")):
                        return "已领取可领邮件"
                    if count is None and current is not None:
                        count = current
                        quiet_since = None
                    if current == count:
                        if quiet_since is None:
                            quiet_since = frame.captured_at
                        elif frame.captured_at - quiet_since >= (1.5 if confirmed else 1.2):
                            return "暂无可批量领取邮件"
                    else:
                        quiet_since = None
                else:
                    quiet_since = None
                    if self._frames.visible(frame, "Find_DailyHome"):
                        raise _NeedReenterHome()
            if self._recover_after_miss(frame, miss_since, expected_node=page):
                miss_since = time.monotonic()
                quiet_since = None
                continue
            time.sleep(0.15)
        if context.tasker.stopping:
            return "任务已停止"
        raise _NetRecoveryFailed("邮件领取结果未确认")

    def _pet_gift(self, context: Context) -> tuple[str, bool]:
        frame = self._wait_for(context, "Find_DailyHome", 3.5)
        if frame is None:
            return "未确认大厅", False
        menu = "OCR_PetDailyMenuEntry"
        if not _sent(_dispatch_point(self._frames, frame, self.QUICK_MENU, lambda check: (
            self._frames.visible(check, "Find_DailyHome") and not self._frames.visible(check, menu)
        ))):
            return "未能复核快捷菜单入口", True
        frame = self._wait_for(context, menu, 1.8)
        if frame is None:
            return "未确认打开宠物礼物所在的快捷菜单", True
        bubble = "Find_PetDailyMenuGiftBubble"
        if not _sent(self._frames.dispatch_node(frame, bubble)):
            # 等待菜单展开后的第二帧，兼容礼物气泡晚于菜单文字出现。
            time.sleep(0.15)
            frame = self._frames.capture()
            if not self._frames.visible(frame, menu) or not _sent(self._frames.dispatch_node(frame, bubble)):
                return "暂无可领取的大厅宠物礼物", True
        settled = self._finish_rewards(context, menu, bubble, pet=True)
        return ("已确认礼物领取" if settled is not None else "礼物领取未确认"), True

    def _finish_rewards(self, context: Context, page: str, button: str, *, pet=False):
        miss_since = time.monotonic()
        deadline = miss_since + 4.5
        handled = False
        page_seen = False
        pet_clicked = False
        while time.monotonic() < deadline and not context.tasker.stopping:
            frame = self._frames.capture()
            if pet and self._frames.visible(frame, "OCR_DailyPetGift"):
                if not pet_clicked and _sent(self._frames.dispatch_node(frame, "OCR_DailyPetClaim")):
                    pet_clicked = handled = True
                    miss_since = time.monotonic()
                page_seen = False
                time.sleep(0.15)
                continue
            popup = _dismiss_daily_reward(self._frames, frame)
            if popup is not None:
                page_seen = False
                if popup:
                    handled = True
                    miss_since = time.monotonic()
            elif self._frames.visible(frame, page) and (handled or not self._frames.visible(frame, button)):
                if page_seen:
                    return frame
                page_seen = True
            else:
                page_seen = False
                if self._frames.visible(frame, "Find_DailyHome"):
                    if pet:
                        return frame if handled else None
                    raise _NeedReenterHome()
                if self._recover_after_miss(frame, miss_since, expected_node=page):
                    miss_since = time.monotonic()
                    continue
            time.sleep(0.15)
        return None

    def _back_to_home(
        self, context: Context, *, back_first: bool = True, check_summon_back: bool = False,
    ) -> bool:
        miss_since = time.monotonic()
        next_back = miss_since + (0 if back_first else 1.2)
        if check_summon_back:
            next_back = max(next_back, self._summon_exit_ready_at)
            self._summon_exit_ready_at = 0.0
        deadline = miss_since + 11
        presses = 0

        def at_home(check):
            return (self._frames.visible(check, "Find_DailyHome")
                    and not self._frames.visible(check, "OCR_DailyHomeOverlay")
                    and not self._frames.visible(check, "OCR_PetDailyMenuEntry"))

        while time.monotonic() < deadline and not context.tasker.stopping:
            frame = self._frames.capture()
            if at_home(frame):
                self._net_guard.mark_progress()
                return True
            if self._recover_after_miss(frame, miss_since):
                miss_since = time.monotonic()
                continue
            if frame.image is not None and frame.captured_at >= next_back and presses < 6:
                summon_back = "OCR_DailySummonBack"
                box = _recognition_box(self._frames.recognize(frame, summon_back)) if check_summon_back else None
                if box is not None:
                    outcome = self._frames.dispatch_box(
                        frame, box, reverify=lambda check: _recognition_box(self._frames.recognize(check, summon_back)),
                    )
                else:
                    outcome = self._frames.dispatch_key(
                        frame, "post_click_key", KEY_BACK,
                        reverify=lambda check: not at_home(check) and not self._frames.visible(check, "OCR_DailyRewardPopup")
                        and not (check_summon_back and self._frames.visible(check, summon_back)),
                    )
                if _sent(outcome):
                    presses += 1
                    next_back = self._frames.clock() + 1.1
            time.sleep(0.25)
        return False
