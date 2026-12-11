import re
import time

from maa.agent.agent_server import AgentServer
from maa.context import Context
from maa.custom_action import CustomAction

from agent.core.agent_common import (
    KEY_BACK, _ControllerActionFailed, _parse_param, _recognition_box, _sent,
)
from agent.domains.auto_battle import AutoBattleGuard
from agent.core.network_recovery import _NeedReenterHome, _NetRecoveryFailed, _observe_network_popup
from agent.core.weak_net import ActionOutcome, FrameSession


# NPC 列表页固定选位（ROI [459,265,461,141] 的中心），不识别直接点
ARENA_NPC_SLOT_X = 690
ARENA_NPC_SLOT_Y = 336
_CHALLENGE_TIMEOUT = 4.5


class _WindowExpired(Exception):
    pass


class _ArenaScreen(FrameSession):
    deadline = None

    def check_deadline(self):
        if self.deadline is not None and self.clock() >= self.deadline:
            raise _WindowExpired()

    def capture(self):
        self.check_deadline()
        frame = super().capture()
        self.check_deadline()
        return frame

    def _dispatch(self, frame, method, *args):
        self.check_deadline()
        return super()._dispatch(frame, method, *args)

    def recognize(self, frame, node, override=None):
        self.check_deadline()
        result = super().recognize(frame, node, override)
        self.check_deadline()
        return result


@AgentServer.custom_action("arena_core")
class ArenaCore(CustomAction):
    """在 NPC 竞技场发起挑战、扫荡或自动战斗，并核对消耗动作的结果。"""

    def run(self, context: Context, argv: CustomAction.RunArg) -> bool:
        max_rounds = _parse_param(argv.custom_action_param).get("max_rounds", 20)
        return ArenaCore()._run(context, max_rounds)

    def _run(self, context, max_rounds):
        self.screen = _ArenaScreen(context, _ControllerActionFailed)
        self._net_guard = self.screen.net
        self._next_popup_probe = float("-inf")
        self._bought = False
        self._buy_attempts = 0
        self.awaiting = None
        done = 0
        try:
            while done < max_rounds and not context.tasker.stopping:
                try:
                    frame, page = self._wait_list_ready()
                    if page == "limit":
                        break
                    if page is None:
                        return False
                    if page == "list":
                        challenged = self._challenge(frame)
                        if challenged == "limit":
                            break
                        if challenged is None:
                            # 选位途中已原地重连，重新确认列表或准备页。
                            continue
                        if not challenged:
                            return False
                    result = self._one_fight()
                    if result == "ok":
                        done += 1
                    elif result == "stop":
                        break
                    elif result != "ready":
                        return False
                except _NeedReenterHome:
                    if self.awaiting is not None or self._net_guard.budget.exhausted:
                        return False
                    if not self._reenter_npc_arena():
                        return False
            if self.awaiting is not None or context.tasker.stopping:
                return False
            print(f"[Arena] 完成，共进行 {done} 场")
            return self._back_to_home()
        except (_ControllerActionFailed, _NetRecoveryFailed, _NeedReenterHome) as exc:
            print(f"[Arena] 动作或网络恢复失败：{exc}")
            return False

    def _frames(self, timeout, interval=0.15):
        if isinstance(interval, (int, float)) and self.screen.deadline is not None:
            delay = interval
            interval = lambda: max(0.0, min(delay, self.screen.deadline - self.screen.clock()))
        yield from self.screen.poll_frames(timeout, interval, can_recover=lambda: self.awaiting is None)

    def _visible(self, frame, node):
        return self.screen.visible(frame, node)

    def _prepare_button(self, frame):
        for node in ("Find_SweepBtn", "Find_BattleStartBtn"):
            result = self.screen.recognize(frame, node)
            if result and result.hit and result.box is not None:
                return node, result.box
        return None, None

    def _on_list_page(self, frame):
        return self._visible(frame, "Find_NpcSwitch") and self._visible(frame, "Find_ArenaConfirm")

    def _network_popup(self, frame, *, full_body=True):
        return _observe_network_popup(
            frame.image, lambda node: self.screen.recognize(frame, node), full_body=full_body, frame=frame,
        )

    def _recover(self, frame, evidence=None, **kwargs):
        if self.awaiting is not None:
            raise _NetRecoveryFailed("未决消耗动作只能观察与核对")
        if evidence is not None and evidence.frame is not frame:
            evidence = None
        return self.screen.recover(frame, self._net_guard.check_or_raise, evidence=evidence, **kwargs)

    def _probe_popup(self, frame):
        full = self._net_guard.body_due()
        popup = self._network_popup(frame, full_body=full)
        if full:
            self._net_guard.body_checked()
        return popup

    def _pending_network(self, frame, *, check_title=False):
        if self._probe_popup(frame):
            self.disconnected = True
            return True
        if self._visible(frame, "HomeFlag") or (check_title and any(
            self._visible(frame, node) for node in (
                "OCR_NetTitleScreen", "Find_NetLoginAnnouncement", "Find_NetAgreement",
            )
        )):
            raise _NetRecoveryFailed("消耗动作发出后离开竞技场，无法核对结果")
        return False

    def _probe_business_popup(self, frame):
        now = self.screen.clock()
        if now < self._next_popup_probe:
            return
        popup = self._probe_popup(frame)
        self._next_popup_probe = self.screen.clock() + 2.5
        if popup and self._recover(frame, popup):
            self.screen.deadline = self.screen.clock() + 8.0
            self._unknown_since = None

    def _business_window(self, poll, failed):
        for attempt in range(2):
            self.screen.deadline = self.screen.clock() + 8.0
            self._unknown_since = self.screen.clock()
            try:
                result = poll()
                expired = self.screen.deadline is not None and self.screen.clock() >= self.screen.deadline
            except _WindowExpired:
                expired = True
                result = failed
            finally:
                self.screen.deadline = None
            if (not expired or result != failed or self.awaiting is not None or attempt or self._unknown_since is None
                    or self.screen.clock() - self._unknown_since < 4.0):
                return result
            if not self._recover(self.screen.capture(), force=True):
                return failed
        return failed

    def _flag_count(self, frame):
        # 容量 5 后允许粘连按千位分隔的征服点数。
        capacity = r"\s*[/／]\s*5(?:\s*\d{1,3}(?:[,，]\d{3})+)?"
        expected = rf"^\s*(?:旗帜\s*[:：]?\s*(\d+)(?:{capacity})?|(\d+){capacity})\s*$"
        node = "Find_NpcSwitch"
        override = {node: {"recognition": {"type": "OCR", "param": {
            "roi": [660, 0, 240, 95],
            "expected": expected,
        }}}}
        result = self.screen.recognize(frame, node, override)
        if result and result.hit:
            readings = result.filtered_results
            if len(readings) == 1:
                match = re.fullmatch(expected, readings[0].text)
                if match:
                    return int(match[1] or match[2])
        return None

    def _send(self, frame, kind, box):
        if self.awaiting is not None:
            return False
        if kind == "购旗":
            outcome = self.screen.dispatch_box(frame, box, reverify=self._recheck_flag_offer)
        elif kind == "发起挑战":
            if not self._challenge_page(frame):
                return False
            outcome = self.screen.dispatch_box(frame, box, reverify=self._recheck_challenge)
        else:
            outcome = self.screen.dispatch_box(frame, box, max_age=None)
        if outcome is ActionOutcome.DEFERRED:
            return False
        self.awaiting = kind
        self.disconnected = False
        return True

    def _challenge_page(self, frame):
        return self._visible(frame, "Find_NpcSwitch") and not any(self._visible(frame, node) for node in (
            "Find_BuyLimitFlag", "Find_BuyFlagPopup", "Find_RankClose",
        ))

    def _recheck_challenge(self, frame):
        if self._challenge_page(frame):
            return _recognition_box(self.screen.recognize(frame, "Find_ArenaConfirmReady"))
        return None

    def _recheck_flag_offer(self, frame):
        # 商品模板包含友情点 100 和 5 面旗帜。
        if not self._visible(frame, "Find_BuyFlagPopup") or any(self._visible(frame, node) for node in (
            "Find_BuyLimitFlag", "OCR_ArenaPvpFriendshipShortage",
        )):
            return None
        return _recognition_box(self.screen.recognize(frame, "Find_BuyFlagBtn"))

    def _reenter_npc_arena(self):
        for frame in self._frames(30, 0.25):
            if self._on_list_page(frame) or self._prepare_button(frame)[0]:
                return True
            for node in ("Find_RankClose", "Find_NpcSwitch", "Find_NormalArenaEntry", "Find_ArenaIcon"):
                if node == "Find_ArenaIcon" and not self._visible(frame, "HomeFlag"):
                    continue
                if _sent(self.screen.dispatch_node(frame, node)):
                    break
            else:
                self._recover(frame)
        return False

    def _wait_list_ready(self):
        return self._business_window(self._poll_list, (None, None))

    def _poll_list(self):
        ready = 0
        for frame in self._frames(90):
            if self._visible(frame, "Find_BuyLimitFlag"):
                return None, "limit"
            if self._visible(frame, "Find_BuyFlagPopup"):
                ready = 0
                self._unknown_since = None
                continue
            if self._visible(frame, "Find_SweepResult"):
                _sent(self.screen.dispatch_node(frame, "Find_SweepConfirm"))
                ready = 0
                self._unknown_since = None
                continue
            if self._on_list_page(frame):
                self._net_guard.mark_progress()
                ready += 1
                self._unknown_since = None
                if ready >= 2:
                    return frame, "list"
                continue
            ready = 0
            if self._prepare_button(frame)[0]:
                self._net_guard.mark_progress()
                return frame, "prepare"
            if self._unknown_since is None:
                self._unknown_since = frame.captured_at
            elif frame.captured_at - self._unknown_since >= 1.2:
                self._probe_business_popup(frame)
        return None, None

    def _challenge(self, frame):
        if self.screen.context.tasker.stopping:
            return False
        self.screen.deadline = self.screen.clock() + _CHALLENGE_TIMEOUT
        try:
            return self._select_slot(frame)
        except _WindowExpired:
            return False
        finally:
            self.screen.deadline = None

    def _select_slot(self, frame):
        slot = ARENA_NPC_SLOT_X, ARENA_NPC_SLOT_Y, 0, 0
        sent = int(_sent(self.screen.dispatch_box(frame, slot, max_age=None)))
        retry_at = time.monotonic() + 0.55 if sent else float("-inf")
        missing_since = None
        for frame in self._frames(_CHALLENGE_TIMEOUT, 0.12):
            if self._visible(frame, "Find_BuyLimitFlag"):
                return "limit"
            if self._visible(frame, "Find_BuyFlagPopup"):
                continue
            result = self.screen.recognize(frame, "Find_ArenaConfirmReady")
            if result and result.hit and result.box is not None:
                if self._send(frame, "发起挑战", result.box):
                    return True
                continue
            on_list = self._on_list_page(frame)
            if on_list:
                self._net_guard.mark_progress()
                missing_since = None
                if sent < 2 and frame.captured_at >= retry_at:
                    if self.screen.context.tasker.stopping:
                        return False
                    if _sent(self.screen.dispatch_box(frame, slot, max_age=None)):
                        sent += 1
                        retry_at = time.monotonic() + 0.55
            else:
                if missing_since is None:
                    missing_since = frame.captured_at
                elif frame.captured_at - missing_since >= 1.2:
                    popup = self._network_popup(frame)
                    if popup:
                        if self._recover(frame, popup):
                            return None
                        return False
        return False

    def _handle_buy_popup(self, frame):
        attempts = getattr(self, "_buy_attempts", 0)
        if self._bought or attempts >= 2:
            _sent(self.screen.dispatch_node(frame, "Find_BuyCancelBtn"))
            return "stop"
        box = self._recheck_flag_offer(frame)
        if box is None:
            return "waiting"
        # 由挑战/出战触发的缺旗弹窗已经表明这次出战被拒绝。
        if self._send(frame, "购旗", box):
            self._buy_attempts = attempts + 1
            return "sent"
        return "deferred"

    def _one_fight(self):
        result = self._business_window(self._poll_fight, "failed")
        if result == "failed":
            print(
                f"[Arena] 单场等待失败 awaiting={getattr(self, 'awaiting', None)} "
                f"disconnected={getattr(self, 'disconnected', False)} "
                f"bought={getattr(self, '_bought', False)} "
                f"buy_attempts={getattr(self, '_buy_attempts', 0)}"
            )
        return result

    def _poll_fight(self):
        # 每次真正进入战斗或新出现扫荡结算，才认领本场。列表回显不能作为扣旗凭证。
        awaiting = "prepare"
        purchase_ready = 0
        pending_title_at = time.monotonic() + 8.0
        stalled_since = None
        last_net_check = float("-inf")

        def observe_pending(frame):
            nonlocal pending_title_at
            check_title = (self._unknown_since is not None and frame.captured_at - self._unknown_since >= 4.0
                           and frame.captured_at >= pending_title_at)
            result = self._pending_network(frame, check_title=check_title)
            if check_title:
                pending_title_at = self.screen.clock() + 5.0
            return result

        for frame in self._frames(90):
            now = frame.captured_at

            kind = self.awaiting
            limited = self._visible(frame, "Find_BuyLimitFlag")
            buy_popup = limited or self._visible(frame, "Find_BuyFlagPopup")
            if buy_popup:
                self._net_guard.mark_progress()
                purchase_ready = 0
                self._unknown_since = None
                if kind == "购旗":
                    if stalled_since is None:
                        stalled_since = now
                    elif now - stalled_since >= 2.0 and now - last_net_check >= 1.5:
                        last_net_check = now
                        observe_pending(frame)
                    continue
                stalled_since = None
                if kind and self.disconnected:
                    return "failed"
                if limited:
                    # 拒绝出战的上限提示可以结束本轮，已发出的购旗仍需独立核账。
                    self.awaiting = None
                    return "stop"
                if kind not in ("发起挑战", "出战") and awaiting != "buy":
                    continue
                self.awaiting = None
                awaiting = "buy"
                outcome = self._handle_buy_popup(frame)
                if outcome == "stop":
                    return outcome
                if outcome == "deferred":
                    return "failed"
                if outcome == "sent":
                    self.screen.deadline = self.screen.clock() + 12.0
                    stalled_since = None
                continue

            if kind != "发起挑战":
                pending_battle = kind in ("出战", "购旗")
                if (self._visible(frame, "Find_SweepResult") or self._visible(frame, "Find_AutoDoneConfirm")
                        or (pending_battle and self._visible(frame, "Find_SweepConfirm"))):
                    if not pending_battle:
                        return "failed"
                    return self._complete_battle(kind, self._settle_battle)
                if self._visible(frame, "Find_InBattleIcon"):
                    if not pending_battle:
                        return "failed"
                    return self._complete_battle(kind, self._fight_real)
                if (kind in (None, "出战") and self._visible(frame, "Find_EquipTipConfirm")
                        and (self._visible(frame, "OCR_ArenaEquipTipPrompt") or not self._network_popup(frame))
                        and _sent(self.screen.dispatch_node(frame, "Find_EquipTipConfirm"))):
                    purchase_ready = 0
                    self._unknown_since = None
                    stalled_since = None
                    continue

            node, box = self._prepare_button(frame)
            if kind == "购旗":
                on_list = self._on_list_page(frame)
                if node or on_list:
                    self._unknown_since = None
                    flags = self._flag_count(frame)
                    # 备战页顶栏通常不显示旗帜数字，未断线且稳定回到备战页时放行继续出战；
                    # 若确实未入账，再次出战弹出的仍是友情点买旗弹窗（受 _buy_attempts 上限约束）。
                    if flags == 5 or (node and flags is None and not self.disconnected):
                        purchase_ready += 1
                    else:
                        purchase_ready = 0
                    if purchase_ready < 3:
                        if stalled_since is None:
                            stalled_since = now
                        elif now - stalled_since >= 2.0 and now - last_net_check >= 1.5:
                            last_net_check = now
                            observe_pending(frame)
                        continue
                    if flags == 5:
                        self._bought = True
                    self.awaiting = None
                    stalled_since = None
                    if not node:
                        return "ready"
                    awaiting = "prepare"
                else:
                    purchase_ready = 0

            if node and (kind == "发起挑战" or (self.awaiting is None and awaiting == "prepare")):
                self._net_guard.mark_progress()
                self._unknown_since = None
                stalled_since = None
                self.awaiting = None
                awaiting = "prepare"
                if self._send(frame, "出战", box):
                    self.screen.deadline = self.screen.clock() + (25.0 if node == "Find_BattleStartBtn" else 20.0)
                continue

            if node:
                self._unknown_since = None
                if stalled_since is None:
                    stalled_since = now
                elif now - stalled_since >= 2.0 and now - last_net_check >= 1.5:
                    last_net_check = now
                    if self.awaiting is not None:
                        if observe_pending(frame):
                            purchase_ready = 0
                    else:
                        self._probe_business_popup(frame)
                continue

            stalled_since = None
            if self._unknown_since is None:
                self._unknown_since = now
            elif now - self._unknown_since >= 1.0 and now - last_net_check >= 1.5:
                last_net_check = now
                if self.awaiting is not None:
                    if observe_pending(frame):
                        purchase_ready = 0
                else:
                    self._probe_business_popup(frame)
        return "failed"

    def _complete_battle(self, kind, settle):
        if kind == "购旗":
            self._bought = True
        self.awaiting = None
        self.screen.deadline = None
        try:
            return "ok" if settle() else "failed"
        except _NeedReenterHome:
            return "failed"

    def _fight_real(self):
        guard = AutoBattleGuard()
        opening_deadline = time.monotonic() + 6.0

        def off_box(check):
            result = self.screen.recognize(check, "Find_BattleAutoOff")
            return result.box if result and result.hit else None

        def interval():
            return 0.25 if not guard.confirmed_on and time.monotonic() < opening_deadline else 1.0

        icon_lost = 0
        last_field_at = time.monotonic()
        for frame in self._frames(246, interval):
            in_battle = self._visible(frame, "Find_InBattleIcon")
            battle_ending = self._visible(frame, "Find_AutoDoneConfirm") or self._visible(frame, "Find_SweepResult")
            field = in_battle and not battle_ending
            on_list = not field and self._on_list_page(frame)
            if on_list or battle_ending or (field and not guard.confirmed_on):
                popup = self._network_popup(frame)
                if popup:
                    guard.interrupt()
                    if frame.captured_at - last_field_at >= 1.2:
                        self._recover(frame, popup)
                    continue
            if on_list:
                return True
            guard.step_frame(
                self.screen, frame, battle_ready=field, battle_ending=battle_ending,
                find_off_box=off_box,
                click_box=lambda box: self.screen.dispatch_box(frame, box, max_age=None),
            )
            if battle_ending:
                break
            if field:
                self._net_guard.mark_progress()
                icon_lost = 0
                last_field_at = frame.captured_at
            elif frame.captured_at >= opening_deadline and frame.captured_at - last_field_at >= 1.2:
                self._recover(frame)
                icon_lost += 1
                if icon_lost >= 3:
                    break
        else:
            return False
        return self._settle_battle()

    def _settle_battle(self):
        next_confirm = 0.0
        missing_since = None
        left_result = False
        for frame in self._frames(60, 0.2):
            showing_result = any(self._visible(frame, node) for node in (
                "Find_SweepResult", "Find_AutoDoneConfirm", "Find_SweepConfirm",
            ))
            if not showing_result and (self._on_list_page(frame) or (
                next_confirm > 0 and self._prepare_button(frame)[0]
            )):
                if next_confirm == 0 or left_result:
                    return True
                left_result = True
                missing_since = None
                continue
            left_result = False
            if frame.captured_at >= next_confirm:
                for node in ("Find_AutoDoneConfirm", "Find_SweepConfirm"):
                    if _sent(self.screen.dispatch_node(frame, node)):
                        next_confirm = self.screen.clock() + 0.8
                        missing_since = None
                        break
            if showing_result:
                self._net_guard.mark_progress()
                missing_since = None
                continue
            if self.screen.is_current(frame):
                if missing_since is None:
                    missing_since = frame.captured_at
                elif frame.captured_at - missing_since >= 1.2:
                    self._recover(frame)
        return False

    def _exit_page(self, frame, *, check_rank=True):
        if check_rank and self._visible(frame, "Find_RankClose"):
            return "rank"
        if self._visible(frame, "Find_BuyLimitFlag"):
            return "limit"
        if self._visible(frame, "Find_BuyFlagPopup"):
            return "buy"
        if self._prepare_button(frame)[0]:
            return "prepare"
        if self._on_list_page(frame):
            return "list"
        if self._visible(frame, "Find_NormalArenaEntry"):
            return "entry"
        return None

    def _back_to_home(self):
        confirm_until = 0.0
        next_network_check = 0.0
        last_page = None
        presses = 0
        unknown_since = None
        for frame in self._frames(25, 0.2):
            if self._visible(frame, "HomeFlag"):
                return True

            close = self.screen.recognize(frame, "Find_RankClose")
            if close and close.hit:
                page = "rank"
            else:
                page = self._exit_page(frame, check_rank=False)
                if page in ("buy", "limit"):
                    close = self.screen.recognize(frame, "Find_BuyCancelBtn")

            close_box = close.box if close and close.hit else None
            can_back = presses < 6 and page in ("prepare", "list", "entry", "limit")
            now = frame.captured_at
            if page is not None:
                self._net_guard.mark_progress()
                unknown_since = None
            elif unknown_since is None:
                unknown_since = now
            if (page is None or page == last_page) and now < confirm_until:
                continue
            # 页面迟迟未变化时，断线弹窗可能盖在仍可识别的竞技场页面上。
            if (page == last_page or (close_box is None and not can_back)) and now >= next_network_check:
                diagnose = unknown_since is not None and now - unknown_since >= 4.0
                popup = None if diagnose else self._network_popup(frame)
                next_network_check = time.monotonic() + 2.5
                if popup or diagnose:
                    try:
                        recovered = self._recover(frame, popup, force=diagnose)
                    except _NeedReenterHome:
                        recovered = True
                    if diagnose:
                        next_network_check = self.screen.clock() + 5.0
                    if recovered:
                        unknown_since = None
                        last_page = None
                        confirm_until = time.monotonic() + 3.0
                    continue

            if close_box is not None:
                outcome = self.screen.dispatch_box(frame, close_box, max_age=None)
            elif can_back:
                outcome = self.screen.dispatch_key(frame, "post_press_key", KEY_BACK)
            else:
                continue
            if not _sent(outcome):
                continue
            presses += int(can_back)
            last_page = page
            confirm_until = time.monotonic() + 3.0

        # 最后一次返回可能贴近总超时，保留剩余的大厅确认时间。
        for frame in self._frames(confirm_until - time.monotonic(), 0.2):
            if self._visible(frame, "HomeFlag"):
                return True
        return False
