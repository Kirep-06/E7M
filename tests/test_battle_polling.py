import unittest
from pathlib import Path
from unittest.mock import patch

import jsonc

from test_weak_net_batch3a import BattleWeakNetworkTests as _Fixture

from altar_action import AltarSession
from battle_common import BattleError, BattleOptions, BattleSession, BattleStopped, RepeatedBattle
from weak_net import RecoveryStatus
from rift_action import RiftRepeatedBattle, RiftSession
from side_story_action import SideStorySession


PIPELINE = Path(__file__).resolve().parents[1] / "assets/resource/pipeline"
BATTLE_RESOURCES = ("common_battle", "hunt", "altar", "rift", "side_story")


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

    def test_ocr_budget_across_round(self):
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
                runner = RiftRepeatedBattle if isinstance(session, RiftSession) else RepeatedBattle
                started = self.now
                ocr_calls = 0

                def capture():
                    elapsed = self.now - started
                    if elapsed >= 32:
                        return {"OCR_BattleGoLobby": True, "OCR_BattleResultTitle": True}
                    if any(t <= elapsed < t + 5 for t in (4, 13, 22)):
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
                self.assertLessEqual(self.now - started - 32, 1.2)
                self.assertLess(ocr_calls, baseline * 0.30)
                self.probe.assert_not_called()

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
        self.image = {button: True, title: True}
        self.transitions[(5, 5)] = self.image, True
        clicks = {}
        self.assertTrue(battle._click_round_prompt(self.ui.frame(title), button, clicks, scene=title))
        for _ in range(3):
            self.advance(0.4)
            self.assertFalse(battle._click_round_prompt(self.ui.frame(title), button, clicks, scene=title))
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
                with patch("battle_common.time.sleep", side_effect=stop):
                    with self.assertRaisesRegex(BattleError, "任务已停止"):
                        runner(session_type(self.context), BattleOptions(1, "none", True))._wait_round("Start", "Returned")
                self.controller.post_click.assert_not_called()


del _Fixture
