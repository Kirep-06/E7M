import re
from contextlib import contextmanager

from agent.core.agent_common import _ControllerActionFailed, _parse_param
from agent.core.network_recovery import _NetRecoveryFailed, task_recovery_guard
from agent.core.weak_net import FrameSession

from .config import (
    _BUY_CONFIRM, _KINDS, _REFRESH, _REFRESH_CONFIRM, _STONE_COST, _GoldShortage, _ReserveReached, _Run, _ShopStop,
    _bool, _option, _refresh_detail_nodes, _targets_from_options,
)
from .refresh import _ShopRefresh
from .shelf import _ShopShelf
from .transaction import _ShopTransactions, _notify


_STAGES = ("上屏扫描", "下滑稳态", "下屏扫描", "购买", "刷新")


def _progress_interval(limit, configured):
    base = max(1, int(configured))
    if limit <= 10:
        return 1
    if limit >= 1000:
        return max(base, 50)
    if limit >= 200:
        return max(base, 20)
    return base


@contextmanager
def _measure(times, stage, clock):
    start, buying = clock(), times["购买"]
    try:
        yield
    finally:
        elapsed = clock() - start
        if stage in ("上屏扫描", "下屏扫描"):
            elapsed -= times["购买"] - buying
        times[stage] += elapsed


class SecretShopRunner(_ShopShelf, _ShopTransactions, _ShopRefresh):
    """编排秘密商店的扫描、购买、刷新与退出。"""

    def _scan(self, screen, state, frame, times, *, bottom=False):
        context = screen.context
        state.deferred_buy_confirms = 0
        state.unexecuted_buys = 0
        for _ in range(12):
            if context.tasker.stopping:
                raise _ShopStop("手动停止")
            targets = self._targets(context, frame.image, state.targets)
            self._sync_gold(screen, state, frame)
            balance = state.gold
            for (kind, cy), cx in sorted(targets.items(), key=lambda item: item[0][1]):
                if context.tasker.stopping:
                    raise _ShopStop("手动停止")
                if not (1450 <= cx + state.offset_x < 1870 and 90 <= cy + state.offset_y < 1065):
                    continue
                if self._sold(context, frame.image, cy):
                    continue
                price = _KINDS[kind][2]
                if balance is not None and balance < price:
                    raise _GoldShortage(balance, kind)
                if state.reserve:
                    if balance is None:
                        raise _ShopStop("无法核验金币余额，已停止购买")
                    if balance < state.reserve + min(_KINDS[item][2] for item in state.targets):
                        raise _ReserveReached(f"当前金币 {balance:,}，继续购买将低于保留额 {state.reserve:,}")
                    if balance - price < state.reserve:
                        continue
                with _measure(times, "购买", screen.clock):
                    frame = self._buy(screen, state, frame, kind, cx, cy, bottom=bottom)
                break
            else:
                state.last_target_ys = tuple(cy for _, cy in targets)
                return frame
        raise _ShopStop("同屏购买重扫超过上限")

    def _home(self, screen, state):
        context = screen.context
        clicked_at = float("-inf")
        for frame in self._frames(screen, timeout=6.0):
            if context.tasker.stopping:
                return
            if screen.visible(frame, "HomeFlag"):
                return
            if frame.captured_at - clicked_at < 0.8:
                continue
            if state.button_box is not None and self._shop_clear(screen, state, frame):
                screen.click_at(frame, 60, 48)
                clicked_at = screen.clock()
            elif screen.visible(frame, _BUY_CONFIRM):
                screen.click_at(frame, 720, 760)
                clicked_at = screen.clock()
            elif screen.visible(frame, _REFRESH_CONFIRM):
                screen.click_at(frame, 750, 690)
                clicked_at = screen.clock()
            elif self._shop_button(screen, state, frame):
                screen.click_at(frame, 60, 48)
                clicked_at = screen.clock()
        print("[SecretShop] 未识别到主页标记")

    def run(self, context, argv):
        param = _parse_param(argv.custom_action_param)
        limit = max(0, int(param.get("max_refresh", 1)))
        interval = _progress_interval(limit, param.get("progress_interval", 5))
        reserve = _option(context, param, "SecretShopGoldReserveConfig", "min_gold_reserve", 0)
        if not re.fullmatch(r"[0-9]{1,12}", str(reserve)):
            _notify(context, "金币保留额设置无效，秘密商店已停止", "crimson")
            return False
        state = _Run(_targets_from_options(context, param), int(reserve),
                     int(param.get("buy_offset_x", 800)), int(param.get("buy_offset_y", 30)),
                     net=task_recovery_guard(context))
        red_enabled = _bool(_option(context, param, "SecretShopRedEquipConfig", "stop_on_85_red_equip", True))
        state.refresh_detail_nodes = _refresh_detail_nodes(context)
        state.gold_seq = -1
        screen = FrameSession(context, _ControllerActionFailed, net=state.net)
        screen.expected_node = _REFRESH
        started = screen.clock()
        totals = dict.fromkeys(_STAGES, 0.0)
        times = totals.copy()
        found_red = success = network_failed = False
        status = "手动停止"
        _notify(context, f"秘密商店开始，目标刷新 {limit} 次，金币保留额 {state.reserve:,}")
        try:
            frame = self._ready(screen, state)
            self._sync_gold(screen, state, frame)
            state.stones = self._stones(context, frame.image)
            frame = self._scroll(screen, state, frame, to_bottom=False)
            while True:
                if context.tasker.stopping:
                    break
                times = dict.fromkeys(_STAGES, 0.0)
                with _measure(times, "上屏扫描", screen.clock):
                    top = self._scan(screen, state, frame, times)
                    top_red = red_enabled and self._red(context, top.image, exclude_ys=state.last_target_ys)
                with _measure(times, "下滑稳态", screen.clock):
                    frame = self._scroll(screen, state, top, to_bottom=True)
                with _measure(times, "下屏扫描", screen.clock):
                    frame = self._scan(screen, state, frame, times, bottom=True)
                    bottom_red = red_enabled and self._red(context, frame.image, exclude_ys=state.last_target_ys)
                if top_red or bottom_red:
                    found_red = success = True
                    status = "发现 85 级传说红装，已停刷并留在商店"
                    if not bottom_red:
                        frame = self._scroll(screen, state, frame, to_bottom=False)
                    break
                if state.refreshes >= limit:
                    success, status = True, "已完成全部刷新和末轮货架扫描"
                    break
                with _measure(times, "刷新", screen.clock):
                    frame = self._refresh(screen, state, top, frame)
                self._log_round(context, state.refreshes, times, totals)
                times = dict.fromkeys(_STAGES, 0.0)
                if state.refreshes % interval == 0 or state.refreshes == limit:
                    _notify(context, f"进度 {state.refreshes}/{limit}，圣约 {state.purchases['covenant']} 次，"
                            f"神秘 {state.purchases['mystic']} 次")
        except (_ReserveReached, _GoldShortage) as exc:
            success, status = True, str(exc)
        except (_ShopStop, _ControllerActionFailed) as exc:
            success, status = False, str(exc)
        except _NetRecoveryFailed as exc:
            network_failed, status = True, str(exc) or "网络恢复失败"
        if context.tasker.stopping:
            status = "手动停止"
        self._log_round(context, state.refreshes + 1, times, totals)
        elapsed = screen.clock() - started
        print("[SecretShop] 阶段汇总 " + self._format_times(totals)
              + f" / 平均单轮 {sum(totals.values()) / (state.refreshes + 1):.2f}s（含末轮扫描）")
        covenant, mystic = state.purchases["covenant"], state.purchases["mystic"]
        gold = covenant * _KINDS["covenant"][2] + mystic * _KINDS["mystic"][2]
        if state.pending is not None:
            state.pending.evidence.setdefault("依据", status)
        verdict = state.pending.log() if state.pending else state.last_verdict
        pending = f" | {verdict}" if verdict else ""
        _notify(context, f"{status} | 用时 {elapsed:.2f}s | 已核实刷新 {state.refreshes}/{limit} 次，"
                f"耗石 {state.refreshes * _STONE_COST} | 圣约 {covenant} 笔 / {covenant * 5} 个，"
                f"神秘 {mystic} 笔 / {mystic * 50} 个 | 已入账金币 {gold:,}{pending}",
                "#16803c" if success else "crimson")
        if not network_failed and not state.pending and not context.tasker.stopping:
            if not found_red and _bool(param.get("back_to_home", True)):
                try:
                    self._home(screen, state)
                except (_ControllerActionFailed, _NetRecoveryFailed) as exc:
                    print(f"[SecretShop] 返回主页动作失败 {exc}")
        return (success or context.tasker.stopping) and not state.pending

    @staticmethod
    def _format_times(times):
        return " / ".join(f"{stage} {seconds:.2f}s" for stage, seconds in times.items())

    def _log_round(self, context, number, times, totals):
        for stage, seconds in times.items():
            if context.tasker.stopping:
                break
            totals[stage] += seconds
        print(f"[SecretShop] 第 {number} 轮 {sum(times.values()):.2f}s，{self._format_times(times)}")
