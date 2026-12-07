import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent"))
from labyrinth_shop_action import Frame, LabyrinthShop
from weak_net import ActionOutcome, FrameSession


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
        shop = LabyrinthShop()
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
        controller = shop.context.tasker.controller

        def sequence(*args):
            for f in (dialog, transit, origin, overlay, map_open, landed):
                controller.post_swipe.assert_not_called()
                yield f
            controller.post_swipe.assert_called_once_with(110, 125, 110, 125, 1000)
            yield merchant

        with patch('labyrinth_shop_action.frames', side_effect=sequence), patch.object(shop, 'shop') as visit:
            shop.explore()
        controller.post_click.assert_called_once_with(110, 125)
        for f in (transit, origin, overlay, map_open, landed):
            f.teleport_title.assert_not_called()
        self.assertNotIn(call('Find_LabMoraleSmiley'), transit.box.call_args_list)
        self.assertEqual(landed.box.call_args_list.count(call('Find_LabMoraleSmiley')), 1)
        visit.assert_called_once_with(merchant)

    def test_purchase_confirm_requires_gold_and_exact_footer_price_without_unrelated_popups(self):
        shop = LabyrinthShop()
        for gold, footer, warning, allowed in (
            (True, '1,200', False, True), (False, '1,200', False, False),
            (True, '12,000', False, False), (True, '1,200', True, False),
        ):
            with self.subTest(gold=gold, footer=footer, warning=warning):
                f = Mock()
                confirm = (950, 730, 200, 60)
                f.dialog_confirm.return_value = confirm
                f.box.side_effect = lambda node, *args: {
                    'Find_LabRowGold': gold, 'OCR_LabPurchaseWarning': warning,
                }[node]
                f.words_with_boxes.return_value = [('目标商品', (780, 480, 192, 40)),
                                                   ('1,200', (780, 540, 120, 40)),
                                                   (footer, (990, 744, 130, 36))]
                self.assertEqual(shop._purchase_confirm(f, '目标商品', 1200), confirm if allowed else None)
                f.teleport_title.assert_not_called()
                f.pause_title.assert_not_called()
                f.visible.assert_not_called()

    def test_purchase_reconciles_exact_debit_and_sold_row_without_replaying(self):
        for after, sold, warning, success in (
            (800, True, False, True), (801, True, False, False),
            (800, False, False, False), (800, True, True, False),
        ):
            with self.subTest(after=after, sold=sold, warning=warning):
                shop = LabyrinthShop()
                shop.context = Mock()
                shop.pending = shop.blocked = None
                shop.count = 0
                first, dialog, result = Mock(), Mock(), Mock()
                first.box.return_value = None
                first.dispatch_box.return_value = ActionOutcome.DISPATCHED
                dialog.dispatch_box.return_value = ActionOutcome.UNCERTAIN
                result.box.return_value = warning
                result.buy_title.return_value = None
                result.balance.return_value = after
                button = (1740, 730, 80, 40)
                result.boxes.return_value = [button]
                result.white.return_value = not sold
                result.words.return_value = ['10/10']
                with patch('labyrinth_shop_action.frames', side_effect=([dialog], [result])), patch.object(
                    shop, '_purchase_confirm', return_value=button
                ), patch.object(shop, '_handle_network_popup') as recover:
                    fresh = shop.purchase(first, button, '目标商品', 200, 1000)
                self.assertIs(fresh, result if success else None)
                self.assertEqual(shop.count, int(success))
                self.assertEqual(shop.pending is None, success)
                dialog.dispatch_box.assert_called_once()
                result.dispatch_box.assert_not_called()
                recover.assert_not_called()
                if sold:
                    result.words.assert_not_called()
