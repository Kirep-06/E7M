import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agent.core.weak_net import ActionOutcome, FrameSession, RecoveryStatus
from agent.domains.labyrinth_shop import navigation, purchase, runner
from agent.domains.labyrinth_shop.frame import Frame
from agent.domains.labyrinth_shop.runner import LabyrinthShopRun


class LabyrinthShopFrameTests(unittest.TestCase):
    def test_row_recognition_shares_session_cache_until_capture_input_or_recovery(self):
        image = np.zeros((1080, 1920, 3), dtype=np.uint8)
        controller = Mock()
        controller.post_screencap.return_value.wait.return_value.get.return_value = image
        recognize = Mock(return_value=SimpleNamespace(hit=True, box=(1, 2, 3, 4)))
        context = SimpleNamespace(tasker=SimpleNamespace(stopping=False, controller=controller),
                                  run_recognition=recognize)
        screen = FrameSession(context, RuntimeError, clock=lambda: 0)
        frame = Frame(screen, screen.capture())
        row = (300, 200, 60, 30)
        self.assertEqual(frame.box("Price", row), (301, 202, 3, 4))
        Frame(screen, frame.frame).result("Price", row)
        recognize.assert_called_once()
        self.assertEqual(recognize.call_args.args[1].nbytes, 5400)
        frame.result("Price", (300, 250, 60, 30))
        frame.result("Price", row, "TemplateMatch")
        frame.result("Title")
        self.assertEqual(len(recognize.call_args.args), 2)
        self.assertEqual(recognize.call_count, 4)

        fresh = Frame(screen, screen.capture())
        self.assertIsNone(frame.result("Price", row))
        self.assertEqual(fresh.box("Price", row), (301, 202, 3, 4))
        self.assertFalse(screen.recover(fresh.frame, lambda *_: False))
        box = fresh.box("Price", row)
        self.assertEqual(recognize.call_count, 6)
        reverify = Mock()
        self.assertIs(fresh.dispatch_box(box, reverify), ActionOutcome.DISPATCHED)
        self.assertIsNone(fresh.result("Price", row))
        self.assertIs(fresh.dispatch_box(box, reverify), ActionOutcome.DEFERRED)
        reverify.assert_not_called()
        controller.post_click.assert_called_once_with(302, 204)
        self.assertEqual(recognize.call_count, 6)

    def test_teleport_waits_for_room_change_then_uses_first_landing_arrow(self):
        shop = LabyrinthShopRun()
        shop.context = SimpleNamespace(tasker=SimpleNamespace(stopping=False, controller=Mock()))
        shop.entered = shop.teleport_armed = True
        shop.blocked = None
        shop.teleport_landed = shop.teleported = shop.done = shop.limit = False
        shop.walks = 0
        shop.auto_battle = Mock()
        shop.pre_teleport_crop = np.zeros((600, 1080, 3), dtype=np.uint8)
        box = (100, 120, 20, 10)

        def frame(value, *nodes):
            f = Mock(image=np.full((1080, 1920, 3), value, dtype=np.uint8))
            f.screen.dispatch_box.return_value = ActionOutcome.DISPATCHED
            f.box.side_effect = lambda node: box if node in nodes else None
            f.shop_title.return_value = None
            return f

        dialog = frame(0, 'Find_LabTeleportConfirmButton')
        transit = frame(50)
        room = ('Find_LabMoveLeftArrow', 'Find_LabMoraleSmiley')
        origin = frame(0, *room)
        overlay = frame(50, *room, 'OCR_LabDialogConfirm')
        map_open = frame(50, *room, 'OCR_LabMapClose')
        landed = frame(50, *room)
        merchant = frame(50)
        merchant.shop_title.return_value = box
        def sequence(*args):
            for f in (dialog, transit, origin, overlay, map_open, landed):
                yield f
                if f is not landed:
                    f.screen.swipe.assert_not_called()
            landed.screen.swipe.assert_called_once_with(landed.frame, 110, 125, 110, 125, 1000)
            yield merchant

        with patch.object(navigation, 'frames', side_effect=sequence), patch.object(navigation, 'shop') as visit:
            navigation.explore(shop)
        dialog.screen.dispatch_box.assert_called_once_with(dialog.frame, box, max_age=None)
        for f in (transit, origin, overlay, map_open, landed):
            f.teleport_title.assert_not_called()
        self.assertNotIn(call('Find_LabMoraleSmiley'), transit.box.call_args_list)
        self.assertEqual(landed.box.call_args_list.count(call('Find_LabMoraleSmiley')), 1)
        visit.assert_called_once_with(shop, merchant)

    def test_giveup_confirmation_requires_intent_for_generic_buttons_and_excludes_other_dialogs(self):
        box = (10, 10, 20, 20)
        nodes = {'OCR_LabGiveupFinish'}
        screen = Mock()
        screen.recognize.side_effect = lambda frame, node, override: SimpleNamespace(hit=node in nodes, box=box)
        view = Frame(screen, Mock())
        self.assertIsNone(view.giveup_finish(False))
        self.assertEqual(view.giveup_finish(True), box)
        for blocker in ('Find_LabBuyDialogTitle', 'Find_LabTeleportTitle'):
            nodes.add(blocker)
            self.assertIsNone(view.giveup_finish(True))
            nodes.remove(blocker)

    def test_purchase_confirm_requires_gold_and_exact_footer_price_without_unrelated_popups(self):
        for gold, footer, blocked_text, allowed in (
            (True, '1,200', None, True), (False, '1,200', None, False),
            (True, '12,000', None, False), (True, '1,200', '网络连接错误', False),
        ):
            with self.subTest(gold=gold, footer=footer, blocked_text=blocked_text):
                f = Mock()
                confirm = (950, 730, 200, 60)
                f.dialog_confirm.return_value = confirm
                f.box.side_effect = lambda node, *args: {
                    'Find_LabRowGold': gold,
                }[node]
                words = [('目标商品', (780, 480, 192, 40)),
                         ('1,200', (780, 540, 120, 40)),
                         (footer, (990, 744, 130, 36))]
                if blocked_text:
                    words.append((blocked_text, (780, 420, 200, 40)))
                f.words_with_boxes.return_value = words
                self.assertEqual(purchase._purchase_confirm(f, '目标商品', 1200), confirm if allowed else None)
                f.teleport_title.assert_not_called()
                f.pause_title.assert_not_called()
                f.visible.assert_not_called()
                self.assertNotIn(call('OCR_LabPurchaseWarning'), f.box.call_args_list)

    def test_row_balance_mismatch_skips_warning(self):
        f = Mock()
        f.buy_title.return_value = f.dialog_cancel.return_value = None
        f.balance.return_value = 999
        self.assertIsNone(purchase._purchase_row(LabyrinthShopRun(), f, '目标商品', 200, 1000, (1740, 730, 80, 40)))
        f.box.assert_not_called()

    def test_network_body_checks_are_ten_seconds_apart(self):
        shop = LabyrinthShopRun()
        shop.context = Mock()
        shop.awaiting_purchase = False
        shop.net_guard = Mock()
        shop.last_net_check = shop.last_net_body_check = 100.0
        f = Mock()
        f.screen.context.tasker.stopping = False
        with (
            patch.object(runner.time, 'monotonic', side_effect=[102, 103, 110, 118, 120]),
            patch.object(shop.net_guard, 'check', return_value=RecoveryStatus.OK) as recover,
        ):
            for _ in range(5):
                self.assertIsNone(shop._handle_network_popup(f))
        self.assertEqual([c.kwargs['full_body'] for c in recover.call_args_list], [False, True, False, True])

    def test_purchase_reconciles_exact_debit_and_sold_row_without_replaying(self):
        for after, sold, warning, success in (
            (800, True, False, True), (801, True, False, False),
            (800, False, False, False), (801, True, True, False),
        ):
            with self.subTest(after=after, sold=sold, warning=warning):
                shop = LabyrinthShopRun()
                shop.context = Mock()
                shop.context.tasker.stopping = False
                shop.blocked = None
                shop.awaiting_purchase = False
                shop.count = 0
                first, dialog, result = Mock(), Mock(), Mock()
                first.box.return_value = None
                first.dispatch_box.return_value = ActionOutcome.DISPATCHED
                dialog.dispatch_box.return_value = ActionOutcome.UNCERTAIN
                result.captured_at = 108.9
                result.visible.return_value = warning
                result.buy_title.return_value = None
                result.balance.return_value = after
                button = (1740, 730, 80, 40)
                result.boxes.return_value = [button]
                result.white.return_value = not sold
                result.words.return_value = ['10/10']
                waiting = [Mock(captured_at=t) for t in (100.1, 101.8, 102.0, 108.5)]
                for f in waiting:
                    f.shop_title.return_value = f.visible.return_value = None
                results = [waiting[0], result] if success else [*waiting, result]
                with (
                    patch.object(purchase.time, 'monotonic', return_value=100),
                    patch.object(purchase, 'frames', side_effect=([dialog], results)),
                    patch.object(purchase, '_purchase_confirm', return_value=button),
                    patch.object(shop, '_handle_network_popup') as recover,
                ):
                    fresh = purchase.purchase(shop, first, button, '目标商品', 200, 1000)
                self.assertIs(fresh, result if success else None)
                self.assertEqual(shop.count, int(success))
                dialog.dispatch_box.assert_called_once()
                result.dispatch_box.assert_not_called()
                recover.assert_not_called()
                self.assertEqual([f.visible.call_count for f in waiting], [0, 0, 0, 0] if success else [0, 1, 0, 1])
                self.assertEqual(result.visible.call_count, int(not success))
                if sold:
                    result.words.assert_not_called()

    def test_timeout_checks_last_image_after_failed_capture_invalidates_frame(self):
        shop = LabyrinthShopRun()
        shop.context = Mock()
        shop.context.tasker.stopping = False
        shop.blocked = None
        last = Mock()
        last.screen.is_current.return_value = False
        shop.context.run_recognition.return_value = SimpleNamespace(hit=True)
        self.assertTrue(purchase._purchase_warning(shop, last))
        shop.context.run_recognition.assert_called_once_with('OCR_LabPurchaseWarning', last.image)
        self.assertIn('购买后出现异常提示', shop.blocked)
        last.dispatch_box.assert_not_called()

    def test_labyrinth_bag_full_closes_before_backing_home_and_completes(self):
        context = SimpleNamespace(tasker=SimpleNamespace(stopping=False, controller=Mock()))
        start_box = (1600, 950, 140, 50)
        dismiss_box = (560, 720, 160, 60)

        def make_frame(*nodes):
            f = Mock()
            f.dispatch_box.return_value = ActionOutcome.DISPATCHED
            f.screen.dispatch_key.return_value = ActionOutcome.DISPATCHED
            f.box.side_effect = lambda node: {
                'OCR_LabBattleStart': start_box,
                'OCR_BattleBagFull': (500, 300, 300, 80),
                'OCR_LabBagDismiss': dismiss_box,
            }.get(node) if node in nodes else None
            f.shop_title.return_value = None
            return f

        for dismiss_node in ('OCR_LabBagDismiss', ''):
            with self.subTest(dismiss_node=dismiss_node):
                first = make_frame('OCR_LabBattleStart')
                popup = make_frame('OCR_LabBattleStart', 'OCR_BattleBagFull', dismiss_node)
                transition = make_frame('OCR_LabBattleStart')
                prep = make_frame('OCR_LabBattleStart')
                home = make_frame()
                shop = LabyrinthShopRun()
                now = 100.0

                def timed_frames(*entries):
                    nonlocal now
                    for now, frame in entries:
                        yield frame

                with (
                    patch.object(navigation.time, 'monotonic', side_effect=lambda: now),
                    patch.object(navigation, 'select_region', return_value=True),
                    patch.object(navigation, 'frames', return_value=timed_frames((100.0, first), (100.2, popup))),
                    patch.object(runner, 'frames', return_value=timed_frames(
                        (100.3, popup), (100.4, transition), (101.0, prep), (101.7, home),
                    )),
                    patch.object(runner, 'is_at_home', side_effect=lambda screen, frame, **kw: frame is home.frame),
                    patch("builtins.print") as log,
                ):
                    self.assertTrue(shop.run(context, SimpleNamespace(custom_action_param={})))
                self.assertIsNone(shop.blocked)
                first.dispatch_box.assert_called_once()
                if dismiss_node:
                    self.assertEqual(popup.dispatch_box.call_args.args[0], dismiss_box)
                    popup.screen.dispatch_key.assert_not_called()
                else:
                    self.assertEqual(popup.screen.dispatch_key.call_args.args[:3],
                                     (popup.frame, "post_click_key", 4))
                transition.screen.dispatch_key.assert_not_called()
                prep.screen.dispatch_key.assert_called_once_with(prep.frame, "post_click_key", 4)
                self.assertIn('装备或英雄背包已满', log.call_args_list[0].args[0])
