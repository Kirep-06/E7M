import re
import time

from maa.agent.agent_server import AgentServer
from maa.context import Context
from maa.custom_action import CustomAction

from agent_common import (
    KEY_BACK, _ControllerActionFailed, _dispatch_point, _parse_param, _recognition_box, _sent, safe_return_home,
)
from auto_battle import AutoBattleGuard
from network_recovery import _NeedReenterHome, _NetGuard, _NetRecoveryFailed, _observe_network_popup
from weak_net import ActionOutcome, FrameSession, OperationStatus, PendingOperation


# NPC 列表页固定选位（ROI [459,265,461,141] 的中心），不识别直接点
ARENA_NPC_SLOT_X = 690
ARENA_NPC_SLOT_Y = 336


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
        self._net_guard = _NetGuard()
        self._next_popup_probe = float("-inf")
        self._bought = False
        self.pending = None
        done = 0
        reentries = 0
        succeeded = controller_failed = False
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
                    if self.pending is not None or reentries >= 3:
                        return False
                    reentries += 1
                    if not self._reenter_npc_arena():
                        return False
            if self.pending is not None or context.tasker.stopping:
                return False
            print(f"[Arena] 完成，共进行 {done} 场")
            succeeded = self._back_to_home()
            return succeeded
        except (_ControllerActionFailed, _NetRecoveryFailed, _NeedReenterHome) as exc:
            controller_failed = isinstance(exc, _ControllerActionFailed)
            print(f"[Arena] 动作或网络恢复失败：{exc}")
            return False
        finally:
            if self.pending is not None:
                print(self.pending.log())
            if not succeeded and not controller_failed and not context.tasker.stopping:
                safe_return_home(context, blocked_nodes=("Find_InBattleIcon", "Find_BuyFlagPopup", "Find_BuyLimitFlag"))

    def _frames(self, timeout, interval=0.15):
        if isinstance(interval, (int, float)) and self.screen.deadline is not None:
            delay = interval
            interval = lambda: max(0.0, min(delay, self.screen.deadline - self.screen.clock()))
        yield from self.screen.poll_frames(timeout, interval)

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
        if self.pending is not None:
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
            self.pending.evidence["断线"] = True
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
            if (not expired or result != failed or self.pending is not None or attempt or self._unknown_since is None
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

    def _send(self, frame, kind, node, box, *, before=None):
        if self.pending is not None:
            raise _ControllerActionFailed("前一项消耗动作仍未决")
        if kind == "购旗":
            reverify = self._recheck_flag_offer
        elif kind == "发起挑战":
            def reverify(check):
                if self._visible(check, "Find_NpcSwitch"):
                    return _recognition_box(self.screen.recognize(check, node))
        else:
            def reverify(check):
                latest, target = self._prepare_button(check)
                if latest == node and not any(self._visible(check, blocker) for blocker in (
                    "HomeFlag", "Find_InBattleIcon", "Find_BuyFlagPopup", "Find_BuyLimitFlag",
                )):
                    return target

        outcome = self.screen.dispatch_box(frame, box, reverify=reverify)
        if outcome is ActionOutcome.DEFERRED:
            return False
        self.pending = PendingOperation(kind, target=node, currency="友情点数" if kind == "购旗" else "旗帜",
                                        quantity=5 if kind == "购旗" else 1,
                                        price=100 if kind == "购旗" else 0,
                                        before=before, phase="发送确认")
        if outcome is ActionOutcome.UNCERTAIN:
            self.pending.evidence["发送失败"] = "控制器发送结果未知"
            if kind != "购旗":
                raise _ControllerActionFailed("控制器发送结果未知")
        self.pending.phase = "等待画面核对"
        return True

    def _recheck_flag_offer(self, frame):
        # 商品模板包含友情点 100 和 5 面旗帜。
        if not self._visible(frame, "Find_BuyFlagPopup") or any(self._visible(frame, node) for node in (
            "Find_BuyLimitFlag", "OCR_ArenaPvpFriendshipShortage",
            "OCR_NetSystemErrorPopup", "OCR_NetInGameDisconnect",
        )):
            return None
        return _recognition_box(self.screen.recognize(frame, "Find_BuyFlagBtn"))

    def _resolve(self, status, evidence):
        if self.pending is not None:
            self.pending.status = status
            self.pending.evidence["结果"] = evidence
            self.pending = None

    def _reenter_npc_arena(self):
        for frame in self._frames(30, 0.25):
            if self._on_list_page(frame) or self._prepare_button(frame)[0]:
                return True
            for node in ("Find_RankClose", "Find_NpcSwitch", "Find_NormalArenaEntry", "Find_ArenaIcon"):
                if node == "Find_ArenaIcon" and not self._visible(frame, "HomeFlag"):
                    continue
                if _sent(self.screen.dispatch_node(
                    frame, node, allowed=(lambda check: self._visible(check, "HomeFlag"))
                    if node == "Find_ArenaIcon" else None,
                )):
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
                _sent(self.screen.dispatch_node(frame, "Find_BuyCancelBtn"))
                return None, "limit"
            if self._visible(frame, "Find_BuyFlagPopup"):
                return None, None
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
        self.screen.deadline = self.screen.clock() + 2.7
        try:
            return self._select_slot(frame)
        except _WindowExpired:
            return False
        finally:
            self.screen.deadline = None

    def _select_slot(self, frame):
        point = ARENA_NPC_SLOT_X, ARENA_NPC_SLOT_Y
        sent = int(_sent(_dispatch_point(self.screen, frame, point, self._on_list_page)))
        retry_at = time.monotonic() + 0.55 if sent else float("-inf")
        missing_since = None
        for frame in self._frames(2.7, 0.12):
            result = self.screen.recognize(frame, "Find_ArenaConfirmReady")
            if result and result.hit and result.box is not None:
                if self._visible(frame, "Find_NpcSwitch"):
                    before = self._flag_count(frame)
                    if self.screen.context.tasker.stopping:
                        return False
                    if self._send(frame, "发起挑战", "Find_ArenaConfirmReady", result.box, before=before):
                        return True
                    continue
            on_list = self._on_list_page(frame)
            if on_list:
                self._net_guard.mark_progress()
                missing_since = None
                if sent < 2 and frame.captured_at >= retry_at:
                    if self.screen.context.tasker.stopping:
                        return False
                    if _sent(_dispatch_point(self.screen, frame, point, self._on_list_page)):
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
        if self._bought:
            _sent(self.screen.dispatch_node(frame, "Find_BuyCancelBtn"))
            return "stop"
        result = self.screen.recognize(frame, "Find_BuyFlagBtn")
        if not result or not result.hit or result.box is None:
            return "waiting"
        # 由挑战/出战触发的缺旗弹窗已经表明这次出战被拒绝。
        return "sent" if self._send(frame, "购旗", "Find_BuyFlagBtn", result.box, before=0) else "deferred"

    def _one_fight(self):
        return self._business_window(self._poll_fight, "failed")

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

            kind = self.pending.kind if self.pending is not None else None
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
                if self.pending is not None and self.pending.evidence.get("断线"):
                    return "failed"
                if kind not in ("发起挑战", "出战") and awaiting != "buy":
                    return "failed"
                self._resolve(OperationStatus.NOT_EXECUTED, "缺旗弹窗")
                awaiting = "buy"
                if limited:
                    _sent(self.screen.dispatch_node(frame, "Find_BuyCancelBtn"))
                    return "stop"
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
                if self._visible(frame, "Find_SweepResult"):
                    if kind not in ("出战", "购旗"):
                        return "failed"
                    return self._complete_battle(kind, "扫荡结算", self._settle_battle)
                if self._visible(frame, "Find_AutoDoneConfirm"):
                    if kind not in ("出战", "购旗"):
                        return "failed"
                    return self._complete_battle(kind, "自动战斗完成", self._settle_battle)
                if self._visible(frame, "Find_InBattleIcon"):
                    if kind not in ("出战", "购旗"):
                        return "failed"
                    return self._complete_battle(kind, "局内图标", self._fight_real)
                if (kind in (None, "出战") and self._visible(frame, "Find_EquipTipConfirm")
                        and not self._network_popup(frame)
                        and _sent(self.screen.dispatch_node(frame, "Find_EquipTipConfirm",
                                                            allowed=lambda check: not self._network_popup(check)))):
                    purchase_ready = 0
                    self._unknown_since = None
                    stalled_since = None
                    continue

            node, box = self._prepare_button(frame)
            if kind in ("发起挑战", "出战") and self.pending.evidence.get("断线"):
                if (node or self._on_list_page(frame)) and "恢复后旗帜" not in self.pending.evidence:
                    flags = self._flag_count(frame)
                    if flags is not None:
                        self.pending.evidence["恢复后旗帜"] = flags
            if kind == "购旗":
                on_list = self._on_list_page(frame)
                if node or on_list:
                    self._unknown_since = None
                    flags = self._flag_count(frame)
                    if flags is not None:
                        self.pending.evidence["核对旗帜"] = flags
                    purchase_ready = purchase_ready + 1 if flags == self.pending.quantity else 0
                    if purchase_ready < 3:
                        if stalled_since is None:
                            stalled_since = now
                        elif now - stalled_since >= 2.0 and now - last_net_check >= 1.5:
                            last_net_check = now
                            observe_pending(frame)
                        continue
                    self._bought = True
                    self._resolve(OperationStatus.CONFIRMED, f"旗帜恢复为 {flags}")
                    stalled_since = None
                    if not node:
                        return "ready"
                    awaiting = "prepare"
                else:
                    purchase_ready = 0

            if node and (kind == "发起挑战" or (self.pending is None and awaiting == "prepare")):
                self._net_guard.mark_progress()
                self._unknown_since = None
                stalled_since = None
                cached_before = self.pending.before if kind == "发起挑战" and self.pending is not None else None
                self._resolve(OperationStatus.CONFIRMED, "已进入准备页")
                before = cached_before if cached_before is not None else self._flag_count(frame)
                awaiting = "prepare"
                if self._send(frame, "出战", node, box, before=before):
                    self.screen.deadline = self.screen.clock() + (25.0 if node == "Find_BattleStartBtn" else 20.0)
                continue

            if node:
                self._unknown_since = None
                if stalled_since is None:
                    stalled_since = now
                elif now - stalled_since >= 2.0 and now - last_net_check >= 1.5:
                    last_net_check = now
                    if self.pending is not None:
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
                if self.pending is not None:
                    if observe_pending(frame):
                        purchase_ready = 0
                else:
                    self._probe_business_popup(frame)
        return "failed"

    def _complete_battle(self, kind, evidence, settle):
        if kind == "购旗":
            self._bought = True
        self._resolve(OperationStatus.CONFIRMED, evidence)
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
            guard.step(
                frame.image, battle_ready=field, battle_ending=battle_ending,
                find_off_box=lambda _: off_box(frame),
                click_box=lambda box: self.screen.dispatch_box(frame, box, reverify=off_box),
                is_stopping=lambda: self.screen.context.tasker.stopping,
                captured_at=frame.captured_at, clock=self.screen.clock,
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
        for frame in self._frames(60, 0.2):
            showing_result = self._visible(frame, "Find_SweepResult") or self._visible(frame, "Find_AutoDoneConfirm")
            if not showing_result:
                if self._on_list_page(frame) or (next_confirm > 0 and self._prepare_button(frame)[0]):
                    return True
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
        if self._visible(frame, "Find_BuyFlagPopup") or self._visible(frame, "Find_BuyLimitFlag"):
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
                if page == "buy":
                    close = self.screen.recognize(frame, "Find_BuyCancelBtn")

            close_box = close.box if close and close.hit else None
            can_back = presses < 6 and page in ("prepare", "list", "entry")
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
                node = "Find_RankClose" if page == "rank" else "Find_BuyCancelBtn"
                outcome = self.screen.dispatch_box(
                    frame, close_box, reverify=lambda check: _recognition_box(self.screen.recognize(check, node))
                    if page == "rank" or self._exit_page(check) == page else None,
                )
            elif can_back:
                outcome = self.screen.dispatch_key(
                    frame, "post_press_key", KEY_BACK,
                    reverify=lambda check: not self._visible(check, "HomeFlag")
                    and not self._network_popup(check) and self._exit_page(check) == page,
                )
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
