import re
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import jsonc

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "agent"))

from lucky_sprint_action import LuckySprintCore
from lucky_sprint_strategy import ACTION_PROTECT, ACTION_RUN


PIPELINE = ROOT / "assets/resource/pipeline"
POPUP_CLOSERS = {
    "ClickRankClose",
    "CloseAnnouncement",
    "CloseCheckinReward",
    "CloseExitGameCancel",
    "CloseFriendPoints",
    "CloseLobbyClickClose",
    "CloseShopDispatchPopup",
    "NetHandleInGamePopup",
    "NetHandleSystemPopup",
    "WorldBossDismissGuildPopup",
}
CONSUMPTION_NODES = {
    "DailyCollectCore",
    "DailyCollectPetAdopt",
    "DailyCollectShopEnergy",
    "DailyShopRun",
    "GuildDaily",
    "LuckySprintCore",
    "SecretShopRun",
    "Find_ShopRefreshConfirm",
    "OCR_ShopBuyConfirm",
    "OCR_GuildAidConfirm",
    "OCR_GuildRequestSubmit",
}


def references(node, field):
    items = node.get(field, [])
    if isinstance(items, (str, dict)):
        items = [items]
    for item in items:
        if isinstance(item, dict):
            yield item["name"], item.get("jump_back", False), item.get("anchor", False)
        else:
            prefix = re.match(r"^(?:\[[^\]]+\])*", item).group()
            yield item[len(prefix):], "[JumpBack]" in prefix, "[Anchor]" in prefix


def has_hit_limit(node):
    return 0 < node.get("max_hit", 0) < 2**32 - 1


class Batch4PipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = {}
        cls.nodes = {}
        cls.anchors = {}
        for path in sorted(PIPELINE.glob("*.json")):
            with path.open(encoding="utf-8-sig") as source:
                nodes = jsonc.load(source)
            if not isinstance(nodes, dict):
                raise AssertionError(f"{path.name}: pipeline must be a JSON object")
            for name, node in nodes.items():
                if name in cls.nodes:
                    raise AssertionError(f"{path.name}: duplicate node {name}")
                anchor = node.get("anchor", {})
                if isinstance(anchor, str):
                    anchor = [anchor]
                if isinstance(anchor, list):
                    anchor = dict.fromkeys(anchor, name)
                for key, target in anchor.items():
                    if target:
                        cls.anchors.setdefault(key, set()).add(target)
            cls.nodes.update(nodes)
            cls.files[path.name] = nodes

    def edges(self, node, fields=("next", "on_error")):
        for field in fields:
            for name, jump_back, anchor in references(node, field):
                if anchor:
                    self.assertIn(name, self.anchors)
                    yield from ((target, jump_back) for target in self.anchors[name])
                else:
                    yield name, jump_back

    def test_all_pipeline_files_parse_and_edges_resolve(self):
        self.assertTrue(self.files)
        for filename, nodes in self.files.items():
            for source, node in nodes.items():
                for target, _ in self.edges(node):
                    with self.subTest(file=filename, source=source, target=target):
                        self.assertIn(target, self.nodes)

    def test_jump_back_only_closes_bounded_popups(self):
        self.assertLessEqual(CONSUMPTION_NODES, self.nodes.keys())
        for source, node in self.nodes.items():
            for target, jump_back in self.edges(node):
                if not jump_back:
                    continue
                with self.subTest(source=source, target=target):
                    self.assertNotIn(target, CONSUMPTION_NODES)
                    self.assertIn(target, POPUP_CLOSERS)
                    self.assertGreater(node.get("timeout", 20000), 0)
                    popup = self.nodes[target]
                    self.assertTrue(has_hit_limit(popup))
                    self.assertFalse(list(self.edges(popup)))

    def test_daily_shop_balance_icon_search_covers_shifted_top_bar(self):
        nodes = self.files["daily_shop.json"]
        for currency in ("Friendship", "Conquest"):
            with self.subTest(currency=currency):
                recognition = nodes[f"Find_DailyShop{currency}BalanceIcon"]["recognition"]
                self.assertEqual(recognition["type"], "TemplateMatch")
                self.assertEqual(recognition["param"]["roi"], [420, 14, 1030, 72])
                self.assertEqual(recognition["param"]["template"], f"daily_shop/{currency.lower()}_balance_icon.png")
                self.assertEqual(recognition["param"]["threshold"], 0.87)

    def test_network_popup_requires_button_and_distinct_body(self):
        for handler, button, body in (
            ("NetHandleSystemPopup", "OCR_NetSystemConfirmBtn", "OCR_NetSystemErrorPopup"),
            ("NetHandleInGamePopup", "OCR_NetPopupActionBtn", "OCR_NetInGameDisconnect"),
        ):
            with self.subTest(handler=handler):
                recognition = self.nodes[handler]["recognition"]
                self.assertEqual(recognition["type"], "Custom")
                self.assertEqual(recognition["param"]["custom_recognition"], "net_popup_guard")
                param = recognition["param"]["custom_recognition_param"]
                self.assertEqual(param["button"], button)
                self.assertEqual(param["body"], body)
                patterns = self.nodes[body]["recognition"]["param"]["expected"]
                for label in ("确定", "确认", "重试", "重新连接", "关闭", "点击关闭"):
                    self.assertFalse(any(re.search(pattern, label) for pattern in patterns), label)

    def test_net_popup_guard_short_circuits_and_maps_cropped_box(self):
        import numpy as np
        from network_recovery import NetPopupGuard

        guard = NetPopupGuard()
        img = np.zeros((1080, 1920, 3), dtype=np.uint8)
        argv = SimpleNamespace(
            image=img,
            custom_recognition_param={
                "button": "OCR_NetSystemConfirmBtn",
                "body": "OCR_NetSystemErrorPopup",
            },
        )
        # 按钮未命中时，绝不调用正文 OCR
        ctx_miss = SimpleNamespace(
            tasker=SimpleNamespace(stopping=False),
            run_recognition=Mock(return_value=SimpleNamespace(hit=False, box=None)),
        )
        self.assertIsNone(guard.analyze(ctx_miss, argv))
        self.assertEqual(ctx_miss.run_recognition.call_count, 1)
        self.assertEqual(ctx_miss.run_recognition.call_args_list[0].args[0], "OCR_NetSystemConfirmBtn")
        self.assertEqual(ctx_miss.run_recognition.call_args_list[0].args[1].shape, (260, 700, 3))

        # 按钮命中但正文未命中时，返回 None
        ctx_body_miss = SimpleNamespace(
            tasker=SimpleNamespace(stopping=False),
            run_recognition=Mock(side_effect=[
                SimpleNamespace(hit=True, box=(10, 20, 80, 40)),
                SimpleNamespace(hit=False, box=None),
            ]),
        )
        self.assertIsNone(guard.analyze(ctx_body_miss, argv))
        self.assertEqual(ctx_body_miss.run_recognition.call_count, 2)

        # 按钮与正文同帧均命中时，返回映回全图坐标的按钮框
        ctx_hit = SimpleNamespace(
            tasker=SimpleNamespace(stopping=False),
            run_recognition=Mock(side_effect=[
                SimpleNamespace(hit=True, box=(10, 20, 80, 40)),
                SimpleNamespace(hit=True, box=(50, 60, 200, 40)),
            ]),
        )
        res = guard.analyze(ctx_hit, argv)
        self.assertIsNotNone(res)
        self.assertEqual(tuple(res.box), (810, 560, 80, 40))

    def test_startup_has_no_unbounded_cycle(self):
        # Any cycle must pass through a node with a finite per-task hit budget.
        startup = self.files["startup.json"]
        visiting = set()
        visited = set()

        def visit(name):
            if name in visited or has_hit_limit(self.nodes[name]):
                return
            self.assertNotIn(name, visiting, f"unbounded startup cycle at {name}")
            visiting.add(name)
            for target, jump_back in self.edges(self.nodes[name]):
                if jump_back:
                    self.assertTrue(has_hit_limit(self.nodes[target]), target)
                visit(target)
            visiting.remove(name)
            visited.add(name)

        for name, node in startup.items():
            if node.get("next"):
                with self.subTest(node=name):
                    self.assertGreater(node["timeout"], 0)
                    self.assertTrue(node.get("on_error"))
            visit(name)

    def test_startup_interface_and_guarded_home_paths(self):
        with (ROOT / "assets/interface.json").open(encoding="utf-8") as source:
            interface = jsonc.load(source)
        self.assertEqual(interface["interface_version"], 2)
        self.assertEqual(interface["agent"]["child_args"], ["../agent/main.py"])
        self.assertEqual(next(c["display_short_side"] for c in interface["controller"] if c["type"] == "Adb"), 1080)
        self.assertEqual([task["name"] for task in interface["task"] if task["entry"] == "StartUp"], ["开启游戏"])

        self.assertEqual(self.nodes["WaitAnnouncement"]["recognition"]["type"], "OCR")
        self.assertEqual(self.nodes["Find_NetFriendPoints"]["recognition"]["type"], "And")
        uncovered = self.nodes["Find_StartupLobbyUncovered"]
        self.assertTrue(uncovered["inverse"])
        self.assertLessEqual({"WaitAnnouncement", "CheckFriendPoints", "CloseCheckinReward", "CloseLobbyClickClose"},
                             set(uncovered["recognition"]["param"]["any_of"]))
        for name in ("StartUp", "LaunchGame", "WaitHomeQuick", "WaitHomeAfterLogin"):
            with self.subTest(node=name):
                next_nodes = self.nodes[name]["next"]
                self.assertNotIn("HomeFlag", next_nodes)
                self.assertLessEqual({"ConfirmHomeSettled", "[JumpBack]NetHandleSystemPopup",
                                      "[JumpBack]NetHandleInGamePopup"}, set(next_nodes))
                self.assertGreater(next_nodes.index("ConfirmHomeSettled"),
                                   next_nodes.index("[JumpBack]NetHandleInGamePopup"))
        settled_next = self.nodes["ConfirmHomeSettled"]["next"]
        self.assertLessEqual({"HomeFlag", "[JumpBack]NetHandleSystemPopup",
                              "[JumpBack]NetHandleInGamePopup"}, set(settled_next))
        self.assertGreater(settled_next.index("HomeFlag"), settled_next.index("[JumpBack]NetHandleInGamePopup"))

    def test_network_variants_and_strict_title_prompt(self):
        cases = {
            "OCR_NetSystemErrorPopup": (("［10002］ 网络出错", "网络错误"), ("点击重试", "确认")),
            "OCR_NetInGameDisconnect": (("无法连接到版本服务器", "与服务器连接断开"), ("重新连接", "关闭")),
            "OCR_NetTitleTapToStart": (("轻触画面开始", "Tap to Start", "点击屏幕开始游戏"),
                                     ("点击屏幕打开商店", "轻触画面查看奖励")),
        }
        for node, (positive, negative) in cases.items():
            patterns = self.nodes[node]["recognition"]["param"]["expected"]
            for label in positive + negative:
                with self.subTest(node=node, label=label):
                    self.assertEqual(any(re.search(pattern, label) for pattern in patterns), label in positive)


class Batch4LuckySprintTests(unittest.TestCase):
    def setUp(self):
        self.controller = Mock()
        self.controller.post_screencap.return_value.wait.return_value.succeeded = True
        self.context = SimpleNamespace(
            tasker=SimpleNamespace(controller=self.controller, stopping=False),
            run_recognition=Mock(side_effect=self.recognize),
        )
        self.visible = {"Find_RunBtn", "Find_ProtectBtn"}
        self.argv = SimpleNamespace(custom_action_param={"max_rounds": 1})

    def recognize(self, node, image):
        if node in self.visible:
            return SimpleNamespace(hit=True, box=(0, 0, 10, 10), best_result=None)
        return None

    def test_failed_run_or_item_click_aborts_before_result_handling(self):
        self.controller.post_click.return_value.wait.return_value.succeeded = False
        for action in (ACTION_RUN, ACTION_PROTECT):
            with self.subTest(action=action):
                self.controller.post_click.reset_mock()
                core = LuckySprintCore()
                with patch("lucky_sprint_action.get_action", return_value=action), \
                        patch.object(core, "_handle_result") as result, \
                        patch.object(core, "_claim_drink") as claim:
                    self.assertFalse(core.run(self.context, self.argv))
                self.controller.post_click.assert_called_once_with(5, 5)
                result.assert_not_called()
                claim.assert_called_once()

    def test_stopping_during_capture_prevents_click(self):
        def stop():
            self.context.tasker.stopping = True
            return SimpleNamespace(succeeded=True, get=Mock())

        self.controller.post_screencap.return_value.wait.side_effect = stop
        self.assertFalse(LuckySprintCore().run(self.context, self.argv))
        self.context.run_recognition.assert_not_called()
        self.controller.post_click.assert_not_called()

    def test_failed_capture_does_not_read_cached_image(self):
        job = self.controller.post_screencap.return_value.wait.return_value
        job.succeeded = False
        self.assertFalse(LuckySprintCore().run(self.context, self.argv))
        job.get.assert_not_called()
        self.controller.post_click.assert_not_called()

    def test_failed_settlement_click_preserves_distance(self):
        self.visible.update({"Find_Settlement", "Find_SettlementOK"})
        click = self.controller.post_click
        click.side_effect = [
            Mock(wait=Mock(return_value=SimpleNamespace(succeeded=True))),
            Mock(wait=Mock(return_value=SimpleNamespace(succeeded=False))),
        ]
        core = LuckySprintCore()
        with patch("lucky_sprint_action.get_action", return_value=ACTION_RUN), \
                patch("lucky_sprint_action._ocr_int", side_effect=[200, 1]), \
                patch("lucky_sprint_action.time.sleep"), \
                patch.object(core, "_claim_drink") as claim:
            self.assertFalse(core.run(self.context, self.argv))
        self.assertEqual(core._distance, 200)
        self.assertEqual(click.call_count, 2)
        claim.assert_called_once()
