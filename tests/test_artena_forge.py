import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

import jsonc
import numpy as np

from agent.actions.artena_forge_action import (
    ArtenaForgeCore,
    ArtenaForgeRunner,
    parse_bag_count,
    sale_due,
)


ROOT = Path(__file__).resolve().parents[1]


class ArtenaForgeOptionsTests(unittest.TestCase):
    def test_bag_digits_and_capacity_thresholds(self):
        self.assertEqual(parse_bag_count("9 / 18"), (9, 18))
        for text in ("", "8/7", "0/0", ">=10/18", "10/18+1"):
            self.assertIsNone(parse_bag_count(text))
        for current, capacity, threshold, expected in (
            (4, 9, 10, False), (5, 9, 10, True),
            (9, 10, 10, False), (10, 10, 10, True),
            (14, 20, 15, False), (15, 20, 15, True),
            (19, 20, 0, False), (20, 20, 0, True),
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
        self.assertEqual(task["resource"], ["亚服（简体中文）"])
        self.assertEqual(pipeline[task["entry"]]["action"]["param"]["custom_action"], "artena_forge_core")
        option = interface["option"][task["option"][0]]
        self.assertEqual(option["default_case"], "10")
        self.assertEqual(pipeline["ArtenaForgeConfig"]["attach"]["sell_threshold"], 10)
        for case, expected in zip(option["cases"], (5, 10, 15, 20, 0), strict=True):
            with self.subTest(case=case["name"]):
                context = Mock()
                context.get_node_data.side_effect = case["pipeline_override"].get
                with patch("agent.actions.artena_forge_action.ArtenaForgeRunner") as runner:
                    runner.return_value.run.return_value = True
                    self.assertTrue(ArtenaForgeCore().run(context, SimpleNamespace(custom_action_param=None)))
                    runner.assert_called_once_with(context, expected)


class ArtenaForgeRunnerTests(unittest.TestCase):
    def setUp(self):
        self.now = 0.0
        self.context = Mock()
        self.context.tasker.stopping = False
        self.context.get_node_data.return_value = None
        self.controller = self.context.tasker.controller
        self.controller.post_click.return_value.wait.return_value.succeeded = True
        self.image = np.zeros((1080, 1920, 3), dtype=np.uint8)
        self.changed_image = np.full_like(self.image, 120)
        self.runner = ArtenaForgeRunner(self.context, 10, clock=lambda: self.now)

    def tick(self, *hits, count="", arrows=(), after=0.5, image=None):
        self.now += after
        frame = self.runner.screen.adopt(self.image if image is None else image, classify=False)
        matches = {"Find_Artena" + name for name in hits}

        def recognize(node, cached_image, override=None):
            self.assertIs(cached_image, frame.image)
            if node == "OCR_ArtenaBagCount":
                return SimpleNamespace(hit=bool(count), best_result=SimpleNamespace(text=count))
            if node == "Find_ArtenaCardArrow":
                roi = override["Find_ArtenaCardArrowShape"]["recognition"]["param"]["roi"]
                if roi[0] not in arrows:
                    return None
                return SimpleNamespace(hit=True, box=(roi[0] + 8, 898, 35, 49))
            if node in matches:
                return SimpleNamespace(hit=True, box=(1191, 937, 56, 65))
            return None

        self.context.run_recognition.side_effect = recognize
        return self.runner._tick(frame)

    def assert_clicks(self, *points):
        self.assertEqual(self.controller.post_click.call_args_list, [call(*point) for point in points])

    def test_lobby_transition_and_first_fever_only_once(self):
        self.tick("LobbyAnvil")
        self.tick("LobbyAnvil")
        self.tick("Main", "FeverReady", count="2/18")
        self.tick("Main", "FeverReady", count="3/18")
        self.assert_clicks((1219, 969), (1547, 980))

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
        self.tick("Main", "FeverReady", count="1/20")
        self.tick("Storage", "StorageSell")
        self.tick("Storage", "StorageSell")
        self.tick("Main", "FeverReady", count="0/20")
        self.tick("Main", count="0/20")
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

    def test_upgrade_waits_for_price_change_and_reopens_to_continue(self):
        self.tick("Main", "MainUpgrade")
        self.tick("UpgradePanel", arrows=(286, 624))
        self.tick("UpgradePanel", arrows=(286, 624))
        self.tick("UpgradePanel", arrows=(286, 624), image=self.changed_image)
        self.tick("UpgradePanel", arrows=(624,))
        self.tick("UpgradePanel", image=self.changed_image)
        self.tick("Main", "MainUpgrade")
        self.assert_clicks(
            (104, 678), (222, 942), (222, 942), (560, 942), (655, 258), (104, 678),
        )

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


if __name__ == "__main__":
    unittest.main()
