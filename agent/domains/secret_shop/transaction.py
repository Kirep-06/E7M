import re

from agent.core.agent_common import _check_visible
from agent.core.network_recovery import _NeedReenterHome, has_network_popup
from agent.core.weak_net import ActionOutcome, OperationStatus, PendingOperation, observe_after

from .config import (
    _BUY_CONFIRM, _KIND_ALIASES, _KINDS, _REFRESH, _REFRESH_CONFIRM, _REFRESH_DETAILS, _REFRESH_DETAIL_NODES,
    _STONE_COST, _GoldShortage, _ShopStop,
)
from .shelf import _digits


_PRICE = re.compile(r"(?<![0-9])[0-9]{1,3}(?:[,，.\s]?[0-9]{3}){1,3}(?![0-9])")
_BUY_RECEIPT_TIMEOUT = 8.0
_BUY_FAST_WINDOW = 2.5
_BUY_CLEAR_OBSERVE = 6.0
_MAX_UNEXECUTED_BUYS = 2


def _notify(context, message, color="#16803c"):
    print(f"[SecretShop] {message}")
    if context.tasker.stopping:
        return
    try:
        context.clone().run_task("SecretShopNotify", {
            "SecretShopNotify": {"focus": {
                "Node.Action.Starting": f'<span style="color:{color};">{message}</span>',
            }},
        })
    except Exception as exc:
        print(f"[SecretShop] 日志面板播报失败 {exc}")


class _ShopTransactions:
    """购买和刷新的确认门禁、待核查交易与购买回执。"""

    @staticmethod
    def _has_gold_icon(context, image, price_box):
        x, y, _, h = price_box
        left, top = max(0, x - 90), max(0, y - 24)
        # 金币模板右侧的留白可能跨过价格文字的起点。
        right, bottom = x + 16, y + h + 24
        shape = getattr(image, "shape", None)
        if isinstance(shape, (tuple, list)) and len(shape) >= 2:
            right, bottom = min(right, shape[1]), min(bottom, shape[0])
        if right <= left or bottom <= top:
            return False
        roi = [left, top, right - left, bottom - top]
        for node in ("Find_ShopGoldIcon", "Find_LabRowGold"):
            result = context.run_recognition(node, image, {node: {"recognition": {"param": {"roi": roi}}}})
            if result and result.hit:
                return True
        return False

    @staticmethod
    def _conflicting_text(result, pattern):
        # 复用同一识别区域的完整 OCR 结果，同时排除货币、其他交易和断线弹窗。
        return any(re.search(pattern, getattr(match, "text", ""))
                   for match in (getattr(result, "all_results", None) or result.filtered_results))

    def _refresh_details(self, screen, state, frame):
        for node in state.refresh_detail_nodes:
            if screen.context.tasker.stopping:
                raise _ShopStop("手动停止")
            result = screen.recognize(frame, node)
            if result and result.hit:
                return not self._conflicting_text(result, r"金币|购买|圣约书签|誓约书签|神秘奖牌|神秘书签|网络|连接|重试")
        return False

    @staticmethod
    def _buy_details(context, image, kind, *, strict=False):
        node = "OCR_ShopBuyDetails"
        if strict:
            result = context.run_recognition(node, image, {node: {"recognition": {"param": {
                "expected": r"圣约书签|誓约书签|神秘奖牌|神秘书签|\d{1,3}(?:[,，.\s]?\d{3})+|金币|天空石|生命之叶|友情点|征服点",
            }}}})
        else:
            result = context.run_recognition(node, image)
        if result is None or not result.hit:
            return False
        if _ShopTransactions._conflicting_text(result, r"天空石|生命之叶|友情点|征服点|刷新|更新|网络|连接|重试"):
            return False
        _, _, price, _ = _KINDS[kind]
        details = []
        for match in result.filtered_results:
            if context.tasker.stopping:
                raise _ShopStop("手动停止")
            details.append(match.text)
        names = "\n".join(details)
        amounts = {_digits(value) for text in details for value in _PRICE.findall(text)}
        aliases = _KIND_ALIASES[kind]
        if not (any(alias in names for alias in aliases) and amounts == {price} and all(
            alias not in names
            for other_kind, other_aliases in _KIND_ALIASES.items()
            if other_kind != kind
            for alias in other_aliases
        )):
            return False
        return not strict or "金币" in names or any(
            match.box is not None and _digits(match.text) == price
            and _ShopTransactions._has_gold_icon(context, image, match.box)
            for match in result.filtered_results
        )

    def _dialog(self, screen, state, frame, point, kind, *, on_relocate=None):
        context = screen.context
        node = _BUY_CONFIRM if kind else _REFRESH_CONFIRM
        cy = point[1] - state.offset_y

        def recheck_entry(fresh):
            nonlocal cy
            if has_network_popup(screen, fresh):
                return None
            if not (state.button_light is not None and self._shop_clear(screen, state, fresh)):
                if screen.visible(fresh, _BUY_CONFIRM) or screen.visible(fresh, _REFRESH_DETAILS):
                    return None
            if kind is None:
                box = self._shop_button(screen, state, fresh)
                return box if box is not None and self._stones(context, fresh.image) == state.stones else None
            if not self._shop_button(screen, state, fresh):
                return None
            self._sync_gold(screen, state, fresh)
            target = self._buy_row(screen, state, fresh, kind, cy)
            if target is not None:
                cy = target[1] - state.offset_y
                if on_relocate is not None:
                    on_relocate(cy)
                return (*target, 0, 0)

        deferred_retried = False
        for attempt in range(2 if kind else 1):
            if context.tasker.stopping:
                raise _ShopStop("手动停止")
            sent = screen.dispatch_box(frame, (*point, 0, 0), reverify=recheck_entry)
            if sent is ActionOutcome.DEFERRED:
                latest = getattr(screen, "current_frame", None) or frame
                recovered, reentered = self._recover(screen, state, latest)
                if recovered is not None:
                    return recovered, None, reentered
                if not deferred_retried:
                    deferred_retried = True
                    fresh = (latest if latest is not None and not latest.blocked and screen.is_fresh(latest)
                             else next(self._frames(screen, timeout=0.6), None))
                    if screen.take_home():
                        return self._ready(screen, state, enter=True, timeout=16.0), None, True
                    if fresh is not None:
                        if screen.visible(fresh, _BUY_CONFIRM) or screen.visible(fresh, _REFRESH_CONFIRM):
                            return self._ready(screen, state, cancel_residual=True), None, False
                        target = recheck_entry(fresh)
                        if target is not None:
                            frame, point = fresh, target[:2]
                            sent = screen.dispatch_box(frame, (*point, 0, 0), reverify=recheck_entry)
                if sent is ActionOutcome.DEFERRED:
                    latest = getattr(screen, "current_frame", None) or frame
                    print(
                        f"[SecretShop] 入口复核失败 kind={kind or 'refresh'} point={point} "
                        f"has_frame={latest is not None} blocked={getattr(latest, 'blocked', None)} "
                        f"gold={state.gold} stones={state.stones}"
                    )
                    raise _ShopStop("当前画面无法复核秘密商店入口")
            clicked_at = screen.clock()
            last, saw_confirm = None, False

            def inspect(last):
                nonlocal saw_confirm
                if context.tasker.stopping:
                    raise _ShopStop("手动停止")
                if kind and state.button_light is not None and self._shop_clear(screen, state, last):
                    return None
                image = last.image
                box = screen.find_box(last, node)
                if box is not None:
                    saw_confirm = True
                    if kind and screen.visible(last, _REFRESH_DETAILS):
                        return None
                    valid = (self._buy_details(context, image, kind) if kind
                             else self._refresh_details(screen, state, last))
                    if valid:
                        return last, box, False

            try:
                result, last = observe_after(screen, inspect, window=10.0, net=state.net, frames=self._frames)
            except _NeedReenterHome:
                return self._ready(screen, state, enter=True, timeout=16.0), None, True
            if result is not None:
                return result
            if screen.take_home():
                return self._ready(screen, state, enter=True, timeout=16.0), None, True
            if last is None or saw_confirm:
                print(
                    f"[SecretShop] 确认弹窗核验失败 kind={kind or 'refresh'} saw_confirm={saw_confirm} "
                    f"has_frame={last is not None} blocked={getattr(last, 'blocked', None)} "
                    f"gold={state.gold} stones={state.stones}"
                )
                raise _ShopStop("确认弹窗未通过商品或价格核验")
            if kind and (_check_visible(context, "OCR_ShopGoldShortage", last.image[300:705, 620:1380])
                         or _check_visible(context, "OCR_ShopGoldShortage", last.image[100:270, 600:1450])):
                raise _ShopStop("金币不足，已停止购买")
            if kind and not attempt and sent is ActionOutcome.DISPATCHED and screen.clock() - clicked_at >= 10:
                # 补点必须从当前货架重新定位，并复核价格和弹窗。
                frame = next(self._frames(screen, timeout=0.6), None)
                if frame is None:
                    if screen.take_home():
                        return self._ready(screen, state, enter=True, timeout=16.0), None, True
                    raise _ShopStop("未取得可复核入口的新画面")
                result = inspect(frame)
                if result is not None:
                    return result
                target = None if saw_confirm else recheck_entry(frame)
                if target is None:
                    raise _ShopStop("无法重新核验秘密商店入口")
                point = target[:2]
            else:
                break
        print(
            f"[SecretShop] 点击后未出现确认弹窗 kind={kind or 'refresh'} point={point} "
            f"gold={state.gold} stones={state.stones}"
        )
        raise _ShopStop("点击后未出现可核验的确认弹窗")

    def _buy_row(self, screen, state, frame, kind, cy, *, verify_price=True):
        context = screen.context
        candidates = [(cx, y) for (_, y), cx in self._targets(context, frame.image, (kind,)).items()]
        matches = [(cx, y) for cx, y in candidates if abs(y - cy) <= 20]
        if not matches and len(candidates) == 1:
            matches = candidates
        if len(matches) != 1:
            return None
        cx, y = matches[0]
        x, tap_y = cx + state.offset_x, y + state.offset_y
        if not (1450 <= x < 1870 and 90 <= tap_y < 1065) or self._sold(context, frame.image, y):
            return None
        price = _KINDS[kind][2]
        balance = state.gold
        if balance is not None and balance < price:
            raise _GoldShortage(balance, kind)
        if not verify_price:
            return x, tap_y
        top = max(0, y - 78)
        crop = frame.image[top:y + 65, 1420:1890]
        result = context.run_recognition("OCR_ShopRowPrice", crop)
        match = result.best_result if result and result.hit else None
        if match is None or match.box is None or _digits(match.text) != price:
            return None
        px, py, w, h = match.box
        if not self._has_gold_icon(context, frame.image, (1420 + px, top + py, w, h)):
            return None
        if state.reserve and (balance is None or balance - price < state.reserve):
            return None
        return x, tap_y

    def _recheck_confirm(self, screen, state, frame, kind):
        context, image = screen.context, frame.image
        if (has_network_popup(screen, frame)
                or screen.visible(frame, _REFRESH_DETAILS if kind else _BUY_CONFIRM)):
            return None
        box = screen.find_box(frame, _BUY_CONFIRM if kind else _REFRESH_CONFIRM)
        if box is None:
            return None
        if kind:
            return box if self._buy_details(context, image, kind, strict=True) else None
        if (state.refresh_detail_nodes != _REFRESH_DETAIL_NODES
                and not any(screen.visible(frame, detail) for detail in state.refresh_detail_nodes)):
            return None
        node = "OCR_ShopRefreshDetailsWide"
        result = screen.recognize(frame, node, {node: {"recognition": {"param": {
            "roi": [640, 405, 660, 375],
            "expected": r"天空石|金币|生命之叶|叶子|圣约书签|誓约书签|神秘奖牌|神秘书签|^\s*\d+\s*$",
        }}}})
        words = [match.text.strip() for match in result.filtered_results] if result and result.hit else []
        if (not any("天空石" in word for word in words)
                or any(re.search(r"金币|生命之叶|叶子|圣约书签|誓约书签|神秘奖牌|神秘书签", word) for word in words)):
            return None
        amounts = {int(amount) for word in words for amount in re.findall(r"\d+", word)}
        if amounts:
            return box if amounts == {_STONE_COST} else None
        # 刷新弹窗可只显示消费文案，金额位于同帧左下角的刷新按钮。
        if not any(re.fullmatch(r"要消耗天空石立即更新吗[？?]", word) for word in words):
            return None
        refresh = screen.recognize(frame, _REFRESH)
        if not refresh or not refresh.hit or refresh.box is None:
            return None
        x, y, w, h = refresh.box
        cost = screen.recognize(frame, node, {node: {"recognition": {"param": {
            "roi": [x + w // 8, y + 4, w * 3 // 10, h - 8],
            "expected": r"^\s*[0-9]+\s*$",
        }}}})
        prices = {_digits(match.text) for match in cost.filtered_results} if cost and cost.hit else set()
        return box if prices == {_STONE_COST} else None

    @staticmethod
    def _resolve(state, status, reason):
        operation = state.pending
        operation.status = status
        operation.evidence["依据"] = reason
        operation.phase = "裁决结束"
        state.last_verdict = operation.log()
        print(f"[SecretShop] {state.last_verdict}")
        if status is OperationStatus.UNCERTAIN:
            raise _ShopStop(reason)
        state.pending = None

    def _send_confirm(self, screen, state, frame, box, label, kind=None, *, baseline=None):
        if state.pending is not None:
            raise _ShopStop("上一笔交易仍待核查")
        if kind:
            _, name, price, units = _KINDS[kind]
            operation = PendingOperation("秘密商店购买", name, "金币", units, price, state.gold,
                                         baseline={"gold": state.gold})
        else:
            operation = PendingOperation("秘密商店刷新", label, "天空石", 1, _STONE_COST,
                                         state.stones, baseline=baseline or {"stones": state.stones})
        operation.phase = "等待货架核对"
        state.pending = operation
        outcome = ActionOutcome.DEFERRED if frame.blocked else screen.dispatch_box(
            frame, box, reverify=lambda latest: self._recheck_confirm(screen, state, latest, kind),
        )
        if outcome is ActionOutcome.DEFERRED:
            self._resolve(state, OperationStatus.NOT_EXECUTED, "确认点击未发出")
        elif outcome is ActionOutcome.UNCERTAIN:
            operation.evidence["确认发送"] = "结果未知"
        return outcome

    def _buy(self, screen, state, frame, kind, cx, cy, *, bottom):
        context = screen.context
        _, name, price, unit = _KINDS[kind]
        seq = state.net.recovery_seq
        point = (cx + state.offset_x, cy + state.offset_y)
        def sync_cy(new_cy):
            nonlocal cy
            cy = new_cy
        confirmation, box, reentered = self._dialog(screen, state, frame, point, kind, on_relocate=sync_cy)
        if box is None:
            return self._scroll(screen, state, confirmation, to_bottom=True) if reentered and bottom else confirmation
        if seq != state.net.recovery_seq:
            return self._ready(screen, state, cancel_residual=True)
        outcome = self._send_confirm(screen, state, confirmation, box, name, kind)
        if outcome is ActionOutcome.DEFERRED:
            state.deferred_buy_confirms += 1
            if state.deferred_buy_confirms >= 3:
                raise _ShopStop("购买确认弹窗连续复核失败，已停止购买")
            home = screen.take_home()
            ready = self._ready(screen, state, enter=home, cancel_residual=True, timeout=16.0 if home else 3.0)
            return self._scroll(screen, state, ready, to_bottom=True) if home and bottom else ready

        state.deferred_buy_confirms = 0
        last = None
        recovered = None
        reentered = False
        reason = None
        fast_until = screen.clock() + _BUY_FAST_WINDOW
        clear_since = None
        clear_elapsed = 0.0
        for last in self._frames_with_final_check(
            screen,
            timeout=_BUY_RECEIPT_TIMEOUT,
            interval=lambda: 0.03 if screen.clock() < fast_until else 0.25,
        ):
            if context.tasker.stopping:
                raise _ShopStop("手动停止")
            if not self._shop_clear(screen, state, last):
                clear_since = None
                continue
            if state.button_light is None and screen.visible(last, _BUY_CONFIRM):
                clear_since = None
                continue
            if state.net.recovery_seq != seq:
                recovered = last
                break
            effective = last.captured_at - screen.paused
            if clear_since is None:
                clear_since = effective
            clear_elapsed = effective - clear_since
            if self._sold(context, last.image, cy) or not self._present(context, last, kind, cy):
                reason = "购买回执显示原商品行已售罄或消失"
                break
            if clear_elapsed >= _BUY_CLEAR_OBSERVE:
                break

        before = state.pending.baseline["gold"]
        if reason is None:
            if recovered is None:
                recovered, reentered = self._recover(screen, state, last)
            if (recovered is None and last is not None and not last.blocked
                    and clear_elapsed >= _BUY_CLEAR_OBSERVE
                    and not screen.visible(last, _BUY_CONFIRM)
                    and self._shop_button(screen, state, last)):
                recovered, reentered = last, False
            if recovered is None:
                print(
                    f"[SecretShop] 购买回执超时 kind={kind} cy={cy} clear_elapsed={clear_elapsed:.2f}s "
                    f"has_frame={last is not None} blocked={getattr(last, 'blocked', None)} "
                    f"before={before} gold={state.gold}"
                )
                self._resolve(state, OperationStatus.UNCERTAIN, f"{name}购买结果无法确认")
            self._sync_gold(screen, state, recovered, force=state.gold_seq == seq)
            last = self._scroll(screen, state, recovered, to_bottom=True) if reentered and bottom else recovered
            self._sync_gold(screen, state, last)
            rows = list(self._targets(context, last.image, (kind,)))
            sold = self._sold(context, last.image, rows[0][1], reconcile=True) if len(rows) == 1 else None
            if sold:
                if before is not None and state.gold in (None, before):
                    state.gold = before - price
                reason = "重新定位的商品行已售罄"
            elif before is not None and state.gold == before - price:
                reason = f"金币由 {before} 扣至 {state.gold}"
            elif sold is False and before is not None and state.gold == before:
                self._resolve(state, OperationStatus.NOT_EXECUTED, "商品未售罄且金币未变")
                state.unexecuted_buys += 1
                if state.unexecuted_buys >= _MAX_UNEXECUTED_BUYS:
                    raise _ShopStop("购买确认后连续未成交，已停止购买")
                return last
            else:
                self._resolve(state, OperationStatus.UNCERTAIN,
                              f"无法核对{name}购买，匹配行数 {len(rows)}，当前金币 {state.gold}")
        elif before is not None:
            state.gold = before - price
        state.unexecuted_buys = 0
        self._resolve(state, OperationStatus.CONFIRMED, reason)
        state.purchases[kind] += 1
        state.net.mark_progress()
        _notify(context, f"购入 {name} ×{unit}，金币 {price:,}")
        return last
