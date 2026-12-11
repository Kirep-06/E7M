import re

from agent.core.weak_net import ActionOutcome, OperationStatus, PendingOperation

from .helpers import BattleError, BattleStopped


class _BattleResources:
    """处理开战扣体证据、资源弹窗和补体确认。"""

    def _launch_blocked(self, image, blocker):
        operation = self.ui.pending
        if operation is None:
            return None
        self._check_launch_debit(image)
        if (not operation.evidence.get("发送成功") or operation.target == "OCR_RiftResume"
                or "扣体后" in operation.evidence):
            operation.evidence["阻断弹窗"] = blocker
            raise BattleError("开战发送结果无法核实")
        self._resolve_pending(OperationStatus.NOT_EXECUTED, blocker)
        return operation.before

    def _check_launch_debit(self, image):
        operation = self.ui.pending
        if operation is None or operation.before is None:
            return
        current = self._read_stamina(image)
        if current is not None and current[1] == operation.before[1] and current[0] < operation.before[0]:
            operation.evidence["扣体后"] = current

    def _sample_launch_debit(self, image, now):
        if self.ui.pending is not None and now >= self._next_debit_check:
            self._next_debit_check = now + 3
            self._check_launch_debit(image)

    def _read_stamina(self, image):
        # 只接受顶部资源栏的带上限读数或明确标注的体力读数。
        text = self._battle_ocr(image, [650, 0, 1240, 60], r"^(?:[体體]力\s*[:：]?\s*\d{1,5}(?:\s*[/／]\s*\d{2,4})?|\d{1,5}\s*[/／]\s*\d{2,4})$")
        if not text:
            return None
        values = [int(value) for value in re.findall(r"\d+", text)]
        return values[0], values[1] if len(values) == 2 else None

    def _read_launch_resource(self, image):
        # 读取开战按钮旁的“消耗/持有”读数（普通副本如 8/4，异界之隙如 1/0）。
        text = self._battle_ocr(image, [1430, 940, 180, 90], r"^\d{1,4}\s*[/／]\s*\d{1,5}$")
        if not text:
            return None
        values = [int(value) for value in re.findall(r"\d+", text)]
        return (values[0], values[1]) if len(values) == 2 else None

    def _read_refill_balance(self, image, suffix):
        roi = [570, 495, 340, 175] if suffix == "Leif" else [1000, 495, 340, 175]
        text = self._battle_ocr(image, roi, r"^持有\s*[:：]\s*\d{1,7}$")
        if not text:
            return None
        match = re.search(r"\d+", text)
        return int(match.group()) if match else None

    def _read_top_skystone(self, image):
        text = self._battle_ocr(image, [1260, 15, 220, 60], r"^\d{1,3}(?:,\d{3})*$|^\d{1,7}$")
        if not text:
            return None
        digits = text.replace(",", "")
        return int(digits) if digits.isdigit() else None

    def _battle_ocr(self, image, roi, expected):
        node = "OCR_BattleStaminaPopup"
        result = self.ui.recognize(node, image, {
            node: {"recognition": {"type": "OCR", "param": {"roi": roi, "expected": expected}}},
        })
        return getattr(result.best_result, "text", "").strip() if result else ""

    def _handle_full_bag(self, image, bag_dismissed):
        self._launch_blocked(image, "背包已满")
        dismissed = not bag_dismissed and self._close_round_popup(
            image, "OCR_BattleBagFull", "OCR_BattleBagDismiss",
        )
        if self.options.stop_on_full_bag or not dismissed:
            raise BattleStopped("装备或英雄背包已满")

    def _handle_stamina_popup(self, image, launch_node, in_battle, refilled):
        before_stamina = self._launch_blocked(image, "资源不足")
        if in_battle or refilled or self.options.refill_mode == "none":
            self._close_round_popup(image, "OCR_BattleStaminaPopup", "OCR_BattlePopupCancel")
            raise BattleStopped("行动力或光谱核心不足，停止连刷")
        return self._refill(image, launch_node, before_stamina)

    def _close_round_popup(self, image, popup_node, button):
        clicks = {}
        self._click_round_prompt(image, button, clicks)
        clear_frames = 0
        for check in self.ui.frames(3.5, interval=0.5, expected=(popup_node,)):
            self.ui.check_stopping()
            if not self.ui.recognize(popup_node, check):
                clear_frames += 1
                if clear_frames >= 2:
                    return True
            else:
                clear_frames = 0
                self._click_round_prompt(check, button, clicks)
        return False

    def _refill(self, image, launch_node, before_stamina=None):
        suffix = "Leif" if self.options.refill_mode == "leif" else "Skystone"
        card_node = f"Find_BattleRefill{suffix}"
        card = self.ui.recognize(card_node, image)
        if card is None or card.box is None:
            self._close_round_popup(image, "OCR_BattleStaminaPopup", "OCR_BattlePopupCancel")
            raise BattleStopped("找不到指定货币的补体入口")

        balance = self._read_refill_balance(image, suffix)
        min_required = 1 if suffix == "Leif" else 30
        if balance is not None and balance < min_required:
            self._close_round_popup(image, "OCR_BattleStaminaPopup", "OCR_BattlePopupCancel")
            raise BattleStopped("指定补体货币余额不足，停止连刷")

        before_stamina = self._read_stamina(image) or before_stamina
        before_resource = self._read_launch_resource(image)
        before_skystone = self._read_top_skystone(image) if suffix == "Skystone" else None

        def recheck_card(frame):
            if not self.ui.recognize("OCR_BattleStaminaPopup", frame):
                return None
            result = self.ui.recognize(card_node, frame)
            return result.box if result else None

        outcome = self.ui.screen.dispatch_box(image, card.box, reverify=recheck_card)
        if outcome is ActionOutcome.DEFERRED:
            return None
        if outcome is ActionOutcome.UNCERTAIN:
            raise BattleError("选择补体货币发送结果未知")

        self.ui.sleep(0.15)
        for check in self.ui.frames(6, interval=0.25, expected=("OCR_BattleStaminaPopup",)):
            if not self.ui.recognize("OCR_BattleStaminaPopup", check):
                return None
            if not self.ui.recognize(card_node, check):
                continue
            buy = self.ui.recognize("OCR_BattleRefillBuy", check)
            if buy is None or buy.box is None:
                continue

            def recheck_buy(frame):
                if (not self.ui.recognize("OCR_BattleStaminaPopup", frame)
                        or not self.ui.recognize(card_node, frame)):
                    return None
                latest = self.ui.recognize("OCR_BattleRefillBuy", frame)
                return latest.box if latest else None

            outcome = self.ui.screen.dispatch_box(check, buy.box, reverify=recheck_buy)
            if outcome is ActionOutcome.DEFERRED:
                return None
            operation = PendingOperation(
                "补体",
                currency=self.options.refill_mode,
                before={
                    "体力": before_stamina if before_stamina is not None else self._read_stamina(check),
                    "资源": before_resource if before_resource is not None else self._read_launch_resource(check),
                    "天空石": (
                        before_skystone
                        if before_skystone is not None
                        else (self._read_top_skystone(check) if suffix == "Skystone" else None)
                    ),
                },
                phase="等待补体结果",
            )
            self.ui.pending = operation
            if outcome is ActionOutcome.UNCERTAIN:
                operation.evidence["发送失败"] = "补体购买发送结果未知"
            return self._verify_refill(launch_node, operation)
        raise BattleError("未能同时核实补体货币与购买按钮")

    def _verify_refill(self, launch_node, operation):
        clear_frames = 0
        for image in self.ui.frames(12, interval=0.3):
            if self.ui.recognize("OCR_BattleStaminaPopup", image):
                clear_frames = 0
                continue
            clear_frames += 1
            ready = self._refill_launch_ready(image, launch_node)
            entered = (not ready
                       and not self.ui.recognize("OCR_BattleSettlement", image)
                       and self.ui.recognize("Find_BattlePauseIcon", image))
            if entered:
                self._resolve_pending(OperationStatus.CONFIRMED, "补体后已进入战斗")
                return True

            stamina = self._read_stamina(image)
            before_stamina = operation.before["体力"]
            stamina_increased = bool(
                stamina and before_stamina and stamina[1] == before_stamina[1] and stamina[0] > before_stamina[0]
            )
            if stamina_increased:
                operation.evidence["补体后体力"] = stamina

            resource = self._read_launch_resource(image)
            before_resource = operation.before["资源"]
            resource_increased = bool(
                resource and before_resource and resource[0] == before_resource[0] and resource[1] > before_resource[1]
            )
            if resource_increased:
                operation.evidence["补体后资源"] = resource

            before_skystone = operation.before["天空石"]
            skystone_decreased = False
            if before_skystone is not None:
                skystone = self._read_top_skystone(image)
                if skystone is not None and skystone < before_skystone:
                    skystone_decreased = True
                    operation.evidence["补体后天空石"] = skystone

            if clear_frames >= 2 and ready and (stamina_increased or resource_increased or skystone_decreased):
                self._resolve_pending(OperationStatus.CONFIRMED, "资源发生变化并回到开战入口")
                return False
        raise BattleError("补体后缺少可核实的资源或战斗变化，交易未决")

    def _refill_launch_ready(self, image, launch_node):
        return self.ui.recognize(launch_node, image) or (
            launch_node == "OCR_BattleRetry"
            and any(self.ui.recognize(node, image) for node in (self._start_node, *self._retry_prepare_nodes) if node)
        )
