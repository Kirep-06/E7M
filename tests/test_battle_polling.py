import unittest
from pathlib import Path
from unittest.mock import patch

import jsonc
import numpy as np

from tests.test_weak_net_batch3a import BattleWeakNetworkTests as _Fixture

from agent.actions.altar_action import AltarSession
from agent.domains.battle import BattleError, BattleOptions, BattleSession, BattleStopped, RepeatedBattle
from agent.core.weak_net import PendingOperation, RecoveryStatus
from agent.actions.rift_action import RiftRepeatedBattle, RiftSession
from agent.actions.side_story_action import SideStorySession


PIPELINE = Path(__file__).resolve().parents[1] / "assets/resource/pipeline"
BATTLE_RESOURCES = ("common_battle", "hunt", "altar", "rift", "side_story", "auto_story")


class BattlePollingTests(unittest.TestCase):
    setUp = _Fixture.setUp
    advance = _Fixture.advance
    recognize = staticmethod(_Fixture.recognize)
    click = _Fixture.click

    def test_battle_composites_use_named_ocr_children(self):
        def inspect(node):
            rec = node.get("recognition", {})
            if not isinstance(rec, dict):
                return
            for key in ("any_of", "all_of"):
                for child in rec.get("param", {}).get(key, []):
                    if isinstance(child, dict):
                        self.assertNotEqual(child["recognition"]["type"], "OCR")
                        inspect(child)

        for resource in BATTLE_RESOURCES:
            data = jsonc.loads((PIPELINE / f"{resource}.json").read_text(encoding="utf-8"))
            for node, config in data.items():
                with self.subTest(resource=resource, node=node):
                    inspect(config)
        startup = jsonc.loads((PIPELINE / "startup.json").read_text(encoding="utf-8"))
        inspect(startup["HomeFlag_OCR"])

    def test_battle_pipeline_keeps_shared_story_nodes_and_templates(self):
        common = jsonc.loads((PIPELINE / "common_battle.json").read_text(encoding="utf-8"))
        for name in ("side_story", "auto_story"):
            story = jsonc.loads((PIPELINE / f"{name}.json").read_text(encoding="utf-8"))
            self.assertFalse(story.keys() & common.keys())
        for node in ("OCR_StorySelectTeam", "Find_AutoStorySelectTeam", "OCR_SideStorySkipPrompt",
                     "Find_AutoStorySkipConfirm", "OCR_SideStoryClearBanner", "OCR_AutoStoryClearBanner"):
            self.assertIn(node, common)
        for node in ("Find_BattleRewardConfirm", "Find_BattleLeaveArrow"):
            self.assertEqual(common[node]["recognition"]["type"], "TemplateMatch")

    def test_side_story_select_team_requires_preparation_title(self):
        side_story = jsonc.loads((PIPELINE / "side_story.json").read_text(encoding="utf-8"))
        self.assertEqual(side_story["OCR_SideStorySelectTeam"]["recognition"], {
            "type": "And",
            "param": {"all_of": ["OCR_StorySelectTeam", "OCR_SideStoryPrepTitle"], "box_index": 0},
        })

    def test_ocr_budget_across_round(self):
        self.check_round_budget(stable_only=False)

    def test_stable_battle_ocr_per_second(self):
        self.check_round_budget(stable_only=True)

    def test_three_minute_round_including_launch_ocr_per_second(self):
        self.check_round_budget(stable_only=False, include_launch=True)

    def check_round_budget(self, *, stable_only, include_launch=False):
        duration = 180 if include_launch else (100 if stable_only else 32)
        nodes = {}
        for name in (*BATTLE_RESOURCES, "startup", "common_network"):
            nodes.update(jsonc.loads((PIPELINE / f"{name}.json").read_text(encoding="utf-8")))
        self.context.get_node_data = nodes.get
        options = BattleOptions(1, "none", True)
        # 修改前在相同虚拟时间和场景下实测的 OCR 叶节点调用数。
        for session_type, start, returned, baseline in (
            (BattleSession, "OCR_HuntStartButton", "OCR_HuntReady", 376),
            (AltarSession, "OCR_AltarStart", "OCR_AltarReturned", 420),
            (RiftSession, "OCR_RiftTeamStart", "OCR_RiftReturned", 315),
            (SideStorySession, "OCR_SideStoryStart", "OCR_SideStoryReturned", 504),
        ):
            with self.subTest(session=session_type.__name__):
                session = session_type(self.context)
                if isinstance(session, SideStorySession):
                    session.battle_active = True
                    session.launch_pending = include_launch
                    session.launch_deadline = self.now + 45
                if include_launch:
                    session.pending = PendingOperation("开战", target=start, evidence={"发送成功": True})
                runner = RiftRepeatedBattle if isinstance(session, RiftSession) else RepeatedBattle
                started = self.now
                ocr_calls = 0

                def capture():
                    elapsed = self.now - started
                    if elapsed >= duration:
                        return {"OCR_BattleGoLobby": True, "OCR_BattleResultTitle": True}
                    if include_launch and (elapsed < 3 or 60 <= elapsed < 62):
                        return {}
                    if not stable_only and not include_launch and any(t <= elapsed < t + 5 for t in (4, 13, 22)):
                        return {"Find_BattleFieldIcon": True} if elapsed % 9 < 7 else {}
                    return {"Find_BattlePauseIcon": True}

                def lookup(node, image, override=None):
                    nonlocal ocr_calls
                    data = nodes.get(node, {}) if isinstance(node, str) else node
                    rec = data.get("recognition", {})
                    kind = rec.get("type") if isinstance(rec, dict) else rec
                    if kind in ("Or", "And"):
                        param = rec["param"]
                        if kind == "Or":
                            return next((hit for child in param["any_of"] if (hit := lookup(child, image))), None)
                        hits = []
                        for child in param["all_of"]:
                            hit = lookup(child, image)
                            if not hit:
                                return None
                            hits.append(hit)
                        return hits[param.get("box_index", 0)]
                    ocr_calls += kind == "OCR"
                    return self.recognize(node, image) if isinstance(node, str) else None

                self.controller.post_screencap.return_value.wait.return_value.get.side_effect = capture
                self.context.run_recognition.side_effect = lookup
                count, _ = runner(session, options)._wait_round(start, returned)
                self.assertEqual(count, 1)
                self.assertLessEqual(self.now - started - duration, 1.2)
                if include_launch:
                    self.assertLessEqual(ocr_calls / duration, 0.78)
                elif stable_only:
                    print(f"{session_type.__name__}: {ocr_calls} OCR / {duration}s")
                    self.assertLessEqual(ocr_calls / duration, 0.7)
                else:
                    self.assertLess(ocr_calls, baseline * 0.30)
                self.probe.assert_not_called()

    def test_pause_loss_checks_result_and_blockers_after_debounce(self):
        for session_type, runner in ((BattleSession, RepeatedBattle), (RiftSession, RiftRepeatedBattle)):
            for blocker in (None, "OCR_BattleStaminaPopup", "OCR_BattleBagFull", "OCR_BattleNetworkPopup"):
                with self.subTest(session=session_type.__name__, blocker=blocker):
                    session = session_type(self.context)
                    battle = runner(session, BattleOptions(1, "none", True))
                    pause = {"Find_BattlePauseIcon": True}
                    result = {"Find_BattleFieldIcon": True, "OCR_BattleGoLobby": True,
                              "OCR_BattleResultTitle": "失败"}
                    if blocker:
                        result[blocker] = True
                    flicker = {}
                    frames = (pause, pause, flicker, result) if runner is RepeatedBattle else (pause, pause, result)
                    self.controller.post_screencap.return_value.wait.return_value.get.side_effect = iter(frames)
                    self.probe.return_value = RecoveryStatus.FAILED
                    with patch.object(battle, "_close_round_popup", return_value=True) as close:
                        if blocker == "OCR_BattleNetworkPopup":
                            with self.assertRaisesRegex(BattleError, "网络恢复失败"):
                                battle._wait_round("Start", "Returned")
                        elif blocker:
                            with self.assertRaises(BattleStopped):
                                battle._wait_round("Start", "Returned")
                            self.assertIs(close.call_args.args[0].image, result)
                        else:
                            count, frame = battle._wait_round("Start", "Returned")
                            self.assertEqual(count, 1)
                            self.assertIs(frame.image, result)
                    self.assertFalse(any(c.args[1] is flicker and c.args[0].startswith("OCR_")
                                         for c in self.context.run_recognition.call_args_list))

    def test_rift_stamina_abort_returns_home_after_black_transition(self):
        session = RiftSession(self.context)
        battle = RiftRepeatedBattle(session, BattleOptions(1, "none", True))
        self.image = {"OCR_BattleStaminaPopup": True, "OCR_BattlePopupCancel": True}
        black = np.zeros((64, 64, 3), dtype=np.uint8)
        self.context.run_recognition.side_effect = (
            lambda node, image, override=None: None if image is black else self.recognize(node, image, override)
        )
        self.transitions[(5, 5)] = (black, True)
        with self.assertRaisesRegex(BattleStopped, "光谱核心不足"):
            battle._wait_round("Start", "Returned")
        started = self.now
        self.controller.post_screencap.return_value.wait.return_value.get.side_effect = (
            lambda: black if self.now - started < 12 else self.image
        )
        self.image = {"OCR_RiftLobby": True}

        def back(key):
            self.assertGreaterEqual(self.now - started, 12)
            self.image = {"HomeFlag": True}
            return self.controller.post_click.return_value

        self.controller.post_click_key.side_effect = back
        self.assertTrue(session.return_home())
        self.controller.post_click_key.assert_called_once()
        self.probe.assert_not_called()

    def test_two_missing_pause_frames_only_probe_settlement_buttons(self):
        pause = {"Find_BattlePauseIcon": True}
        first, second = {}, {}
        result = {"OCR_BattleGoLobby": True}
        scenes = iter((pause, first, second, pause, first, result))
        self.controller.post_screencap.return_value.wait.return_value.get.side_effect = lambda: next(scenes)
        battle = RepeatedBattle(self.ui, BattleOptions(1, "none", True))
        self.assertEqual(battle._wait_round("Start", "Returned")[0], 1)
        checks = self.context.run_recognition.call_args_list
        self.assertEqual([c.args[0] for c in checks if c.args[1] is second and c.args[0].startswith("OCR_")],
                         ["OCR_BattleGoLobby", "OCR_BattleRetry"])
        self.controller.post_click.assert_not_called()

    def test_full_bag_exit_waits_through_unknown_menu_and_cancels_game_exit(self):
        for session_type in (AltarSession, RiftSession):
            with self.subTest(session=session_type.__name__):
                session = session_type(self.context)
                self.image = {"OCR_BattleBagFull": True, "OCR_BattleBagDismiss": True}
                menu = {}
                self.transitions[(5, 5)] = (menu, True)
                exit_popup = {"HomeFlag": True, "OCR_ExitGamePrompt": True,
                              "Find_ExitGameCancel": (10, 0, 10, 10)}
                self.transitions[(15, 5)] = ({"HomeFlag": True}, True)
                started = self.now

                def back(key):
                    self.assertIs(self.image, menu)
                    self.assertGreaterEqual(self.now - started, 1.2)
                    self.image = exit_popup
                    return self.controller.post_click.return_value

                self.controller.post_click_key.reset_mock()
                self.controller.post_click_key.side_effect = back
                self.assertTrue(session.return_home())
                self.controller.post_click.assert_called_with(15, 5)
                self.controller.post_click_key.assert_called_once()
                self.assertLess(self.now - started, 5)
                self.probe.assert_not_called()

    def test_loading_checks_first_frame_then_limits_popup_scan_until_hud(self):
        for session_type in (BattleSession, AltarSession, RiftSession, SideStorySession):
            for blocker in ("OCR_BattleStaminaPopup", "OCR_BattleBagFull"):
                with self.subTest(session=session_type.__name__, blocker=blocker):
                    self.check_loading_popup(session_type, blocker)

    def check_loading_popup(self, session_type, blocker):
        session = session_type(self.context)
        session.pending = PendingOperation("开战", target="Start", evidence={"发送成功": True})
        started = self.now
        scans = []

        def observe(node, image, override=None):
            if node == blocker and override is None:
                scans.append(self.now - started)
            return self.recognize(node, image, override)

        self.context.run_recognition.side_effect = observe
        self.controller.post_screencap.return_value.wait.return_value.get.side_effect = (
            lambda: {blocker: True} if self.now - started >= 3.6 else {}
        )
        runner = RiftRepeatedBattle if session_type is RiftSession else RepeatedBattle
        battle = runner(session, BattleOptions(1, "none", True))
        with patch.object(battle, "_close_round_popup", return_value=True), self.assertRaises(BattleStopped):
            battle._wait_round("Start", "Returned")
        self.assertEqual(scans[0], 0)
        self.assertTrue(all(b - a >= 1.5 for a, b in zip(scans, scans[1:])))
        self.assertLessEqual(scans[-1] - 3.6, 2)
        self.controller.post_click.assert_not_called()

    def test_rift_waits_for_home_after_last_back(self):
        session = RiftSession(self.context)
        started = self.now
        self.controller.post_screencap.return_value.wait.return_value.get.side_effect = (
            lambda: {"HomeFlag": True} if self.now - started >= 15 else {"OCR_RiftLobby": True}
        )
        self.assertTrue(session.return_home())
        self.assertEqual(self.controller.post_click_key.call_count, 7)

    def test_rift_last_menu_fades_across_navigation_deadline(self):
        session = RiftSession(self.context)
        started = self.now
        menu = {"Find_CommonBackArrow": True, "OCR_RiftExitMenuTitle": True}
        fade = np.zeros((100, 100, 3), dtype=np.uint8)
        fade[0:2, 0:2] = 64

        def capture():
            if self.now - started < 29:
                return fade
            if not self.controller.post_click_key.called:
                return menu
            return fade if self.now - started < 33 else {"HomeFlag": True}

        self.controller.post_screencap.return_value.wait.return_value.get.side_effect = capture
        self.assertTrue(session.return_home())
        self.controller.post_click_key.assert_called_once()
        checks = self.context.run_recognition.call_args_list
        self.assertFalse(any(c.args[1] is fade for c in checks))
        self.assertFalse(any(c.args[0] == "OCR_BattleResultTitle" for c in checks))

    def test_side_story_battle_return_reverifies_only_home_page_and_exit_prompt(self):
        session = SideStorySession(self.context)
        page = {"Find_CommonBackArrow": True}
        exit_popup = {
            "HomeFlag": True, "OCR_ExitGamePrompt": True,
            "Find_ExitGameCancel": (10, 0, 10, 10), "Find_ExitGameConfirm": (30, 0, 10, 10),
        }
        frames = iter((page, exit_popup, exit_popup, {"HomeFlag": True}))
        self.transitions[(15, 5)] = ({"HomeFlag": True}, True)
        self.controller.post_screencap.return_value.wait.return_value.get.side_effect = lambda: next(frames)

        def recognize(node, image, override=None):
            if image is page and node == "OCR_ExitGamePrompt":
                self.advance(0.9)
            return self.recognize(node, image, override)

        self.context.run_recognition.side_effect = recognize
        with patch.object(session, "_exit_dialog", wraps=session._exit_dialog) as dialogs:
            self.assertTrue(session.return_home())
        dialogs.assert_not_called()
        self.controller.post_click_key.assert_not_called()
        self.controller.post_click.assert_called_once_with(15, 5)

    def test_side_story_battle_return_scans_dialogs_after_back_stalls(self):
        session = SideStorySession(self.context)
        self.image = {"Find_CommonBackArrow": True, "OCR_BattleBagFull": True, "OCR_BattleBagDismiss": True}
        self.transitions[(5, 5)] = ({"HomeFlag": True}, True)
        self.controller.post_click_key.return_value = self.controller.post_click.return_value
        with patch.object(session, "_exit_dialog", wraps=session._exit_dialog) as dialogs:
            self.assertTrue(session.return_home())
        dialogs.assert_called_once()
        self.controller.post_click_key.assert_called_once()
        self.controller.post_click.assert_called_once_with(5, 5)

    def test_side_story_battle_launch_prioritizes_templates_and_throttles_ocr(self):
        session = SideStorySession(self.context)
        session.launch_pending = True
        session.pending = PendingOperation("开战", target="OCR_SideStoryStart")
        session.next_launch_probe = self.now + 0.6
        session.launch_deadline = self.now + 45
        self.image = {}
        session.frame("OCR_BattleStaminaPopup")
        nodes = [c.args[0] for c in self.context.run_recognition.call_args_list]
        self.assertIn("Find_BattlePauseIcon", nodes)
        self.assertIn("Find_BattleFieldIcon", nodes)
        self.assertNotIn("OCR_SideStorySkipPrompt", nodes)
        self.assertNotIn("OCR_SideStoryBattleControls", nodes)
        self.advance(0.7)
        session.frame()
        nodes = [c.args[0] for c in self.context.run_recognition.call_args_list]
        self.assertIn("OCR_SideStorySkipPrompt", nodes)
        self.assertIn("OCR_SideStoryBattleControls", nodes)
        self.context.run_recognition.reset_mock()
        self.image = {"Find_BattleFieldIcon": True}
        session.frame("OCR_BattleStaminaPopup")
        self.assertFalse(session.launch_pending)
        self.assertIsNotNone(session.pending)
        nodes = [c.args[0] for c in self.context.run_recognition.call_args_list]
        self.assertNotIn("OCR_SideStorySkipPrompt", nodes)
        self.assertNotIn("OCR_SideStoryBattleControls", nodes)

    def test_blockers_and_disconnect_over_visible_field(self):
        for session_type, runner in ((BattleSession, RepeatedBattle), (RiftSession, RiftRepeatedBattle)):
            for blocker in ("OCR_BattleStaminaPopup", "OCR_BattleBagFull", "OCR_BattleNetworkPopup"):
                with self.subTest(session=session_type.__name__, blocker=blocker):
                    session = session_type(self.context)
                    battle = runner(session, BattleOptions(1, "none", True))
                    started = self.now
                    first_seen = None

                    def capture():
                        scene = {"Find_BattleFieldIcon": True}
                        if self.now - started >= 1:
                            scene[blocker] = True
                        return scene

                    def observe(node, image, override=None):
                        nonlocal first_seen
                        if node == blocker and node in image and first_seen is None:
                            first_seen = self.now
                        return self.recognize(node, image, override)

                    self.controller.post_screencap.return_value.wait.return_value.get.side_effect = capture
                    self.context.run_recognition.side_effect = observe
                    self.probe.reset_mock()
                    self.probe.return_value = RecoveryStatus.FAILED
                    with patch.object(battle, "_close_round_popup", return_value=True) as close:
                        if blocker == "OCR_BattleNetworkPopup":
                            with self.assertRaisesRegex(BattleError, "网络恢复失败"):
                                battle._wait_round("Start", "Returned")
                            self.probe.assert_called_once()
                            close.assert_not_called()
                        else:
                            with self.assertRaises(BattleStopped):
                                battle._wait_round("Start", "Returned")
                            close.assert_called_once()
                            self.probe.assert_not_called()
                    self.assertIsNotNone(first_seen)
                    self.assertLessEqual(first_seen - started - 1, 5.0)
                    self.controller.post_click.assert_not_called()

    def test_lingering_reward_prompt_is_not_clicked_on_transition_frames(self):
        battle = RepeatedBattle(self.ui, BattleOptions(1, "none", True))
        button = "OCR_BattleResultConfirm"
        title = "OCR_BattleResultTitle"
        self.image = {button: True, title: True, "Find_BattleRewardConfirm": True}
        self.transitions[(5, 5)] = self.image, True
        clicks = {}
        self.assertTrue(battle._click_round_prompt(self.ui.frame(title), button, clicks, scene=title))
        for probe in (button, "Find_BattleRewardConfirm", button):
            self.advance(0.4)
            self.assertFalse(battle._click_round_prompt(self.ui.frame(title), probe, clicks, scene=title))
        self.controller.post_click.assert_called_once_with(5, 5)

    def test_rift_raw_retry_does_not_confirm_settlement(self):
        session = RiftSession(self.context)
        self.image = {"OCR_BattleRetry": True}
        frame = session.frame()
        self.assertTrue(session.recognize("OCR_RiftRetryButton", frame))
        self.assertIsNone(session.recognize("OCR_BattleRetry", frame))
        self.controller.post_click.assert_not_called()

    def test_stop_during_stable_poll(self):
        for session_type, runner in ((BattleSession, RepeatedBattle), (RiftSession, RiftRepeatedBattle)):
            with self.subTest(session=session_type.__name__):
                self.context.tasker.stopping = False
                self.image = {"Find_BattleFieldIcon": True}
                def stop(seconds):
                    self.context.tasker.stopping = True
                    self.advance(seconds)
                with patch("agent.domains.battle.session.time.sleep", side_effect=stop):
                    with self.assertRaisesRegex(BattleError, "任务已停止"):
                        runner(session_type(self.context), BattleOptions(1, "none", True))._wait_round("Start", "Returned")
                self.controller.post_click.assert_not_called()


del _Fixture
