import re
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

import numpy as np
import jsonc

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent.actions import daily_shop_action as shop
from agent.actions import pet_daily_action as pet
from agent.core.agent_common import KEY_BACK, _ControllerActionFailed
from agent.actions.arena_npc_action import ArenaCore, _ArenaScreen
from agent.core.network_recovery import _NetGuard, _NetRecoveryFailed
from agent.core.weak_net import ActionOutcome, FrameSession
from agent.domains.labyrinth_shop import navigation as lab_navigation, purchase as lab_purchase
from agent.domains.labyrinth_shop.frame import Frame
from agent.domains.labyrinth_shop.runner import LabyrinthShopRun


class Batch3BTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.image = {}
        self.transitions = {}
        self.controller = Mock()
        self.controller.post_screencap.return_value.wait.return_value.get.side_effect = lambda: self.image
        self.controller.post_click.side_effect = self.click
        self.context = SimpleNamespace(
            tasker=SimpleNamespace(controller=self.controller, stopping=False),
            run_recognition=Mock(side_effect=self.recognize),
        )
        for name, callback in (("monotonic", lambda: self.now), ("sleep", self.advance)):
            patcher = patch.object(shop.time, name, side_effect=callback)
            patcher.start()
            self.addCleanup(patcher.stop)

    def advance(self, seconds):
        self.now += seconds

    def assert_no_disconnect_ocr(self):
        checked = {c.args[0] for c in self.context.run_recognition.call_args_list}
        self.assertTrue(checked.isdisjoint({"OCR_NetSystemErrorPopup", "OCR_NetInGameDisconnect"}), checked)

    def labyrinth_frame(self):
        screen = FrameSession(self.context, _ControllerActionFailed)
        return Frame(screen, screen.capture())

    @staticmethod
    def recognize(node, image, override=None):
        value = image.get(node)
        if override and node in override:
            params = override[node]["recognition"]["param"]
            value = image.get((node, params.get("roi") if "expected" not in params else "override"))
            if value and "expected" in params and not re.search(params["expected"], value[0]):
                return None
        if value is None:
            return None
        text, box = value
        match = SimpleNamespace(text=text, box=box)
        return SimpleNamespace(hit=True, box=box, best_result=match, filtered_results=[match])

    def click(self, x, y):
        self.image, succeeded = self.transitions[(x, y)]
        return Mock(wait=Mock(return_value=SimpleNamespace(succeeded=succeeded)))

    def test_screenshot_failure_cannot_reuse_cached_coordinates(self):
        screen = FrameSession(self.context, _ControllerActionFailed)
        fresh = screen.capture()
        job = self.controller.post_screencap.return_value.wait.return_value
        job.get.reset_mock()
        job.succeeded = False
        failed = screen.capture()
        self.assertFalse(screen.is_current(fresh))
        self.assertFalse(screen.is_current(failed))
        self.assertFalse(screen.click(failed, 5, 5))
        job.get.assert_not_called()
        self.controller.post_click.assert_not_called()

    def test_shop_unverified_confirmation_preserves_scene(self):
        for sent in (False, True):
            with self.subTest(sent=sent):
                self.controller.post_click.reset_mock()
                self.image = {
                    "OCR_DailyShopDialogTitle": ("购买商品", (0, 0, 10, 10)),
                    "Find_DailyShopFriendshipCurrency": ("", (950, 800, 10, 10)),
                }
                self.transitions[(1045, 805)] = ({}, sent)
                run = shop._DailyShopRun(self.context)

                def buy(params):
                    result = run._confirm_purchase("Friendship", shop.ENERGY, 1, 1, 100)
                    return bool(result and run._wait_paid_result("General", "Friendship", 100))

                original_words = shop._ShopFrame.words

                def words(frame, name, roi=None):
                    if name == "DialogItem":
                        return [(shop.ENERGY, (0, 0, 10, 10)), ("剩余可购买次数1次", (0, 0, 10, 10))]
                    if name == "Buttons":
                        return [("取消", (850, 800, 10, 10)), ("购买", (1040, 800, 10, 10))]
                    if name == "Price":
                        return [("100", (1000, 800, 10, 10))]
                    return original_words(frame, name, roi)

                with patch.object(run, "_shop", side_effect=buy), patch.object(run, "_back_to_home") as home, \
                        patch.object(shop._ShopFrame, "words", words):
                    self.assertFalse(run.run({}))
                self.controller.post_click.assert_called_once_with(1045, 805)
                home.assert_not_called()

    def test_paid_shop_slow_price_ocr_revalidates_item_currency_and_button(self):
        title = ("购买商品", (800, 170, 100, 20))
        currency = ("", (950, 800, 10, 10))
        for change in ("same", "gone", "other_currency"):
            with self.subTest(change=change):
                self.controller.post_click.reset_mock()
                self.context.run_recognition.reset_mock()
                original = {
                    "OCR_DailyShopDialogTitle": title,
                    "Find_DailyShopFriendshipCurrency": currency,
                    "button_x": 1040,
                }
                latest = original | {"button_x": 1080}
                if change == "gone":
                    latest.pop("OCR_DailyShopDialogTitle")
                elif change == "other_currency":
                    latest["Find_DailyShopConquestCurrency"] = currency
                self.image = original
                self.transitions[(1085, 805)] = ({}, True)
                run = shop._DailyShopRun(self.context)
                original_words = shop._ShopFrame.words

                def words(frame, name, roi=None):
                    image = frame.frame.image
                    if name == "DialogItem":
                        return [(shop.ENERGY, (0, 0, 10, 10)), ("剩余可购买次数1次", (0, 0, 10, 10))]
                    if name == "Buttons" and "button_x" in image:
                        return [("取消", (850, 800, 10, 10)), ("购买", (image["button_x"], 800, 10, 10))]
                    if name == "Price":
                        if image is original:
                            self.image = latest
                        self.advance(1.0)
                        return [("100", (1000, 800, 10, 10))]
                    return original_words(frame, name, roi)

                with patch.object(shop._ShopFrame, "words", words):
                    result = run._confirm_purchase("Friendship", shop.ENERGY, 1, 1, 100)
                if change == "same":
                    self.assertTrue(result)
                    self.controller.post_click.assert_called_once_with(1085, 805)
                    self.assert_no_disconnect_ocr()
                else:
                    self.assertIsNone(result)
                    self.controller.post_click.assert_not_called()

    def test_daily_shop_energy_retries_price_button_before_confirming_once(self):
        price_box = (584, 517, 60, 39)
        buy_box = (1040, 800, 10, 10)
        for change in ("delayed_dialog", "no_dialog", "price", "quota", "balance"):
            with self.subTest(change=change):
                run = shop._DailyShopRun(self.context)
                self.controller.post_click.reset_mock()
                started = self.now
                def dialog():
                    return (change == "delayed_dialog" and self.now - started >= 5.5
                            and self.controller.post_click.call_count >= 2)

                def words(frame, name, roi=None):
                    changed = self.controller.post_click.call_count > 0
                    if dialog():
                        return {
                            "DialogTitle": [("购买商品", buy_box)],
                            "DialogItem": [(shop.ENERGY, buy_box), ("剩余可购买次数1次", buy_box)],
                            "Buttons": [("取消", (850, 800, 10, 10)), ("购买", buy_box)],
                            "Price": [("100", buy_box)],
                        }.get(name, [])
                    if name == "Item" and roi[1] == 236:
                        return [(shop.ENERGY, (539, 246, 123, 27))]
                    return {
                        "Quota": [("0/1" if changed and change == "quota" else "1/1", price_box)],
                        "CardFooter": [("每日购买", (558, 476, 86, 29)),
                                       ("101" if changed and change == "price" else "100", price_box)],
                        "DialogTitle": [("天空石", buy_box)],
                        "Buttons": [("买", price_box)],
                    }.get(name, [])

                self.controller.post_click.side_effect = lambda x, y: Mock(
                    wait=Mock(return_value=SimpleNamespace(succeeded=True)))
                with patch.object(shop._ShopFrame, "words", words), \
                        patch.object(shop._ShopFrame, "active", return_value=True), \
                        patch.object(shop._ShopFrame, "box", side_effect=lambda node, roi=None:
                                     (950, 800, 10, 10) if node == "Find_DailyShopFriendshipCurrency" else None), \
                        patch.object(shop._ShopFrame, "balance", side_effect=lambda currency:
                                     668 if change == "balance" and self.controller.post_click.called else 768), \
                        patch.object(run, "_recover", return_value=False), \
                        patch.object(run, "_wait_paid_result") as settled:
                    result = run._buy_item(shop._ShopFrame(run.screen, run.screen.capture()),
                                           "友情点", "General", "Friendship", shop.ENERGY, 626, 1, 100)
                expected = [call(614, 536)]
                if change in ("delayed_dialog", "no_dialog"):
                    expected.append(call(614, 536))
                if change == "delayed_dialog":
                    expected.append(call(1045, 805))
                    settled.assert_called_once_with("General", "Friendship", 668)
                    self.assertIs(result, settled.return_value)
                else:
                    self.assertIsNone(result)
                    settled.assert_not_called()
                self.assertEqual(self.controller.post_click.call_args_list, expected)

    def test_daily_shop_back_retry_uses_capture_time_and_post_click_clock(self):
        run = shop._DailyShopRun(self.context)
        clicks_at = []
        box = (0, 0, 10, 10)

        def click(x, y):
            clicks_at.append(self.now)
            self.advance(0.6)
            return Mock(wait=Mock(return_value=SimpleNamespace(succeeded=True)))

        def back(frame):
            if frame.frame.image == "early":
                self.advance(0.8)
            return None if frame.frame.image == "home" else box

        def back_frames(*args, **kwargs):
            for timestamp, page in ((100, "shop"), (101.1, "early"), (102, "shop"), (103, "home")):
                self.now = timestamp
                self.image = page
                yield shop._ShopFrame(run.screen, run.screen.capture())

        self.controller.post_click.side_effect = click
        with patch.object(shop, "_frames", back_frames), \
                patch.object(shop._ShopFrame, "back", property(back)), \
                patch.object(shop._ShopFrame, "visible", lambda frame, node: (
                    frame.frame.image == "home" if node == "Find_DailyHome" else node == "DailyShopRun"
                )):
            self.assertTrue(run._back_to_home())
        self.assertEqual(clicks_at, [100, 102])

    def test_adopt_result_without_close_text_waits_for_house_before_care(self):
        run = pet._PetDailyRun(self.context)
        box = (860, 120, 197, 63)
        self.image = {(pet.ADOPT_RESULT, "override"): ("领养结果", box)}
        self.controller.post_click_key.side_effect = lambda key: Mock(
            wait=Mock(return_value=SimpleNamespace(succeeded=True)))
        closed_at = None

        def capture():
            nonlocal closed_at
            if not self.controller.post_click_key.called:
                return self.image
            if closed_at is None:
                closed_at = self.now
            return {} if self.now - closed_at < 1 else {pet.HOUSE: ("宠物小屋", box)}

        self.controller.post_screencap.return_value.wait.return_value.get.side_effect = capture
        def adopt(context):
            run.awaiting_free_result = True
            return run._finish_adopt(context)

        def care(context):
            self.assertGreaterEqual(self.now - closed_at, 1)
            self.controller.post_screencap.return_value.wait.return_value.get.side_effect = lambda: {
                pet.HOME: ("主页", box)}
            return True, "完成"

        with patch.object(run, "_enter_house", return_value=True), patch.object(run, "_do_free_adopt", adopt), \
                patch.object(run, "_do_free_care", side_effect=care) as interact:
            self.assertTrue(run.run({"claim_lobby_gift": False}))
        interact.assert_called_once()
        self.controller.post_click_key.assert_called_once_with(KEY_BACK)

    def test_adopt_blank_after_confirmed_result_cannot_complete(self):
        run = pet._PetDailyRun(self.context)
        run.awaiting_free_result = True
        self.image = {(pet.ADOPT_RESULT, "override"): ("领养结果", (860, 120, 197, 63))}
        def back(key):
            self.image = {}
            return Mock(wait=Mock(return_value=SimpleNamespace(succeeded=True)))
        self.controller.post_click_key.side_effect = back
        self.assertFalse(run._finish_adopt(self.context)[0])
        self.controller.post_click_key.assert_called_once_with(KEY_BACK)

    def test_stale_pet_free_care_never_uses_old_box_after_cost_prompt(self):
        runner = pet._PetDailyRun(self.context)
        box = (5, 0, 10, 10)
        self.image = {pet.CARE_MODAL: ("照顾", box), (pet.CARE_CONFIRM, "override"): ("免费", box)}
        frame = runner.screen.capture()
        self.advance(0.81)
        self.image |= {pet.COST: ("消耗雌蕊圣叶", box)}

        self.assertFalse(runner._send_free(
            frame, box, lambda fresh: runner._recheck_free(fresh, care=True),
        ))
        self.controller.post_click.assert_not_called()

    def test_pet_free_actions_submit_without_disconnect_ocr(self):
        box = (5, 0, 10, 10)
        for action, page in (
            ("adopt", {pet.ADOPT_PAGE: ("", box), pet.FREE_ADOPT: ("免费", box)}),
            ("care", {pet.CARE_MODAL: ("照顾", box), (pet.CARE_CONFIRM, "override"): ("免费", box)}),
        ):
            with self.subTest(action=action):
                runner = pet._PetDailyRun(self.context)
                self.image = page
                self.transitions[(10, 5)] = (page, True)
                self.context.run_recognition.reset_mock()
                self.controller.post_click.reset_mock()
                with patch.object(runner, f"_finish_{action}", return_value=(True, "完成")):
                    self.assertTrue(getattr(runner, f"_do_free_{action}")(self.context)[0])
                self.controller.post_click.assert_called_once_with(10, 5)
                self.assert_no_disconnect_ocr()

    def test_stale_npc_flag_offer_requires_same_popup_before_submitting(self):
        arena = ArenaCore()
        arena.screen = FrameSession(self.context, _ControllerActionFailed)
        arena._bought = False
        arena.awaiting = None
        box = (20, 0, 10, 10)
        self.image = {"Find_BuyFlagPopup": ("", box), "Find_BuyFlagBtn": ("购买", box)}
        frame = arena.screen.capture()
        self.advance(0.81)
        self.image = {"Find_BuyFlagBtn": ("购买", (40, 0, 10, 10))}

        self.assertEqual(arena._handle_buy_popup(frame), "deferred")
        self.assertIsNone(arena.awaiting)
        self.controller.post_click.assert_not_called()
        self.assert_no_disconnect_ocr()

    def test_shop_reads_shifted_balance_once_per_frame(self):
        for currency, icon_x, balance in (("Friendship", 850, 7), ("Conquest", 1130, 42)):
            with self.subTest(currency=currency):
                context = Mock()
                context.tasker.stopping = False
                context.tasker.controller.post_screencap.return_value.wait.return_value.get.return_value = "frame"
                screen = shop.FrameSession(context, RuntimeError)
                frame = shop._ShopFrame(screen, screen.capture())
                node = "OCR_DailyShopBalance"
                icon_node = f"Find_DailyShop{currency}BalanceIcon"
                x = icon_x + 37
                context.run_recognition.side_effect = [
                    SimpleNamespace(hit=True, box=(icon_x, 30, 37, 37)),
                    SimpleNamespace(hit=True, filtered_results=[
                        SimpleNamespace(text="98,765", box=(x + 48, 35, 60, 24)),
                        SimpleNamespace(text=str(balance), box=(x + 25, 35, 22, 24)),
                    ]),
                ]

                self.assertEqual(frame.balance(currency), balance)
                self.assertEqual(frame.balance(currency), balance)
                self.assertEqual(context.run_recognition.call_args_list, [
                    call(icon_node, frame.image),
                    call(node, frame.image, {node: {"recognition": {
                        "type": "OCR", "param": {"roi": [x - 3, 24, 115, 51]},
                    }}}),
                ])

    def test_shop_balance_failure_and_invalid_price_fail_task(self):
        for balance, unit_price, completed in ((None, 100, False), (200, 101, False), (7, 100, True)):
            with self.subTest(balance=balance, unit_price=unit_price):
                run = shop._DailyShopRun(self.context)
                current = Mock()
                current.balance.return_value = balance
                params = {"buy_daily_free": False, "buy_friendship_flag": False, "buy_conquest_energy": False}
                with patch.object(run, "_switch_section", return_value=current), \
                        patch.object(run, "_find_card", return_value=(current, (1, unit_price, (0, 0, 10, 10)), 0)), \
                        patch.object(run, "_back_to_home", return_value=True), \
                        patch.object(shop, "_frames", return_value=iter(())):
                    self.assertIs(run.run(params), completed)
                current.balance.assert_called_once_with("Friendship")
                current.click.assert_not_called()

    def test_shop_scroll_requires_changed_and_settled_list(self):
        get = self.controller.post_screencap.return_value.wait.return_value.get
        for levels, changed in (([0], False), ([10, 20] * 14, False), ([0, 0, 12, 30] + [70] * 10, True)):
            with self.subTest(changed=changed, levels=levels[:5]):
                run = shop._DailyShopRun(self.context)
                images = [np.full((75, 144, 3), n, dtype=np.uint8) for n in levels]
                self.image = np.zeros((75, 144, 3), dtype=np.uint8)
                get.side_effect = lambda: self.image
                before = shop._ShopFrame(run.screen, run.screen.capture())
                self.controller.post_swipe.return_value.wait.return_value.succeeded = True
                captures = iter(images)
                get.side_effect = lambda: next(captures, images[-1])
                with patch.object(shop._ShopFrame, "active", return_value=True), \
                        patch.object(shop._ShopFrame, "back", (15, 9, 79, 79)), \
                        patch.object(shop._ShopFrame, "network_popup", False), \
                        patch.object(shop._ShopFrame, "list_image", lambda frame: frame.frame.image):
                    after = run._scroll(before, "General")
                self.assertFalse(run.screen.is_current(before.frame))
                if changed:
                    self.assertEqual(int(after.frame.image[0, 0, 0]), 70)
                    self.assertGreaterEqual(after.frame.captured_at - before.frame.captured_at, 0.7)
                else:
                    self.assertIsNone(after)

    def test_shop_sold_out_free_item_continues_to_next_section(self):
        run = shop._DailyShopRun(self.context)
        general, arena = Mock(), Mock()
        with patch.object(run, "_switch_section", side_effect=[general, arena]), \
                patch.object(run, "_find_card", side_effect=[
                    (general, (0, None, None), 2), (arena, (0, None, None), 0),
                ]) as find, patch.object(run, "_rewind") as rewind, \
                patch.object(run, "_back_to_home", return_value=True) as home:
            self.assertTrue(run.run({"buy_friendship_energy": False, "buy_friendship_flag": False}))
        self.assertEqual(find.call_args.args[:3], (arena, "Arena", shop.ENERGY))
        rewind.assert_not_called()
        home.assert_called_once()

    def test_shop_sold_out_free_then_energy_entry_recovers_from_deferred_check(self):
        run = shop._DailyShopRun(self.context)
        current = Mock()
        current.balance.return_value = 200
        card = (1, 100, (584, 517, 60, 39))
        fresh = shop._ShopFrame(run.screen, run.screen.capture())
        store, home = Mock(), Mock()
        store.frame.captured_at = self.now
        store.visible.side_effect = lambda node: node == "DailyShopRun"
        home.visible.side_effect = lambda node: node in ("Find_DailyHome", "DailyShopRun")
        with patch.object(run, "_switch_section", return_value=current), \
                patch.object(run, "_find_card", side_effect=[
                    (current, (0, None, None), 0), (current, card, 0)]), \
                patch.object(shop, "_frames", side_effect=[[fresh], [store, home]]), \
                patch.object(shop._ShopFrame, "active", return_value=True), \
                patch.object(shop, "_card", return_value=card), \
                patch.object(run, "_card_entry", return_value=card[2]) as recheck, \
                patch.object(run.screen, "dispatch_box", side_effect=[
                    shop.ActionOutcome.DEFERRED, shop.ActionOutcome.DISPATCHED]), \
                patch.object(run, "_confirm_purchase", return_value=True) as confirm, \
                patch.object(run, "_wait_paid_result", return_value=fresh):
            self.assertTrue(run.run({"buy_conquest_energy": False, "buy_friendship_flag": False}))
        recheck.assert_called_once()
        confirm.assert_called_once()
        store.click.assert_called_once_with(store.back)
        home.click.assert_not_called()

    def test_shop_free_claim_last_item_accepts_verified_zero_quota_without_rewind(self):
        run = shop._DailyShopRun(self.context)
        entry, settled = Mock(), Mock()
        settled.purchase_dialog = False
        settled.frame.captured_at = self.now
        with patch.object(run, "_switch_section", return_value=entry), \
                patch.object(run, "_find_card", return_value=(entry, (1, 0, (0, 0, 10, 10)), 2)), \
                patch.object(run.screen, "dispatch_box", return_value=shop.ActionOutcome.DISPATCHED), \
                patch.object(shop, "_frames", return_value=[settled]), \
                patch.object(run, "_close_reward", return_value=False), \
                patch.object(shop, "_card", return_value=(0, None, None)), \
                patch.object(run, "_rewind") as rewind, patch.object(run, "_back_to_home", return_value=True):
            self.assertTrue(run.run({"buy_friendship_energy": False, "buy_friendship_flag": False,
                                     "buy_conquest_energy": False}))
        rewind.assert_not_called()

    def test_shop_rewind_requires_fresh_tab_before_next_item(self):
        for active in (True, False):
            with self.subTest(active=active):
                run = shop._DailyShopRun(self.context)
                general, fresh = Mock(), Mock()
                fresh.active.return_value = active
                fresh.purchase_dialog = fresh.exit_prompt = False
                fresh.cancel = None
                fresh.visible.return_value = False
                with patch.object(run, "_switch_section", return_value=general), \
                        patch.object(run, "_scroll", return_value=None), \
                        patch.object(shop, "_frames", return_value=[fresh]), \
                        patch.object(run, "_find_card", side_effect=[
                            (general, (0, None, None), 1), (fresh, (0, None, None), 0),
                        ]) as find:
                    self.assertIs(run._shop({"buy_friendship_flag": False, "buy_conquest_energy": False}), active)
                if active:
                    self.assertEqual(find.call_args.args[:3], (fresh, "General", shop.ENERGY))
                else:
                    self.assertEqual(find.call_count, 1)

    def test_shop_card_entry_accepts_card_icon_and_rejects_other_currency(self):
        price_box = (584, 517, 78, 41)
        for hit_node, expected in (
            ("Find_DailyShopFriendshipCardIcon", price_box),
            ("Find_DailyShopConquestCardIcon", None),
            (None, None),
        ):
            with self.subTest(hit_node=hit_node):
                frame = Mock()
                frame.active.return_value = True
                frame.purchase_dialog = frame.exit_prompt = False
                frame.cancel = None
                frame.visible.return_value = False
                frame.balance.return_value = 723
                rois = []
                def fake_box(node, roi=None):
                    rois.append(roi)
                    return (588, 520, 40, 40) if node == hit_node else None
                frame.box.side_effect = fake_box
                with patch.object(shop, "_card", return_value=(1, 100, price_box)):
                    got = shop._DailyShopRun._card_entry(
                        frame, "General", shop.ENERGY, 626, 1, 100, 1, 100, "Friendship", 723
                    )
                self.assertEqual(got, expected)
                self.assertTrue(all(r[0] == 484 and r[0] + r[2] == 662 for r in rois))

    def test_shop_paid_item_rewinds_after_paging_before_next_item(self):
        run = shop._DailyShopRun(self.context)
        general, rewound = Mock(), Mock()
        with patch.object(run, "_switch_section", return_value=general), \
                patch.object(run, "_find_card", side_effect=[
                    (general, (0, None, None), 2), (rewound, (0, None, None), 0),
                ]) as find, \
                patch.object(run, "_rewind", return_value=rewound) as rewind:
            self.assertTrue(run._shop({"buy_daily_free": False, "buy_conquest_energy": False}))
        rewind.assert_called_once_with(general, "General", 2)
        self.assertEqual(find.call_args.args[:3], (rewound, "General", shop.FLAG))

    def test_pet_adopt_exhausted_continues_care_and_returns_home(self):
        box = (0, 0, 10, 10)
        for nodes in ({pet.ADOPT_USED: "可免费领养0", pet.FREE_ADOPT: "免费"},
                      {},
                      {pet.FREE_ADOPT: "免费", (pet.FREE_ADOPT, "override"): "领养券"}):
            with self.subTest(nodes=nodes):
                self.image = {node: (label, box) for node, label in nodes.items()}
                self.image[pet.ADOPT_PAGE] = ("领养宠物", box)
                run = pet._PetDailyRun(self.context)
                with patch.object(run, "_enter_house", return_value=True), \
                        patch.object(run, "_do_free_care", return_value=(True, "已照顾")) as care, \
                        patch.object(run, "_return_to", return_value=True) as leave:
                    self.assertTrue(run.run({"claim_lobby_gift": False}))
                care.assert_called_once_with(self.context)
                self.assertEqual(leave.call_args_list, [call(self.context, allow_house=True), call(self.context)])
                self.controller.post_click.assert_not_called()

    def test_pet_adopt_missing_page_or_transient_page_fails(self):
        box = (0, 0, 10, 10)
        for first in ({}, {pet.ADOPT_PAGE: ("领养宠物", box)}):
            with self.subTest(first=first):
                frames = iter([first])
                self.controller.post_screencap.return_value.wait.return_value.get.side_effect = lambda: next(frames, {})
                run = pet._PetDailyRun(self.context)
                self.assertFalse(run._do_free_adopt(self.context)[0])
                self.controller.post_click.assert_not_called()
        bubble_frame = {pet.ADOPT_PAGE: ("领养宠物", box), pet.FREE_ADOPT_BUBBLE: ("可免费领养1", box)}
        self.controller.post_screencap.return_value.wait.return_value.get.side_effect = lambda: bubble_frame
        run = pet._PetDailyRun(self.context)
        self.assertFalse(run._do_free_adopt(self.context)[0])
        self.controller.post_click.assert_not_called()

    def test_pet_return_rechecks_home_after_back_fade(self):
        box = (0, 0, 10, 10)
        home = {pet.HOME: ("大厅", box)}
        exit_prompt = {**home, pet.EXIT_PROMPT: ("确定要结束游戏吗", box), pet.CANCEL: ("取消", box)}
        for show_exit in (False, True):
            with self.subTest(show_exit=show_exit):
                self.controller.post_click_key.reset_mock()
                self.controller.post_click.reset_mock()
                self.image = {pet.HOUSE: ("宠物小屋", box)}
                self.transitions[(5, 5)] = (home, True)
                back_at = None

                def back(key):
                    nonlocal back_at
                    back_at = self.now
                    return Mock(wait=Mock(return_value=SimpleNamespace(succeeded=True)))

                def capture():
                    if back_at is None:
                        return self.image
                    if show_exit and self.now - back_at >= 0.7 and not self.controller.post_click.called:
                        return exit_prompt
                    return home

                self.controller.post_click_key.side_effect = back
                self.controller.post_screencap.return_value.wait.return_value.get.side_effect = capture
                run = pet._PetDailyRun(self.context)
                self.assertTrue(run._return_to(self.context))
                self.assertGreaterEqual(self.now - back_at, 0.85)
                self.controller.post_click_key.assert_called_once_with(KEY_BACK)
                if show_exit:
                    self.controller.post_click.assert_called_once_with(5, 5)
                else:
                    self.controller.post_click.assert_not_called()

    def test_home_flag_requires_brightness_before_template_or_ocr(self):
        path = Path(__file__).resolve().parents[1] / "assets/resource/pipeline/startup.json"
        nodes = jsonc.loads(path.read_text(encoding="utf-8"))
        home = nodes["HomeFlag"]["recognition"]
        self.assertEqual(home["type"], "And")
        brightness, fallback = home["param"]["all_of"]
        self.assertEqual(brightness, "Find_HomeBright")
        self.assertEqual(nodes[brightness]["recognition"], {
            "type": "ColorMatch",
            "param": {
                "method": 4, "roi": [45, 200, 85, 85],
                "lower": [150, 150, 150], "upper": [255, 255, 255], "count": 200,
            },
        })
        self.assertEqual(fallback["recognition"]["type"], "Or")
        templates, ocr = fallback["recognition"]["param"]["any_of"]
        self.assertEqual(templates["recognition"]["param"]["all_of"],
                         ["Find_HomeSanctuaryIcon", "Find_HomeSecretShopIcon"])
        self.assertEqual(ocr, "HomeFlag_OCR")

    def test_arena_weekly_reward_claim_recognizes_arena_after_popups(self):
        path = Path(__file__).resolve().parents[1] / "assets/resource/pipeline/arena.json"
        nodes = jsonc.loads(path.read_text(encoding="utf-8"))
        routes = nodes["ArenaWeeklyRewardClaim"]["next"]
        self.assertLess(routes.index("ArenaWeeklyRewardDismiss"), routes.index("ClickNpcSwitch"))
        self.assertLess(routes.index("[JumpBack]ClickRankClose"), routes.index("ClickNpcSwitch"))

    def test_arena_entry_nodes_have_freeze_guard_retry_and_novice_template(self):
        path = Path(__file__).resolve().parents[1] / "assets/resource/pipeline/arena.json"
        nodes = jsonc.loads(path.read_text(encoding="utf-8"))
        expected_tpls = ["arena/novice_arena_entry.png"]
        for name in ("ClickNormalArena", "RetryClickNormalArena", "Find_NormalArenaEntry"):
            self.assertEqual(nodes[name]["recognition"]["param"]["template"], expected_tpls)
        click_normal = nodes["ClickNormalArena"]
        retry_normal = nodes["RetryClickNormalArena"]
        self.assertGreaterEqual(click_normal["pre_wait_freezes"]["time"], 150)
        self.assertEqual(click_normal["timeout"], 5000)
        self.assertEqual(click_normal["on_error"], ["RetryClickNormalArena", "WaitArenaInnerAfterClick"])
        self.assertEqual(retry_normal["next"], click_normal["next"])
        self.assertEqual(retry_normal["on_error"], ["ArenaNavError"])
        wait_inner = nodes["WaitArenaInnerAfterClick"]
        self.assertEqual(wait_inner["next"], click_normal["next"])
        self.assertGreaterEqual(wait_inner["timeout"], 10000)
        self.assertEqual(wait_inner["on_error"], ["ArenaNavError"])
        self.assertEqual(nodes["ClickArenaIcon"]["on_error"], ["RetryClickArenaIcon", "WaitArenaEntryAfterClick"])
        self.assertEqual(nodes["RetryClickArenaIcon"]["on_error"], ["ArenaNavError"])
        wait_entry = nodes["WaitArenaEntryAfterClick"]
        self.assertEqual(wait_entry["next"], nodes["ClickArenaIcon"]["next"])
        self.assertGreaterEqual(wait_entry["timeout"], 10000)
        self.assertEqual(wait_entry["on_error"], ["ArenaNavError"])

    def test_pet_adopt_switch_to_paid_preserves_scene(self):
        box = (0, 0, 10, 10)
        page = {pet.ADOPT_PAGE: ("", box), pet.FREE_ADOPT_BUBBLE: ("可免费领养 1", box)}
        self.image = page | {pet.COST: ("需要消耗领养券", box), pet.FREE_ADOPT: ("免费", box)}
        get = self.controller.post_screencap.return_value.wait.return_value.get
        get.side_effect = [page, page, self.image]
        run = pet._PetDailyRun(self.context)
        with patch.object(run, "_return_to") as leave:
            self.assertFalse(run.run({"claim_lobby_gift": False, "pet_interact": False}))
        self.controller.post_click.assert_not_called()
        leave.assert_not_called()

    def test_pet_failed_free_adopt_is_pending(self):
        box = (0, 0, 10, 10)
        self.image = {pet.ADOPT_PAGE: ("", box), pet.FREE_ADOPT: ("免费", box)}
        self.transitions[(5, 5)] = (self.image, False)
        run = pet._PetDailyRun(self.context)
        with patch.object(run, "_return_to") as leave:
            self.assertFalse(run.run({"claim_lobby_gift": False, "pet_interact": False}))
        self.controller.post_click.assert_called_once_with(5, 5)
        leave.assert_not_called()

    def test_pet_care_rejects_paid_price_even_with_free_recognition(self):
        box = (0, 0, 10, 10)
        self.image = {
            pet.CARE_MODAL: ("照顾宠物", box),
            pet.CARE_STIGMA_COST: ("50", box),
            (pet.CARE_CONFIRM, "override"): ("免费照顾", box),
        }
        run = pet._PetDailyRun(self.context)
        with patch.object(run, "_return_to") as leave:
            self.assertFalse(run.run({"claim_lobby_gift": False, "free_adopt": False}))
        self.controller.post_click.assert_not_called()
        leave.assert_not_called()

    def test_pet_care_popup_disappearance_is_uncertain(self):
        box = (0, 0, 10, 10)
        self.image = {pet.CARE_MODAL: ("照顾宠物", box), (pet.CARE_CONFIRM, "override"): ("免费照顾", box)}
        self.transitions[(5, 5)] = ({pet.PET_DETAIL: ("好感度", box)}, True)
        run = pet._PetDailyRun(self.context)
        with patch.object(run, "_return_to") as leave:
            self.assertFalse(run.run({"claim_lobby_gift": False, "free_adopt": False}))
        self.controller.post_click.assert_called_once_with(5, 5)
        leave.assert_not_called()

    def test_arena_failed_flag_purchase_never_replays(self):
        prepare = {"Find_SweepBtn": ("", (0, 0, 10, 10))}
        buy = {"Find_BuyFlagPopup": ("", (10, 0, 10, 10)), "Find_BuyFlagBtn": ("", (20, 0, 10, 10))}
        self.image = prepare
        self.transitions[(5, 5)] = (buy, True)
        self.transitions[(25, 5)] = (buy, False)
        arena = ArenaCore()
        with patch.object(arena, "_back_to_home") as home:
            self.assertFalse(arena._run(self.context, 2))
        self.assertEqual(arena.awaiting, "购旗")
        self.assertEqual(self.controller.post_click.call_args_list, [call(5, 5), call(25, 5)])
        home.assert_not_called()

    def test_labyrinth_unconfirmed_purchase_keeps_pending_and_skips_cleanup(self):
        shop = LabyrinthShopRun()
        dialog = Mock()
        dialog.buy_title.return_value = (800, 255, 100, 30)
        dialog.dialog_cancel.return_value = (570, 732, 300, 76)
        dialog.dialog_confirm.return_value = (905, 732, 444, 76)
        recognized_text = [
            ((740, 480, 190, 32), "下级装备强化石"),
            ((960, 744, 240, 48), "19,800 购买"),
        ]

        dialog.box.side_effect = lambda node, *args: (920, 730, 30, 30) if node == 'Find_LabRowGold' else None
        dialog.words_with_boxes.return_value = [(label, box) for box, label in recognized_text]
        dialog.dispatch_box.side_effect = lambda box, reverify, **kwargs: self.labyrinth_frame().dispatch_box(box, reverify, **kwargs)
        self.transitions[(5, 5)] = ({}, True)
        self.transitions[(1127, 770)] = ({}, False)
        with (
            patch.object(lab_navigation, "select_region", return_value=True),
            patch.object(
                lab_navigation, "explore",
                side_effect=lambda run: lab_purchase.purchase(
                    run, self.labyrinth_frame(), (0, 0, 10, 10), "下级装备强化石", 19_800, 30_000,
                ),
            ),
            patch.object(lab_purchase, "frames", side_effect=(iter([dialog]), iter([]))),
            patch.object(shop, "exit_home") as home,
        ):
            self.assertFalse(shop.run(self.context, SimpleNamespace(custom_action_param={})))
        dialog.words_with_boxes.assert_called_once_with("OCR_LabText", (560, 250, 810, 578))
        self.assertEqual(self.controller.post_click.call_args_list, [call(5, 5), call(1127, 770)])
        home.assert_not_called()

    def test_arena_purchase_limit_after_popup_transition_returns_home(self):
        generic = {"Find_BuyFlagPopup": ("", (10, 0, 10, 10))}
        limit = {
            **generic, "Find_BuyLimitFlag": ("", (20, 0, 10, 10)),
            "Find_BuyCancelBtn": ("", (30, 0, 10, 10)),
        }
        home = {"HomeFlag": ("", (0, 0, 10, 10))}
        self.transitions[(35, 5)] = (home, True)
        frames = iter([generic, limit, limit])
        capture = self.controller.post_screencap.return_value.wait.return_value.get
        capture.side_effect = lambda: next(frames, self.image)
        self.assertTrue(ArenaCore()._run(self.context, 2))
        self.controller.post_click.assert_called_once_with(35, 5)

    def test_arena_purchase_limit_rejects_pending_battle_start(self):
        self.image = {"Find_BattleStartBtn": ("", (0, 0, 10, 10))}
        limit = {
            "Find_BuyLimitFlag": ("", (20, 0, 10, 10)),
            "Find_BuyCancelBtn": ("", (30, 0, 10, 10)),
        }
        self.transitions.update({
            (5, 5): (limit, True),
            (35, 5): ({"HomeFlag": ("", (0, 0, 10, 10))}, True),
        })
        arena = ArenaCore()
        self.assertTrue(arena._run(self.context, 2))
        self.assertIsNone(arena.awaiting)
        self.assertEqual(self.controller.post_click.call_args_list, [call(5, 5), call(35, 5)])

    def test_arena_pending_start_does_not_click_network_retry(self):
        prepare = {"Find_BattleStartBtn": ("", (0, 0, 10, 10))}
        lost = {"OCR_NetInGameDisconnect": ("", (10, 0, 10, 10)), "OCR_NetPopupActionBtn": ("", (20, 0, 10, 10))}
        self.image = prepare
        self.transitions[(5, 5)] = (lost, True)
        arena = ArenaCore()
        with patch.object(arena, "_back_to_home") as home:
            self.assertFalse(arena._run(self.context, 2))
        self.assertEqual(arena.awaiting, "出战")
        self.assertTrue(arena.disconnected)
        self.controller.post_click.assert_called_once_with(5, 5)
        self.assertFalse(arena._send(arena.screen.capture(), "出战", (0, 0, 10, 10)))
        home.assert_not_called()

    def test_arena_equipment_tip_preserves_pending_start(self):
        for has_prompt, blocked in ((True, False), (False, False), (False, True)):
            with self.subTest(has_prompt=has_prompt, blocked=blocked):
                arena = ArenaCore()
                arena.screen = _ArenaScreen(self.context, _ControllerActionFailed)
                arena._net_guard = _NetGuard()
                arena.awaiting = "出战"
                self.image = {"Find_EquipTipConfirm": ("", (20, 0, 10, 10))}
                if has_prompt:
                    self.image["OCR_ArenaEquipTipPrompt"] = ("不再显示", (0, 0, 10, 10))
                if blocked:
                    self.image["OCR_NetSystemErrorPopup"] = ("", (0, 0, 10, 10))
                self.transitions[(25, 5)] = ({}, True)
                self.controller.post_click.reset_mock()
                frame = arena.screen.capture()
                with patch.object(arena, "_frames", return_value=[frame]), \
                        patch.object(arena, "_network_popup", wraps=arena._network_popup) as network_popup:
                    self.assertEqual(arena._one_fight(), "failed")
                if has_prompt:
                    network_popup.assert_not_called()
                else:
                    self.assertIn(call(frame), network_popup.call_args_list)
                self.assertEqual(arena.awaiting, "出战")
                self.assertEqual(self.controller.post_click.call_args_list, [] if blocked else [call(25, 5)])

    def test_arena_slot_recognition_at_deadline_cannot_send_challenge(self):
        arena = ArenaCore()
        arena.screen = _ArenaScreen(self.context, _ControllerActionFailed)
        arena.awaiting = None
        box = (0, 0, 10, 10)
        self.image = {"Find_NpcSwitch": ("", box), "Find_ArenaConfirmReady": ("", box)}
        self.transitions[(690, 336)] = (self.image, True)

        def slow_count(*args):
            if args[0] == "Find_ArenaConfirmReady":
                self.advance(4.5)
            return self.recognize(*args)

        self.context.run_recognition.side_effect = slow_count
        self.assertFalse(arena._challenge(arena.screen.capture()))
        self.assertIsNone(arena.screen.deadline)
        self.assertIsNone(arena.awaiting)
        self.controller.post_click.assert_called_once_with(690, 336)

    def test_arena_challenge_rechecks_after_slow_recognition_without_disconnect_ocr(self):
        arena = ArenaCore()
        arena.screen = _ArenaScreen(self.context, _ControllerActionFailed)
        arena.awaiting = None
        box = (0, 0, 10, 10)
        preparing = {"Find_NpcSwitch": ("", box), "Find_ArenaConfirmReady": ("", box)}
        latest = preparing | {"Find_ArenaConfirmReady": ("", (20, 0, 10, 10))}
        self.transitions[(690, 336)] = (preparing, True)
        self.transitions[(25, 5)] = ({}, True)

        def recognize(node, image):
            if node == "Find_ArenaConfirmReady" and image is preparing:
                self.advance(3.0)
                self.image = latest
            return self.recognize(node, image)

        self.context.run_recognition.side_effect = recognize
        self.assertTrue(arena._challenge(arena.screen.capture()))
        self.assertEqual(self.controller.post_click.call_args_list, [call(690, 336), call(25, 5)])
        self.assert_no_disconnect_ocr()

    def test_arena_bad_captures_stop_at_business_deadline(self):
        for method, failure in (("_one_fight", "failed"), ("_wait_list_ready", (None, None))):
            with self.subTest(method=method):
                arena = ArenaCore()
                arena.screen = _ArenaScreen(self.context, _ControllerActionFailed)
                arena.awaiting = None
                self.image = None
                start = self.now
                with patch.object(arena, "_recover", return_value=False):
                    self.assertEqual(getattr(arena, method)(), failure)
                self.assertAlmostEqual(self.now - start, 8)
                self.controller.post_click.assert_not_called()

    def test_arena_reads_flags_without_counting_adjacent_currencies(self):
        arena = ArenaCore()
        arena.screen = FrameSession(self.context, _ControllerActionFailed)
        for reading, count in (
            ("5/5", 5), ("10/5", 10), ("旗帜 5", 5), ("旗帜：5/5", 5),
            ("5/54,723", 5), ("4/54,683", 4), ("0/54,723", 0),
            (" 10 ／ 5 14，723 ", 10),
            ("105,032,160", None), ("4,723", None), ("5/10", None), ("5/54", None),
        ):
            with self.subTest(reading=reading):
                self.context.run_recognition.reset_mock()
                self.image = {("Find_NpcSwitch", "override"): (reading, (762, 19, 120, 55))}
                self.assertEqual(arena._flag_count(arena.screen.capture()), count)
                self.context.run_recognition.assert_called_once()
                override = self.context.run_recognition.call_args.args[2]
                self.assertEqual(override["Find_NpcSwitch"]["recognition"]["param"]["roi"], [660, 0, 240, 95])

    def test_arena_confirms_purchase_with_merged_flag_ocr_after_network_recovers(self):
        prepare = {"Find_SweepBtn": ("", (0, 0, 10, 10))}
        buy = {"Find_BuyFlagPopup": ("", (10, 0, 10, 10)), "Find_BuyFlagBtn": ("", (20, 0, 10, 10))}
        lost = {"OCR_NetSystemErrorPopup": ("", (30, 0, 10, 10)), "OCR_NetSystemConfirmBtn": ("", (40, 0, 10, 10))}
        refreshed = {"Find_SweepBtn": ("", (50, 0, 10, 10))}
        self.image = prepare
        self.transitions[(5, 5)] = (buy, True)
        self.transitions[(25, 5)] = (lost, True)
        self.transitions[(55, 5)] = ({"Find_SweepResult": ("", (70, 0, 10, 10))}, True)
        capture = self.controller.post_screencap.return_value.wait.return_value.get
        missed = 0
        readings = ["5/54,723", "5/54,723", "4/54,683", "5/54,723", "5/54,723", "5/54,723"]

        def get_frame():
            nonlocal missed
            if self.image is lost:
                missed += 1
                if missed == 3:
                    self.image = refreshed
            if self.image is refreshed:
                self.assertEqual(self.controller.post_click.call_args_list, [call(5, 5), call(25, 5)])
                self.assertTrue(readings, "连续三帧读到 5 面旗帜后应已确认购旗")
                return {**refreshed, ("Find_NpcSwitch", "override"): (readings.pop(0), (762, 19, 120, 55))}
            return self.image

        capture.side_effect = get_frame
        arena = ArenaCore()
        with patch.object(arena, "_settle_battle", return_value=True), patch.object(arena, "_back_to_home", return_value=True):
            self.assertTrue(arena._run(self.context, 1))
        self.assertIsNone(arena.awaiting)
        self.assertFalse(readings)
        self.assertEqual(self.controller.post_click.call_args_list, [call(5, 5), call(25, 5), call(55, 5)])

    def test_arena_buy_flag_resumes_on_prepare_page_without_top_flag_ocr(self):
        prepare = {"Find_BattleStartBtn": ("", (0, 0, 10, 10)), ("Find_NpcSwitch", "override"): ("剪", (762, 19, 120, 55))}
        buy = {"Find_BuyFlagPopup": ("", (10, 0, 10, 10)), "Find_BuyFlagBtn": ("", (20, 0, 10, 10))}
        refreshed = {"Find_BattleStartBtn": ("", (50, 0, 10, 10)), ("Find_NpcSwitch", "override"): ("蘭", (762, 19, 120, 55))}
        self.image = prepare
        self.transitions[(5, 5)] = (buy, True)
        self.transitions[(25, 5)] = (refreshed, True)
        self.transitions[(55, 5)] = ({"Find_InBattleIcon": ("", (70, 0, 10, 10))}, True)
        arena = ArenaCore()
        with patch.object(arena, "_fight_real", return_value=True), patch.object(arena, "_back_to_home", return_value=True):
            self.assertTrue(arena._run(self.context, 1))
        self.assertIsNone(arena.awaiting)
        self.assertEqual(self.controller.post_click.call_args_list, [call(5, 5), call(25, 5), call(55, 5)])

    def test_arena_buy_flag_allows_retry_when_unfilled_and_stops_at_cap(self):
        prepare = {"Find_BattleStartBtn": ("", (0, 0, 10, 10))}
        buy = {
            "Find_BuyFlagPopup": ("", (10, 0, 10, 10)),
            "Find_BuyFlagBtn": ("", (20, 0, 10, 10)),
            "Find_BuyCancelBtn": ("", (60, 0, 10, 10)),
        }
        self.image = prepare
        self.transitions[(5, 5)] = (buy, True)
        self.transitions[(25, 5)] = (prepare, True)
        self.transitions[(65, 5)] = (prepare, True)
        arena = ArenaCore()
        with patch.object(arena, "_back_to_home", return_value=True):
            self.assertTrue(arena._run(self.context, 2))
        self.assertIsNone(arena.awaiting)
        self.assertEqual(
            self.controller.post_click.call_args_list,
            [call(5, 5), call(25, 5), call(5, 5), call(25, 5), call(5, 5), call(65, 5)],
        )

    def test_arena_recovery_reuses_popup_body_and_button_from_observed_frame(self):
        arena = ArenaCore()
        arena.screen = FrameSession(self.context, _ControllerActionFailed)
        arena._net_guard = _NetGuard()
        arena.awaiting = None
        body, button = "OCR_NetInGameDisconnect", "OCR_NetPopupActionBtn"
        lost = self.image = {body: ("", (0, 0, 10, 10)), button: ("", (20, 0, 10, 10))}
        self.transitions[(25, 5)] = ({}, True)
        frame = arena.screen.capture()
        evidence = arena._network_popup(frame)
        self.controller.post_click.assert_not_called()
        self.assertTrue(arena._recover(frame, evidence))
        nodes = [c.args[0] for c in self.context.run_recognition.call_args_list if c.args[1] is lost]
        self.assertEqual(nodes.count(body), 1)
        self.assertEqual(nodes.count(button), 1)
        self.controller.post_click.assert_called_once_with(25, 5)

    def test_arena_resumes_after_disconnect_during_slot_selection(self):
        box = (0, 0, 10, 10)
        self.image = {"Find_NpcSwitch": ("", box), "Find_ArenaConfirm": ("", box)}
        self.transitions[(690, 336)] = ({
            "OCR_NetSystemErrorPopup": ("", box), "OCR_NetSystemConfirmBtn": ("", (20, 0, 10, 10)),
        }, True)
        self.transitions[(25, 5)] = ({"Find_SweepBtn": ("", (30, 0, 10, 10))}, True)
        self.transitions[(35, 5)] = ({"Find_SweepResult": ("", box)}, True)
        arena = ArenaCore()
        with patch.object(arena, "_settle_battle", return_value=True), patch.object(arena, "_back_to_home", return_value=True):
            self.assertTrue(arena._run(self.context, 1))
        self.assertEqual(self.controller.post_click.call_args_list, [call(690, 336), call(25, 5), call(35, 5)])

    def test_arena_unknown_window_defers_title_to_final_diagnostic(self):
        arena = ArenaCore()
        arena.screen = _ArenaScreen(self.context, _ControllerActionFailed)
        arena._net_guard = _NetGuard()
        arena.awaiting = None
        arena._next_popup_probe = float("-inf")
        start = self.now
        seen = []

        def recognize(node, image):
            seen.append((node, self.now - start))
            return None

        self.context.run_recognition.side_effect = recognize
        self.assertEqual(arena._wait_list_ready(), (None, None))
        title_times = [t for node, t in seen if node == "OCR_NetTitleScreen"]
        self.assertEqual(len(title_times), 1)
        self.assertGreaterEqual(title_times[0], 8.0)
        self.controller.post_click.assert_not_called()

    def test_arena_slow_recognition_ends_window_before_next_node(self):
        arena = ArenaCore()
        arena.screen = _ArenaScreen(self.context, _ControllerActionFailed)
        arena.awaiting = None

        def slow(*args):
            self.advance(8.1)
            return SimpleNamespace(hit=True, box=(0, 0, 10, 10))

        self.context.run_recognition.side_effect = slow
        with patch.object(arena, "_recover", return_value=False) as diagnostic:
            self.assertEqual(arena._wait_list_ready(), (None, None))
        diagnostic.assert_called_once()
        self.assertTrue(diagnostic.call_args.kwargs["force"])
        self.context.run_recognition.assert_called_once()
        self.controller.post_click.assert_not_called()

    def test_all_pending_arena_operations_can_only_observe_disconnect(self):
        arena = ArenaCore()
        arena.screen = FrameSession(self.context, _ControllerActionFailed)
        arena._net_guard = _NetGuard()
        self.image = {node: ("", (0, 0, 10, 10)) for node in (
            "OCR_NetInGameDisconnect", "OCR_NetPopupActionBtn",
        )}
        for kind in ("购旗", "发起挑战", "出战"):
            arena.awaiting = kind
            frame = arena.screen.capture()
            self.assertTrue(arena._pending_network(frame))
            self.assertTrue(arena.disconnected)
            with self.assertRaises(_NetRecoveryFailed):
                arena._recover(frame, force=True)
        self.controller.post_click.assert_not_called()

    def test_arena_hot_path_skips_network_ocr(self):
        box = (0, 0, 10, 10)
        listing = {"Find_NpcSwitch": ("", box), "Find_ArenaConfirm": ("", box)}
        confirm_ready = {"Find_NpcSwitch": ("", box), "Find_ArenaConfirmReady": ("", (10, 0, 10, 10))}
        prepare = {"Find_SweepBtn": ("", (20, 0, 10, 10)), ("Find_NpcSwitch", "override"): ("5/5", (762, 19, 120, 55))}
        result = {"Find_SweepResult": ("", (30, 0, 10, 10)), "Find_SweepConfirm": ("", (40, 0, 10, 10))}
        self.image = listing
        self.transitions[(690, 336)] = (confirm_ready, True)
        self.transitions[(15, 5)] = (prepare, True)
        self.transitions[(25, 5)] = (result, True)
        self.transitions[(45, 5)] = (listing, True)
        arena = ArenaCore()
        with (
            patch.object(arena, "_network_popup", wraps=arena._network_popup) as network,
            patch.object(arena, "_pending_network", wraps=arena._pending_network) as pending_net,
            patch.object(arena, "_back_to_home", return_value=True),
        ):
            self.assertTrue(arena._run(self.context, 1))
        network.assert_not_called()
        pending_net.assert_not_called()
        self.assertIsNone(arena.awaiting)
        self.assertEqual(
            self.controller.post_click.call_args_list,
            [call(690, 336), call(15, 5), call(25, 5), call(45, 5)],
        )

    def test_arena_sweep_confirm_without_victory_completes_pending_battle(self):
        box = (0, 0, 10, 10)
        listing = {"Find_NpcSwitch": ("", box), "Find_ArenaConfirm": ("", box)}
        result = {**listing, "Find_SweepConfirm": ("", (40, 0, 10, 10))}
        self.transitions[(45, 5)] = (listing, True)
        for kind in ("出战", "购旗"):
            with self.subTest(kind=kind):
                self.image = result
                self.controller.post_click.reset_mock()
                arena = ArenaCore()
                arena.screen = _ArenaScreen(self.context, _ControllerActionFailed)
                arena._net_guard = arena.screen.net
                arena.awaiting = kind
                arena._bought = False
                with patch.object(arena, "_pending_network") as pending_network:
                    self.assertEqual(arena._one_fight(), "ok")
                self.assertIsNone(arena.awaiting)
                self.assertEqual(arena._bought, kind == "购旗")
                self.assertIs(self.image, listing)
                pending_network.assert_not_called()
                self.controller.post_click.assert_called_once_with(45, 5)

    def test_arena_settlement_waits_for_two_consecutive_exit_frames_after_confirm(self):
        box = (0, 0, 10, 10)
        result = {"Find_SweepConfirm": ("", box)}
        listing = {"Find_NpcSwitch": ("", box), "Find_ArenaConfirm": ("", box)}
        preparing = {"Find_SweepBtn": ("", box)}
        self.transitions[(5, 5)] = (listing, True)

        for destination in (listing, preparing):
            with self.subTest(destination=destination):
                screens = (result, destination, result, destination, {}, destination, destination)
                capture = self.controller.post_screencap.return_value.wait.return_value.get
                capture.reset_mock(side_effect=True)
                capture.side_effect = iter(screens)
                self.controller.post_click.reset_mock()
                arena = ArenaCore()
                arena.screen = _ArenaScreen(self.context, _ControllerActionFailed)
                arena._net_guard = arena.screen.net

                self.assertTrue(arena._settle_battle())
                self.assertEqual(capture.call_count, len(screens))
                self.controller.post_click.assert_called_once_with(5, 5)

    def test_arena_real_fight_skips_list_checks_until_result(self):
        box = (0, 0, 10, 10)
        listing = {"Find_NpcSwitch": ("", box), "Find_ArenaConfirm": ("", box)}
        battle = {**listing, "Find_InBattleIcon": ("", box)}
        result = {"Find_InBattleIcon": ("", box), "Find_AutoDoneConfirm": ("", (10, 0, 10, 10))}
        self.controller.post_screencap.return_value.wait.return_value.get.side_effect = iter(
            (battle, result, result, listing, listing)
        )
        self.transitions[(15, 5)] = (listing, True)
        arena = ArenaCore()
        arena.screen = FrameSession(self.context, _ControllerActionFailed)

        arena._net_guard = _NetGuard()
        arena.screen.deadline = None
        self.assertTrue(arena._fight_real())

        checked = self.context.run_recognition.call_args_list
        battle_nodes = [entry.args[0] for entry in checked if entry.args[1] is battle]
        self.assertEqual(battle_nodes[:3], ["Find_InBattleIcon", "Find_AutoDoneConfirm", "Find_SweepResult"])
        self.assertNotIn("Find_NpcSwitch", battle_nodes)
        self.controller.post_click.assert_called_once_with(15, 5)

    def test_arena_back_to_home_skips_network_ocr_on_normal_and_slow_returns(self):
        box = (0, 0, 10, 10)
        home = {"HomeFlag": ("", box)}
        entry = {"Find_NormalArenaEntry": ("", box)}
        listing = {"Find_NpcSwitch": ("", box), "Find_ArenaConfirm": ("", box)}
        prepare = {"Find_SweepBtn": ("", box)}
        limit = {"Find_BuyLimitFlag": ("", box), "Find_BuyCancelBtn": ("", (10, 0, 10, 10))}
        self.transitions = {(5, 5): (limit, True), (15, 5): (prepare, True)}
        capture = self.controller.post_screencap.return_value.wait.return_value.get

        for capture_delay in (0.0, 4.8):
            with self.subTest(capture_delay=capture_delay):
                start = self.now
                self.image = {"Find_RankClose": ("", box)}
                pages = iter((listing, entry, home))
                self.controller.post_click.reset_mock()
                self.controller.post_press_key.reset_mock()

                def get_frame():
                    self.advance(1.5 if self.image is home and capture_delay else capture_delay)
                    return self.image

                def press_back(key):
                    self.assertEqual(key, KEY_BACK)
                    self.image = next(pages)
                    return Mock(wait=Mock(return_value=SimpleNamespace(succeeded=True)))

                capture.side_effect = get_frame
                self.controller.post_press_key.side_effect = press_back
                arena = ArenaCore()
                with patch.object(arena, "_network_popup", wraps=arena._network_popup) as network:
                    self.assertTrue(arena._run(self.context, 0))
                network.assert_not_called()
                self.assertEqual(self.controller.post_click.call_args_list, [call(5, 5), call(15, 5)])
                self.assertEqual(self.controller.post_press_key.call_args_list, [call(KEY_BACK)] * 3)
                if capture_delay:
                    self.assertGreater(self.now - start, 25)

    def test_arena_back_to_home_recovers_disconnect_with_or_without_page_match(self):
        box = (0, 0, 10, 10)
        prepare = {"Find_BattleStartBtn": ("", box)}
        entry = {"Find_NormalArenaEntry": ("", box)}
        home = {"HomeFlag": ("", box)}
        disconnect = {
            "OCR_NetInGameDisconnect": ("", box),
            "OCR_NetPopupActionBtn": ("", (20, 0, 10, 10)),
        }
        for covered_page, recovered_page in (({}, entry), (prepare, home)):
            with self.subTest(covered_page=bool(covered_page)):
                self.image = prepare
                pages = iter((covered_page | disconnect, home))
                self.transitions[(25, 5)] = (recovered_page, True)
                self.controller.post_click.reset_mock()
                self.controller.post_press_key.reset_mock()

                def press_back(key):
                    self.assertEqual(key, KEY_BACK)
                    self.image = next(pages)
                    return Mock(wait=Mock(return_value=SimpleNamespace(succeeded=True)))

                self.controller.post_press_key.side_effect = press_back
                arena = ArenaCore()
                self.assertTrue(arena._run(self.context, 0))
                self.controller.post_click.assert_called_once_with(25, 5)
                expected_presses = 2 if recovered_page is entry else 1
                self.assertEqual(self.controller.post_press_key.call_args_list, [call(KEY_BACK)] * expected_presses)

    def test_labyrinth_purchase_rejects_wrong_item_or_substring_price(self):
        for words in (["其他商品", "100"], ["目标商品", "10000"], ["目标商品"]):
            with self.subTest(words=words):
                self.controller.post_click.reset_mock()
                shop = LabyrinthShopRun()
                shop.context = self.context
                shop.blocked = None
                shop.awaiting_purchase = False
                dialog = Mock()
                dialog.buy_title.return_value = (0, 0, 10, 10)
                dialog.dialog_cancel.return_value = (10, 0, 10, 10)
                dialog.dialog_confirm.return_value = (20, 0, 10, 10)
                dialog.box.side_effect = lambda node, *args: (930, 730, 30, 30) if node == "Find_LabRowGold" else None
                dialog.words_with_boxes.return_value = [(word, (950, 740, 100, 30)) for word in words]
                current = self.labyrinth_frame()
                dialog.screen, dialog.frame = current.screen, current.frame
                self.transitions[(5, 5)] = ({}, True)
                self.transitions[(15, 5)] = ({}, True)
                with patch.object(lab_purchase, "frames", return_value=iter([dialog])):
                    self.assertIsNone(lab_purchase.purchase(shop, self.labyrinth_frame(), (0, 0, 10, 10), "目标商品", 100, 200))
                dialog.words_with_boxes.assert_called_once_with("OCR_LabText", (560, 250, 810, 578))
                self.assertIn("购买弹窗内容与目标不符", shop.blocked)
                self.assertEqual(self.controller.post_click.call_args_list, [call(5, 5), call(15, 5)])

    def test_labyrinth_retry_waits_for_frame_captured_after_cooldown(self):
        run = LabyrinthShopRun()
        run.context = self.context
        run.awaiting_purchase = False
        run.blocked = None
        first, retry = (0, 0, 10, 10), (20, 0, 10, 10)
        self.transitions.update({(5, 5): ({}, True), (25, 5): ({}, True)})
        click = self.controller.post_click.side_effect

        def slow_click(x, y):
            self.advance(0.4)
            return click(x, y)

        self.controller.post_click.side_effect = slow_click

        def confirmation_frames(*args):
            self.advance(1.7)
            early = Mock(captured_at=self.now)
            early.buy_title.return_value = early.dialog_cancel.return_value = None

            yield early
            self.advance(1.0)
            ready = self.labyrinth_frame()
            yield ready

        initial = self.labyrinth_frame()
        with (
            patch.object(lab_purchase, "frames", side_effect=confirmation_frames),
            patch.object(run, "_handle_network_popup", return_value=None) as network,
            patch.object(lab_purchase, "_purchase_row", return_value=retry) as relocate,
        ):
            self.assertIsNone(lab_purchase.purchase(run, initial, first, "目标商品", 100, 200))
        network.assert_called_once()
        relocate.assert_called_once()
        self.assertGreaterEqual(relocate.call_args.args[1].captured_at, 102.2)
        self.assertEqual(self.controller.post_click.call_args_list, [call(5, 5), call(25, 5)])

    def test_labyrinth_lingering_start_and_stale_transition_cannot_relaunch(self):
        shop = LabyrinthShopRun()
        shop.context = self.context
        shop.entered = shop.done = shop.limit = False
        shop.blocked = None
        self.image = {"OCR_LabBattleStart": ("战斗开始", (10, 10, 20, 20))}
        self.transitions[(20, 20)] = (self.image, True)

        def sequence(*_):
            yield self.labyrinth_frame()
            self.advance(2.0)
            yield self.labyrinth_frame()

        with patch.object(lab_navigation, "frames", sequence):
            lab_navigation.explore(shop)
        self.controller.post_click.assert_called_once_with(20, 20)
        stale = self.labyrinth_frame()
        self.advance(1)
        self.image = dict(self.image, Find_LabMoraleSmiley=("", (0, 0, 8, 8)))
        self.assertIs(stale.dispatch_box((10, 10, 20, 20), lab_navigation._start_button), ActionOutcome.DEFERRED)
        self.controller.post_click.assert_called_once_with(20, 20)

    def test_labyrinth_failed_start_click_does_not_mark_entered(self):
        shop = LabyrinthShopRun()
        shop.context = self.context
        shop.blocked = None
        shop.entered = shop.done = shop.limit = shop.teleported = shop.teleport_armed = False
        self.image = {"OCR_LabBattleStart": ("战斗开始", (10, 10, 20, 20))}
        frame = self.labyrinth_frame()
        self.transitions[(20, 20)] = ({}, False)
        with patch.object(lab_navigation, "frames", return_value=iter([frame])):
            lab_navigation.explore(shop)
        self.assertFalse(shop.entered)
        self.assertEqual(shop.blocked, "点击迷宫战斗开始失败")


if __name__ == "__main__":
    unittest.main()
