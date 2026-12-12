import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

import jsonc
import numpy as np

from agent.actions.artena_forge_action import (
    ArtenaForgeCore,
    ArtenaForgeRunner,
    BAG_OCR_ROI,
    BATTLE_POLL,
    FAST_POLL,
    LOBBY_WAKE_TARGET,
    parse_bag_count,
    sale_due,
)


ROOT = Path(__file__).resolve().parents[1]


class ArtenaForgeOptionsTests(unittest.TestCase):
    def test_bag_digits_and_capacity_thresholds(self):
        self.assertEqual(parse_bag_count("9 / 18"), (9, 18))
        self.assertEqual(parse_bag_count("264/1010"), (264, 1010))
        self.assertEqual(parse_bag_count("10000/10000"), (10000, 10000))
        self.assertEqual(parse_bag_count(" 10,000 / 10,000 "), (10000, 10000))
        for text in ("", "8/7", "0/0", "1011/1010", ",/10", ">=10/18", "10/18+1"):
            self.assertIsNone(parse_bag_count(text))
        for current, capacity, threshold, expected in (
            (4, 9, 10, False), (5, 9, 10, True),
            (9, 10, 10, False), (10, 10, 10, True),
            (14, 20, 15, False), (15, 20, 15, True),
            (19, 20, 0, False), (20, 20, 0, True),
            (19, 1010, 20, False), (264, 1010, 20, True),
            (9999, 10000, 0, False), (10000, 10000, 0, True),
        ):
            with self.subTest(current=current, capacity=capacity, threshold=threshold):
                self.assertEqual(sale_due(current, capacity, threshold), expected)

    def test_interface_passes_every_option_to_the_subscribed_action(self):
        interface = jsonc.loads((ROOT / "assets/interface.json").read_text(encoding="utf-8"))
        pipeline = jsonc.loads(
            (ROOT / "assets/resource/pipeline/artena_forge.json").read_text(encoding="utf-8")
        )
        task = next(task for task in interface["task"] if task["name"] == "阿蒂娜的铁匠之路")
        self.assertEqual(interface["interface_version"], 2)
        self.assertNotIn("resource", task)
        self.assertEqual(pipeline[task["entry"]]["action"]["param"]["custom_action"], "artena_forge_core")
        option = interface["option"][task["option"][0]]
        self.assertEqual(option["type"], "input")
        self.assertEqual(option["inputs"][0]["name"], "sell_threshold")
        self.assertEqual(option["inputs"][0]["default"], "10")
        self.assertEqual(option["inputs"][0]["pipeline_type"], "int")
        self.assertEqual(
            option["pipeline_override"],
            {"ArtenaForgeConfig": {"attach": {"sell_threshold": "{sell_threshold}"}}},
        )
        self.assertEqual(pipeline["ArtenaForgeConfig"]["attach"]["sell_threshold"], 10)
        self.assertEqual(pipeline["OCR_ArtenaBagCount"]["recognition"]["param"]["roi"], list(BAG_OCR_ROI))
        for value in (0, 10, 50):
            with self.subTest(value=value):
                context = Mock()
                context.get_node_data.side_effect = {"ArtenaForgeConfig": {"attach": {"sell_threshold": value}}}.get
                with patch("agent.actions.artena_forge_action.ArtenaForgeRunner") as runner:
                    runner.return_value.run.return_value = True
                    self.assertTrue(ArtenaForgeCore().run(context, SimpleNamespace(custom_action_param=None)))
                    runner.assert_called_once_with(context, value)


class ArtenaForgeRunnerTests(unittest.TestCase):
    def setUp(self):
        self.now = 0.0
        self.context = Mock()
        self.context.tasker.stopping = False
        self.context.get_node_data.return_value = None
        self.controller = self.context.tasker.controller
        self.controller.post_click.return_value.wait.return_value.succeeded = True
        self.image = np.zeros((1080, 1920, 3), dtype=np.uint8)
        self.runner = ArtenaForgeRunner(self.context, 10, clock=lambda: self.now)

    def tick(self, *hits, count="", upgrade_slots=(), after=0.5):
        self.now += after
        frame = self.runner.screen.adopt(self.image, classify=False)
        matches = {name if name == "HomeFlag" else "Find_Artena" + name for name in hits}

        def recognize(node, cached_image, override=None):
            self.assertIs(cached_image, frame.image)
            if node == "OCR_ArtenaBagCount":
                return SimpleNamespace(hit=bool(count), best_result=SimpleNamespace(text=count))
            if node == "Find_ArtenaCardUpgradeable":
                recognition = override[node]["recognition"]
                self.assertEqual(recognition["type"], "ColorMatch")
                x, y, w, h = recognition["param"]["roi"]
                self.assertEqual((y, w, h), (925, 125, 35))
                slot = [160, 498, 835, 1172, 1510].index(x)
                return SimpleNamespace(hit=slot in upgrade_slots)
            if node in matches:
                return SimpleNamespace(hit=True, box=(1191, 937, 56, 65))
            return None

        self.context.run_recognition.side_effect = recognize
        return self.runner._tick(frame)

    def assert_clicks(self, *points):
        self.assertEqual(self.controller.post_click.call_args_list, [call(*point) for point in points])

    def test_fever_is_checked_on_later_main_polls_without_a_sale(self):
        self.tick("LobbyAnvil")
        self.tick("LobbyAnvil")
        self.tick("Main", count="2/18")
        self.tick("Main", "FeverReady", count="2/18", after=2)
        self.tick("Main", "FeverFlames", count="3/18")
        self.assert_clicks((1219, 969), (1547, 980))
        self.assertNotIn("Find_ArtenaLobbyVerified", [c.args[0] for c in self.context.run_recognition.call_args_list])

    def test_lobby_verification_is_throttled_and_never_reclicks_during_entry(self):
        self.tick("LobbyCandidate")
        self.tick("LobbyVerified", after=0.5)
        self.assert_clicks()
        self.tick("LobbyVerified", after=1.5)
        self.tick("LobbyVerified", after=2.1)
        self.tick("Main", count="2/18")
        self.assert_clicks((1219, 969))
        nodes = [c.args[0] for c in self.context.run_recognition.call_args_list]
        self.assertEqual(nodes.count("Find_ArtenaLobbyVerified"), 2)

    def test_recovery_allows_immediate_lobby_verification(self):
        self.tick()
        self.runner._returned_home()
        self.tick("LobbyVerified")
        self.assert_clicks((1219, 969))

    @patch("agent.actions.artena_forge_action.save_entry_miss")
    def test_lobby_timeout_saves_first_visible_bar_once(self, save):
        self.tick("HomeFlag")
        first = self.runner.lobby_snapshot
        self.assertEqual(first.shape, (180, 1000, 3))
        self.assertFalse(np.shares_memory(first, self.image))
        self.tick("HomeFlag", after=2.1)
        save.assert_not_called()
        with patch.object(self.runner.screen, "recover", return_value=False):
            with self.assertRaisesRegex(RuntimeError, "未识别到铁匠铺"):
                self.tick(after=15)
        save.assert_called_once_with("ArtenaForge", first)
        self.assertIsNone(self.runner.lobby_snapshot)
        self.assert_clicks()

    @patch("agent.actions.artena_forge_action.save_entry_miss")
    def test_lobby_snapshot_discarded_on_entry_or_recovery(self, save):
        self.tick()
        self.assertIsNone(self.runner.lobby_snapshot)
        self.tick("HomeFlag", after=2.1)
        self.assertIsNotNone(self.runner.lobby_snapshot)
        self.runner._returned_home()
        self.assertIsNone(self.runner.lobby_snapshot)
        self.tick("HomeFlag")
        self.tick("LobbyAnvil")
        self.assertIsNone(self.runner.lobby_snapshot)
        save.assert_not_called()

    def test_hidden_lobby_ui_retries_safe_wake_tap_with_limit_and_recovers(self):
        with patch.object(self.runner.screen, "recover", return_value=False):
            # 前 3 秒内不盲点，避免干扰正常大厅进入
            self.assertEqual(self.tick(after=1.0), FAST_POLL)
            self.assertEqual(self.tick(after=1.5), FAST_POLL)
            self.assert_clicks()
            # 满 3 秒无页面且无 HomeFlag：第 1 次安全轻触唤醒，并重置复核节流
            self.assertEqual(self.tick(after=0.6), 0.5)
            self.assert_clicks(LOBBY_WAKE_TARGET)
            # 冷却期内不连点
            self.assertEqual(self.tick(after=1.0), FAST_POLL)
            self.assert_clicks(LOBBY_WAKE_TARGET)
            # 间隔满 3 秒仍未唤出：第 2 次重试
            self.assertEqual(self.tick(after=2.1), 0.5)
            self.assert_clicks(LOBBY_WAKE_TARGET, LOBBY_WAKE_TARGET)
            # 唤出大厅后下一帧立即命中低分铁砧进入
            self.tick("LobbyVerified", after=0.5)
            self.assert_clicks(LOBBY_WAKE_TARGET, LOBBY_WAKE_TARGET, (1219, 969))
            self.assertEqual(self.runner.lobby_wake_attempts, 0)

    def test_hidden_lobby_ui_wake_stops_after_max_attempts_and_skips_in_forge(self):
        with patch.object(self.runner.screen, "recover", return_value=False):
            for delta in (3.0, 3.0, 3.0, 3.0):
                self.tick(after=delta)
            # 最多重试 3 次，第 4 个间隔不再点击
            self.assert_clicks(LOBBY_WAKE_TARGET, LOBBY_WAKE_TARGET, LOBBY_WAKE_TARGET)
            with self.assertRaisesRegex(RuntimeError, "未识别到铁匠铺"):
                self.tick(after=3.5)
            self.assert_clicks(LOBBY_WAKE_TARGET, LOBBY_WAKE_TARGET, LOBBY_WAKE_TARGET)

        # 已进入铁匠铺后的短暂过渡空帧不会误触大厅唤醒
        self.runner = ArtenaForgeRunner(self.context, 10, clock=lambda: self.now)
        self.controller.post_click.reset_mock()
        self.tick("Main", count="1/20", after=0.5)
        with patch.object(self.runner.screen, "recover", return_value=False):
            self.tick(after=4.0)
        self.assert_clicks()

    def test_active_fever_is_skipped_and_normal_full_badge_bypasses_ocr(self):
        self.tick("Main", "FeverReady", "FeverFlames", "BagFull", "MainUpgrade")
        self.assert_clicks((1246, 933))
        self.assertFalse(any(c.args[0] == "OCR_ArtenaBagCount" for c in self.context.run_recognition.call_args_list))
        self.tick("Storage")
        self.assert_clicks((1246, 933))
        self.tick("Storage", "StorageSell")
        self.assert_clicks((1246, 933), (960, 930))

    def test_shop_notice_forces_sale_below_limit_then_fever_and_upgrade(self):
        self.tick("ShopUpgradePopup")
        self.tick("Main", count="1/20")
        self.tick("Storage", "StorageSell")
        self.tick("Storage", "StorageSell")
        self.tick("Main", "FeverReady", count="0/20")
        self.tick("Main", count="0/20", after=0.9)
        self.assert_clicks((960, 1046), (1246, 933), (960, 930), (1547, 980), (104, 678))

    def test_sale_popup_can_stay_open_and_requires_inventory_to_drop(self):
        self.tick("Main", count="10/20")
        self.tick("Storage", "StorageSell")
        self.tick("Storage", "StorageSell", after=0.9)
        self.tick("Storage", "StorageSell", after=0.4)
        self.assert_clicks((1246, 933), (960, 930), (960, 1046))
        self.tick("Main", count="10/20")
        with self.assertRaisesRegex(RuntimeError, "未确认装备数量减少"):
            self.tick("Main", after=7.0)
        self.assert_clicks((1246, 933), (960, 930), (960, 1046))

    def test_auto_closed_sale_waits_for_inventory_before_resuming(self):
        self.tick("Main", "BagFull")
        self.tick("Storage", "StorageSell")
        self.tick("Main", "BagFull", "MainUpgrade")
        self.tick("Main", "MainUpgrade", count="20/20")
        self.tick("Main", "MainUpgrade")
        self.assert_clicks((1246, 933), (960, 930))
        self.tick("Main", "MainUpgrade", count="0/20")
        self.assert_clicks((1246, 933), (960, 930), (104, 678))

    def test_return_to_lobby_rejects_sale_with_unconfirmed_inventory(self):
        self.tick("Main", count="10/20")
        self.tick("Storage", "StorageSell")
        self.tick("Main", count="10/20")
        with self.assertRaisesRegex(RuntimeError, "无法确认上次出售或升级结果"):
            self.runner._returned_home()
        self.assert_clicks((1246, 933), (960, 930))

    def test_upgrade_clicks_all_matching_slots_and_rescans_after_settle(self):
        self.tick("Main", "MainUpgrade")
        with patch("agent.actions.artena_forge_action.time.sleep") as sleep:
            self.tick("UpgradePanel", upgrade_slots=(0, 1, 4))
        self.assertEqual(sleep.call_args_list, [call(0.12), call(0.12)])
        self.assert_clicks((104, 678), (222, 942), (560, 942), (1572, 942))
        self.tick("UpgradePanel", upgrade_slots=(0,), after=0.39)
        self.assert_clicks((104, 678), (222, 942), (560, 942), (1572, 942))
        self.tick("UpgradePanel", upgrade_slots=(0,), after=0.02)
        for _ in range(2):
            self.assertEqual(self.tick("UpgradePanel", "CardSilver"), FAST_POLL)
            self.assert_clicks((104, 678), (222, 942), (560, 942), (1572, 942), (222, 942))
        self.tick("UpgradePanel", "CardSilver")
        self.tick("Main", "MainUpgrade")
        self.assert_clicks(
            (104, 678), (222, 942), (560, 942), (1572, 942), (222, 942),
            (655, 258), (104, 678),
        )

    def test_new_upgrade_panel_waits_for_two_unconfirmed_empty_frames(self):
        self.tick("Main", "MainUpgrade")
        for _ in range(2):
            self.assertEqual(self.tick("UpgradePanel"), FAST_POLL)
            self.assert_clicks((104, 678))
        self.tick("UpgradePanel")
        self.assert_clicks((104, 678), (655, 258))

    def test_upgrade_batch_stops_during_click_interval(self):
        def stop(_delay):
            self.context.tasker.stopping = True

        self.tick("Main", "MainUpgrade")
        with patch("agent.actions.artena_forge_action.time.sleep", side_effect=stop):
            self.tick("UpgradePanel", upgrade_slots=(0, 1, 4))
        self.assert_clicks((104, 678), (222, 942))

    def test_short_on_silver_suspends_challenge_until_sale_and_gray_lock(self):
        self.tick("Main", "ChallengeReady", count="1/20")
        self.tick("UpgradePanel", "CardSilver")
        self.tick("Main", "ChallengeReady", count="2/20")
        self.tick("Main", "ChallengeReady", count="4/20")
        self.assert_clicks((104, 678), (655, 258))
        self.tick("Main", "ChallengeReady", count="10/20")
        self.tick("Storage", "StorageSell")
        self.tick("Main", "ChallengeReady", count="0/20")
        self.tick("UpgradePanel", "CardLock")
        self.tick("Main", "ChallengeReady", count="1/20")
        self.assert_clicks(
            (104, 678), (655, 258), (1246, 933), (960, 930),
            (104, 678), (655, 258), (960, 198),
        )

    def test_challenge_confirm_countdown_battle_failure_retry_and_success(self):
        self.runner.challenge_authorized = True
        self.tick("ChallengeConfirm")
        self.tick("ChallengeConfirm")
        self.tick(after=2.0)
        self.tick("ChallengeBattle")
        self.tick("ChallengeFailure")
        self.tick("ChallengeFailure")
        self.tick("ChallengeBattle")
        self.tick("ChallengeSuccess")
        self.tick("ChallengeSuccess")
        self.assert_clicks((960, 950), (1053, 776), (960, 773))

    def test_existing_confirmation_is_closed_before_upgrade_gate(self):
        self.tick("ChallengeConfirm")
        self.tick("Main", "ChallengeReady", count="0/20")
        self.assert_clicks((960, 1046), (104, 678))

    def test_task_glow_poll_is_throttled_and_resets_after_sale(self):
        self.tick("Main", "TaskGlow")
        self.tick("Main", "TaskGlow", count="0/18")
        self.tick("Main", "TaskGlow", count="0/18", after=28.5)
        self.assert_clicks((1685, 180))
        self.tick("Main", "TaskGlow", count="0/18", after=1.0)
        self.tick("Main", count="10/18")
        self.tick("Storage", "StorageSell")
        self.tick("Main", "TaskGlow", count="0/18")
        self.assert_clicks((1685, 180), (1685, 180), (1246, 933), (960, 930), (1685, 180))

    def test_stopping_after_capture_blocks_all_recognition_and_actions(self):
        def capture():
            self.context.tasker.stopping = True
            return self.runner.screen.adopt(self.image, classify=False)

        with patch.object(self.runner.screen, "capture", side_effect=capture) as take_frame:
            self.assertTrue(self.runner.run())
        take_frame.assert_called_once()
        self.context.run_recognition.assert_not_called()
        self.assert_clicks()

    def test_full_bag_threshold_skips_idle_ocr_and_dirty_roi_caches_unchanged_digits(self):
        self.runner = ArtenaForgeRunner(self.context, 0, clock=lambda: self.now)
        self.tick("Main", count="5/20")
        self.assertFalse(any(c.args[0] == "OCR_ArtenaBagCount" for c in self.context.run_recognition.call_args_list))

        self.runner = ArtenaForgeRunner(self.context, 10, clock=lambda: self.now)
        self.context.run_recognition.reset_mock()
        self.image[920:950, 1270:1450] = (200, 180, 160)
        self.tick("Main", count="3/20")
        self.tick("Main", count="3/20", after=2.0)
        ocr_calls = [c for c in self.context.run_recognition.call_args_list if c.args[0] == "OCR_ArtenaBagCount"]
        self.assertEqual(len(ocr_calls), 1)
        self.image[925:945, 1275:1320] = (20, 20, 20)
        self.tick("Main", count="264/1010", after=2.0)
        ocr_calls = [c for c in self.context.run_recognition.call_args_list if c.args[0] == "OCR_ArtenaBagCount"]
        self.assertEqual(len(ocr_calls), 2)

    def test_hot_page_shortcut_settle_delay_and_battle_poll(self):
        delay = self.tick("Main", "MainUpgrade")
        self.assertEqual(delay, 0.5)
        self.tick("UpgradePanel", "CardSilver")
        self.context.run_recognition.reset_mock()
        self.tick("UpgradePanel", "CardSilver", after=0.1)
        probed = [c.args[0] for c in self.context.run_recognition.call_args_list[:2]]
        self.assertEqual(probed, ["Find_ArtenaShopUpgradePopup", "Find_ArtenaUpgradePanel"])
        self.runner.pending = None
        self.assertEqual(self.tick("ChallengeBattle"), BATTLE_POLL)

    def test_fever_tap_respects_settle_and_cooldown(self):
        delay = self.tick("Main", "FeverReady", count="1/20")
        self.assertEqual(delay, 0.8)
        self.tick("Main", "FeverReady", count="1/20", after=0.9)
        self.assert_clicks((1547, 980))
        self.tick("Main", "FeverReady", count="1/20", after=1.5)
        self.assert_clicks((1547, 980), (1547, 980))


if __name__ == "__main__":
    unittest.main()
