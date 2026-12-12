import sys
import time
import unittest
from itertools import product
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import ANY, Mock, call, patch

import cv2
import jsonc
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agent.core.agent_common import _ControllerActionFailed, _find_box
from agent.core.weak_net import ActionOutcome, Frame, FrameSession, RecoveryResult, RecoveryStatus
from agent.domains.secret_shop import runner
from agent.domains.secret_shop.config import (
    _BUY_CONFIRM, _REFRESH, _REFRESH_CONFIRM, _REFRESH_DETAILS, _REFRESH_DETAIL_NODES,
    _GoldShortage, _Run, _ShopStop, _refresh_detail_nodes, _targets_from_options,
)
from agent.domains.secret_shop.shelf import _buy_panel, _shelf


def hit(box=None, *matches):
    return SimpleNamespace(hit=True, box=box, filtered_results=matches, best_result=matches[0] if matches else None)


def text(value):
    return SimpleNamespace(text=value, box=(0, 0, 30, 18))


class SecretShopTests(unittest.TestCase):
    def setUp(self):
        self.context = Mock()
        self.context.tasker.stopping = False
        self.context.get_node_data.return_value = {}
        self.screen = Mock(context=self.context)
        self.screen.clock.return_value = 0.0
        self.screen.take_home.return_value = False
        self.screen.paused = 0.0
        self.screen.visible.return_value = False
        self.screen.find_box.side_effect = lambda frame, node: _find_box(self.context, node, frame.image)
        self.screen.dispatch_box.return_value = ActionOutcome.DISPATCHED
        self.core = runner.SecretShopRunner()
        self.core._shop_button = Mock(return_value=(100, 900, 120, 50))
        self.state = _Run(("covenant", "mystic"))
        self.clear = self.frame(0)
        self.confirm = self.frame(1)
        self.sold = self.frame(2)
        self.times = dict.fromkeys(runner._STAGES, 0.0)

    @staticmethod
    def frame(value):
        return Frame(np.full((1080, 1920, 3), value, dtype=np.uint8), 0.0, 0)

    def purchase_recognition(self, node, image, *args, friendship=False):
        value = image[0, 0, 0]
        target = "Find_ShopFriendship" if friendship else "Find_ShopCovenant"
        if node == target and value == 0:
            self.assertEqual(image.shape, (1015, 185, 3))
            return hit((35, 115, 112, 86) if friendship else (28, 200, 120, 114))
        if node == _BUY_CONFIRM and value == 1:
            return hit((1130, 740, 100, 35))
        if node == "OCR_ShopBuyDetails" and value == 1:
            name, price = ("友情点数", "18,000") if friendship else ("圣约书签", "184,000")
            return hit(None, text(name), text(price))
        return SimpleNamespace(hit=False)

    def test_scan_buy_verifies_same_frame_details_and_receipt(self):
        self.context.run_recognition.side_effect = self.purchase_recognition
        self.core._frames = Mock(side_effect=(iter([self.confirm]), iter([self.sold])))
        self.state.gold = 1000000
        self.core._gold = Mock()
        frame = self.core._scan(self.screen, self.state, self.clear, self.times)
        self.assertEqual(self.state.gold, 816000)
        self.core._gold.assert_not_called()
        self.assertIs(frame, self.sold)
        self.assertEqual(self.screen.dispatch_box.call_args_list, [
            call(self.clear, (1698, 337, 0, 0), reverify=ANY),
            call(self.confirm, (1130, 740, 100, 35), reverify=ANY),
        ])
        self.assertEqual(self.state.purchases, {"covenant": 1, "mystic": 0, "friendship": 0})
        self.assertFalse(self.state.pending)

    def test_friendship_purchase_debits_exact_balance_after_receipt(self):
        self.context.run_recognition.side_effect = lambda *args: self.purchase_recognition(*args, friendship=True)
        self.core._frames = Mock(side_effect=(iter([self.confirm]), iter([self.sold])))
        self.state.targets = ("friendship",)
        self.state.gold = 18_000
        self.core._gold = Mock()
        frame = self.core._scan(self.screen, self.state, self.clear, self.times)
        self.assertIs(frame, self.sold)
        self.assertEqual(self.state.gold, 0)
        self.assertEqual(self.state.purchases["friendship"], 1)
        self.assertIsNone(self.state.pending)
        self.core._gold.assert_not_called()
        self.assertEqual(self.screen.dispatch_box.call_args_list, [
            call(self.clear, (1701, 238, 0, 0), reverify=ANY),
            call(self.confirm, (1130, 740, 100, 35), reverify=ANY),
        ])
        self.assertEqual(
            [c.args for c in self.context.run_recognition.call_args_list if c.args[0] == "OCR_ShopBuyDetails"],
            [("OCR_ShopBuyDetails", self.confirm.image)],
        )

    def test_gold_icon_roi_includes_template_padding_and_clips_to_image(self):
        for image, price_box, expected in (
            (object(), (967, 500, 80, 26), [877, 476, 106, 74]),
            (SimpleNamespace(shape=(540, 975, 3)), (967, 500, 80, 26), [877, 476, 98, 64]),
            (self.clear.image, (20, 10, 80, 26), [0, 0, 36, 60]),
        ):
            with self.subTest(price_box=price_box, expected=expected):
                self.context.run_recognition.reset_mock()
                self.context.run_recognition.side_effect = [None, hit()]
                self.assertTrue(self.core._has_gold_icon(self.context, image, price_box))
                self.assertEqual(self.context.run_recognition.call_args_list, [
                    call(node, image, {node: {"recognition": {"param": {"roi": expected}}}})
                    for node in ("Find_ShopGoldIcon", "Find_LabRowGold")
                ])
        self.context.run_recognition.reset_mock()
        self.assertFalse(self.core._has_gold_icon(self.context, self.clear.image, (2050, 500, 80, 26)))
        self.context.run_recognition.assert_not_called()

    def test_scan_retries_two_deferred_purchase_confirmations(self):
        for repeated in (False, True):
            with self.subTest(repeated=repeated):
                state = _Run(("covenant",), gold=1_000_000)
                self.context.run_recognition.side_effect = self.purchase_recognition
                sent = ActionOutcome.DISPATCHED
                self.screen.dispatch_box.reset_mock()
                self.screen.dispatch_box.side_effect = [
                    sent, ActionOutcome.DEFERRED,
                    sent, ActionOutcome.DEFERRED,
                    sent, ActionOutcome.DEFERRED if repeated else sent,
                ]
                self.core._ready = Mock(return_value=self.clear)
                self.core._frames = Mock(side_effect=(
                    iter([self.confirm]), iter([self.confirm]), iter([self.confirm]), iter([self.sold]),
                ))
                if repeated:
                    with self.assertRaisesRegex(_ShopStop, "购买确认弹窗连续复核失败，已停止购买"):
                        self.core._scan(self.screen, state, self.clear, self.times)
                else:
                    self.assertIs(self.core._scan(self.screen, state, self.clear, self.times), self.sold)
                self.assertEqual(self.screen.dispatch_box.call_count, 6)
                self.assertEqual(self.core._ready.call_count, 2)
                self.core._ready.assert_called_with(self.screen, state, enter=False, cancel_residual=True, timeout=3.0)
                self.assertIsNone(state.pending)
                self.assertEqual(state.purchases["covenant"], 0 if repeated else 1)

    def test_targets_filters_left_shifted_toast_icon(self):
        def recognize(node, image, *args):
            if node == "Find_ShopCovenant":
                return hit(None, SimpleNamespace(box=(11, 49, 120, 114)), SimpleNamespace(box=(28, 757, 120, 114)))
            if node == "Find_ShopMystic":
                return hit(None, SimpleNamespace(box=(19, 49, 112, 112)), SimpleNamespace(box=(35, 863, 112, 112)))
            return SimpleNamespace(hit=False)

        self.context.run_recognition.side_effect = recognize
        targets = self.core._targets(self.context, self.clear.image, ("covenant", "mystic"))
        self.assertEqual(targets, {("covenant", 864): 898, ("mystic", 969): 901})

    def test_same_frame_match_checks_sold_row_before_click(self):
        def recognize(node, image, *args):
            if node == "OCR_ShopRowStatus":
                self.assertEqual(image.shape, (110, 420, 3))
                return hit()
            return self.purchase_recognition(node, image, *args)

        self.context.run_recognition.side_effect = recognize
        self.core._scan(self.screen, self.state, self.clear, self.times, bottom=True)
        self.screen.dispatch_box.assert_not_called()
        self.assertEqual([call.args[0] for call in self.context.run_recognition.call_args_list],
                         ["Find_ShopCovenant", "Find_ShopMystic", "OCR_ShopRowStatus"])

    def test_mystic_only_overrides_normal_purchase_switches(self):
        self.context.get_node_data.side_effect = {
            "SecretShopPurchaseModeConfig": {"attach": {"mystic_only": True}},
        }.get
        kinds = _targets_from_options(self.context, {"buy_mystic": False})
        self.context.run_recognition.return_value = SimpleNamespace(hit=False)
        self.core._targets(self.context, self.clear.image, kinds)
        self.assertEqual(kinds, ("mystic",))
        self.assertEqual(self.context.run_recognition.call_args.args[0], "Find_ShopMystic")
        self.assertEqual(self.context.run_recognition.call_count, 1)

    def test_purchase_checkbox_combinations(self):
        interface = Path(__file__).resolve().parents[1] / "assets" / "interface.json"
        options = jsonc.loads(interface.read_text(encoding="utf-8"))["option"]
        purchase = options["购买商品"]
        self.assertEqual(purchase["type"], "checkbox")
        self.assertEqual(purchase["default_case"], ["圣约书签", "神秘奖牌", "友情点数"])
        self.assertEqual(options["85级红装是否停止"]["default_case"], "No")
        cases = {case["name"]: case["pipeline_override"] for case in purchase["cases"]}
        self.assertEqual(len({node for override in cases.values() for node in override}), 3)
        for selected in product((False, True), repeat=3):
            with self.subTest(selected=selected):
                nodes = dict(options["秘密商店刷新次数"]["pipeline_override"])
                for enabled, name in zip(selected, purchase["default_case"]):
                    if enabled:
                        nodes.update(cases[name])
                self.context.get_node_data.side_effect = nodes.get
                expected = tuple(kind for enabled, kind in zip(selected, ("covenant", "mystic", "friendship"))
                                 if enabled)
                self.assertEqual(_targets_from_options(self.context, {}), expected)
                if not expected:
                    with patch.object(runner, "FrameSession") as session, patch("builtins.print") as log:
                        self.assertTrue(self.core.run(self.context, SimpleNamespace(custom_action_param={
                            "max_refresh": 10,
                        })))
                    session.assert_not_called()
                    log.assert_called_once_with("[SecretShop] 未选择购买商品，已结束秘密商店任务")

    def test_purchase_options_preserve_legacy_defaults_and_switches(self):
        self.assertEqual(_targets_from_options(self.context, {}), ("covenant", "mystic"))
        self.assertEqual(_targets_from_options(self.context, {"buy_covenant": False}), ("mystic",))
        self.assertEqual(_targets_from_options(self.context, {
            "buy_covenant": False, "buy_mystic": False, "buy_friendship": True,
        }), ("friendship",))

    def test_insufficient_gold_stops_scan_and_row_recheck(self):
        self.context.run_recognition.side_effect = self.purchase_recognition
        self.state.gold = 108_549
        with self.assertRaisesRegex(_GoldShortage, "金币不足.*108,549.*184,000"):
            self.core._scan(self.screen, self.state, self.clear, self.times)
        with self.assertRaises(_GoldShortage):
            self.core._buy_row(self.screen, self.state, self.clear, "covenant", 307)
        self.screen.dispatch_box.assert_not_called()

    def test_friendship_purchase_blocks_one_gold_below_price(self):
        self.context.run_recognition.side_effect = lambda *args: self.purchase_recognition(*args, friendship=True)
        self.state.targets = ("friendship",)
        self.state.gold = 17_999
        with self.assertRaisesRegex(_GoldShortage, "17,999.*友情点数.*18,000"):
            self.core._scan(self.screen, self.state, self.clear, self.times)
        self.assertEqual(self.state.gold, 17_999)
        self.assertIsNone(self.state.pending)
        self.screen.dispatch_box.assert_not_called()

    def test_next_confirm_frame_skips_gold_shortage_ocr(self):
        self.core._frames = Mock(return_value=iter([self.clear, self.confirm]))
        self.context.run_recognition.side_effect = self.purchase_recognition
        frame, _, _ = self.core._dialog(self.screen, self.state, self.clear, (1685, 335), "covenant")
        self.assertIs(frame, self.confirm)
        self.assertNotIn("OCR_ShopGoldShortage",
                         [c.args[0] for c in self.context.run_recognition.call_args_list])
        self.screen.dispatch_box.assert_called_once()

    def test_retry_entry_rechecks_latest_row_after_full_window(self):
        fresh = Frame(self.clear.image, 10.1, 0)
        def frames(*args, **kwargs):
            self.screen.clock.return_value = 10.1
            yield self.clear
        self.core._frames = Mock(side_effect=(frames(), iter([self.clear]), iter([fresh]), iter([self.confirm])))
        self.core._buy_row = Mock(return_value=(1700, 340))
        self.context.run_recognition.side_effect = self.purchase_recognition
        frame, _, _ = self.core._dialog(self.screen, self.state, self.clear, (1685, 335), "covenant")
        self.assertIs(frame, self.confirm)
        self.core._buy_row.assert_called_once_with(self.screen, self.state, fresh, "covenant",
                                                   335 - self.state.offset_y)
        self.assertEqual(self.screen.dispatch_box.call_args_list, [
            call(self.clear, (1685, 335, 0, 0), reverify=ANY),
            call(fresh, (1700, 340, 0, 0), reverify=ANY),
        ])

    def test_confirm_arriving_during_final_shortage_ocr_prevents_retry(self):
        self.core._frames = Mock(side_effect=(iter([self.clear]), iter([self.clear]), iter([self.confirm])))
        def recognize(node, image):
            if node == "OCR_ShopGoldShortage":
                self.screen.clock.return_value = 11
            return self.purchase_recognition(node, image)
        self.context.run_recognition.side_effect = recognize
        frame, _, _ = self.core._dialog(self.screen, self.state, self.clear, (1685, 335), "covenant")
        self.assertIs(frame, self.confirm)
        self.screen.dispatch_box.assert_called_once()

    def test_recover_skips_network_ocr_on_clear_shop(self):
        self.screen.find_box.side_effect = None
        self.screen.find_box.return_value = None
        self.assertEqual(self.core._recover(self.screen, self.state, self.clear), (None, False))
        self.screen.recover.assert_not_called()
        self.core._shop_button.return_value = None
        self.screen.recover.return_value = False
        self.state.net = Mock()
        self.core._recover(self.screen, self.state, self.clear)
        self.screen.recover.assert_called_once_with(self.clear, self.state.net.check_or_raise, force=True, blocked=False,
                                                        expected_node=_REFRESH)

    def test_gold_shortage_toast_stops_without_retry(self):
        self.core._frames = Mock(side_effect=lambda *a, **kw: iter([self.clear]))
        self.context.run_recognition.side_effect = lambda node, image: (
            hit() if node == "OCR_ShopGoldShortage" else SimpleNamespace(hit=False)
        )
        with self.assertRaisesRegex(_ShopStop, "金币不足"):
            self.core._dialog(self.screen, self.state, self.clear, (1685, 335), "covenant")
        self.screen.dispatch_box.assert_called_once_with(self.clear, (1685, 335, 0, 0), reverify=ANY)

    def test_confirmation_with_wrong_price_or_item_is_never_clicked(self):
        self.core._frames = Mock(side_effect=lambda *args, **kwargs: iter([self.confirm]))
        self.core._recover = Mock(return_value=(None, False))
        for name, price in (("圣约书签", "280,000"), ("神秘奖牌", "184,000")):
            with self.subTest(name=name, price=price):
                def recognize(node, image):
                    if node == "OCR_ShopBuyDetails":
                        return hit(None, text(name), text(price))
                    return self.purchase_recognition(node, image)

                self.context.run_recognition.side_effect = recognize
                with self.assertRaisesRegex(_ShopStop, "确认弹窗"):
                    self.core._dialog(self.screen, self.state, self.clear, (1685, 335), "covenant")
        self.assertEqual(self.screen.dispatch_box.call_args_list, [
            call(self.clear, (1685, 335, 0, 0), reverify=ANY),
        ] * 2)

    def test_purchase_dispatch_uses_new_button_only_when_frame_is_stale(self):
        for scenario in ("fast", "slow", "gone", "paid_overlay"):
            with self.subTest(scenario=scenario):
                now = 0.0
                controller = self.context.tasker.controller
                controller.reset_mock()
                controller.post_screencap.return_value.wait.return_value.get.side_effect = (
                    self.confirm.image, self.sold.image,
                )
                screen = FrameSession(self.context, _ControllerActionFailed, clock=lambda: now)
                original = screen.capture()

                def recognize(node, image, *args):
                    nonlocal now
                    if node == _REFRESH_DETAILS and scenario == "paid_overlay":
                        return hit((750, 445, 420, 70))
                    if scenario == "gone":
                        return SimpleNamespace(hit=False)
                    if node == _BUY_CONFIRM:
                        return hit((1180, 750, 100, 40))
                    if node == "OCR_ShopBuyDetails":
                        now += 1.0
                        return hit(None, text("圣约书签"), text("金币"), text("184,000"))
                    return SimpleNamespace(hit=False)

                state = _Run(("covenant",))
                self.context.run_recognition.reset_mock()
                self.context.run_recognition.side_effect = recognize
                now = 0.8 if scenario == "fast" else 0.81
                args = (screen, state, original, (1130, 740, 100, 40), "圣约书签", "covenant")
                if scenario in ("fast", "slow"):
                    self.core._send_confirm(*args)
                    self.assertEqual(state.pending.price, 184_000)
                    if scenario == "fast":
                        controller.post_click.assert_called_once_with(1180, 760)
                        self.context.run_recognition.assert_not_called()
                    else:
                        controller.post_click.assert_called_once_with(1230, 770)
                else:
                    self.assertIs(self.core._send_confirm(*args), ActionOutcome.DEFERRED)
                    self.assertIsNone(state.pending)
                    controller.post_click.assert_not_called()
                self.assertEqual(controller.post_screencap.call_count, 1 if scenario == "fast" else 2)

    def test_refresh_entry_rechecks_current_button_instead_of_cached_position(self):
        now = 0.0
        controller = self.context.tasker.controller
        controller.post_screencap.return_value.wait.return_value.get.side_effect = (
            self.clear.image, self.sold.image,
        )
        screen = FrameSession(self.context, _ControllerActionFailed, clock=lambda: now)
        original = screen.capture()
        self.context.run_recognition.side_effect = lambda *args: SimpleNamespace(hit=False)
        self.state.button_box = (0, 0, 10, 10)
        self.state.stones = 100
        self.core._shop_button.return_value = (15, 10, 10, 10)
        now = 1.0
        with patch.object(self.core, "_stones", return_value=100), \
                patch.object(self.core, "_frames", return_value=iter([self.confirm])), \
                patch.object(self.core, "_recover", return_value=(None, False)):
            with self.assertRaisesRegex(_ShopStop, "确认弹窗"):
                self.core._dialog(screen, self.state, original, (5, 5), None)
        controller.post_click.assert_called_once_with(20, 15)
        self.assertIsNone(self.state.pending)

    def test_refresh_prompt_keeps_configured_composite_when_overridden(self):
        node = {"type": "Or", "param": {"any_of": list(_REFRESH_DETAIL_NODES)}}
        self.context.get_node_data.return_value = {"recognition": node}
        self.assertEqual(_refresh_detail_nodes(self.context), _REFRESH_DETAIL_NODES)
        node["param"]["any_of"].reverse()
        self.assertEqual(_refresh_detail_nodes(self.context), (_REFRESH_DETAILS,))

    def test_stale_refresh_confirmation_requires_three_skystones(self):
        for cost, button_cost in ((3, None), (30, 3), (None, 3), (None, 30), (None, None)):
            with self.subTest(cost=cost, button_cost=button_cost):
                now = 0.0
                controller = self.context.tasker.controller
                controller.reset_mock()
                controller.post_screencap.return_value.wait.return_value.get.side_effect = (
                    self.confirm.image, self.sold.image,
                )
                screen = FrameSession(self.context, _ControllerActionFailed, clock=lambda: now)
                original = screen.capture()
                state = _Run(("covenant",), stones=100)

                def recognize(node, image, override=None):
                    if node == _REFRESH_CONFIRM:
                        return hit((1180, 650, 100, 40))
                    if node == "OCR_ShopRefreshDetails":
                        return hit()
                    if node == _REFRESH:
                        return hit((119, 957, 362, 70))
                    if node == "OCR_ShopRefreshDetailsWide":
                        roi = override[node]["recognition"]["param"]["roi"]
                        if roi == [164, 961, 108, 62]:
                            return hit(None, text(str(button_cost))) if button_cost is not None else None
                        amounts = (text(str(cost)),) if cost is not None else ()
                        return hit(None, text("要消耗天空石立即更新吗？"), *amounts)
                    return SimpleNamespace(hit=False)

                self.context.run_recognition.side_effect = recognize
                now = 1.0
                args = (screen, state, original, (1100, 650, 100, 40), "刷新")
                if cost == 3 or (cost is None and button_cost == 3):
                    self.core._send_confirm(*args)
                    self.assertEqual(state.pending.price, 3)
                    controller.post_click.assert_called_once_with(1230, 670)
                else:
                    self.assertIs(self.core._send_confirm(*args), ActionOutcome.DEFERRED)
                    self.assertIsNone(state.pending)
                    controller.post_click.assert_not_called()
                self.assertEqual((state.stones, state.refreshes), (100, 0))

    def test_purchase_recovery_uses_current_row_and_one_balance_read(self):
        for sold, gold, rows, verdict in (
            (True, 816000, [710], "EXECUTED"), (False, 816000, [], "EXECUTED"),
            (False, 1000000, [710], "NOT_EXECUTED"), (False, None, [710], "NOT_EXECUTED"),
            (None, 1000000, [710], "UNRESOLVED"), (False, 999999, [710], "UNRESOLVED"), (False, 1000000, [], "UNRESOLVED"),
        ):
            with self.subTest(sold=sold, gold=gold, rows=rows):
                state = _Run(("covenant",), gold=1000000)
                self.screen.reset_mock()
                self.core._dialog = Mock(return_value=(self.confirm, (1100, 740, 100, 35), False))
                self.core._frames = Mock(return_value=iter([]))
                self.core._recover = Mock(return_value=(self.clear, True))
                self.core._scroll = Mock(return_value=self.sold)
                self.core._targets = Mock(return_value={("covenant", y): 898 for y in rows})
                self.core._sold = Mock(return_value=sold)
                self.core._gold = Mock(return_value=gold)
                args = (self.screen, state, self.clear, "covenant", 898, 305)
                if verdict == "UNRESOLVED":
                    with self.assertRaises(_ShopStop):
                        self.core._buy(*args, bottom=True)
                    self.assertEqual(state.pending.resolution, verdict)
                else:
                    self.assertIs(self.core._buy(*args, bottom=True), self.sold)
                    self.assertIsNone(state.pending)
                self.assertIn("裁决=" + verdict, state.last_verdict)
                self.assertEqual(state.purchases["covenant"], int(verdict == "EXECUTED"))
                self.core._gold.assert_called_once()
                self.core._scroll.assert_called_once_with(self.screen, state, self.clear, to_bottom=True)
                self.core._targets.assert_called_once_with(self.context, self.sold.image, ("covenant",))
                if rows:
                    self.core._sold.assert_called_once_with(self.context, self.sold.image, 710, reconcile=True)
                self.screen.dispatch_box.assert_called_once()

    def test_red_equipment_prefilter_checks_price_only(self):
        image = self.clear.image.copy()
        cv2.rectangle(image, (824, 220), (948, 346), (10, 10, 240), thickness=7)
        for price, expected, nodes in (
            ("1,400,000", True, ["OCR_ShopEquipRedPrice", "OCR_ShopRowStatus"]),
            ("940,000", False, ["OCR_ShopEquipRedPrice"]),
            ("29,000", False, ["OCR_ShopEquipRedPrice"]),
        ):
            with self.subTest(price=price):
                self.context.run_recognition.reset_mock()
                self.context.run_recognition.side_effect = (
                    lambda node, crop, p=price: hit(None, text(p)) if node == "OCR_ShopEquipRedPrice" else SimpleNamespace(hit=False)
                )
                self.assertEqual(self.core._red(self.context, image), expected)
                self.assertEqual([call.args[0] for call in self.context.run_recognition.call_args_list], nodes)
        self.context.run_recognition.reset_mock()
        self.assertFalse(self.core._red(self.context, self.clear.image))
        self.context.run_recognition.assert_not_called()

    def test_red_equipment_skips_sold_out_row(self):
        image = self.clear.image.copy()
        cv2.rectangle(image, (824, 680), (948, 806), (10, 10, 240), thickness=7)
        self.context.run_recognition.side_effect = (
            lambda node, crop: hit(None, text("1,400,000")) if node == "OCR_ShopEquipRedPrice" else hit(None, text("0/1"))
        )
        self.assertFalse(self.core._red(self.context, image))
        self.assertEqual([call.args[0] for call in self.context.run_recognition.call_args_list],
                         ["OCR_ShopEquipRedPrice", "OCR_ShopRowStatus"])

    def test_red_equipment_skips_bottom_clipped_row(self):
        image = self.clear.image.copy()
        # 模拟上屏最底部半露红装：价格可见但下方 0/1 购买按钮超出屏幕底边。
        cv2.rectangle(image, (835, 975), (960, 1035), (10, 10, 240), thickness=6)
        self.context.run_recognition.side_effect = (
            lambda node, crop: hit(None, SimpleNamespace(text="1,400,000", box=(279, 45, 148, 38)))
        )
        self.assertFalse(self.core._red(self.context, image))
        self.assertEqual([call.args[0] for call in self.context.run_recognition.call_args_list],
                         ["OCR_ShopEquipRedPrice"])

    def test_red_equipment_detects_broken_frame_and_red_label(self):
        broken = self.clear.image.copy()
        # 模拟左上角被等级数字、右下角被套装图标截断的碎红边（单段宽/高均 < 65）。
        cv2.line(broken, (885, 224), (940, 224), (10, 10, 230), thickness=4)
        cv2.line(broken, (840, 280), (840, 338), (10, 10, 230), thickness=4)
        label_only = self.clear.image.copy()
        # 模拟图标暗红漏出阈值，仅右侧品质标签“装备”为红色。
        cv2.rectangle(label_only, (1040, 235), (1095, 258), (15, 15, 235), thickness=-1)
        for name, image in (("broken_frame", broken), ("red_label", label_only)):
            with self.subTest(case=name):
                self.context.run_recognition.reset_mock()
                self.context.run_recognition.side_effect = (
                    lambda node, crop: hit(None, text("1,400,000")) if node == "OCR_ShopEquipRedPrice" else SimpleNamespace(hit=False)
                )
                self.assertTrue(self.core._red(self.context, image))
                self.assertEqual([call.args[0] for call in self.context.run_recognition.call_args_list],
                                 ["OCR_ShopEquipRedPrice", "OCR_ShopRowStatus"])

    def test_red_equipment_excludes_mystic_row_without_affecting_adjacent_row(self):
        image = self.clear.image.copy()
        # 上方神秘奖牌行（cy≈283）与相邻下方 85 红装行（cy≈493，间距 210px）同屏。
        cv2.rectangle(image, (845, 227), (957, 339), (10, 10, 240), thickness=-1)
        self.context.run_recognition.reset_mock()
        self.assertFalse(self.core._red(self.context, image, exclude_ys=(283,)))
        self.context.run_recognition.assert_not_called()

        cv2.rectangle(image, (835, 430), (965, 556), (10, 10, 240), thickness=6)
        self.context.run_recognition.reset_mock()
        self.context.run_recognition.side_effect = (
            lambda node, crop: hit(None, text("1,400,000")) if node == "OCR_ShopEquipRedPrice" else SimpleNamespace(hit=False)
        )
        self.assertTrue(self.core._red(self.context, image, exclude_ys=(283,)))
        self.assertEqual(self.context.run_recognition.call_count, 2)

    def test_bottom_retries_swallowed_swipe_and_uses_fresh_frame(self):
        still, moving, bottom = self.frame(0), self.frame(10), self.frame(35)
        self.context.run_recognition.return_value = SimpleNamespace(hit=False)
        self.core._frames = Mock(side_effect=(iter([self.clear, still]), iter([moving, bottom, bottom, bottom])))
        self.screen.clock.side_effect = (0.0, 0.21, 0.22)
        with patch.object(time, "sleep") as sleep:
            self.assertIs(self.core._scroll(self.screen, self.state, self.clear, to_bottom=True), bottom)
        self.assertEqual([call.args[0] for call in self.screen.swipe.call_args_list], [self.clear, still])
        self.assertEqual(self.screen.swipe.call_args.args[1:], (1250, 880, 1250, 260, 280))
        sleep.assert_not_called()

    def test_scroll_waits_past_brief_rebound_apex_until_truly_settled(self):
        apex, rebound, settled = self.frame(25), self.frame(30), self.frame(40)
        self.context.run_recognition.return_value = SimpleNamespace(hit=False)
        self.core._frames = Mock(return_value=iter([apex, apex, rebound, settled, settled, settled]))
        self.screen.clock.return_value = 0.0
        result = self.core._scroll(self.screen, self.state, self.clear, to_bottom=True)
        self.assertIs(result, settled)

    def test_buy_row_relocates_unique_target_after_rebound_drift(self):
        self.core._targets = Mock(return_value={("mystic", 649): 901})
        self.core._sold = Mock(return_value=False)
        self.core._has_gold_icon = Mock(return_value=True)
        self.context.run_recognition.return_value = hit((10, 10, 80, 30), text("280,000"))
        target = self.core._buy_row(self.screen, self.state, self.clear, "mystic", 551)
        self.assertEqual(target, (901 + self.state.offset_x, 649 + self.state.offset_y))

    def test_buy_row_rejects_ambiguous_relocation_when_multiple_targets_exist(self):
        self.core._targets = Mock(return_value={("mystic", 400): 901, ("mystic", 649): 901})
        self.assertIsNone(self.core._buy_row(self.screen, self.state, self.clear, "mystic", 551))

    def test_buy_receipt_uses_relocated_cy_after_dialog_retry(self):
        fresh = Frame(self.clear.image, 10.1, 0)
        after_buy = Frame(self.clear.image, 11.0, 0)
        def first_window(*args, **kwargs):
            self.screen.clock.return_value = 10.1
            yield self.clear
        self.core._frames = Mock(side_effect=(first_window(), iter([self.clear]), iter([fresh]), iter([self.confirm])))
        self.core._frames_with_final_check = Mock(return_value=iter([after_buy]))
        self.core._buy_row = Mock(return_value=(901 + self.state.offset_x, 649 + self.state.offset_y))
        self.core._sold = Mock(return_value=True)
        self.core._present = Mock(return_value=True)
        self.context.run_recognition.side_effect = lambda node, image: (
            hit(None, text("神秘奖牌"), text("280,000")) if node == "OCR_ShopBuyDetails"
            else self.purchase_recognition(node, image)
        )
        self.core._buy(self.screen, self.state, self.clear, "mystic", 901, 551, bottom=True)
        self.core._sold.assert_called_once_with(self.context, after_buy.image, 649)

    def test_scroll_poll_extends_for_slow_capture_within_hard_limit(self):
        now = [0.0]
        screen = FrameSession(self.context, _ControllerActionFailed, clock=lambda: now[0])
        controller = self.context.tasker.controller

        def capture():
            now[0] += 0.65
            return SimpleNamespace(succeeded=True, get=lambda: self.clear.image)

        def sleep(delay):
            now[0] += delay

        controller.post_screencap.return_value.wait.side_effect = capture
        with patch.object(time, "sleep", side_effect=sleep) as pause:
            delivered = list(self.core._frames(screen, interval=0.03, slow_capture=True))
        self.assertEqual(len(delivered), 8)
        self.assertGreater(delivered[-1].captured_at, 2.5)
        self.assertLess(delivered[-1].captured_at, 6.0)
        self.assertGreaterEqual(now[0], 6.0)
        self.assertEqual(controller.post_screencap.call_count, 9)
        self.assertEqual(pause.call_args_list, [call(0.03)] * 8)

    def test_poll_raises_shop_stop_on_next_attempt(self):
        screen = FrameSession(self.context, _ControllerActionFailed, clock=lambda: 0.0)
        controller = self.context.tasker.controller
        job = controller.post_screencap.return_value.wait.return_value
        job.succeeded = True
        job.get.return_value = self.clear.image
        frames = self.core._frames(screen)
        self.assertIs(next(frames).image, self.clear.image)
        self.context.tasker.stopping = True
        with patch.object(time, "sleep") as pause:
            with self.assertRaisesRegex(_ShopStop, "^手动停止$"):
                next(frames)
        pause.assert_called_once_with(0.03)
        controller.post_screencap.assert_called_once_with()

    def test_skystone_ocr_ignores_numbers_separated_from_crystal(self):
        def recognize(node, image, *args):
            if node == "Find_ShopSkystoneIcon":
                return hit((1100, 32, 30, 24))
            self.assertEqual(image.shape, (37, 190, 3))
            return hit(None, SimpleNamespace(text="1,234", box=(8, 5, 50, 20)),
                       SimpleNamespace(text="59", box=(100, 5, 18, 20)))

        self.context.run_recognition.side_effect = recognize
        self.assertEqual(self.core._stones(self.context, self.clear.image), 1234)

    def test_shop_clear_populates_cache_and_skips_template_on_match(self):
        core = runner.SecretShopRunner()
        box = (100, 900, 120, 50)
        frame = self.frame(150)
        self.context.run_recognition.return_value = hit(box)

        self.assertTrue(core._shop_clear(self.screen, self.state, frame))
        self.assertEqual(self.state.button_box, box)
        self.assertEqual(self.state.button_light, 150)
        self.assertEqual(self.state.button_patch.shape, (8, 16))
        self.assertTrue(core._shop_clear(self.screen, self.state, frame))
        self.context.run_recognition.assert_called_once_with(_REFRESH, frame.image)

    def test_shop_clear_falls_back_for_dark_mask_and_different_bright_patch(self):
        core = runner.SecretShopRunner()
        box = (100, 900, 120, 50)
        clear, dark, different = self.frame(150), self.frame(100), self.frame(150)
        different.image[900:950, 100:160] = 250
        self.context.run_recognition.return_value = hit(box)
        self.assertTrue(core._shop_clear(self.screen, self.state, clear))

        self.context.run_recognition.reset_mock()
        self.context.run_recognition.side_effect = (hit(box), SimpleNamespace(hit=False))
        self.assertFalse(core._shop_clear(self.screen, self.state, dark))
        self.assertFalse(core._shop_clear(self.screen, self.state, different))
        self.assertEqual(self.context.run_recognition.call_count, 2)
        self.assertEqual(self.state.button_light, 150)

        moved_box = (300, 900, 120, 50)
        different.image[900:950, 300:420] = 180
        self.context.run_recognition.side_effect = None
        self.context.run_recognition.return_value = hit(moved_box)
        self.assertTrue(core._shop_clear(self.screen, self.state, different))
        self.assertEqual(self.state.button_box, moved_box)
        self.assertEqual(self.state.button_light, 180)
        self.assertTrue(np.all(self.state.button_patch == 180))

    def test_refresh_with_new_stable_shelf_reuses_button_and_deducts_cached_balance(self):
        core = runner.SecretShopRunner()
        self.state.stones = 100
        top, bottom, fresh = self.frame(150), self.frame(150), self.frame(150)
        fresh.image[80:1040, 810:1320] = 90
        self.context.run_recognition.return_value = hit((100, 900, 120, 50))
        self.assertTrue(core._shop_clear(self.screen, self.state, bottom))
        self.context.run_recognition.reset_mock()
        core._dialog = Mock(return_value=(self.confirm, (1100, 640, 100, 50), False))
        core._frames = Mock(return_value=iter([bottom, fresh, fresh]))
        core._stones = Mock()

        self.assertIs(core._refresh(self.screen, self.state, top, bottom), fresh)
        self.assertEqual((self.state.stones, self.state.refreshes), (97, 1))
        core._dialog.assert_called_once_with(self.screen, self.state, bottom, (160, 925), None)
        self.context.run_recognition.assert_not_called()
        self.screen.dispatch_box.assert_called_once()
        core._stones.assert_not_called()

    def test_refresh_receipt_checks_confirm_only_on_clear_frames(self):
        blank, fresh = self.frame(15), self.frame(30)
        self.core._frames = Mock(return_value=iter([self.confirm, fresh, blank, fresh, fresh]))
        self.core._shop_clear = Mock(side_effect=(False, True, True, True, True))
        self.screen.visible.side_effect = (True, False, False, False)

        frame, completed = self.core._refresh_receipt(
            self.screen, self.state, _shelf(self.clear.image), _shelf(self.sold.image), 100
        )
        self.assertIs(frame, fresh)
        self.assertTrue(completed)
        self.assertEqual(self.screen.visible.call_args_list, [
            call(fresh, _REFRESH_CONFIRM),
            call(blank, _REFRESH_CONFIRM),
            call(fresh, _REFRESH_CONFIRM),
            call(fresh, _REFRESH_CONFIRM),
        ])

    def test_refresh_receipt_waits_for_transition_and_bright_settle(self):
        old_top = _shelf(self.frame(48).image)
        old_bottom = _shelf(self.frame(38).image)
        tail_fade = self.frame(32)
        stale_shifted = self.frame(42)
        blank = self.frame(24)
        animating = self.frame(34)
        fresh = self.frame(54)
        self.core._frames = Mock(return_value=iter([
            tail_fade, stale_shifted, stale_shifted,
            blank, blank,
            animating,
            fresh, fresh,
        ]))
        self.core._stones = Mock()

        frame, completed = self.core._refresh_receipt(
            self.screen, self.state, old_top, old_bottom, 100
        )
        self.assertIs(frame, fresh)
        self.assertTrue(completed)
        self.core._stones.assert_not_called()

    def test_late_refresh_waits_for_goods_even_when_balance_has_dropped(self):
        old, blank, masked, fresh = (self.frame(v) for v in (48, 20, 38, 54))
        for frame in (blank, masked, fresh):
            frame.image[900:950, 100:220] = 48
        core = runner.SecretShopRunner()
        self.context.run_recognition.return_value = hit((100, 900, 120, 50))
        self.assertTrue(core._shop_clear(self.screen, self.state, old))
        core._frames = Mock(return_value=iter([blank, blank, masked, masked, fresh, fresh]))
        core._stones = Mock(return_value=97)
        shelf = _shelf(old.image)
        with patch.object(self.screen, "clock", side_effect=(0.0, 0.1, 2.0, 2.1, 4.2, 6.0, 6.2)):
            self.assertEqual(
                core._refresh_receipt(self.screen, self.state, shelf, shelf, 100, panel_light=_buy_panel(old.image)),
                (fresh, True),
            )
        self.assertEqual(core._frames.call_args.kwargs["timeout"], 10.0)
        core._stones.assert_not_called()

    def test_refresh_first_frame_is_dark_new_shelf_and_balance_ocr_is_throttled(self):
        old, fresh = self.frame(150), self.frame(150)
        fresh.image[80:1040, 810:1320] = 90
        observations = [Frame(fresh.image, t, 0) for t in (0.0, 1.4, 1.5, 1.6, 1.9, 2.0)]

        def frames():
            for frame in observations:
                self.screen.clock.return_value = frame.captured_at
                yield frame

        self.state.stones = 100
        self.core._dialog = Mock(return_value=(self.confirm, (1, 2, 3, 4), False))
        self.core._frames = Mock(return_value=frames())
        ocr_times = []

        def stones(context, image):
            ocr_times.append(self.screen.clock())
            return 100 if len(ocr_times) == 1 else 97

        self.core._stones = Mock(side_effect=stones)
        self.assertIs(self.core._refresh(self.screen, self.state, old, old), observations[-1])
        self.assertEqual(ocr_times, [1.5, 2.0])
        self.assertEqual((self.state.stones, self.state.refreshes), (97, 1))

    def test_buy_panel_uses_high_percentile_for_sparse_normal_shelf(self):
        old_img = self.frame(20).image
        old_img[120:980, 1620:1830] = 95
        fresh_img = self.frame(15).image
        # 仅保留 4 个正常亮态按钮区，模拟短价格与底部留黑导致的低均值正常货架。
        for y in (160, 360, 560, 760):
            fresh_img[y:y + 50, 1620:1830] = 94
        self.assertGreaterEqual(_buy_panel(fresh_img), _buy_panel(old_img) * 0.85)

    def test_refresh_receipt_falls_back_to_balance_on_dim_settled_clear_shelf(self):
        old = self.frame(100)
        dim_settled = self.frame(72)
        self.core._frames = Mock(return_value=iter([dim_settled, dim_settled]))
        self.core._recover = Mock(return_value=(None, False))
        self.core._stones = Mock(return_value=97)
        shelf = _shelf(old.image)

        frame, completed = self.core._refresh_receipt(
            self.screen, self.state, shelf, shelf, 100, panel_light=_buy_panel(old.image)
        )
        self.assertIs(frame, dim_settled)
        self.assertTrue(completed)
        self.core._stones.assert_called_once()

    def test_refresh_with_similar_shelves_uses_balance_after_clear_wait(self):
        self.core._frames = Mock(return_value=iter([self.sold, self.sold, self.sold]))
        self.core._stones = Mock(return_value=97)
        with patch.object(self.screen, "clock", side_effect=(0.0, 0.0, 1.0, 1.6)):
            frame, completed = self.core._refresh_receipt(
                self.screen, self.state, _shelf(self.clear.image), _shelf(self.sold.image), 100
            )
        self.assertIs(frame, self.sold)
        self.assertTrue(completed)
        self.core._stones.assert_called_once()

    def test_refresh_receipt_grants_grace_window_for_dim_loading_mask(self):
        dim = self.frame(12)
        fresh = self.frame(54)
        self.core._frames = Mock(side_effect=(iter([dim, dim]), iter([dim, fresh, fresh])))
        self.core._shop_clear = Mock(side_effect=(False, False, False, False, True, True))
        self.core._recover = Mock(return_value=(None, False))
        self.screen.visible.return_value = False
        self.screen.find_box = Mock(return_value=(110, 900, 100, 50))
        self.core._stones = Mock()

        frame, completed = self.core._refresh_receipt(
            self.screen, self.state, _shelf(self.frame(48).image), _shelf(self.frame(38).image), 100
        )
        self.assertIs(frame, fresh)
        self.assertTrue(completed)
        self.assertEqual(self.core._frames.call_count, 2)
        self.assertEqual(self.core._frames.call_args_list[1].kwargs["timeout"], 15.0)
        self.core._recover.assert_called_once_with(self.screen, self.state, dim)
        self.core._stones.assert_not_called()

    def test_refresh_receipt_skips_grace_window_when_not_loading_mask(self):
        from agent.core.weak_net import PendingOperation

        other = self.frame(12)
        self.state.pending = PendingOperation("秘密商店刷新", "刷新", "天空石", 1, 3, 100)
        self.core._frames = Mock(return_value=iter([other]))
        self.core._shop_clear = Mock(return_value=False)
        self.core._recover = Mock(return_value=(None, False))
        self.screen.visible.return_value = False
        self.screen.find_box = Mock(return_value=None)

        with self.assertRaises(_ShopStop):
            self.core._refresh_receipt(
                self.screen, self.state, _shelf(self.clear.image), _shelf(self.sold.image), 100
            )
        self.assertEqual(self.core._frames.call_count, 1)
        self.core._recover.assert_called_once_with(self.screen, self.state, other)

    def test_disconnect_reconciles_paid_refresh_before_any_retry(self):
        old = self.frame(150)
        for value in (150, 90):
            with self.subTest(value=value):
                recovered, settled = self.frame(150), self.frame(150)
                recovered.image[80:1040, 810:1320] = settled.image[80:1040, 810:1320] = value
                self.state.stones, self.state.refreshes = 100, 0
                self.screen.reset_mock()
                self.core._dialog = Mock(return_value=(self.confirm, (1100, 640, 100, 50), False))
                self.core._frames = Mock(side_effect=(iter([]), iter([settled])))
                self.core._recover = Mock(return_value=(recovered, False))
                self.core._stones = Mock(return_value=97)
                self.assertIs(self.core._refresh(self.screen, self.state, old, old), settled)
                self.assertEqual((self.state.stones, self.state.refreshes), (97, 1))
                self.core._stones.assert_called_once()
                self.screen.dispatch_box.assert_called_once()

    def test_refresh_retries_once_per_negative_verdict(self):
        for mode in ("deferred", "title", "banner"):
            with self.subTest(mode=mode):
                state = _Run((), stones=100)
                operations = []
                def dispatch(*args, **kwargs):
                    operations.append(state.pending)
                    if mode == "deferred" and len(operations) == 1:
                        return ActionOutcome.DEFERRED
                    return ActionOutcome.DISPATCHED
                self.screen.dispatch_box.side_effect = dispatch
                self.screen.clock.return_value = self.screen.paused = 0
                self.core._dialog = Mock(return_value=(self.confirm, (1100, 640, 100, 50), False))
                self.core._ready = Mock(return_value=self.sold)
                self.core._gold = Mock(return_value=1000000)
                def recover(*args):
                    status = RecoveryStatus.RETURNED_HOME if mode == "title" else RecoveryStatus.RECOVERED_IN_PLACE
                    state.net.budget.on_episode(RecoveryResult(status, True, mode, 1.0), 0.0)
                    if mode == "title":
                        return self.clear, True
                    return self.sold, False
                self.core._recover = Mock(side_effect=recover)
                def observe():
                    if mode == "title":
                        yield self.clear
                    else:
                        self.screen.clock.return_value = 15
                        self.screen.paused = 6
                        yield self.sold
                        self.assertEqual(len(operations), 1)
                        self.assertIs(state.pending, operations[0])
                        self.screen.clock.return_value = 16
                        yield Frame(self.sold.image, 16, 0)
                fresh = self.frame(32)
                paid = iter([self.sold, fresh, fresh])
                streams = [paid] if mode == "deferred" else [iter([]), observe(), paid]
                self.core._frames = Mock(side_effect=streams)
                self.core._stones = Mock(return_value=100)
                self.assertIs(self.core._refresh(self.screen, state, self.clear, self.sold), fresh)
                self.assertEqual([op.resolution for op in operations], ["NOT_EXECUTED", "EXECUTED"])
                self.assertIsNot(operations[0], operations[1])
                self.assertEqual((state.stones, state.refreshes), (97, 1))

    def test_refresh_inconsistent_recovered_shelf_or_balance_stops(self):
        for color, stones in ((2, 98), (2, None)):
            with self.subTest(color=color, stones=stones):
                recovered = self.frame(color)
                state = _Run((), stones=100)
                self.screen.reset_mock()
                self.core._dialog = Mock(return_value=(self.confirm, (1, 2, 3, 4), False))
                self.core._frames = Mock(side_effect=(iter([]), iter([recovered]), iter([])))
                self.core._recover = Mock(return_value=(recovered, False))
                self.core._stones = Mock(return_value=stones)
                with self.assertRaises(_ShopStop):
                    self.core._refresh(self.screen, state, self.clear, self.sold)
                self.assertEqual(state.pending.resolution, "UNRESOLVED")
                self.screen.dispatch_box.assert_called_once()

    def test_recovered_refresh_transition_or_late_debit(self):
        old, fresh = self.frame(150), self.frame(150)
        fresh.image[80:1040, 810:1320] = 90
        for final_balance in (None, 97, 100):
            with self.subTest(final_balance=final_balance):
                state = _Run((), stones=100)
                self.screen.reset_mock()
                self.core._dialog = Mock(return_value=(self.confirm, (1, 2, 3, 4), False))
                self.core._recover = Mock(return_value=(old, False))
                self.core._frames = Mock(side_effect=(iter([]), iter([fresh, fresh]), iter([fresh])))
                balances = [100, 100, final_balance]
                self.core._stones = Mock(side_effect=balances)
                self.assertIs(self.core._refresh(self.screen, state, old, old), fresh)
                self.assertEqual((state.stones, state.refreshes), (97, 1))
                self.assertIn("裁决=EXECUTED", state.last_verdict)
                self.assertEqual(self.core._stones.call_count, len(balances))
                self.screen.dispatch_box.assert_called_once()

    def test_two_deferred_refreshes_stop_without_a_third_confirmation(self):
        self.state.stones = 100
        self.screen.dispatch_box.return_value = ActionOutcome.DEFERRED
        self.core._dialog = Mock(return_value=(self.confirm, (1, 2, 3, 4), False))
        self.core._ready = Mock(return_value=self.sold)
        with self.assertRaisesRegex(_ShopStop, "补刷一次"):
            self.core._refresh(self.screen, self.state, self.clear, self.sold)
        self.assertEqual(self.screen.dispatch_box.call_count, 2)
        self.assertEqual((self.state.stones, self.state.refreshes), (100, 0))
        self.assertIsNone(self.state.pending)

    def test_blocked_capture_pauses_reconciliation_and_sends_no_input(self):
        now = [0.0]
        state = self.state
        screen = FrameSession(self.context, _ControllerActionFailed, clock=lambda: now[0], net=state.net)
        images = iter([self.sold.image, self.confirm.image])
        controller = self.context.tasker.controller
        controller.post_screencap.return_value.wait.return_value.get.side_effect = lambda: next(images, self.sold.image)
        state.net.classify = lambda context, image: image is self.confirm.image
        def recover(context, image, expected):
            now[0] += 12.0
            state.net.budget.recovery_seq += 1
            return RecoveryStatus.RECOVERED_IN_PLACE
        state.net.resolve_blocked = recover
        first = screen.capture()
        state.stones = 100
        self.core._send_confirm(screen, state, first, (1, 2, 3, 4), "刷新",
                                baseline={"stones": 100, "relogin_seq": 0})
        operation = state.pending
        self.core._shop_clear = Mock(return_value=True)
        self.context.run_recognition.return_value = SimpleNamespace(hit=False)
        self.core._stones = Mock(return_value=100)
        self.core._gold = Mock(return_value=900000)
        for method in ("click_at", "swipe", "key", "dispatch_box", "dispatch_node", "dispatch_key"):
            setattr(screen, method, Mock(side_effect=AssertionError(method)))
        def advance(delay):
            now[0] += delay
        shelf = _shelf(first.image)
        with patch.object(time, "sleep", side_effect=advance):
            frame, completed = self.core._reconcile_refresh(screen, state, first, shelf, shelf, 100)
        self.assertFalse(completed)
        self.assertEqual(screen.paused, 12.0)
        self.assertGreaterEqual(frame.captured_at, 22.0)
        self.assertEqual(operation.resolution, "NOT_EXECUTED")
        self.core._gold.assert_called_once()
        for method in ("click_at", "swipe", "key", "dispatch_box", "dispatch_node", "dispatch_key"):
            getattr(screen, method).assert_not_called()
        controller.post_click.assert_called_once()
        controller.post_swipe.assert_not_called()
        controller.post_press_key.assert_not_called()
        self.assertTrue(all(c.args[1] is self.sold.image for c in self.core._stones.call_args_list))

    def test_disconnect_with_unclear_refresh_keeps_pending_and_stops(self):
        self.state.stones = 100
        self.core._dialog = Mock(return_value=(self.confirm, (1100, 640, 100, 50), False))
        self.core._frames = Mock(side_effect=(iter([]), iter([self.sold]), iter([])))
        self.core._recover = Mock(return_value=(self.sold, False))
        self.core._stones = Mock(return_value=None)
        with self.assertRaisesRegex(_ShopStop, "无法核对"):
            self.core._refresh(self.screen, self.state, self.clear, self.sold)
        self.screen.dispatch_box.assert_called_once()
        self.assertEqual((self.state.stones, self.state.refreshes, self.state.pending.target), (100, 0, "刷新"))

    def test_zero_refresh_scans_both_shelves_and_returns_home(self):
        self.core._ready = Mock(return_value=self.clear)
        self.core._stones = Mock(return_value=100)
        self.core._scroll = Mock(side_effect=(self.clear, self.confirm))
        self.core._scan = Mock(side_effect=(self.clear, self.sold))
        self.core._red = Mock(return_value=False)
        self.core._refresh = Mock()
        self.core._home = Mock()
        self.core._gold = Mock(return_value=1000000)
        args = SimpleNamespace(custom_action_param={"max_refresh": 0})

        with patch.object(runner, "FrameSession", return_value=self.screen):
            self.assertTrue(self.core.run(self.context, args))

        self.assertEqual(self.core._scan.call_args_list, [
            call(self.screen, ANY, self.clear, ANY),
            call(self.screen, ANY, self.confirm, ANY, bottom=True),
        ])
        self.core._gold.assert_called_once()
        self.core._refresh.assert_not_called()
        self.core._home.assert_called_once_with(self.screen, ANY)

    def test_home_dismisses_confirm_popup_before_clicking_back(self):
        popup = Frame(self.confirm.image, 0.0, 0)
        clear = Frame(self.clear.image, 1.0, 1)
        home = Frame(self.sold.image, 2.0, 2)
        self.core._frames = Mock(return_value=iter([popup, clear, home]))
        self.core._shop_clear = Mock(side_effect=(False, True))
        self.state.button_box = (100, 900, 120, 50)
        self.screen.visible.side_effect = lambda frame, node: (
            (frame is popup and node == _BUY_CONFIRM)
            or (frame is home and node == "HomeFlag")
        )
        with patch.object(self.screen, "clock", side_effect=(0.0, 1.0)):
            self.core._home(self.screen, self.state)
        self.assertEqual(self.screen.click_at.call_args_list, [
            call(popup, 720, 760),
            call(clear, 60, 48),
        ])

    def test_buy_reconciles_unexecuted_on_clear_shop_and_limits_retries(self):
        early = Frame(self.clear.image, 0.5, 1)
        settled = Frame(self.clear.image, 6.6, 2)
        state = _Run(("covenant",), gold=1_000_000)
        self.core._dialog = Mock(return_value=(self.confirm, (1100, 740, 100, 35), False))
        self.core._frames = Mock(side_effect=(iter([early, settled]), iter([early, settled])))
        self.core._recover = Mock(return_value=(None, False))
        self.core._targets = Mock(return_value={("covenant", 973): 898})
        self.core._sold = Mock(return_value=False)
        self.core._gold = Mock(return_value=1_000_000)

        result = self.core._buy(self.screen, state, self.clear, "covenant", 898, 973, bottom=True)
        self.assertIs(result, settled)
        self.assertIsNone(state.pending)
        self.assertIn("裁决=NOT_EXECUTED", state.last_verdict)
        self.assertEqual(state.purchases["covenant"], 0)
        self.assertEqual(state.unexecuted_buys, 1)
        self.assertEqual(self.core._frames.call_args.kwargs["timeout"], 8.0)

        with self.assertRaisesRegex(_ShopStop, "连续未成交"):
            self.core._buy(self.screen, state, self.clear, "covenant", 898, 973, bottom=True)
        self.assertIsNone(state.pending)
        self.assertEqual(state.unexecuted_buys, 2)

    def test_buy_reconciles_late_gold_debit_on_clear_shop(self):
        early = Frame(self.clear.image, 0.5, 1)
        settled = Frame(self.clear.image, 6.6, 2)
        state = _Run(("covenant",), gold=1_000_000)
        self.core._dialog = Mock(return_value=(self.confirm, (1100, 740, 100, 35), False))
        self.core._frames = Mock(return_value=iter([early, settled]))
        self.core._recover = Mock(return_value=(None, False))
        self.core._targets = Mock(return_value={("covenant", 973): 898})
        self.core._sold = Mock(return_value=False)
        self.core._gold = Mock(return_value=816_000)

        result = self.core._buy(self.screen, state, self.clear, "covenant", 898, 973, bottom=True)
        self.assertIs(result, settled)
        self.assertIsNone(state.pending)
        self.assertIn("裁决=EXECUTED", state.last_verdict)
        self.assertEqual(state.purchases["covenant"], 1)
        self.assertEqual(state.gold, 816_000)
        self.assertEqual(state.unexecuted_buys, 0)

    def test_buy_stops_unresolved_when_clear_observation_too_short(self):
        early = Frame(self.clear.image, 0.5, 1)
        short = Frame(self.clear.image, 3.0, 2)
        state = _Run(("covenant",), gold=1_000_000)
        self.core._dialog = Mock(return_value=(self.confirm, (1100, 740, 100, 35), False))
        self.core._frames = Mock(return_value=iter([early, short]))
        self.core._recover = Mock(return_value=(None, False))
        self.core._targets = Mock(return_value={("covenant", 973): 898})
        self.core._sold = Mock(return_value=False)
        self.core._gold = Mock(return_value=1_000_000)

        with self.assertRaisesRegex(_ShopStop, "购买结果无法确认"):
            self.core._buy(self.screen, state, self.clear, "covenant", 898, 973, bottom=True)
        self.assertEqual(state.pending.resolution, "UNRESOLVED")
        self.core._gold.assert_not_called()

    def test_buy_handles_mid_loop_network_recovery_without_unbound_reentered(self):
        after_net = Frame(self.sold.image, 1.0, 1)
        state = _Run(("covenant",), gold=1_000_000)
        self.core._dialog = Mock(return_value=(self.confirm, (1100, 740, 100, 35), False))
        def frames(*args, **kwargs):
            state.net.budget.recovery_seq += 1
            yield after_net
        self.core._frames = Mock(side_effect=frames)
        self.core._recover = Mock()
        self.core._targets = Mock(return_value={("covenant", 973): 898})
        self.core._sold = Mock(return_value=True)
        self.core._gold = Mock(return_value=816_000)

        result = self.core._buy(self.screen, state, self.clear, "covenant", 898, 973, bottom=True)
        self.assertIs(result, after_net)
        self.assertEqual(state.purchases["covenant"], 1)
        self.core._recover.assert_not_called()

    def test_progress_interval_scales_for_long_runs(self):
        from agent.domains.secret_shop.runner import _progress_interval

        self.assertEqual(_progress_interval(5, 5), 1)
        self.assertEqual(_progress_interval(100, 5), 5)
        self.assertEqual(_progress_interval(200, 5), 20)
        self.assertEqual(_progress_interval(5000, 5), 50)
        self.assertEqual(_progress_interval(5000, 100), 100)

    def test_buy_details_accepts_cn_aliases_and_rejects_cross_item(self):
        from types import SimpleNamespace

        def make_ctx(texts):
            matches = [SimpleNamespace(text=t, box=(968, 746, 121, 37)) for t in texts]
            res = SimpleNamespace(hit=True, filtered_results=matches, all_results=matches)
            ctx = SimpleNamespace(
                tasker=SimpleNamespace(stopping=False),
                run_recognition=Mock(return_value=res),
            )
            return ctx

        self.assertTrue(self.core._buy_details(make_ctx(["誓约书签", "184,000"]), None, "covenant"))
        self.assertTrue(self.core._buy_details(make_ctx(["神秘书签", "280,000"]), None, "mystic"))
        self.assertFalse(self.core._buy_details(make_ctx(["誓约书签", "神秘书签", "184,000"]), None, "covenant"))
        self.assertFalse(self.core._buy_details(make_ctx(["神秘书签", "184,000"]), None, "covenant"))
        self.assertTrue(self.core._buy_details(make_ctx(["友情点数", "18,000"]), None, "friendship"))
        self.assertTrue(self.core._buy_details(
            make_ctx(["友情点数", "18,000", "金币"]), None, "friendship", strict=True,
        ))
        self.assertFalse(self.core._buy_details(make_ctx(["友情点数", "180,000"]), None, "friendship"))
        self.assertFalse(self.core._buy_details(make_ctx(["友情点数", "18,000", "天空石"]), None, "friendship"))
        self.assertFalse(self.core._buy_details(make_ctx(["神秘奖牌", "18,000"]), None, "friendship"))

    def test_dialog_deferred_on_blocked_frame_recovers_and_reenters_shop(self):
        blocked = Frame(self.clear.image, 1.0, 1, blocked=True)
        recovered = Frame(self.clear.image, 2.0, 2)
        self.screen.current_frame = blocked
        self.screen.dispatch_box.return_value = ActionOutcome.DEFERRED
        self.core._recover = Mock(return_value=(recovered, True))

        frame, box, reentered = self.core._dialog(self.screen, self.state, self.clear, (1685, 335), "covenant")
        self.assertIs(frame, recovered)
        self.assertIsNone(box)
        self.assertTrue(reentered)
        self.core._recover.assert_called_once_with(self.screen, self.state, blocked)

    def test_dialog_deferred_on_disconnect_popup_recovers_in_place(self):
        popup_frame = Frame(self.clear.image, 1.0, 1)
        recovered = Frame(self.clear.image, 2.0, 2)
        self.screen.current_frame = popup_frame
        self.screen.dispatch_box.return_value = ActionOutcome.DEFERRED
        self.core._recover = Mock(return_value=(recovered, False))

        frame, box, reentered = self.core._dialog(self.screen, self.state, self.clear, (1685, 335), "covenant")
        self.assertIs(frame, recovered)
        self.assertIsNone(box)
        self.assertFalse(reentered)
        self.core._recover.assert_called_once_with(self.screen, self.state, popup_frame)

    def test_dialog_deferred_retries_transient_miss_once_and_stops_when_persistent(self):
        fresh = Frame(self.clear.image, 1.0, 1)
        self.screen.current_frame = None
        self.screen.is_fresh.return_value = False
        self.screen.visible.return_value = False
        self.screen.take_home.return_value = False
        self.core._recover = Mock(return_value=(None, False))
        self.core._frames = Mock(side_effect=(iter([fresh]), iter([self.confirm])))
        self.core._buy_row = Mock(return_value=(1690, 338))
        self.context.run_recognition.side_effect = self.purchase_recognition
        self.screen.dispatch_box.side_effect = (ActionOutcome.DEFERRED, ActionOutcome.DISPATCHED)

        frame, box, reentered = self.core._dialog(self.screen, self.state, self.clear, (1685, 335), "covenant")
        self.assertIs(frame, self.confirm)
        self.assertIsNotNone(box)
        self.assertFalse(reentered)
        self.assertEqual(self.screen.dispatch_box.call_count, 2)

        self.screen.dispatch_box.side_effect = None
        self.screen.dispatch_box.return_value = ActionOutcome.DEFERRED
        self.core._frames = Mock(return_value=iter([fresh]))
        self.core._buy_row = Mock(return_value=None)
        with self.assertRaisesRegex(_ShopStop, "当前画面无法复核秘密商店入口"):
            self.core._dialog(self.screen, self.state, self.clear, (1685, 335), "covenant")

    def test_dialog_and_buy_skip_buy_confirm_ocr_on_transition_frames(self):
        self.state.button_light = 150.0
        self.state.button_box = (100, 900, 200, 80)
        self.core._shop_clear = Mock(side_effect=[True, False])
        self.core._frames = Mock(return_value=iter([self.clear, self.confirm]))
        self.context.run_recognition.side_effect = self.purchase_recognition
        self.screen.find_box.reset_mock()

        frame, box, reentered = self.core._dialog(self.screen, self.state, self.clear, (1685, 335), "covenant")
        self.assertIs(frame, self.confirm)
        self.assertIsNotNone(box)
        self.assertFalse(reentered)
        buy_confirm_calls = [c for c in self.screen.find_box.call_args_list if c.args[1] == "OCR_ShopBuyConfirm"]
        self.assertEqual(len(buy_confirm_calls), 1)
        self.assertIs(buy_confirm_calls[0].args[0], self.confirm)

        dim = Frame(self.clear.image, 1.0, 1)
        done = Frame(self.clear.image, 1.1, 1)
        self.core._dialog = Mock(return_value=(self.confirm, (1100, 740, 100, 35), False))
        self.core._frames_with_final_check = Mock(return_value=iter([dim, done]))
        self.core._shop_clear = Mock(side_effect=[False, True])
        self.core._sold = Mock(return_value=True)
        self.screen.visible.reset_mock()

        result = self.core._buy(self.screen, self.state, self.clear, "covenant", 898, 300, bottom=False)
        self.assertIs(result, done)
        buy_visible_calls = [c for c in self.screen.visible.call_args_list if c.args[1] == "OCR_ShopBuyConfirm"]
        self.assertEqual(buy_visible_calls, [])

    def test_sync_gold_keeps_existing_balance_and_retries_when_ocr_returns_none(self):
        self.state.gold = 200_000_000
        self.state.gold_seq = 0
        self.state.net.budget.recovery_seq = 1
        self.core._gold = Mock(side_effect=[None, 199_816_000])

        self.core._sync_gold(self.screen, self.state, self.clear)
        self.assertEqual(self.state.gold, 200_000_000)
        self.assertEqual(self.state.gold_seq, 0)

        self.core._sync_gold(self.screen, self.state, self.clear)
        self.assertEqual(self.state.gold, 199_816_000)
        self.assertEqual(self.state.gold_seq, 1)

    def test_refresh_allows_unreadable_skystones_and_confirms_by_shelf_change(self):
        top = Frame(np.full((1080, 1920, 3), 200, dtype=np.uint8), 0.0, 0)
        bottom = Frame(np.full((1080, 1920, 3), 180, dtype=np.uint8), 0.1, 0)
        changed = Frame(np.full((1080, 1920, 3), 120, dtype=np.uint8), 0.5, 1)
        state = _Run(("covenant",), stones=None)
        self.core._stones = Mock(return_value=None)
        self.core._shop_button = Mock(return_value=(119, 957, 362, 70))
        self.core._shop_clear = Mock(return_value=True)
        self.core._dialog = Mock(return_value=(self.confirm, (1100, 640, 100, 50), False))
        self.core._send_confirm = Mock(side_effect=lambda *a, **kw: (
            setattr(state, "pending", SimpleNamespace(
                baseline={"stones": None}, status=None, evidence={}, phase="", log=lambda: ""
            )) or ActionOutcome.DISPATCHED
        ))
        self.core._refresh_receipt = Mock(return_value=(changed, True))

        frame = self.core._refresh(self.screen, state, top, bottom)
        self.assertIs(frame, changed)
        self.core._refresh_receipt.assert_called_once()

    def test_reconcile_refresh_confirms_changed_shelf_when_skystones_unreadable(self):
        old_top = _shelf(np.full((1080, 1920, 3), 200, dtype=np.uint8))
        old_bottom = _shelf(np.full((1080, 1920, 3), 180, dtype=np.uint8))
        new_img = np.full((1080, 1920, 3), 120, dtype=np.uint8)
        first = Frame(new_img, 1.0, 1)
        second = Frame(new_img, 1.2, 1)
        state = _Run(("covenant",), stones=None)
        state.pending = SimpleNamespace(
            baseline={"stones": None, "relogin_seq": 0}, status=None, evidence={}, phase="", log=lambda: ""
        )
        self.core._shop_clear = Mock(return_value=True)
        self.core._sync_gold = Mock()
        self.core._stones = Mock(return_value=None)
        self.core._frames = Mock(return_value=iter([second]))
        self.screen.visible.return_value = False

        frame, completed = self.core._reconcile_refresh(
            self.screen, state, first, old_top, old_bottom, None, panel_light=100.0
        )
        self.assertIs(frame, second)
        self.assertTrue(completed)
        self.assertEqual(state.refreshes, 1)
        self.assertIsNone(state.pending)

    def test_buy_row_relocates_without_row_price_or_gold_icon_ocr(self):
        self.core._targets = Mock(return_value={("covenant", 307): 898})
        self.core._sold = Mock(return_value=False)
        self.context.run_recognition.reset_mock()

        target = self.core._buy_row(self.screen, self.state, self.clear, "covenant", 307)
        self.assertEqual(target, (898 + self.state.offset_x, 307 + self.state.offset_y))
        self.context.run_recognition.assert_not_called()

    def test_reconcile_refresh_waits_through_loading_mask_instead_of_aborting(self):
        old_top = _shelf(np.full((1080, 1920, 3), 200, dtype=np.uint8))
        old_bottom = _shelf(np.full((1080, 1920, 3), 180, dtype=np.uint8))
        dim_img = np.full((1080, 1920, 3), 50, dtype=np.uint8)
        new_img = np.full((1080, 1920, 3), 120, dtype=np.uint8)
        mask_frame = Frame(dim_img, 1.0, 1)
        first_clear = Frame(new_img, 2.0, 1)
        second_clear = Frame(new_img, 2.3, 1)
        state = _Run(("covenant",), stones=100)
        state.pending = SimpleNamespace(
            baseline={"stones": 100, "relogin_seq": 0}, status=None, evidence={}, phase="", log=lambda: ""
        )
        self.core._shop_clear = Mock(side_effect=[False, False, True, True])
        self.core._sync_gold = Mock()
        self.core._stones = Mock(return_value=97)
        self.core._frames = Mock(side_effect=[iter([first_clear]), iter([second_clear])])
        self.screen.visible.return_value = False
        self.screen.find_box.side_effect = None
        self.screen.find_box.return_value = (119, 957, 362, 70)

        frame, completed = self.core._reconcile_refresh(
            self.screen, state, mask_frame, old_top, old_bottom, 100, panel_light=100.0
        )
        self.assertIs(frame, second_clear)
        self.assertTrue(completed)
        self.assertEqual(state.refreshes, 1)
        self.assertEqual(state.stones, 97)
