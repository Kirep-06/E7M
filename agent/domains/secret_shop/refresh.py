from agent.core.weak_net import ActionOutcome, OperationStatus

from .config import _REFRESH, _REFRESH_CONFIRM, _STONE_COST, _ShopStop
from .shelf import _buy_panel, _delta, _shelf


_LOADING_MASK_GRACE_TIMEOUT = 15.0


class _RefreshShelf:
    def __init__(self, top, bottom, *, panel_light=None):
        self.top, self.bottom = top, bottom
        self.panel_light = panel_light
        self.light = panel_light if panel_light is not None else min(float(top.mean()), float(bottom.mean()))
        self.reset()

    def reset(self):
        self.previous = None
        self.transition = False
        self.still = False
        self.last_light = 0.0

    def observe(self, image):
        current = _shelf(image)
        step = _delta(self.previous, current) if self.previous is not None else None
        light = _buy_panel(image) if self.panel_light is not None else current.mean()
        if light < self.light * 0.75 or (step is not None and step >= 12.0):
            self.transition = True
        self.still = step is not None and step <= 2.5
        self.last_light = light
        stable = self.still and light >= self.light * 0.85
        self.previous = current
        jumped = stable and self.transition and min(_delta(self.top, current), _delta(self.bottom, current)) >= 4.0
        return stable, jumped


class _ShopRefresh:
    """刷新命令、货架回执与扣钻裁决。"""

    def _is_loading_mask(self, screen, state, frame):
        if frame is None or frame.blocked:
            return False
        if self._shop_clear(screen, state, frame):
            return False
        if screen.visible(frame, _REFRESH_CONFIRM):
            return False
        return screen.find_box(frame, _REFRESH) is not None

    def _observe_refresh_window(
        self, screen, state, shelf, old_top, old_bottom, before, *, timeout, interval, seq, seen_mask=False
    ):
        clear_since = None
        last_balance_check = float("-inf")
        last = None
        if seen_mask:
            shelf.previous = None
            shelf.transition = True
        for last in self._frames(screen, timeout=timeout, interval=interval):
            if screen.context.tasker.stopping:
                raise _ShopStop("手动停止")
            clear = self._shop_clear(screen, state, last)
            if not clear or screen.visible(last, _REFRESH_CONFIRM):
                clear_since = None
                if seen_mask and not clear:
                    shelf.previous = None
                else:
                    shelf.reset()
                continue
            if state.net.recovery_seq != seq:
                self._sync_gold(screen, state, last)
                return self._reconcile_refresh(
                    screen, state, last, old_top, old_bottom, before, panel_light=shelf.panel_light
                ), last
            now = screen.clock()
            if clear_since is None:
                clear_since = now
            stable, jumped = shelf.observe(last.image)
            if not stable:
                continue
            if jumped:
                return self._refresh_paid(state, last, "货架刷新跳变后已停稳"), last
            if before is not None and now - clear_since >= 1.5 and now - last_balance_check >= 0.5:
                last_balance_check = now
                if self._stones(screen.context, last.image) == before - _STONE_COST:
                    return self._refresh_paid(state, last, "天空石已扣 3"), last
        return None, last

    def _refresh_receipt(self, screen, state, old_top, old_bottom, before, *, panel_light=None):
        shelf = _RefreshShelf(old_top, old_bottom, panel_light=panel_light)
        seq = state.net.recovery_seq
        fast_until = screen.clock() + 4.0
        result, last = self._observe_refresh_window(
            screen, state, shelf, old_top, old_bottom, before,
            timeout=10.0,
            interval=lambda: 0.03 if screen.clock() < fast_until else 0.15,
            seq=seq,
        )
        if result is not None:
            return result
        recovered, reentered = self._recover(screen, state, last)
        if recovered is None and self._is_loading_mask(screen, state, last):
            result, last = self._observe_refresh_window(
                screen, state, shelf, old_top, old_bottom, before,
                timeout=_LOADING_MASK_GRACE_TIMEOUT,
                interval=0.25,
                seq=state.net.recovery_seq,
                seen_mask=True,
            )
            if result is not None:
                return result
            recovered, reentered = self._recover(screen, state, last)
        if recovered is None:
            clear_last = last is not None and not last.blocked and self._shop_clear(screen, state, last)
            confirm_last = last is not None and screen.visible(last, _REFRESH_CONFIRM)
            stones_last = None
            if (before is not None and clear_last and not confirm_last
                    and shelf.still and shelf.last_light >= shelf.light * 0.65):
                stones_last = self._stones(screen.context, last.image)
                if stones_last == before - _STONE_COST:
                    return self._refresh_paid(state, last, "天空石已扣 3")
            print(
                f"[SecretShop] 刷新诊断 clear={clear_last} confirm={confirm_last} "
                f"still={shelf.still} trans={shelf.transition} "
                f"light={shelf.last_light:.1f}/{shelf.light:.1f} stones={stones_last}/{before}"
            )
            self._resolve(state, OperationStatus.UNCERTAIN, "刷新结果无法确认")
        self._sync_gold(screen, state, recovered)
        return self._reconcile_refresh(
            screen, state, recovered, old_top, old_bottom, before, reentered, panel_light=panel_light
        )

    def _refresh_paid(self, state, frame, reason):
        if state.pending is not None:
            before = state.pending.baseline.get("stones")
            if before is not None:
                state.stones = before - _STONE_COST
            state.refreshes += 1
            self._resolve(state, OperationStatus.CONFIRMED, reason)
            state.net.mark_progress()
        return frame, True

    def _settle_paid_refresh(self, screen, state, shelf):
        for frame in self._frames(screen, timeout=10.0, interval=0.15):
            if screen.context.tasker.stopping:
                raise _ShopStop("手动停止")
            if not self._shop_clear(screen, state, frame) or screen.visible(frame, _REFRESH_CONFIRM):
                shelf.reset()
                continue
            if shelf.observe(frame.image)[0]:
                self._sync_gold(screen, state, frame)
                return frame, True
        if screen.take_home():
            return self._ready(screen, state, enter=True, timeout=16.0), True
        raise _ShopStop("刷新扣款已核实，货架未停稳")

    def _reconcile_refresh(
        self, screen, state, frame, old_top, old_bottom, before, reentered=False, *, panel_light=None
    ):
        shelf = _RefreshShelf(old_top, old_bottom, panel_light=panel_light)
        consistent = True
        expected = old_top if reentered else old_bottom
        start = screen.clock() - screen.paused

        def observations():
            yield frame
            yield from self._frames(screen, timeout=10.0, interval=0.25)
            # poll_frames 在截止时结束，必须重新采集窗口末帧。
            yield from self._frames(screen, timeout=0.6, interval=0.15)

        saw_clear = False
        for last in observations():
            if screen.context.tasker.stopping:
                raise _ShopStop("手动停止")
            if last.blocked or screen.visible(last, _REFRESH_CONFIRM):
                self._resolve(state, OperationStatus.UNCERTAIN, "恢复后无法核对无遮挡货架")
            if not self._shop_clear(screen, state, last):
                if self._is_loading_mask(screen, state, last):
                    shelf.reset()
                    start = screen.clock() - screen.paused
                    continue
                self._resolve(state, OperationStatus.UNCERTAIN, "恢复后无法核对无遮挡货架")
            saw_clear = True
            self._sync_gold(screen, state, last)
            stable, jumped = shelf.observe(last.image)
            changed_shelf = stable and min(_delta(old_top, shelf.previous), _delta(old_bottom, shelf.previous)) >= 4.0
            balance = self._stones(screen.context, last.image) if before is not None else None
            if before is not None and balance == before - _STONE_COST:
                self._refresh_paid(state, last, "恢复后天空石已扣 3")
                if stable:
                    return last, True
                return self._settle_paid_refresh(screen, state, shelf)
            if jumped or changed_shelf:
                return self._refresh_paid(state, last, "恢复后货架刷新变化且已停稳")
            if before is not None and balance is not None and balance != before:
                self._resolve(state, OperationStatus.UNCERTAIN, f"恢复后无法核对天空石余额 {balance}")
            consistent = consistent and _delta(expected, shelf.previous) <= 2.5
            relogin = state.net.budget.relogin_seq > state.pending.baseline["relogin_seq"]
            if consistent and stable and (relogin or last.captured_at - screen.paused - start >= 10.0):
                reason = "标题页重登后" if relogin else "无遮挡有效观察满 10 秒后"
                self._resolve(state, OperationStatus.NOT_EXECUTED, reason + "货架与基线一致")
                return last, False
        if not saw_clear:
            self._resolve(state, OperationStatus.UNCERTAIN, "恢复后无法核对无遮挡货架")
        if not consistent:
            self._resolve(state, OperationStatus.UNCERTAIN, "恢复后无法核对货架，余额未变且货架不一致")
        if screen.take_home():
            fresh = self._ready(screen, state, enter=True, timeout=16.0)
            return self._reconcile_refresh(
                screen, state, fresh, old_top, old_bottom, before, True, panel_light=panel_light
            )
        self._resolve(state, OperationStatus.UNCERTAIN, "恢复后无法核对刷新的货架和天空石余额")

    def _refresh(self, screen, state, top, frame):
        context = screen.context
        if state.stones is None or state.stones < _STONE_COST:
            state.stones = self._stones(context, frame.image)
        before = state.stones
        if before is not None and before < _STONE_COST:
            raise _ShopStop("天空石余额不足 3")
        old_top = _shelf(top.image)
        top_light = _buy_panel(top.image)
        for attempt in range(2):
            if context.tasker.stopping:
                raise _ShopStop("手动停止")
            old_bottom = _shelf(frame.image)
            panel_light = min(top_light, _buy_panel(frame.image))
            button = self._shop_button(screen, state, frame) if state.button_box is None else (
                state.button_box if self._shop_clear(screen, state, frame) else None)
            if button is None:
                frame, _ = self._recover(screen, state, frame)
                if frame is None:
                    raise _ShopStop("未找到刷新按钮")
                continue
            x, y, w, h = button
            frame, box, _ = self._dialog(screen, state, frame, (x + w // 2, y + h // 2), None)
            if box is None:
                continue
            baseline = {"stones": before, "top": old_top, "bottom": old_bottom,
                        "relogin_seq": state.net.budget.relogin_seq}
            outcome = self._send_confirm(screen, state, frame, box, "刷新", baseline=baseline)
            if outcome is ActionOutcome.DEFERRED:
                if not attempt:
                    frame = self._ready(screen, state, cancel_residual=True)
                continue
            frame, completed = self._refresh_receipt(
                screen, state, old_top, old_bottom, before, panel_light=panel_light
            )
            if completed:
                return frame
        raise _ShopStop("恢复后补刷一次仍未成功")
