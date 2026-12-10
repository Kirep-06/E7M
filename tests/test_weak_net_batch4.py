import re
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import jsonc

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


PIPELINE = ROOT / "assets/resource/pipeline"
NETWORK_HANDLERS = {"NetWaitBanner", "NetHandlePopup"}
POPUP_CLOSERS = NETWORK_HANDLERS | {
    "ClickRankClose",
    "CloseAnnouncement",
    "CloseCheckinReward",
    "CloseExitGameCancel",
    "CloseFriendPoints",
    "CloseLobbyClickClose",
    "CloseWebBannerPopup",
    "WorldBossDismissGuildPopup",
}
CONSUMPTION_NODES = {
    "DailyFreeSummonCore",
    "DailyReputationCore",
    "DailyMailCore",
    "DailyPetAdoptCore",
    "DailyShopEnergyRun",
    "DailyShopRun",
    "GuildDaily",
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
                    if target not in NETWORK_HANDLERS:
                        self.assertTrue(has_hit_limit(popup))
                    self.assertFalse(list(self.edges(popup)))

    def test_navigation_banner_immediately_precedes_each_popup(self):
        banner, popup = "[JumpBack]NetWaitBanner", "[JumpBack]NetHandlePopup"
        for filename, nodes in self.files.items():
            for name, node in nodes.items():
                for field in ("next", "on_error"):
                    edges = node.get(field, [])
                    if popup in edges:
                        with self.subTest(file=filename, node=name, field=field):
                            self.assertEqual(edges.count(banner), edges.count(popup))
                            for index, edge in enumerate(edges):
                                if edge == popup:
                                    self.assertGreater(index, 0)
                                    self.assertEqual(edges[index - 1], banner)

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
        handler = self.nodes["NetHandlePopup"]
        self.assertEqual(handler["recognition"], {"type": "And", "param": {
            "all_of": ["OCR_NetNavigationButton", "Find_NetNavigationPopup"], "box_index": 1,
        }})
        cancel, network = self.nodes["Find_NetNavigationPopup"]["recognition"]["param"]["any_of"]
        self.assertEqual(cancel, "Find_ExitGameCancel")
        self.assertEqual(network, "Find_NetPairedButton")
        self.assertNotIn("Find_NotExitGamePrompt", self.nodes)
        for name in NETWORK_HANDLERS:
            self.assertNotIn("max_hit", self.nodes[name])
            self.assertEqual(self.nodes[name]["action"], {"type": "Custom", "param": {
                "custom_action": "net_wait_recover",
            }})
        gate = self.nodes["OCR_NetNavigationButton"]["recognition"]["param"]
        gx, gy, gw, gh = gate["roi"]
        paired = self.nodes["Find_NetPairedButton"]["recognition"]
        self.assertEqual(paired["type"], "Or")
        pairs = paired["param"]["any_of"]
        self.assertEqual(len(pairs), 2)
        for branch, (button, body) in zip(pairs, (
            ("OCR_NetSystemConfirmBtn", "OCR_NetSystemErrorPopup"),
            ("OCR_NetPopupActionBtn", "OCR_NetInGameDisconnect"),
        )):
            with self.subTest(button=button):
                self.assertEqual(branch["recognition"], {"type": "And", "param": {
                    "all_of": [button, body], "box_index": 0,
                }})
                original = self.nodes[button]["recognition"]["param"]
                x, y, w, h = original["roi"]
                self.assertTrue(gx <= x and gy <= y and gx + gw >= x + w and gy + gh >= y + h)
                for label in ("点击重试", "点击关闭", "确定", "确认", "重试", "重新连接", "关闭"):
                    if any(re.search(pattern, label) for pattern in original["expected"]):
                        self.assertTrue(any(re.search(pattern, label) for pattern in gate["expected"]), label)
                patterns = self.nodes[body]["recognition"]["param"]["expected"]
                for label in ("确定", "确认", "重试", "重新连接", "关闭", "点击关闭"):
                    self.assertFalse(any(re.search(pattern, label) for pattern in patterns), label)

    def test_net_popup_guard_short_circuits_and_maps_cropped_box(self):
        import numpy as np
        from agent.core.network_recovery import NetPopupGuard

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
                SimpleNamespace(hit=False, box=None),
            ]),
        )
        res = guard.analyze(ctx_hit, argv)
        self.assertIsNotNone(res)
        self.assertEqual(tuple(res.box), (810, 560, 80, 40))

    def test_network_prefers_exit_cancel_even_with_cached_system_evidence(self):
        from agent.core.network_recovery import _PopupEvidence, _try_dismiss_network_popup

        image = object()
        confirm, cancel = (1150, 650, 80, 40), (740, 650, 80, 40)
        results = {
            "OCR_ExitGamePrompt": (800, 450, 320, 35),
            "OCR_NetSystemErrorPopup": (800, 450, 320, 35),
            "OCR_NetSystemConfirmBtn": confirm,
            "OCR_ExitGameCancel": cancel,
        }
        context = Mock(tasker=SimpleNamespace(stopping=False))
        context.run_recognition.side_effect = lambda node, _: (
            SimpleNamespace(hit=True, box=results[node]) if node in results else None
        )
        for evidence in (None, _PopupEvidence(image, "system", confirm)):
            with self.subTest(evidence=evidence), patch("agent.core.network_recovery._checked_click") as click:
                self.assertEqual(_try_dismiss_network_popup(context, image, evidence=evidence), "exit_game")
                click.assert_called_once_with(context, 780, 670)
        results.pop("OCR_ExitGameCancel")
        with patch("agent.core.network_recovery._checked_click") as click:
            self.assertEqual(_try_dismiss_network_popup(context, image), "exit_game_no_btn")
            click.assert_not_called()

    def test_daily_shop_navigation_validates_pages_and_disables_back_fallback(self):
        for root, entry, run in (("DailyShop", "ClickDailyShopEntry", "DailyShopRun"),
                                 ("DailyShopEnergy", "DailyShopEnergyEntry", "DailyShopEnergyRun")):
            for step in (root, entry):
                edges = self.nodes[step]["next"]
                self.assertLess(edges.index("[JumpBack]CloseExitGameCancel"),
                                edges.index(entry if step == root else run))
            self.assertEqual(self.nodes[entry]["recognition"]["param"], {
                "all_of": ["HomeFlag", "OCR_DailyHomeShop"], "box_index": 1,
            })
            self.assertEqual(self.nodes[run]["recognition"]["param"]["all_of"], ["Find_DailyShopPage"])
        self.assertEqual(self.nodes["Find_DailyShopPage"]["recognition"]["param"]["all_of"],
                         ["Find_DailyShopBack", "OCR_DailyShopTitle"])
        fallback = self.nodes["DailyShopNavReturnHome"]["action"]["param"]["custom_action_param"]
        self.assertEqual(fallback["max_steps"], 0)

    def test_secret_shop_cn_shortage_label(self):
        patterns = self.nodes["OCR_ShopGoldShortage"]["recognition"]["param"]["expected"]
        for text in ("购买金牌", "购买金牌。要前往商店吗？", "金币不足"):
            self.assertTrue(any(re.search(pattern, text) for pattern in patterns))

    def test_daily_collect_mail_count_and_labyrinth_card_cn_ocr(self):
        for node, labels in (
            ("OCR_DailyMailCount", ("限将无法接收新邮件 6/100", "保存中的邮件 6／100")),
            ("OCR_DailyMailNoBatch", ("无法使用全部领取的邮件。",)),
            ("OCR_LabyrinthCard", ("迷宫", "醫迷宫")),
        ):
            expected = self.nodes[node]["recognition"]["param"]["expected"]
            for label in labels:
                self.assertIsNotNone(re.search(expected, label))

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
                if jump_back and target not in NETWORK_HANDLERS:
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
                self.assertEqual(next_nodes.count("[JumpBack]NetHandlePopup"), 1)
                self.assertGreater(next_nodes.index("ConfirmHomeSettled"),
                                   next_nodes.index("[JumpBack]NetHandlePopup"))
        settled_next = self.nodes["ConfirmHomeSettled"]["next"]
        self.assertEqual(settled_next.count("[JumpBack]NetHandlePopup"), 1)
        self.assertGreater(settled_next.index("HomeFlag"), settled_next.index("[JumpBack]NetHandlePopup"))
        for override in PIPELINE.parents[1].glob("resource_*/pipeline/*_override.json"):
            with override.open(encoding="utf-8-sig") as source:
                launch = jsonc.load(source).get("LaunchGame", {})
            if "next" in launch:
                self.assertEqual(launch["next"], self.nodes["LaunchGame"]["next"], override)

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


class Batch4MailClaimTests(unittest.TestCase):
    def setUp(self):
        from agent.actions.daily_collect_action import _DailyCollectRun
        from agent.core.weak_net import ActionOutcome

        self.context = SimpleNamespace(tasker=SimpleNamespace(stopping=False))
        self.run = _DailyCollectRun()
        self.screen = Mock()
        self.run._frames = self.screen
        self.screen.dispatch_node.return_value = ActionOutcome.DISPATCHED
        self.screen.visible.side_effect = lambda frame, node: node in frame.visible_nodes
        self.prompt = SimpleNamespace(captured_at=0, visible_nodes={"OCR_DailyMailClaimPrompt"})

    def test_mail_no_batch_toast_finishes_immediately_after_confirmation(self):
        toast = SimpleNamespace(captured_at=3.8, visible_nodes={"OCR_DailyMailNoBatch"})
        self.screen.capture.side_effect = [self.prompt, toast]
        self.screen.recognize.return_value = None
        with (
            patch("agent.actions.daily_collect_action.time.monotonic", side_effect=[0, 0, 2.5, 3.8]),
            patch("agent.actions.daily_collect_action.time.sleep") as sleep,
        ):
            self.assertEqual(self.run._finish_mail_claim(self.context, 1), "暂无可批量领取邮件")
        sleep.assert_not_called()
        self.screen.dispatch_node.assert_called_once()
        self.assertEqual(self.screen.dispatch_node.call_args.args, (self.prompt, "OCR_DailyMailConfirm"))

    def test_mail_unchanged_count_can_settle_past_original_deadline(self):
        self.screen.capture.side_effect = [self.prompt] + [
            SimpleNamespace(captured_at=t, visible_nodes={"OCR_DailyMailPage"}) for t in (3.8, 4.4, 5.4)
        ]
        self.screen.recognize.side_effect = lambda _, node: (
            SimpleNamespace(hit=True, best_result=SimpleNamespace(text="保存中的邮件 1/100"))
            if node == "OCR_DailyMailCount" else None
        )
        with (
            patch("agent.actions.daily_collect_action.time.monotonic", side_effect=[0, 0, 2.5, 3.8, 4.4, 5.4]),
            patch("agent.actions.daily_collect_action.time.sleep"),
            patch.object(self.run, "_recover_after_miss", return_value=False),
        ):
            self.assertEqual(self.run._finish_mail_claim(self.context, 1), "暂无可批量领取邮件")
        self.assertEqual(self.screen.capture.call_count, 4)
        self.screen.dispatch_node.assert_called_once()
        self.assertEqual(self.screen.dispatch_node.call_args.args, (self.prompt, "OCR_DailyMailConfirm"))
