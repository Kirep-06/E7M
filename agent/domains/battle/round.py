import time

import numpy as np

from agent.core.click_budget import ClickBudget
from agent.core.weak_net import ActionOutcome, OperationStatus
from agent.domains.auto_battle import AutoBattleGuard

from .helpers import BattleError


class _BattleRound:
    """轮询单轮战斗，处理自动战斗与结算。"""

    def _wait_round(self, launch_node, returned_node):
        in_battle = False
        settlement_seen = False
        next_rank_check = 0.0
        last_blocker_check = float("-inf")
        pause_misses = None
        next_launch_scan = self.ui.first_launch_scan_at()
        auto_battle = AutoBattleGuard()
        refilled = False
        bag_dismissed = False
        resume_launch = False
        resume_frames = 0
        retry_prepare_frames = 0
        retry_prepare_nodes = (
            (self._start_node, *self._retry_prepare_nodes)
            if launch_node == "OCR_BattleRetry"
            else ()
        )
        prompt_clicks = {}
        started_at = time.monotonic()
        launch_deadline = started_at + 45
        base_timeout = 45 + self.round_timeout_per_run
        hard_timeout = base_timeout + self.max_extra_timeout
        round_deadline = started_at + base_timeout
        hard_deadline = started_at + hard_timeout
        expected = [
            "Find_BattlePauseIcon", "Find_BattleInProgress",
            "OCR_BattleSettlement", "OCR_BattleStaminaPopup",
            "OCR_BattleBagFull", "OCR_BattleClearBanner", "OCR_AccountRankUp",
        ]
        expected.extend(retry_prepare_nodes)
        poll_frame = previous_sample = None
        similar_frames = 0

        def poll_phase():
            return in_battle, settlement_seen, resume_launch, self.ui.pending is not None

        def poll_interval():
            nonlocal poll_frame, previous_sample, similar_frames
            frame, poll_frame = poll_frame, None
            if (frame is None or self.ui.pending is not None or frame_phase != poll_phase()
                    or frame.generation != self.ui.screen.generation):
                previous_sample, similar_frames = None, 0
                return 0.35
            if in_battle and not settlement_seen and pause_misses not in (1, 2):
                previous_sample, similar_frames = None, 0
                return 1.0
            pixels = frame.image
            if not isinstance(pixels, np.ndarray) or pixels.ndim < 2 or not pixels.size:
                previous_sample, similar_frames = None, 0
                return 0.35
            sample = pixels[::32, ::32].astype(np.float32)
            if (previous_sample is not None and previous_sample.shape == sample.shape
                    and np.abs(sample - previous_sample).mean() <= 2.0):
                similar_frames += 1
            else:
                similar_frames = 1
            previous_sample = sample
            return 0.7 if similar_frames >= 3 else 0.35

        def current_expected():
            if settlement_seen:
                return ("Find_BattleRewardConfirm", "Find_BattleLeaveArrow", "OCR_BattleSettlement",
                        returned_node, "OCR_BattleClearBanner", "OCR_AccountRankUp")
            if in_battle and pause_misses is not None and self.ui.pending is None:
                return ("Find_BattlePauseIcon", "Find_BattleFieldIcon")
            if in_battle and not settlement_seen and self.ui.pending is None:
                nodes = ("Find_BattlePauseIcon", "Find_BattleFieldIcon",
                         "Find_BattleRewardConfirm", "Find_BattleLeaveArrow", "OCR_BattleGoLobby",
                         "OCR_BattleBagFull", "OCR_BattleStaminaPopup", "OCR_BattleSettlement", "OCR_BattleClearBanner")
                if self.ui.recovery_gate.misses >= 2:
                    return (*nodes, "OCR_AccountRankUp")
                return nodes
            if resume_launch:
                return (launch_node, *expected)
            if not in_battle and self.ui.clock() < next_launch_scan:
                return ("Find_BattlePauseIcon", "Find_BattleFieldIcon")
            if not in_battle and launch_node != "OCR_BattleRetry":
                return (
                    "Find_BattlePauseIcon", "Find_BattleInProgress",
                    "OCR_BattleStaminaPopup", "OCR_BattleBagFull",
                    *retry_prepare_nodes,
                )
            return tuple(expected)

        for image in self.ui.frames(
            hard_timeout,
            interval=poll_interval,
            expected=current_expected,
        ):
            if self.ui.context.tasker.stopping:
                raise BattleError("任务已停止")
            now = time.monotonic()
            if now >= round_deadline:
                break
            poll_frame, frame_phase = image, poll_phase()
            pause_visible = self.ui.recognize("Find_BattlePauseIcon", image)
            pause_lost = False
            if pause_visible:
                pause_misses = 0
            elif in_battle and not settlement_seen and self.ui.pending is None and pause_misses is not None:
                pause_misses += 1
                if pause_misses == 1:
                    continue
                if pause_misses == 2 and not (self.ui.recognize("Find_BattleRewardConfirm", image)
                                               or self.ui.recognize("Find_BattleLeaveArrow", image)
                                               or self.ui.recognize("OCR_BattleGoLobby", image)
                                               or self.ui.recognize("OCR_BattleRetry", image)):
                    continue
                pause_lost = True
                pause_misses = None
            icon = pause_visible or self.ui.recognize("Find_BattleFieldIcon", image)
            stable_battle = in_battle and icon and self.ui.pending is None and not settlement_seen
            if not in_battle and now >= launch_deadline:
                self._check_launch_debit(image)
                raise BattleError("开战后未看到新战斗或结算")
            if not in_battle and not icon and not resume_launch:
                # 读条期间每帧找 HUD，低频检查资源弹窗和无 HUD 的开战证据。
                if now < next_launch_scan:
                    continue
                next_launch_scan = now + self.ui.launch_scan_seconds
            if not settlement_seen and not stable_battle and self.ui.recognize("HomeFlag", image):
                raise BattleError("战斗中已返回主页，场次无法核对")

            # 暂停图标短暂消失只查结算入口，持续消失或命中入口后再排除遮罩。
            patrol_interval = self.blocker_check_seconds if pause_visible else self.field_check_seconds
            check_blockers = (pause_lost or not icon or (not in_battle and not pause_visible)
                              or settlement_seen or self.ui.pending is not None
                              or (stable_battle and now - last_blocker_check >= patrol_interval))
            if check_blockers or not in_battle:
                last_blocker_check = now
            if in_battle and (icon or pause_lost) and check_blockers and self.ui.recover_masked_disconnect(image):
                continue
            if not settlement_seen and check_blockers and self.ui.recognize("OCR_BattleBagFull", image):
                retry_prepare_frames = 0
                auto_battle.interrupt()
                self._handle_full_bag(image, bag_dismissed)
                bag_dismissed = True
                resume_launch = not in_battle
                round_deadline = min(hard_deadline, max(round_deadline, time.monotonic() + self.refill_extend_seconds))
                continue

            if not settlement_seen and check_blockers and self.ui.recognize("OCR_BattleStaminaPopup", image):
                retry_prepare_frames = 0
                auto_battle.interrupt()
                entered_battle = self._handle_stamina_popup(image, launch_node, in_battle, refilled)
                if entered_battle is None:
                    continue
                refilled = True
                resume_launch = not entered_battle
                if entered_battle:
                    in_battle = True
                refill_now = time.monotonic()
                launch_deadline = refill_now + 45
                round_deadline = min(hard_deadline, max(round_deadline, refill_now + self.refill_extend_seconds))
                continue

            if not in_battle and self.ui.pending is not None:
                if (self.ui.recognize("OCR_BattleResultTitle", image)
                        and not (self.ui.recognize("OCR_BattleRetry", image)
                                 or self.ui.recognize("OCR_BattleGoLobby", image))
                        and (self.ui.recognize("Find_BattleRewardConfirm", image)
                             or self.ui.recognize("OCR_BattleResultConfirm", image))):
                    self._resolve_pending(OperationStatus.CONFIRMED, "已进入新一轮奖励结算")
                    in_battle = True

            # 没有 HUD 的连续过场仍逐帧查结算按钮，横幅也逐帧识别，升级提示最多每两秒检查一次。
            check_rank = (icon or not in_battle or settlement_seen or self.ui.pending is not None
                          or now >= next_rank_check)
            if icon:
                next_rank_check = 0.0
            elif check_rank:
                next_rank_check = now + 2

            # 暗化结算层有时仍能识别到暂停图标，定期检查并在轮次截止前复核末帧结算。
            if in_battle and (not stable_battle or check_blockers or round_deadline - now <= 3.0):
                prompt = None
                if self.ui.recognize("Find_BattleRewardConfirm", image):
                    prompt = "Find_BattleRewardConfirm"
                elif self.ui.recognize("OCR_BattleRetry", image):
                    if self._retry_returns and not self._round_won:
                        self._clear_banner(image)
                    return 1, image
                elif (self.ui.recognize("Find_BattleLeaveArrow", image)
                      or self.ui.recognize("OCR_BattleGoLobby", image)):
                    return 1, image
                elif (self.ui.recognize("OCR_BattleResultConfirm", image)
                      and self.ui.recognize("OCR_BattleResultTitle", image)):
                    prompt = "OCR_BattleResultConfirm"
                elif self._clear_banner(image):
                    auto_battle.interrupt()
                    prompt = "OCR_BattleClearBanner"
                if prompt:
                    if not settlement_seen:
                        # 看到结算后才将回流页加入后续帧的弱网判定。
                        settlement_seen = True
                    round_deadline = min(hard_deadline, max(round_deadline, now + self.settlement_extend_seconds))
                    self._click_round_prompt(image, prompt, prompt_clicks)
                    continue

            if stable_battle:
                if not settlement_seen and check_blockers and self.ui.recognize("OCR_AccountRankUp", image):
                    auto_battle.interrupt()
                    self._click_rank_up(image, prompt_clicks)
                    continue
                self._step_auto_battle(auto_battle, image, battle_ready=True, battle_ending=False)
                continue

            settled = self.ui.recognize("OCR_BattleSettlement", image)
            if (in_battle and settlement_seen and not settled
                    and not icon and self.ui.recognize(returned_node, image)):
                self._round_returned = True
                return 1, image
            field = (not settlement_seen and not settled and not (self.ui.pending and self.ui.recognize(launch_node, image))
                     and (self.ui.battle_icon(image) if in_battle and self.ui.pending is None
                          else self.ui.battle_visible(image)))
            if field:
                self._resolve_pending(OperationStatus.CONFIRMED, "已进入战斗")
                in_battle = True
                resume_launch = False
                self._step_auto_battle(auto_battle, image, battle_ready=field, battle_ending=settled)
                continue
            if in_battle and check_rank and self.ui.recognize("OCR_AccountRankUp", image):
                auto_battle.interrupt()
                round_deadline = min(hard_deadline, max(round_deadline, now + self.settlement_extend_seconds))
                self._click_rank_up(image, prompt_clicks)
                continue
            self._step_auto_battle(auto_battle, image, battle_ready=False, battle_ending=settled)

            self._sample_launch_debit(image, now)
            if (retry_prepare_nodes and not in_battle and not settled
                    and not self.ui.recognize("OCR_BattleRetry", image)
                    and any(self.ui.recognize(node, image) for node in retry_prepare_nodes)):
                retry_prepare_frames += 1
                # 已命中准备页时在下一帧复核，无需再等完整的读条探测间隔。
                next_launch_scan = now
                if retry_prepare_frames >= 2:
                    if resume_launch and self.ui.pending is None:
                        return None, image
                    self._check_launch_debit(image)
                    operation = self.ui.pending
                    evidence = "重新进行返回准备页"
                    if (operation is None or not operation.evidence.get("发送成功")
                            or "扣体后" in operation.evidence):
                        if operation is not None:
                            operation.evidence["界面"] = evidence
                        raise BattleError("重新进行返回准备页，开战结果无法核实")
                    self._resolve_pending(OperationStatus.NOT_EXECUTED, evidence)
                    return None, image
            else:
                retry_prepare_frames = 0
            if resume_launch and self.ui.recognize(launch_node, image):
                resume_frames += 1
                if resume_frames < 2 and not refilled:
                    continue
                if self._launch(launch_node, image) is ActionOutcome.DEFERRED:
                    continue
                resume_launch = False
                resume_frames = 0
                launch_deadline = time.monotonic() + 45
                continue
            resume_frames = 0
        raise BattleError("等待战斗结算超时")

    def _step_auto_battle(self, guard, frame, *, battle_ready, battle_ending):
        recoveries = self.ui.recovery_gate.recovery_seq
        if recoveries != self._auto_recovery_count:
            guard.interrupt()
            self._auto_recovery_count = recoveries
        if guard.confirmed_on:
            return

        def off_box(check):
            result = self.ui.recognize("Find_BattleAutoOff", check)
            return result.box if result is not None else None

        guard.step_frame(
            self.ui.screen, frame, battle_ready=battle_ready, battle_ending=battle_ending,
            find_off_box=off_box,
            click_box=lambda box: self.ui.screen.dispatch_box(frame, box, reverify=off_box),
        )

    def _click_round_prompt(self, image, button, clicks, *, scene=None):
        budget_key = "Find_BattleRewardConfirm" if button == "OCR_BattleResultConfirm" else button
        budget = clicks.get(budget_key)
        if budget is None:
            cooldown = 1.5 if button in (
                "OCR_BattleClearBanner", "Find_BattleRewardConfirm", "OCR_BattleResultConfirm", "OCR_RiftRewardTap",
            ) else 0.6
            budget = clicks[budget_key] = ClickBudget(3, cooldown)
        if not budget.ready(image):
            return False
        allowed = (lambda check: self.ui.recognize(scene, check)) if scene else None
        outcome = self.ui.dispatch_click(button, image, allowed=allowed)
        if outcome is not ActionOutcome.DEFERRED:
            budget.record_sent(self.ui.clock)
        return self.ui.sent(outcome)

    def _click_rank_up(self, image, clicks):
        node = "OCR_AccountRankUp"
        if node not in clicks:
            clicks[node] = ClickBudget(10, 0.8)
        budget = clicks[node]
        if not budget.ready(image):
            return False
        outcome = self.ui.dispatch_click(node, image)
        if outcome is not ActionOutcome.DEFERRED:
            budget.record_sent(self.ui.clock)
        return self.ui.sent(outcome)

    def _clear_banner(self, image):
        banner = self.ui.recognize("OCR_BattleClearBanner", image)
        if banner:
            label = getattr(banner.best_result, "text", "").upper().split()
            self._round_won |= "".join(label) in ("CLEAR", "VICTORY", "胜利")
        return banner

    def _finish_settlement(self, returned_node):
        # 奖励确认、升级弹窗与返回大厅各有独立的补点预算。
        sent = {}
        for image in self.ui.frames(20, interval=0.5, expected=(
            "Find_BattleRewardConfirm", "Find_BattleLeaveArrow",
            "OCR_BattleSettlement", returned_node, "HomeFlag", "OCR_AccountRankUp",
        )):
            self.ui.check_stopping()
            if self.ui.recognize("Find_BattleRewardConfirm", image):
                button = "Find_BattleRewardConfirm"
            elif self.ui.recognize("Find_BattleLeaveArrow", image):
                button = "Find_BattleLeaveArrow"
            elif self.ui.recognize("OCR_BattleGoLobby", image):
                button = "OCR_BattleGoLobby"
            elif (self.ui.recognize("OCR_BattleResultConfirm", image)
                  and self.ui.recognize("OCR_BattleResultTitle", image)):
                button = "OCR_BattleResultConfirm"
            elif self.ui.recognize("OCR_AccountRankUp", image):
                button = "OCR_AccountRankUp"
            elif self.ui.recognize(returned_node, image) or self.ui.recognize("HomeFlag", image):
                return
            else:
                continue
            budget_key = "Find_BattleRewardConfirm" if button == "OCR_BattleResultConfirm" else button
            clicks, last_click_at = sent.get(budget_key, (0, float("-inf")))
            if clicks < 3 and image.captured_at - last_click_at >= 2.5:
                if self.ui.sent(self.ui.dispatch_click(button, image)):
                    sent[budget_key] = clicks + 1, self.ui.clock()
        raise BattleError("结算后未回到可识别页面")
