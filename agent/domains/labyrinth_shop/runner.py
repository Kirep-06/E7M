import gc
import time

from agent.core.action_lifecycle import run_session_action
from agent.core.agent_common import _ControllerActionFailed, _parse_param
from agent.core.config import int_param
from agent.core.navigation import is_at_home
from agent.core.network_recovery import _NeedReenterHome, _NetRecoveryFailed
from agent.core.polling import abort_from_home, recover_after_miss
from agent.core.weak_net import ActionOutcome, FrameSession, RecoveryStatus
from agent.domains.auto_battle import AutoBattleGuard

from . import navigation
from .frame import click, frames


class LabyrinthShopRun:
    def run(self, context, argv):
        self.context = context
        self.params = _parse_param(argv.custom_action_param)
        self.blocked = None
        self.bag_full = False
        self.entered = self.done = self.limit = self.teleported = self.teleport_armed = False
        self.auto_battle = AutoBattleGuard(
            cooldown=0.8, stability_box=(1656, 18, 70, 62), confirm_on_motion=True,
        )
        self.awaiting_purchase = False
        self.teleport_landed = False
        self.pre_teleport_crop = None
        self.last_net_check = 0.0
        self.last_net_body_check = time.monotonic()
        self.count = self.scrolls = self.drags = self.walks = 0
        self.screen = FrameSession(context, _ControllerActionFailed)
        self.net_guard = self.screen.net
        try:
            self.max_purchases = int_param(self.params.get('max_purchases', 0), 'max_purchases', 0, allow_string=False)
        except ValueError:
            self.blocked = 'max_purchases 参数无效'

        def execute():
            if not self.blocked and navigation.select_region(self):
                navigation.explore(self)
            return not self.blocked and (self.done or self.limit or self.bag_full)

        def fallback_home(succeeded, error):
            if self.awaiting_purchase:
                return False
            try:
                return self.exit_home()
            except (_ControllerActionFailed, _NetRecoveryFailed) as exc:
                self.fail(str(exc))
                return False

        def cleanup():
            self.screen.clear()
            self.pre_teleport_crop = self.auto_battle = self.context = self.screen = self.net_guard = None
            gc.collect()

        completed = run_session_action(
            execute, errors=(_ControllerActionFailed, _NetRecoveryFailed),
            on_error=lambda exc: self.fail(str(exc)), fallback_home_policy=fallback_home, cleanup=cleanup,
        )
        if self.blocked:
            print('[LabyrinthShop] ' + self.blocked)
        elif self.bag_full and completed:
            print('[LabyrinthShop] 已安全返回大厅，结束迷宫商店巡检')
        elif self.limit:
            print(f'[LabyrinthShop] 已达本次购买上限（{self.count} 件），安全退出')
        else:
            print(f'[LabyrinthShop] 迷宫商店巡检完成，共购买 {self.count} 件')
        return bool(completed and not context.tasker.stopping and not self.blocked)

    def fail(self, message):
        if not self.blocked:
            self.blocked = message

    def _handle_network_popup(self, f):
        """零正常热路径开销的网络弹窗兜底：仅在主态失配且距上次探测 >= 1.5s 时调用；超限即明确失败停止。"""
        now = time.monotonic()

        def on_returned_home(error):
            self.entered = False
            return abort_from_home(error)

        try:
            if recover_after_miss(
                f.screen, f, elapsed=now - self.last_net_check, miss_threshold=1.5,
                can_recover=lambda: not self.awaiting_purchase, on_returned_home=on_returned_home,
                probe=lambda frame: self._probe_network_popup(frame, now),
            ):
                return 'handled'
        except _NetRecoveryFailed as error:
            self.fail(str(error))
            return 'limit'
        return None

    def _probe_network_popup(self, f, now):
        self.last_net_check = now
        try:
            full_body = now - self.last_net_body_check >= 10.0
            if full_body:
                self.last_net_body_check = now
            status = self.net_guard.check(self.context, f.image, force=True, blocked=False,
                                          full_body=full_body, check_title=True)
        except (RuntimeError, _NetRecoveryFailed) as error:
            raise _NetRecoveryFailed(f'网络恢复动作失败：{error}') from error
        if status is RecoveryStatus.OK:
            return False
        f.screen.invalidate()
        self.auto_battle.interrupt()
        if status is RecoveryStatus.RECOVERED_IN_PLACE:
            return True
        if status is RecoveryStatus.RETURNED_HOME:
            raise _NeedReenterHome('网络恢复后已回到大厅，迷宫流程中断')
        raise _NetRecoveryFailed('网络恢复失败')

    def exit_home(self):
        last_state = None
        last_time = 0.0
        last_matched = time.monotonic()
        giveup_at = 0.0
        awaiting_giveup = False
        for f in frames(self, 32):
            if self.context.tasker.stopping:
                return False
            now = time.monotonic()
            if self.bag_full and last_state == 'bag_dismiss' and now - last_time < 0.65:
                continue
            bag_visible = self.bag_full and f.box('OCR_BattleBagFull')
            # 仅在已离开迷宫局内时检查大厅，避免每帧浪费 HomeFlag/OCR_DailyHomeMenu。
            if not self.entered and not bag_visible and is_at_home(
                f.screen, f.frame, exclude_nodes=('OCR_DailyHomeOverlay',), text_fallback=True,
            ):
                return True
            state = None
            action = None
            if bag_visible:
                state = 'bag_dismiss'
                dismiss = f.box('OCR_LabBagDismiss')
                if dismiss:
                    action = lambda: f.dispatch_box(dismiss, lambda fresh: fresh.box('OCR_LabBagDismiss'))
                else:
                    action = lambda: f.screen.dispatch_key(
                        f.frame, "post_click_key", 4,
                        reverify=lambda fresh: f.screen.visible(fresh, 'OCR_BattleBagFull'),
                    )
            elif self.entered:
                finish = f.giveup_finish(awaiting_giveup)
                if finish:
                    state = 'giveup_finish'
                    action = lambda: f.dispatch_box(finish, lambda fresh: fresh.giveup_finish(awaiting_giveup))
                elif f.pause_title():
                    box = f.giveup_button()
                    if box:
                        state, action = 'pause', lambda b=box: click(f, b)
                elif f.buy_title() or f.teleport_title():
                    cancel = f.dialog_cancel()
                    if cancel:
                        state, action = 'cancel', lambda b=cancel: click(f, b)
                elif f.shop_title():
                    state, action = 'shop', lambda: f.screen.dispatch_key(f.frame, "post_click_key", 4)
                elif f.box('OCR_LabMapClose'):
                    box = f.box('OCR_LabMapClose')
                    state, action = 'map_close', lambda b=box: click(f, b)
                elif f.box('OCR_LabyrinthDetail') or f.box('OCR_LabyrinthList') or f.box('OCR_AltarBattleMenu') or f.box('OCR_LabBattleStart'):
                    self.entered = False
                    state, action = 'back_nav', lambda: f.screen.dispatch_key(f.frame, "post_click_key", 4)
                elif (now - giveup_at > 2.0) and (
                    f.box('Find_LabMoraleSmiley') or f.box('OCR_LabMerchant') or f.box('Find_LabBattleHourglass')
                ):
                    box = f.box('Find_LabPauseIcon')
                    if box:
                        state, action = 'pause_icon', lambda b=box: click(f, b)
            else:
                if f.box('OCR_LabyrinthDetail') or f.box('OCR_LabyrinthList') or f.box('OCR_AltarBattleMenu') or f.box('OCR_LabBattleStart'):
                    state, action = 'back_nav', lambda: f.screen.dispatch_key(f.frame, "post_click_key", 4)
            if state is None:
                if now - last_matched >= 1.5:
                    net = self._handle_network_popup(f)
                    if net == 'limit':
                        return False
                    if net == 'handled':
                        last_matched = time.monotonic()
                continue
            f.screen.net.mark_progress()
            last_matched = now
            if state == last_state and now - last_time < 0.65:
                continue
            outcome = action()
            if outcome is False or outcome is ActionOutcome.DEFERRED:
                continue
            awaiting_giveup = state == 'pause'
            if state == 'giveup_finish':
                giveup_at = now
            last_state, last_time = state, now
        self.fail('未能确认安全返回大厅')
        return False
