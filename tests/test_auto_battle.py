import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import ANY, Mock, call, patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent.domains.auto_battle import AutoBattleGuard
from agent.domains.battle_common import BattleOptions, RepeatedBattle
from agent.actions.labyrinth_shop_action import _LabyrinthShopRun
from agent.actions.arena_npc_action import ARENA_NPC_SLOT_X, ARENA_NPC_SLOT_Y, ArenaCore
from agent.core.weak_net import ActionOutcome, Frame


class AutoBattleGuardTests(unittest.TestCase):
    def setUp(self):
        self.guard = AutoBattleGuard()
        self.box = (1660, 22, 58, 52)
        self.find_off_box = Mock(return_value=self.box)
        self.click_box = Mock()
        self.is_stopping = Mock(return_value=False)
        self.white = self.image_with_icon((255, 255, 255))
        self.dark = self.image_with_icon((0, 0, 0))
        self.green = self.image_with_icon((0, 255, 0))

    def image_with_icon(self, color):
        image = np.zeros((140, 1800, 3), dtype=np.uint8)
        x, y, w, h = self.box
        image[y:y + h, x:x + w] = color
        return image

    def step(self, now, image=None, *, ready=True, ending=False):
        self.guard.step(
            self.white if image is None else image,
            battle_ready=ready, battle_ending=ending, find_off_box=self.find_off_box,
            click_box=self.click_box, is_stopping=self.is_stopping, now=now,
        )

    def test_two_misses_stay_unknown_until_glow_confirms_and_locks(self):
        self.step(0)
        self.click_box.assert_not_called()
        self.step(0.25)
        self.click_box.assert_called_once_with(self.box)
        self.find_off_box.return_value = None
        self.step(0.75, self.dark)
        self.assertFalse(self.guard.confirmed_on)
        self.step(1.25, self.dark)
        self.assertFalse(self.guard.confirmed_on)
        # 漏检后恢复看到关闭图标，冷却结束后仍可重试点击，不会被误锁死。
        self.find_off_box.return_value = self.box
        self.step(1.5)
        self.step(1.75)
        self.assertEqual(self.click_box.call_count, 2)
        # 观测到明确开启态绿光后才锁定，直到 reset。
        self.find_off_box.return_value = None
        self.step(2.0, self.green)
        self.assertTrue(self.guard.confirmed_on)
        self.find_off_box.reset_mock(return_value=True)
        self.find_off_box.return_value = self.box
        self.step(2.5)
        self.find_off_box.assert_not_called()
        self.guard.reset()
        self.assertFalse(self.guard.confirmed_on)
        self.step(3.5)
        self.step(4.0)
        self.assertEqual(self.click_box.call_count, 3)

    def test_swallowed_click_retries_after_cooldown_up_to_limit(self):
        self.step(0)
        self.step(0.25)
        self.step(0.5)
        self.step(1.24)
        self.click_box.assert_called_once_with(self.box)
        self.step(1.25)
        self.assertEqual(self.click_box.call_count, 2)
        for now in (1.5, 2.25, 2.5, 3.25, 3.5, 4.25, 5.25):
            self.step(now)
        self.assertEqual(self.click_box.call_args_list, [call(self.box)] * 4)

    def test_rotating_icon_and_already_enabled_green_icon_are_not_clicked(self):
        self.step(0)
        self.step(0.25, self.image_with_icon((240, 240, 240)))
        self.find_off_box.return_value = None
        self.step(0.5, self.green)
        self.assertTrue(self.guard.confirmed_on)
        self.click_box.assert_not_called()

    def test_victory_fade_blocks_white_icon_even_without_confirmation(self):
        self.step(0)
        self.find_off_box.reset_mock()
        self.step(1, ending=True)
        self.step(2, ending=True)
        self.find_off_box.assert_not_called()
        self.click_box.assert_not_called()

    def test_stopping_blocks_recognition_and_click(self):
        self.step(0)
        self.find_off_box.reset_mock()
        self.is_stopping.return_value = True
        self.step(1)
        self.find_off_box.assert_not_called()
        self.click_box.assert_not_called()

        self.is_stopping.return_value = False
        self.step(2)
        self.is_stopping.side_effect = [False, True]
        self.step(3)
        self.click_box.assert_not_called()

    def test_missing_icon_during_transition_stays_unknown_without_click(self):
        self.find_off_box.return_value = None
        self.step(0, self.dark)
        self.assertFalse(self.guard.confirmed_on)
        self.find_off_box.reset_mock()
        self.step(0.25, self.green, ready=False)
        self.find_off_box.assert_not_called()
        self.step(0.5, self.dark)
        self.step(0.75, self.dark)
        self.assertFalse(self.guard.confirmed_on)
        self.click_box.assert_not_called()

    def test_off_candidate_requires_elapsed_time_and_same_location(self):
        self.step(0)
        self.step(0.08)
        self.click_box.assert_not_called()
        self.box = (1661, 22, 58, 52)
        self.find_off_box.return_value = self.box
        self.step(0.2)
        self.click_box.assert_not_called()
        self.step(0.4)
        self.click_box.assert_called_once_with(self.box)

    def test_interruption_requires_new_off_observations(self):
        self.step(0)
        self.guard.interrupt()
        self.step(1)
        self.click_box.assert_not_called()
        self.step(1.25)
        self.click_box.assert_called_once()

    def test_rejected_click_is_not_replayed(self):
        self.click_box.return_value = False
        self.step(0)
        self.step(0.25)
        self.step(2)
        self.step(2.25)
        self.click_box.assert_called_once()

    def test_labyrinth_uses_its_off_template_on_existing_frames(self):
        shop = _LabyrinthShopRun()
        shop.context = SimpleNamespace(tasker=SimpleNamespace(stopping=False))
        shop.auto_battle = AutoBattleGuard(cooldown=0.8, stability_box=(1656, 18, 70, 62))
        click = Mock(return_value=ActionOutcome.DISPATCHED)
        frame = SimpleNamespace(image=self.white, box=self.find_off_box,
                                screen=SimpleNamespace(clock=lambda: 1.0, context=shop.context), dispatch_box=click)
        for timestamp, sent in ((0, False), (0.08, False), (0.16, True)):
            frame.captured_at = timestamp
            self.assertEqual(shop._step_auto_battle(frame), sent)
        self.assertEqual(self.find_off_box.call_args_list, [call("Find_LabAutoBattleOff")] * 3)
        click.assert_called_once_with(self.box, ANY)

    def test_capture_clock_controls_stability_and_post_send_cooldown(self):
        self.click_box.side_effect = [ActionOutcome.DEFERRED, ActionOutcome.DISPATCHED, ActionOutcome.DISPATCHED]
        clock = Mock(return_value=10.0)

        def observe(captured_at):
            return self.guard.step(
                self.white, battle_ready=True, battle_ending=False, find_off_box=self.find_off_box,
                click_box=self.click_box, captured_at=captured_at, clock=clock,
            )

        self.assertFalse(observe(0.0))
        self.assertFalse(observe(0.15))
        self.click_box.assert_not_called()
        self.assertFalse(observe(0.16))
        self.assertEqual(self.guard._attempts, 0)
        self.assertFalse(observe(0.2))
        self.assertTrue(observe(0.4))
        clock.return_value = 20.0
        self.assertFalse(observe(10.5))
        self.assertFalse(observe(10.95))
        self.assertTrue(observe(11.0))
        self.assertEqual(self.guard._attempts, 2)

    def test_labyrinth_motion_confirms_already_enabled_even_when_off_template_matches(self):
        self.guard = AutoBattleGuard(stability_box=(1656, 18, 70, 62), confirm_on_motion=True)
        self.step(0)
        self.step(0.16, self.image_with_icon((230, 230, 230)))
        self.assertTrue(self.guard.confirmed_on)
        self.step(0.5)
        self.click_box.assert_not_called()
        self.assertEqual(self.find_off_box.call_count, 2)

    def test_single_transient_miss_does_not_reset_off_observation(self):
        self.step(0.0)
        self.find_off_box.return_value = None
        self.step(0.10, self.dark)
        self.find_off_box.return_value = self.box
        self.step(0.25)
        self.click_box.assert_called_once_with(self.box)

    def test_two_consecutive_misses_or_stale_miss_reset_off_candidate(self):
        self.step(0.0)
        self.find_off_box.return_value = None
        self.step(0.10, self.dark)
        self.step(0.20, self.dark)
        self.find_off_box.return_value = self.box
        self.step(0.30)
        self.click_box.assert_not_called()
        # 单帧漏检发生在 1.5s 之后时也会重置，防止拿陈旧观察配对。
        self.find_off_box.return_value = None
        self.step(2.0, self.dark)
        self.find_off_box.return_value = self.box
        self.step(2.1)
        self.click_box.assert_not_called()
        self.step(2.3)
        self.click_box.assert_called_once_with(self.box)


class ArenaChallengeTests(unittest.TestCase):
    def setUp(self):
        self.arena = ArenaCore()
        self.arena.screen = Mock()
        self.arena.screen.clock.return_value = 0
        self.arena._net_guard = Mock()
        self.arena.screen.dispatch_box.return_value = ActionOutcome.DISPATCHED
        self.arena.screen.context.tasker.stopping = False
        self.arena._network_popup = Mock(return_value=None)
        self.arena._on_list_page = Mock(side_effect=lambda frame: frame.image == "list")
        self.arena._visible = Mock(side_effect=lambda frame, node: frame.image == "selected"
                                   and node == "Find_NpcSwitch")
        self.arena._send = Mock()
        self.box = (800, 935, 200, 90)
        self.arena.screen.recognize.side_effect = self.recognize
        self.initial = Frame("list", 0, 0)

    def recognize(self, frame, node):
        self.assertEqual(node, "Find_ArenaConfirmReady")
        return SimpleNamespace(hit=True, box=self.box) if frame.image == "selected" else None

    def challenge(self, *frames):
        self.arena._frames = Mock(return_value=iter(frames))
        with patch("agent.actions.arena_npc_action.time.monotonic", return_value=0):
            return self.arena._challenge(self.initial)

    def test_retries_slot_once_on_list_then_submits_selected_button(self):
        too_early = Frame("list", 0.54, 1)
        outside_list = Frame("transition", 0.55, 1)
        retry = Frame("list", 0.65, 1)
        still_unselected = Frame("list", 0.80, 2)
        selected = Frame("selected", 1.0, 2)
        self.assertTrue(self.challenge(too_early, outside_list, retry, still_unselected, selected))
        point = (ARENA_NPC_SLOT_X, ARENA_NPC_SLOT_Y, 0, 0)
        self.assertEqual(self.arena.screen.dispatch_box.call_args_list, [
            call(self.initial, point, max_age=None),
            call(retry, point, max_age=None),
        ])
        self.arena._send.assert_called_once_with(
            selected, "发起挑战", self.box,
        )

    def test_selected_button_has_priority_over_slot_retry(self):
        selected = Frame("selected", 0.55, 1)
        self.assertTrue(self.challenge(selected))
        self.arena.screen.dispatch_box.assert_called_once_with(
            self.initial, (ARENA_NPC_SLOT_X, ARENA_NPC_SLOT_Y, 0, 0), max_age=None,
        )
        self.arena._send.assert_called_once()

    def test_unselected_button_never_submits(self):
        self.assertFalse(self.challenge(Frame("list", 0.7, 1), Frame("list", 1.0, 2)))
        self.assertEqual(self.arena.screen.dispatch_box.call_count, 2)
        self.arena._send.assert_not_called()


class BattleSettlementTests(unittest.TestCase):
    def test_settlement_cooldowns_are_per_step_and_require_verified_buttons(self):
        ui = Mock()
        ui.frames.return_value = (Frame(nodes, 10 + index * 0.2, 0) for index, nodes in enumerate((
            {"OCR_AccountRankUp"},
            {"OCR_AccountRankUp"},
            {"OCR_BattleSettlement", "OCR_BattleRetry", "OCR_BattleResultConfirm"},
            {"Find_BattleRewardConfirm"},
            {"OCR_BattleGoLobby"},
            {"Returned"},
        )))
        ui.recognize.side_effect = lambda node, frame: node in frame.image
        ui.clock.return_value = 10.0
        battle = RepeatedBattle(ui, BattleOptions(1, "none", True))
        battle._finish_settlement("Returned")
        self.assertEqual([entry.args[0] for entry in ui.dispatch_click.call_args_list], [
            "OCR_AccountRankUp", "Find_BattleRewardConfirm", "OCR_BattleGoLobby",
        ])


if __name__ == "__main__":
    unittest.main()
