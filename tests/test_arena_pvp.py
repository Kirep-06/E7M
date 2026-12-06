import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "agent"))

from arena_pvp_action import ArenaPvpOptions, ArenaPvpSession
from battle_common import BattleError, BattleStopped
from agent_common import KEY_BACK
from weak_net import ActionOutcome, OperationStatus, PendingOperation, RecoveryStatus


PLAYER_LIST = "ArenaPvpPlayerList"
OPPONENT = "OCR_ArenaPvpOpponentBattle"
CHALLENGE = "OCR_ArenaPvpChallengeBtn"
START = "ArenaPvpStart"
FIELD = "Find_BattleInProgress"
AUTO_OFF = "Find_BattleAutoOff"
OUTCOME = "OCR_ArenaPvpOutcome"
CONFIRM = "ArenaPvpResultConfirm"
FREE = "OCR_ArenaPvpFreeRefresh"
COOLDOWN = "OCR_ArenaPvpRefreshCooldown"
FLAG_OFFER = "ArenaPvpFlagOffer"
FLAG_BUY = "ArenaPvpFlagBuy"
FLAG_CANCEL = "ArenaPvpFlagCancel"
FLAG_LIMIT = "ArenaPvpFlagLimit"
FRIENDSHIP = "OCR_ArenaPvpFriendshipOption"
SHORTAGE = "OCR_ArenaPvpFriendshipShortage"
EQUIP = "ArenaPvpEquipPopup"
EQUIP_CONTINUE = "ArenaPvpEquipContinue"
HOME_ENTRY = "OCR_ArenaPvpHomeEntry"
RANK = "ArenaPvpRankPopup"
RANK_CLOSE = "ArenaPvpRankClose"
ARENA_TITLE = "OCR_ArenaPvpArenaTitle"
NORMAL_ENTRY = "ArenaPvpNormalEntry"
PLAYER_SWITCH = "OCR_ArenaPvpPlayerSwitch"

BUTTONS = (AUTO_OFF, OPPONENT, CHALLENGE, START, CONFIRM, FREE, FLAG_BUY, FLAG_CANCEL,
           EQUIP_CONTINUE, HOME_ENTRY, RANK_CLOSE, PLAYER_SWITCH, NORMAL_ENTRY)
BOXES = {node: (index * 20, 0, 10, 10) for index, node in enumerate(BUTTONS)}
SELECT_OPPONENT = [(PLAYER_LIST, OPPONENT), (PLAYER_LIST, CHALLENGE), (START,)]


class ArenaPvpOptionsTests(unittest.TestCase):
    def test_defaults_and_string_parameters(self):
        self.assertEqual(ArenaPvpOptions.from_param(None), ArenaPvpOptions(1, True, 2, 2))
        options = ArenaPvpOptions.from_param(
            '{"max_runs":"0","buy_flag_with_friendship":"False","max_refreshes":0,"max_losses":"1"}'
        )
        self.assertEqual(options, ArenaPvpOptions(0, False, 0, 1))

    def test_invalid_parameters(self):
        for raw in (
            "[1]", "{", 5, {"unknown": 2}, {"max_runs": -1}, {"max_runs": True},
            {"max_refreshes": -1}, {"max_refreshes": 1.5}, {"max_losses": 0},
            {"buy_flag_with_friendship": 1}, {"buy_flag_with_friendship": "yes"},
        ):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                ArenaPvpOptions.from_param(raw)


class ArenaPvpSessionTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        clock = patch("arena_pvp_action.time.monotonic", side_effect=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)
        recovery = patch("battle_common.recover_battle_network", return_value=RecoveryStatus.OK)
        self.recover = recovery.start()
        self.addCleanup(recovery.stop)
        self.controller = Mock()
        self.controller.post_screencap.side_effect = self.capture
        self.controller.post_click.side_effect = self.click
        self.controller.post_click_key.return_value.wait.return_value.succeeded = True
        self.context = SimpleNamespace(
            tasker=SimpleNamespace(controller=self.controller, stopping=False),
            run_recognition=Mock(side_effect=self.recognize),
        )
        self.failed_clicks = set()

    def session(self, scenes, **options):
        self.scenes = iter(scenes)
        session = ArenaPvpSession(self.context, ArenaPvpOptions.from_param(options))
        session.sleep = lambda _seconds: self.advance_clock()
        return session

    def advance_clock(self, seconds=1):
        self.now += seconds

    def slow_recognition(self, target, seconds=2.3):
        def recognize(node, image, override=None):
            if node == target and node in self.visible:
                self.advance_clock(seconds)
            return self.recognize(node, image, override)

        self.context.run_recognition.side_effect = recognize

    def capture(self):
        scene = next(self.scenes, None)
        self.assertIsNotNone(scene, "竞技场流程未在预期的画面内结束")
        if scene == "stop":
            self.context.tasker.stopping = True
            scene = ()
        self.visible = scene if isinstance(scene, dict) else dict.fromkeys(scene, "")
        self.image = np.zeros((16, 16, 3), dtype=np.uint8)
        job = SimpleNamespace(succeeded=True, get=lambda: self.image)
        return SimpleNamespace(wait=lambda: job)

    def recognize(self, node, image, _override=None):
        self.assertIs(image, self.image)
        if node in self.visible:
            return SimpleNamespace(hit=True, box=BOXES.get(node), best_result=SimpleNamespace(text=self.visible[node]))

    def click(self, x, y):
        succeeded = (x, y) not in self.failed_clicks
        return SimpleNamespace(wait=lambda: SimpleNamespace(succeeded=succeeded))

    def assert_clicks(self, *nodes):
        self.assertEqual(
            self.controller.post_click.call_args_list,
            [call(BOXES[node][0] + 5, 5) for node in nodes],
        )

    def test_return_home_advances_when_the_layer_changes(self):
        title = "OCR_ArenaPvpArenaTitle"
        entry = "ArenaPvpNormalEntry"
        menu = "OCR_ArenaPvpBattleMenu"
        popup = (RANK, RANK_CLOSE, PLAYER_LIST, title)
        session = self.session([
            (START,), (START,), popup, popup, (PLAYER_LIST, title), (title,),
            (entry,), (menu,), ("HomeFlag",),
        ])
        session.sleep = self.advance_clock
        keys = []
        key_job = self.controller.post_click_key.return_value
        self.controller.post_click_key.side_effect = lambda _key: keys.append(tuple(self.visible)) or key_job

        self.assertTrue(session.return_home())
        self.assert_clicks(RANK_CLOSE)
        self.assertEqual(keys, [(START,), (PLAYER_LIST, title), (title,), (entry,), (menu,)])
        self.assertEqual(self.controller.post_click_key.call_args_list, [call(KEY_BACK)] * 5)
        self.assertAlmostEqual(self.now, 8 * 0.15)
        self.recover.assert_not_called()

    def test_return_home_retries_cancel_only_if_flag_popup_is_still_visible(self):
        for popup in (FLAG_LIMIT, FLAG_OFFER):
            for still_visible in (False, True):
                with self.subTest(popup=popup, still_visible=still_visible):
                    self.controller.post_click.reset_mock()
                    dialog = (popup, FLAG_CANCEL)
                    tail = [dialog] * 4 if still_visible else []
                    session = self.session(
                        [*SELECT_OPPONENT, dialog, *tail, (PLAYER_LIST,), ("HomeFlag",)],
                        buy_flag_with_friendship=False,
                    )
                    with self.assertRaises(BattleStopped):
                        session.play()
                    session.sleep = self.advance_clock

                    self.assertTrue(session.return_home())
                    cancels = [FLAG_CANCEL] * (2 if still_visible else 1)
                    self.assert_clicks(OPPONENT, CHALLENGE, START, *cancels)
        self.recover.assert_not_called()

    def test_return_home_unknown_page_waits_for_recovery_gate(self):
        session = self.session([(), (), (), ("HomeFlag",)])
        session.sleep = self.advance_clock
        key_job = self.controller.post_click_key.return_value

        def back(_key):
            self.assertEqual(self.controller.post_screencap.call_count, session.recovery_gate.threshold)
            self.recover.assert_called_once()
            return key_job

        self.controller.post_click_key.side_effect = back
        self.assertTrue(session.return_home())
        self.controller.post_click_key.assert_called_once_with(KEY_BACK)
        self.assert_clicks()

    def test_return_home_uses_network_recovery_before_touching_unknown_page(self):
        self.recover.return_value = RecoveryStatus.RETURNED_HOME
        session = self.session([(), (), ()])
        session.sleep = self.advance_clock

        self.assertTrue(session.return_home())
        self.recover.assert_called_once()
        self.controller.post_click_key.assert_not_called()
        self.assert_clicks()

    def test_return_home_leaves_unverified_operation_untouched(self):
        session = self.session([])
        operation = PendingOperation("开战", target=START)
        session.pending = operation

        self.assertFalse(session.return_home())
        self.assertIs(session.pending, operation)
        self.controller.post_screencap.assert_not_called()
        self.controller.post_click_key.assert_not_called()
        self.assert_clicks()

    def test_selected_opponent_only_checks_challenge_button(self):
        session = self.session([(PLAYER_LIST, OPPONENT), (PLAYER_LIST, OPPONENT, CHALLENGE)])
        session.set_phase("list")
        session.opponent_selected = True
        for expected_phase in ("list", "prepare"):
            frame = session.frame(PLAYER_LIST)
            self.context.run_recognition.reset_mock()
            session.play_from_list(frame)
            self.context.run_recognition.assert_called_once_with(CHALLENGE, frame.image)
            self.assertEqual(session.phase, expected_phase)
        self.assert_clicks(CHALLENGE)

    def test_friendship_shortage_ocr_runs_only_after_launch_or_purchase(self):
        for phase in ("prepare", "equip", "field", "launch", "purchase"):
            with self.subTest(phase=phase):
                session = self.session([(SHORTAGE, FLAG_CANCEL)])
                session.set_phase(phase)
                self.context.run_recognition.reset_mock()
                frame = session.frame(*session.expected_nodes())
                if phase in ("launch", "purchase"):
                    with self.assertRaisesRegex(BattleStopped, "友情点不足"):
                        session.handle_popup(frame)
                    checks = [entry.args[0] for entry in self.context.run_recognition.call_args_list]
                    for node in (FLAG_LIMIT, FLAG_OFFER, EQUIP):
                        self.assertLess(checks.index(node), checks.index(SHORTAGE))
                else:
                    self.assertFalse(session.handle_popup(frame))
                    checks = [entry.args[0] for entry in self.context.run_recognition.call_args_list]
                    self.assertNotIn(SHORTAGE, checks)

    def test_launch_schedules_first_field_probe_after_half_a_second(self):
        session = self.session([*SELECT_OPPONENT, "stop"])
        with self.assertRaisesRegex(BattleError, "任务已停止"):
            session.play()
        self.assertEqual(session.phase, "launch")
        self.assertEqual(session.next_field_probe, 2.5)

    def test_field_probe_uses_fast_interval_until_auto_battle_is_confirmed(self):
        session = self.session([(FIELD, AUTO_OFF), (FIELD, AUTO_OFF), (FIELD,), (FIELD,), (FIELD,)])
        session.set_phase("launch")
        session.next_field_probe = 0.5
        frame = session.frame()
        session.probe_field(frame)
        self.context.run_recognition.assert_not_called()

        for now, next_probe, confirmed in (
            (0.5, 0.85, False), (0.85, 1.2, False), (1.2, 1.55, False),
            (1.55, 2.35, True), (2.35, 3.15, True),
        ):
            with self.subTest(now=now):
                self.now = session.next_field_probe
                self.assertAlmostEqual(self.now, now)
                if now >= 1.55:
                    frame.image[:] = (0, 255, 0)
                session.probe_field(frame)
                self.assertAlmostEqual(session.next_field_probe, next_probe)
                self.assertEqual(session.auto_battle.confirmed_on, confirmed)
                if now < 2.35:
                    frame = session.frame(FIELD)
        self.assert_clicks(AUTO_OFF)

    def test_select_launch_enable_auto_and_settle_once(self):
        result = {OUTCOME: "Victory", CONFIRM: "", FIELD: "", AUTO_OFF: ""}
        session = self.session(
            [*SELECT_OPPONENT, (FIELD, AUTO_OFF), (FIELD, AUTO_OFF), result, result, (PLAYER_LIST,)],
            max_runs=1,
        )
        with patch.object(session.auto_battle, "step", wraps=session.auto_battle.step) as step, \
                patch.object(session.auto_battle, "reset", wraps=session.auto_battle.reset) as reset, \
                self.assertRaisesRegex(BattleStopped, "已达场次上限"):
            session.play()
        self.assert_clicks(OPPONENT, CHALLENGE, START, AUTO_OFF, CONFIRM)
        self.assertEqual(session.completed, 1)
        self.assertIsNone(session.pending)
        self.assertNotIn(ARENA_TITLE, [entry.args[0] for entry in self.context.run_recognition.call_args_list])
        reset.assert_called_once_with()
        self.assertTrue(any(entry.kwargs["battle_ending"] and entry.args[0] is not None for entry in step.call_args_list))
        self.recover.assert_not_called()

    def test_stable_field_skips_peripheral_recognition_and_checks_settlement(self):
        pause = "Find_BattlePauseIcon"
        for pause_on_result in (False, True):
            with self.subTest(pause_on_result=pause_on_result):
                scenes = [(pause,), (pause,)]
                result = {OUTCOME: "Victory", CONFIRM: ""}
                if pause_on_result:
                    result[pause] = ""
                    scenes.extend((result, {pause: "", OUTCOME: "Victory"}))
                scenes.extend((result, (PLAYER_LIST,)))
                self.now = 0
                self.controller.post_click.reset_mock()
                session = self.session(scenes, max_runs=1)
                session.set_phase("field")
                session.auto_battle.confirmed_on = True
                checked = {}

                def recognize(node, image, override=None):
                    checked.setdefault(self.now, []).append(node)
                    return self.recognize(node, image, override)

                self.context.run_recognition.side_effect = recognize
                with patch.object(session, "sleep", wraps=session.sleep) as sleep:
                    with self.assertRaisesRegex(BattleStopped, "已达场次上限"):
                        session.play()

                self.assertEqual(checked[0], [pause, OUTCOME])
                self.assertEqual(checked[1], [pause])
                self.assertEqual(sleep.call_args_list[:2], [call(0.6), call(0.6)])
                if pause_on_result:
                    self.assertEqual(checked[2], [pause])
                    self.assertEqual(checked[3], [pause, OUTCOME, CONFIRM])
                    self.assertIn(CONFIRM, checked[4])
                else:
                    self.assertIn("HomeFlag", checked[2])
                    self.assertIn(CONFIRM, checked[2])
                self.assertEqual(session.completed, 1)
                self.assert_clicks(CONFIRM)
                self.recover.assert_not_called()

    def test_loss_streak_refreshes_once_and_requires_new_list_cooldown(self):
        loss = {OUTCOME: "失败", CONFIRM: ""}
        session = self.session(
            [*SELECT_OPPONENT, loss, *SELECT_OPPONENT, loss, (PLAYER_LIST, OPPONENT, FREE),
             (PLAYER_LIST, FREE), (COOLDOWN,), (PLAYER_LIST, FREE), (PLAYER_LIST, COOLDOWN), "stop"],
            max_runs=3,
        )
        with self.assertRaisesRegex(BattleError, "任务已停止"):
            session.play()
        self.assert_clicks(OPPONENT, CHALLENGE, START, CONFIRM, OPPONENT, CHALLENGE, START, CONFIRM, FREE)
        self.assertEqual((session.completed, session.refreshes, session.losses), (2, 1, 0))
        self.assertFalse(session.loss_refresh_pending)
        self.assertIsNone(session.pending)

    def test_existing_cooldown_prevents_free_refresh(self):
        session = self.session([(PLAYER_LIST, FREE, COOLDOWN)], max_runs=2)
        session.loss_refresh_pending = True
        with self.assertRaisesRegex(BattleStopped, "免费刷新已用尽"):
            session.play()
        self.assert_clicks()
        self.assertEqual(session.refreshes, 0)

    def test_purchase_enters_battle_and_uses_equip_continue_once(self):
        result = {OUTCOME: "胜利", CONFIRM: ""}
        offer = (FLAG_OFFER, FLAG_BUY, FRIENDSHIP)
        equip = (EQUIP, EQUIP_CONTINUE)
        session = self.session(
            [*SELECT_OPPONENT, offer, offer, equip, equip, (FIELD,), result, (PLAYER_LIST,)],
            max_runs=1,
        )
        with self.assertRaisesRegex(BattleStopped, "已达场次上限"):
            session.play()
        self.assert_clicks(OPPONENT, CHALLENGE, START, FLAG_BUY, EQUIP_CONTINUE, CONFIRM)
        self.assertTrue(session.purchase_sent)
        self.assertEqual(session.completed, 1)
        self.assertIsNone(session.pending)
        check = next(entry for entry in self.context.run_recognition.call_args_list if entry.args[0] == FRIENDSHIP)
        self.assertEqual(check.args[2][FRIENDSHIP]["recognition"]["param"]["roi"], list(BOXES[FLAG_BUY]))

    def test_purchase_limit_and_disabled_purchase_stop_without_payment(self):
        for popup, buy_enabled, message in (
            (FLAG_LIMIT, True, "购买次数已达上限"),
            (FLAG_OFFER, False, "挑战旗帜耗尽"),
        ):
            with self.subTest(popup=popup):
                self.controller.post_click.reset_mock()
                session = self.session(
                    [*SELECT_OPPONENT, (popup, FLAG_CANCEL, FLAG_BUY, FRIENDSHIP)],
                    buy_flag_with_friendship=buy_enabled,
                )
                with self.assertRaisesRegex(BattleStopped, message):
                    session.play()
                self.assert_clicks(OPPONENT, CHALLENGE, START, FLAG_CANCEL)
                self.assertFalse(session.purchase_sent)
                self.assertIsNone(session.pending)
                self.assertTrue(session.can_return_home)

    def test_second_flag_offer_stops_after_one_successful_purchase(self):
        offer = (FLAG_OFFER, FLAG_BUY, FRIENDSHIP, FLAG_CANCEL)
        session = self.session(
            [*SELECT_OPPONENT, offer, {OUTCOME: "Win", CONFIRM: ""}, *SELECT_OPPONENT, offer],
            max_runs=2,
        )
        with self.assertRaisesRegex(BattleStopped, "挑战旗帜耗尽"):
            session.play()
        self.assert_clicks(OPPONENT, CHALLENGE, START, FLAG_BUY, CONFIRM, OPPONENT, CHALLENGE, START, FLAG_CANCEL)
        self.assertEqual(session.completed, 1)
        self.assertIsNone(session.pending)

    def test_recovery_home_reserves_unverified_launch_without_replay(self):
        self.recover.return_value = RecoveryStatus.RETURNED_HOME
        self.failed_clicks.add((BOXES[START][0] + 5, 5))
        session = self.session([*SELECT_OPPONENT, (START,), (START,), (START,)], max_runs=1)
        session.play()
        self.assert_clicks(OPPONENT, CHALLENGE, START)
        self.recover.assert_called_once()
        self.assertTrue(session.home_confirmed)
        self.assertEqual((session.completed, session.uncertain_runs), (0, 1))
        self.assertIsNone(session.pending)

    def test_recovery_home_reenters_if_run_budget_remains(self):
        self.recover.return_value = RecoveryStatus.RETURNED_HOME
        session = self.session(
            [*SELECT_OPPONENT, (), (), (), ("HomeFlag", HOME_ENTRY), *SELECT_OPPONENT,
             {OUTCOME: "Win", CONFIRM: ""}, (PLAYER_LIST,)],
            max_runs=2,
        )
        with self.assertRaisesRegex(BattleStopped, "已达场次上限"):
            session.play()
        self.assert_clicks(OPPONENT, CHALLENGE, START, HOME_ENTRY, OPPONENT, CHALLENGE, START, CONFIRM)
        self.assertEqual((session.completed, session.uncertain_runs), (1, 1))

    def test_unverified_purchase_blocks_cleanup_even_after_recovery_home(self):
        self.recover.return_value = RecoveryStatus.RETURNED_HOME
        offer = (FLAG_OFFER, FLAG_BUY, FRIENDSHIP)
        session = self.session([*SELECT_OPPONENT, offer, offer, offer, offer], max_runs=2)
        with self.assertRaisesRegex(BattleError, "操作结果未核实"):
            session.play()
        self.assert_clicks(OPPONENT, CHALLENGE, START, FLAG_BUY)
        self.recover.assert_called_once()
        self.assertTrue(session.home_confirmed)
        self.assertEqual(session.uncertain_runs, 1)
        self.assertEqual((session.pending.kind, session.pending.status), ("购旗", OperationStatus.UNCERTAIN))
        self.assertFalse(session.can_return_home)
        self.assertFalse(session.return_home())

    def test_unverified_refresh_preserves_budget_after_recovery_in_place(self):
        self.recover.return_value = RecoveryStatus.RECOVERED_IN_PLACE
        free_list = (PLAYER_LIST, FREE)
        session = self.session([free_list] * 5)
        session.losses = 2
        session.loss_refresh_pending = True
        with self.assertRaisesRegex(BattleStopped, "已保留本次刷新额度"):
            session.play()
        self.assert_clicks(FREE)
        self.recover.assert_called_once()
        self.assertEqual((session.refreshes, session.losses), (1, 2))
        self.assertEqual((session.pending.kind, session.pending.status), ("免费刷新", OperationStatus.UNCERTAIN))
        self.assertFalse(session.can_return_home)

    def test_continuously_slow_outcome_ocr_uses_lightweight_reverification(self):
        result = {OUTCOME: "VICTORY", CONFIRM: ""}
        scenes = [*SELECT_OPPONENT, result, result, *SELECT_OPPONENT, result, result, (PLAYER_LIST,)]
        session = self.session(scenes, max_runs=2)
        self.slow_recognition(OUTCOME)
        with self.assertRaisesRegex(BattleStopped, "已达场次上限"):
            session.play()
        self.assert_clicks(OPPONENT, CHALLENGE, START, CONFIRM, OPPONENT, CHALLENGE, START, CONFIRM)
        self.assertEqual(session.completed, 2)
        self.assertEqual(self.controller.post_screencap.call_count, len(scenes))
        outcome_images = [entry.args[1] for entry in self.context.run_recognition.call_args_list
                          if entry.args[0] == OUTCOME]
        confirm_images = [entry.args[1] for entry in self.context.run_recognition.call_args_list
                          if entry.args[0] == CONFIRM]
        self.assertEqual(len(confirm_images), 4)
        self.assertTrue(all(all(image is not old for old in outcome_images) for image in confirm_images[1::2]))

    def test_fresh_transition_frame_cannot_bypass_settlement_cooldown(self):
        result = {OUTCOME: "VICTORY", CONFIRM: ""}
        session = self.session([result, result], max_runs=1)
        session.set_phase("field")
        post_click = self.click

        def delayed_click(x, y):
            self.advance_clock(0.4)
            return post_click(x, y)

        self.controller.post_click.side_effect = delayed_click
        self.assertTrue(session.settle(session.frame()))
        self.assertEqual(session.ui_clicks["result"], (1, 0.4))
        self.advance_clock(1)
        frame = session.frame()
        self.slow_recognition(OUTCOME, seconds=0.5)
        self.assertTrue(session.settle(frame))
        self.assertTrue(session.screen.is_fresh(frame))
        self.assert_clicks(CONFIRM)
        self.assertEqual(session.completed, 1)
        self.assertEqual(self.controller.post_screencap.call_count, 2)

    def test_stale_settlement_defers_when_scene_changes_but_confirm_still_matches(self):
        result = {OUTCOME: "VICTORY", CONFIRM: ""}
        for anchor in (PLAYER_LIST, "OCR_SideStorySkip"):
            with self.subTest(anchor=anchor):
                session = self.session([result, (anchor, CONFIRM)])
                session.set_phase("field")
                self.slow_recognition(OUTCOME)
                self.assertTrue(session.settle(session.frame()))
                self.assert_clicks()
                self.assertEqual((session.phase, session.completed), ("field", 0))
                self.assertFalse(session.result_exit_sent)
                self.assertEqual(session.ui_clicks, {})

    def test_stale_navigation_defers_when_arena_story_replaces_tab(self):
        session = self.session([(ARENA_TITLE, PLAYER_SWITCH), (PLAYER_SWITCH, "OCR_SideStorySkip")])
        self.slow_recognition(ARENA_TITLE)
        session.navigate(session.frame())
        self.assert_clicks()
        self.assertIsNone(session.navigation_click)
        self.assertEqual(session.ui_clicks, {})
        self.assertEqual(self.controller.post_screencap.call_count, 2)

    def test_stale_free_refresh_defers_without_exhausting_budget(self):
        free_list = (PLAYER_LIST, FREE)
        for changed in ((PLAYER_LIST,), (*free_list, COOLDOWN), (*free_list, RANK)):
            with self.subTest(changed=changed):
                session = self.session([free_list, changed])
                session.set_phase("list")
                session.loss_refresh_pending = True
                self.slow_recognition(FREE)
                session.play_from_list(session.frame())
                self.assert_clicks()
                self.assertIsNone(session.pending)
                self.assertTrue(session.loss_refresh_pending)
                self.assertEqual((session.phase, session.refreshes, session.refresh_pending_until), ("list", 0, 0))

    def test_stale_purchase_rechecks_currency_and_exclusive_dialogs(self):
        offer = (FLAG_OFFER, FLAG_BUY, FRIENDSHIP)
        for changed in ((FLAG_OFFER, FLAG_BUY), (*offer, FLAG_LIMIT), (*offer, EQUIP), offer):
            with self.subTest(changed=changed):
                session = self.session([offer, changed])
                session.set_phase("launch")
                launch = PendingOperation("开战", target=START)
                session.pending = launch
                self.slow_recognition(FRIENDSHIP)
                self.assertTrue(session.handle_popup(session.frame()))
                if changed == offer:
                    self.assert_clicks(FLAG_BUY)
                    self.assertEqual((session.phase, session.pending.kind), ("purchase", "购旗"))
                    self.assertTrue(session.purchase_sent)
                else:
                    self.assert_clicks()
                    self.assertIs(session.pending, launch)
                    self.assertEqual(session.phase, "launch")
                    self.assertFalse(session.purchase_sent)

    def test_stale_start_defers_when_flag_dialog_covers_the_button(self):
        session = self.session([(START,), (START, FLAG_OFFER), "stop"])
        session.set_phase("prepare")
        self.slow_recognition(START)
        with self.assertRaisesRegex(BattleError, "任务已停止"):
            session.play()
        self.assert_clicks()
        self.assertEqual(session.phase, "prepare")
        self.assertIsNone(session.pending)

    def test_dispatch_uses_original_box_at_age_limit_and_new_box_after_it(self):
        for age in (0.8, 0.81):
            with self.subTest(age=age):
                self.now = 0
                self.controller.reset_mock()
                session = self.session([(), ()])
                frame = session.frame()
                self.advance_clock(age)
                reverify = Mock(return_value=(120, 10, 20, 10))
                outcome = session.screen.dispatch_box(frame, (10, 20, 10, 10), reverify=reverify)
                self.assertIs(outcome, ActionOutcome.DISPATCHED)
                self.context.run_recognition.assert_not_called()
                if age == 0.8:
                    reverify.assert_not_called()
                    self.controller.post_screencap.assert_called_once_with()
                    self.controller.post_click.assert_called_once_with(15, 25)
                else:
                    new_frame = reverify.call_args.args[0]
                    self.assertEqual(new_frame.seq, frame.seq + 1)
                    self.assertEqual(new_frame.captured_at, self.now)
                    self.assertEqual(self.controller.post_screencap.call_count, 2)
                    self.controller.post_click.assert_called_once_with(130, 15)

    def test_return_home_deferred_popup_close_does_not_press_back(self):
        session = self.session([(RANK, RANK_CLOSE), (RANK,), ("HomeFlag",)])
        self.slow_recognition(RANK)
        self.assertTrue(session.return_home())
        self.assert_clicks()
        self.controller.post_click_key.assert_not_called()
        self.assertEqual(self.controller.post_screencap.call_count, 3)

    def test_return_home_stale_key_checks_the_current_layer(self):
        for updated in (("HomeFlag",), (START,), (START, RANK)):
            with self.subTest(updated=updated):
                self.controller.reset_mock()
                session = self.session([(START,), updated, ("HomeFlag",)])
                self.slow_recognition(START)
                self.assertTrue(session.return_home())
                expected = [call(KEY_BACK)] if updated == (START,) else []
                self.assertEqual(self.controller.post_click_key.call_args_list, expected)
                self.assertEqual(self.controller.post_screencap.call_count, 3)

    def test_stale_auto_battle_does_not_consume_attempt_on_scene_change(self):
        field = (FIELD, AUTO_OFF)
        session = self.session([field, field, (PLAYER_LIST, AUTO_OFF), field, field, field])
        session.set_phase("field")
        session.step_auto_battle(session.frame(), battle_ready=True)
        self.advance_clock(0.2)
        self.slow_recognition(AUTO_OFF)
        session.step_auto_battle(session.frame(), battle_ready=True)
        self.assert_clicks()
        self.assertEqual(session.auto_battle._attempts, 0)
        session.step_auto_battle(session.frame(), battle_ready=True)
        session.step_auto_battle(session.frame(), battle_ready=True)
        self.assert_clicks(AUTO_OFF)
        self.assertEqual(session.auto_battle._attempts, 1)

    def test_navigate_enters_normal_arena_when_entry_selection_has_arena_title(self):
        session = self.session(
            [("HomeFlag", HOME_ENTRY), (ARENA_TITLE, NORMAL_ENTRY), (PLAYER_LIST,), "stop"], max_runs=1,
        )
        with self.assertRaisesRegex(BattleError, "任务已停止"):
            session.play()
        self.assert_clicks(HOME_ENTRY, NORMAL_ENTRY)
        self.assertEqual(session.phase, "list")
        self.recover.assert_not_called()

    def test_navigate_switches_from_non_player_arena_tab_to_player_list(self):
        session = self.session([(ARENA_TITLE, PLAYER_SWITCH, NORMAL_ENTRY), (PLAYER_LIST,), "stop"], max_runs=1)
        with self.assertRaisesRegex(BattleError, "任务已停止"):
            session.play()
        self.assert_clicks(PLAYER_SWITCH)
        self.assertEqual(session.phase, "list")
        checked_nodes = [entry.args[0] for entry in self.context.run_recognition.call_args_list]
        self.assertEqual(checked_nodes.count(PLAYER_SWITCH), 1)
        self.assertNotIn(NORMAL_ENTRY, checked_nodes)

    def test_stale_normal_entry_defers_when_player_switch_appears(self):
        session = self.session([(ARENA_TITLE, NORMAL_ENTRY), (ARENA_TITLE, PLAYER_SWITCH, NORMAL_ENTRY)])
        self.slow_recognition(ARENA_TITLE)
        session.navigate(session.frame())
        self.assert_clicks()
        self.assertIsNone(session.navigation_click)
        self.assertEqual(self.controller.post_screencap.call_count, 2)

    def test_settlement_recovers_player_list_from_non_player_arena_tab(self):
        result = {OUTCOME: "Victory", CONFIRM: ""}
        session = self.session([result, (ARENA_TITLE, PLAYER_SWITCH), (PLAYER_LIST,)], max_runs=1)
        session.set_phase("field")
        session.navigation_click = "switch"
        with patch.object(session, "set_phase", wraps=session.set_phase) as set_phase:
            with self.assertRaisesRegex(BattleStopped, "已达场次上限"):
                session.play()
        self.assertEqual(set_phase.call_args_list, [call("settlement"), call("navigate"), call("list")])
        self.assert_clicks(CONFIRM, PLAYER_SWITCH)
        self.assertEqual(session.completed, 1)
        checked_nodes = [entry.args[0] for entry in self.context.run_recognition.call_args_list]
        self.assertEqual(checked_nodes.count(ARENA_TITLE), 1)
        self.assertEqual(checked_nodes.count(PLAYER_SWITCH), 1)
        self.recover.assert_not_called()

    def test_settlement_navigation_finishes_on_home_at_limit_or_with_no_flags(self):
        for max_runs, home in (
            (1, ("HomeFlag", HOME_ENTRY)),
            (2, ("HomeFlag", HOME_ENTRY, "OCR_ArenaPvpHomeNoFlags")),
        ):
            with self.subTest(max_runs=max_runs):
                self.controller.post_click.reset_mock()
                session = self.session([
                    {OUTCOME: "Victory", CONFIRM: ""}, (ARENA_TITLE, PLAYER_SWITCH), home,
                ], max_runs=max_runs)
                session.set_phase("field")
                session.play()
                self.assertTrue(session.home_confirmed)
                self.assertEqual(session.completed, 1)
                self.assert_clicks(CONFIRM, PLAYER_SWITCH)

    def test_settlement_navigation_reenters_on_home_with_runs_remaining(self):
        session = self.session([
            {OUTCOME: "Victory", CONFIRM: ""}, (ARENA_TITLE, PLAYER_SWITCH),
            ("HomeFlag", HOME_ENTRY), *SELECT_OPPONENT,
            {OUTCOME: "Victory", CONFIRM: ""}, ("HomeFlag", HOME_ENTRY),
        ], max_runs=2)
        session.set_phase("field")
        session.play()
        self.assertEqual((session.completed, session.home_reentries), (2, 1))
        self.assertTrue(session.home_confirmed)
        self.assert_clicks(CONFIRM, PLAYER_SWITCH, HOME_ENTRY, OPPONENT, CHALLENGE, START, CONFIRM)

    def test_navigation_limits_repeated_returns_home(self):
        home = ("HomeFlag", HOME_ENTRY)
        arena = (ARENA_TITLE, NORMAL_ENTRY)
        session = self.session([home, arena] * 4 + [home], max_runs=2)
        with self.assertRaisesRegex(BattleError, "重进竞技场超过上限"):
            session.play()
        self.assertTrue(session.home_confirmed)
        self.assertEqual(session.home_reentries, 3)
        self.assert_clicks(*((HOME_ENTRY, NORMAL_ENTRY) * 4))


if __name__ == "__main__":
    unittest.main()
