from itertools import cycle
import re
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import cv2
import jsonc
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from agent.core import network_recovery as net
from agent.actions.abyss_action import AbyssAutoRunner
from agent.actions.auto_story_action import AutoStoryRunner
from agent.core.agent_common import _ControllerActionFailed, safe_return_home
from agent.core.weak_net import (ActionOutcome, FrameBlocked, FrameSession, NetBudget, RecoveryResult,
                      RecoveryStatus as Status, Session)
from agent.domains.secret_shop.config import _BUY_CONFIRM, _REFRESH, _Run
from agent.domains.secret_shop.runner import SecretShopRunner


class BannerRecoveryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with (ROOT / "assets/resource/pipeline/common_network.json").open(encoding="utf8") as source:
            cls.rules = jsonc.load(source)

    def setUp(self):
        self.now = 0.0
        self.clean = np.zeros((1080, 1920, 3), np.uint8)
        self.blue = self.clean.copy()
        blue = cv2.cvtColor(np.uint8([[[107, 195, 50]]]), cv2.COLOR_HSV2BGR)[0, 0]
        self.blue[600:750, :300] = self.blue[600:750, 1620:] = blue
        self.image = self.clean
        self.context = Mock()
        self.context.tasker.stopping = False
        self.context.get_node_data.side_effect = self.rules.get
        self.context.run_recognition.side_effect = self.recognize
        self.controller = self.context.tasker.controller
        self.controller.post_screencap.return_value.wait.return_value.get.side_effect = lambda: self.image
        self.screen = FrameSession(self.context, RuntimeError, clock=lambda: self.now)
        self.screen.expected_node = _REFRESH
        self.banner_text = True
        pause = patch.object(net.time, "sleep", side_effect=self.advance)
        pause.start()
        self.addCleanup(pause.stop)

    def advance(self, delay):
        self.now += delay

    def recognize(self, node, image, *args):
        matched = (node == "OCR_NetReconnectBanner" and self.banner_text
                   or node == _REFRESH and image is self.clean)
        return SimpleNamespace(hit=matched, box=(10, 20, 12, 10) if matched else None)

    def episode(self, image, **kwargs):
        return net.recover_episode(self.context, image, detector=self.screen.net.detector,
                                   expected_node=_REFRESH, clock=self.screen.clock, **kwargs)

    def relogin(self):
        return self.episode(self.image, retry_kind="title")

    def test_banner_probes_delayed_retry_and_ignores_old_frames_after_click(self):
        button_checks = []
        clicks = []

        def capture():
            if self.now == 2:
                return self.clean.copy()
            return self.blue.copy() if self.now < 4 else self.clean

        self.controller.post_screencap.return_value.wait.return_value.get.side_effect = capture

        def recognize(node, image, *args):
            if node == "OCR_NetBannerRetryBtn" and self.now < 4:
                button_checks.append(self.now)
                self.assertEqual(image.shape, (220, 640, 3))
                return SimpleNamespace(hit=self.now >= 1.5, box=(10, 20, 12, 10))
            return self.recognize(node, image)

        def click(*point):
            clicks.append((self.now, point))
            return Mock(wait=Mock(return_value=SimpleNamespace(succeeded=False)))

        self.context.run_recognition.side_effect = recognize
        self.controller.post_click.side_effect = click
        self.assertEqual(self.episode(self.blue).status, Status.RECOVERED_IN_PLACE)
        self.assertEqual(clicks, [(1.5, (656, 605))])
        self.assertEqual(button_checks, [0, 0.5, 1, 1.5])
        self.assertLess(self.now, 5)

    def test_title_login_recovers_banner_and_waits_for_two_clean_home_frames(self):
        title = {"Find_StartupLobbyUncovered", "OCR_NetTitleTapToStart"}
        home = {"HomeFlag"}
        after_tap = [self.blue, self.blue, self.blue.copy(), home, home]
        capture = self.controller.post_screencap.return_value.wait.return_value.get
        capture.side_effect = after_tap

        def recognize(node, image, *args):
            if isinstance(image, set):
                hit = node in image
            else:
                hit = node == "OCR_NetReconnectBanner" or (
                    node == "OCR_NetBannerRetryBtn" and self.now >= 1)
            return SimpleNamespace(hit=hit, box=(10, 20, 12, 10) if hit else None)

        self.context.run_recognition.side_effect = recognize
        result = self.episode(title, retry_kind="title")
        self.assertEqual((result.status, result.kind, result.verified), (Status.RETURNED_HOME, "title", True))
        self.assertEqual([call.args for call in self.controller.post_click.call_args_list], [(960, 540), (656, 605)])
        self.assertEqual(capture.call_count, len(after_tap))

    def test_task_budget_and_frame_permissions_are_shared_across_entry_points(self):
        task = SimpleNamespace(task_id=21, node_id_list=[], entry="StartUp")
        self.context.get_task_job.return_value.job_id = task.task_id
        self.addCleanup(net._task_guards.pop, task.task_id, None)
        args = SimpleNamespace(task_detail=task, node_name="NetWaitBanner")
        screen = FrameSession(self.context, RuntimeError, clock=lambda: self.now)
        frame = screen.capture()
        guard = screen.net
        self.controller.post_screencap.return_value.wait.return_value.get.side_effect = (
            lambda: self.blue if self.now < 1 else self.clean)
        with patch.object(net.time, "monotonic", side_effect=lambda: self.now):
            self.assertTrue(net.NetWaitRecover().run(self.context, args))
            self.assertFalse(screen.is_current(frame))
            self.assertIs(screen.dispatch_box(frame, (0, 0, 2, 2)), ActionOutcome.DEFERRED)
            result = RecoveryResult(Status.RETURNED_HOME, True, "title", 1)
            with patch.object(net, "recover_episode", return_value=result) as recover:
                self.assertTrue(net.NetReloginToHome().run(self.context, args))
                self.assertIs(recover.call_args.kwargs["guard"], guard)
        self.assertIs(FrameSession(self.context, RuntimeError).net, guard)
        self.assertEqual((guard.recovery_seq, guard.budget.relogin_seq, guard.budget.unproductive), (2, 1, 2))
        guard.budget.failures = 3
        self.assertFalse(safe_return_home(self.context))
        self.controller.post_click_key.assert_not_called()

    def test_safe_home_waits_out_banner_before_using_lobby_or_back(self):
        self.controller.post_screencap.return_value.wait.return_value.get.side_effect = (
            lambda: self.blue if self.now < 2 else self.clean)
        self.context.run_recognition.side_effect = lambda node, image, *args: SimpleNamespace(
            hit=node == "OCR_NetReconnectBanner" or (node == "HomeFlag" and image is self.clean),
            box=None,
        )
        self.assertFalse(safe_return_home(self.context, max_steps=0, net=self.screen.net))
        self.assertTrue(safe_return_home(self.context, net=self.screen.net))
        self.assertEqual(self.screen.net.recovery_seq, 1)
        self.controller.post_click_key.assert_not_called()
        self.controller.post_click.assert_not_called()

    def test_banner_clearing_during_observation_only_still_invalidates_old_frames(self):
        before = self.screen.capture()
        self.image = self.blue
        self.assertTrue(self.screen.capture().blocked)
        self.image = self.clean
        after = self.screen.capture()
        self.assertNotEqual(before.input_epoch, after.input_epoch)
        self.assertIs(self.screen.dispatch_box(before, (0, 0, 2, 2)), ActionOutcome.DEFERRED)
        self.assertIs(self.screen.dispatch_box(after, (10, 20, 2, 2)), ActionOutcome.DISPATCHED)
        self.controller.post_click.assert_called_once_with(11, 21)

    def test_jump_back_restarts_arena_navigation_only_after_confirmed_home(self):
        task = SimpleNamespace(task_id=22, node_id_list=[1, 2], entry="ArenaDaily")
        self.addCleanup(net._task_guards.pop, task.task_id, None)
        args = SimpleNamespace(task_detail=task, node_name="NetWaitBanner")
        self.context.tasker.get_node_detail.side_effect = lambda node_id: SimpleNamespace(
            name="ClickArenaIcon" if node_id == 1 else "NetWaitBanner", completed=node_id == 1,
        )
        self.context.get_node_data.return_value = {
            "next": [{"name": "ClickNormalArena"}, {"name": "NetWaitBanner", "jump_back": True}],
        }
        self.context.get_node_data.side_effect = None
        for status in (Status.RECOVERED_IN_PLACE, Status.RETURNED_HOME):
            result = RecoveryResult(status, True, "banner", 1)
            with patch.object(net, "recover_episode", return_value=result):
                self.assertTrue(net.NetWaitRecover().run(self.context, args))
            if status is Status.RECOVERED_IN_PLACE:
                self.context.override_next.assert_not_called()
        self.context.override_next.assert_called_once_with(
            "ClickArenaIcon", ["CheckArenaHome", "ClickNormalArena", "[JumpBack]NetWaitBanner"],
        )

    def test_title_transition_uses_the_existing_recovery_deadline(self):
        title = {"OCR_NetTitleScreen"}
        capture = self.controller.post_screencap.return_value.wait.return_value.get
        capture.side_effect = lambda: self.blue if self.now < 2 else title
        self.context.run_recognition.side_effect = lambda node, image, *args: SimpleNamespace(
            hit=node in image if isinstance(image, set) else node == "OCR_NetReconnectBanner",
            box=None,
        )
        result = self.episode(self.blue, hard_deadline=4)
        self.assertEqual((result.status, result.kind, result.elapsed), (Status.FAILED, "title", 4))
        self.controller.post_click.assert_not_called()

    def test_abyss_and_story_never_process_banner_as_a_business_frame(self):
        cases = (
            (AbyssAutoRunner, "_step_nav", "Find_AbyssBattleStart"),
            (AutoStoryRunner, "_step_stage_select", "OCR_AutoStoryEpisodeHeader"),
        )
        for runner_type, step, anchor in cases:
            with self.subTest(runner=runner_type):
                self.now = 0
                self.controller.post_screencap.return_value.wait.return_value.get.side_effect = (
                    lambda: self.blue if self.now < 1 else self.clean)
                self.context.run_recognition.side_effect = lambda node, image, *args: SimpleNamespace(
                    hit=node == "OCR_NetReconnectBanner" or (node == anchor and image is self.clean),
                    box=None,
                )
                runner = runner_type(self.context, clock=lambda: self.now, sleep=self.advance)
                with patch.object(runner, step, return_value=True) as business:
                    self.assertTrue(runner.run())
                self.assertEqual(runner.screen.net.recovery_seq, 1)
                self.assertLess(self.now, 2)
                business.assert_called_once()
                self.assertIs(business.call_args.args[0], self.clean)

    def test_network_wait_banner_clicks_retry_as_soon_as_it_appears(self):
        task = SimpleNamespace(task_id=20, node_id_list=[])
        args = SimpleNamespace(task_detail=task, node_name="NetWaitBanner")
        self.addCleanup(net._task_guards.pop, task.task_id, None)
        for appears_at in (0.0, 0.5):
            with self.subTest(appears_at=appears_at):
                net._task_guards.pop(task.task_id, None)
                self.now, self.image = 0.0, self.blue
                self.controller.post_click.reset_mock()
                self.context.run_recognition.reset_mock()

                def recognize(node, image, *args):
                    if node == "OCR_NetBannerRetryBtn" and self.image is self.blue and self.now >= appears_at:
                        return SimpleNamespace(hit=True, box=(10, 20, 12, 10))
                    if node == "HomeFlag" and image is self.clean:
                        return SimpleNamespace(hit=True)
                    return self.recognize(node, image, *args)

                def retry(x, y):
                    self.assertEqual(self.now, appears_at)
                    self.image = self.clean
                    return Mock(wait=Mock(return_value=SimpleNamespace(succeeded=True)))

                self.context.run_recognition.side_effect = recognize
                self.controller.post_click.side_effect = retry
                with patch.object(net.time, "monotonic", side_effect=lambda: self.now):
                    self.assertTrue(net.NetWaitRecover().run(self.context, args))
                self.controller.post_click.assert_called_once_with(656, 605)
                checks = [c.args[0] for c in self.context.run_recognition.call_args_list]
                self.assertEqual(checks.count("OCR_ExitGamePrompt"), 2)
                self.assertNotIn("OCR_NetReconnectBanner", checks)

    def test_spinning_banner_does_not_click_background_confirmation(self):
        self.image = self.blue
        retry_params = self.rules["OCR_NetBannerRetryBtn"]["recognition"]["param"]
        self.assertEqual(retry_params["roi"], [640, 580, 640, 220])
        for label in ("点击重试", "重新连接", "重试"):
            self.assertTrue(any(re.search(pattern, label) for pattern in retry_params["expected"]))

        for label in ("确认", "确定", "关闭", "点击关闭"):
            with self.subTest(label=label):
                self.now = 0.0

                def recognize(node, image, *args):
                    if node in ("OCR_NetBannerRetryBtn", "OCR_NetPopupActionBtn"):
                        patterns = self.rules[node]["recognition"]["param"]["expected"]
                        if any(re.search(pattern, label) for pattern in patterns):
                            return SimpleNamespace(hit=True, box=(10, 20, 12, 10))
                    return None

                self.context.run_recognition.side_effect = recognize
                self.assertIs(self.episode(self.blue, blocked=True).status, Status.FAILED)
                self.controller.post_click.assert_not_called()

    def test_network_banner_retry_respects_exit_prompt_and_clicks_once(self):
        self.image = self.blue
        for exit_prompt, clicks in ((True, 0), (False, 1)):
            with self.subTest(exit_prompt=exit_prompt):
                self.now = 0.0
                self.controller.post_click.reset_mock()

                def recognize(node, image, *args):
                    hit = node == "OCR_NetBannerRetryBtn" or (exit_prompt and node == "OCR_ExitGamePrompt")
                    return SimpleNamespace(hit=hit, box=(10, 20, 12, 10) if hit else None)

                self.context.run_recognition.side_effect = recognize
                result = self.episode(self.blue, blocked=True)
                self.assertIs(result.status, Status.FAILED)
                self.assertEqual(self.controller.post_click.call_count, clicks)
                self.assertLessEqual(result.elapsed, 15)

    def test_relogin_clicks_retry_after_banner_enters_passive_wait(self):
        self.image = self.blue

        def recognize(node, image, *args):
            if node == "OCR_NetBannerRetryBtn" and self.now >= 0.5:
                return SimpleNamespace(hit=True, box=(10, 20, 12, 10))
            if node == "HomeFlag" and image is self.clean:
                return SimpleNamespace(hit=True)
            return self.recognize(node, image, *args)

        def retry(x, y):
            self.assertEqual(self.now, 0.5)
            self.image = self.clean
            return Mock(wait=Mock(return_value=SimpleNamespace(succeeded=True)))

        self.context.run_recognition.side_effect = recognize
        self.controller.post_click.side_effect = retry
        with patch.object(net.time, "monotonic", side_effect=lambda: self.now):
            self.assertTrue(self.relogin().verified)
        self.controller.post_click.assert_called_once_with(656, 605)
        checks = [c.args[0] for c in self.context.run_recognition.call_args_list]
        self.assertEqual(checks.count("OCR_NetReconnectBanner"), 1)
        self.assertEqual(checks.count("OCR_ExitGamePrompt"), 2)

    def test_relogin_banner_retry_respects_exit_prompt_and_clicks_once(self):
        for exit_prompt, retry_times in ((True, []), (False, [0.0])):
            with self.subTest(exit_prompt=exit_prompt):
                self.now, self.image = 0.0, self.blue
                clicks = []

                def recognize(node, image, *args):
                    hit = (node == "OCR_NetBannerRetryBtn"
                           or (exit_prompt and node == "OCR_ExitGamePrompt" and self.now < 2)
                           or (node == "HomeFlag" and image is self.clean))
                    if hit:
                        return SimpleNamespace(hit=True, box=(10, 20, 12, 10))
                    return self.recognize(node, image, *args)

                def retry(x, y):
                    clicks.append(self.now)
                    return self.controller.post_click.return_value

                self.context.run_recognition.side_effect = recognize
                self.controller.post_screencap.return_value.wait.return_value.get.side_effect = (
                    lambda: self.blue if self.now < 2.0 else self.clean
                )
                self.controller.post_click.side_effect = retry
                with patch.object(net.time, "monotonic", side_effect=lambda: self.now):
                    self.assertTrue(self.relogin().verified)
                self.assertEqual(clicks, retry_times)

    def test_network_banner_stop_during_exit_check_prevents_retry(self):
        self.image = self.blue

        def recognize(node, image, *args):
            if node == "OCR_ExitGamePrompt":
                self.context.tasker.stopping = True
                return None
            if node == "OCR_NetBannerRetryBtn":
                return SimpleNamespace(hit=True, box=(10, 20, 12, 10))
            return self.recognize(node, image, *args)

        self.context.run_recognition.side_effect = recognize
        for relogin in (False, True):
            with self.subTest(relogin=relogin):
                self.context.tasker.stopping = False
                with patch.object(net.time, "monotonic", side_effect=lambda: self.now):
                    if relogin:
                        self.assertFalse(self.relogin().verified)
                    else:
                        self.assertIs(self.episode(self.blue, blocked=True).status, Status.STOPPED)
                self.assertTrue(self.context.tasker.stopping)
                self.controller.post_click.assert_not_called()

    def test_navigation_recovers_seventh_banner_and_eleventh_popup(self):
        task = SimpleNamespace(task_id=17, node_id_list=[])
        args = SimpleNamespace(task_detail=task, node_name="NetWaitBanner")
        lifecycle = net.NavigationRecoveryLifecycle()
        self.addCleanup(lifecycle.on_tasker_task, self.context.tasker, net.NotificationType.Succeeded, task)
        popup = object()
        self.context.tasker.get_node_detail.side_effect = lambda node_id: SimpleNamespace(
            name=args.node_name if node_id % 2 else "WaitHomeQuick", completed=True,
        )

        def recognize(node, image, *args):
            hit = (image is self.clean and node == "HomeFlag" or image is popup and
                   node in ("OCR_NetNavigationButton", "OCR_NetSystemConfirmBtn", "OCR_NetSystemErrorPopup"))
            box = (900, 640, 120, 40) if hit else None
            text = "确认" if node in ("OCR_NetNavigationButton", "OCR_NetSystemConfirmBtn") else ""
            item = SimpleNamespace(box=box, text=text) if hit else None
            return SimpleNamespace(hit=hit, box=box, best_result=item, filtered_results=[item] if hit else [])

        self.context.run_recognition.side_effect = recognize
        job = self.controller.post_screencap.return_value.wait.return_value
        with patch.object(net.time, "monotonic", side_effect=lambda: self.now):
            for n in range(18):
                task.node_id_list.extend([2 * n, 2 * n + 1])
                if n < 7:
                    job.get.side_effect = [self.clean, self.clean]
                else:
                    args.node_name = "NetHandlePopup"
                    job.get.side_effect = [popup, self.clean, self.clean]
                self.assertTrue(net.NetWaitRecover().run(self.context, args), n)
                self.assertEqual(net._task_guards[17].budget.recovery_seq, n + 1)
            self.assertEqual(self.controller.post_click.call_count, 11)
            lifecycle.on_tasker_task(self.context.tasker, net.NotificationType.Succeeded, task)
            self.assertNotIn(17, net._task_guards)
            task.task_id = 18
            args.node_name = "NetWaitBanner"
            task.node_id_list = [1]
            job.get.side_effect = [self.clean, self.clean]
            self.assertTrue(net.NetWaitRecover().run(self.context, args))
            self.assertEqual(net._task_guards[18].budget.recovery_seq, 1)

    def test_consecutive_jump_backs_without_navigation_exhaust_budget(self):
        task = SimpleNamespace(task_id=19, node_id_list=[])
        args = SimpleNamespace(task_detail=task, node_name="NetWaitBanner")
        self.addCleanup(net._task_guards.pop, 19, None)
        result = RecoveryResult(Status.RECOVERED_IN_PLACE, False, "banner", 6)
        with patch.object(net, "recover_episode", return_value=result):
            for index in range(6):
                task.node_id_list.append(index)
                self.assertEqual(net.NetWaitRecover().run(self.context, args), index < 5)
        self.assertTrue(net._task_guards[19].budget.exhausted)

    def test_zero_inputs_on_original_and_recaptured_blocked_frames(self):
        fresh = self.screen.capture()
        self.context.run_recognition.assert_not_called()
        self.image = self.blue
        self.now = 1
        verify = Mock()
        self.assertIs(self.screen.dispatch_box(fresh, (0, 0, 1, 1), reverify=verify), ActionOutcome.DEFERRED)
        verify.assert_not_called()
        frame = self.screen.capture()
        self.assertTrue(frame.blocked)
        for send in (lambda: self.screen.click_at(frame, 1, 1),
                     lambda: self.screen.swipe(frame, 1, 1, 2, 2, 10),
                     lambda: self.screen.key(frame, "post_click_key", 4),
                     lambda: self.screen._dispatch(frame, "post_click", 1, 1)):
            with self.assertRaises(FrameBlocked):
                send()
        self.assertIs(self.screen.dispatch_node(frame, "node"), ActionOutcome.DEFERRED)
        self.assertIs(self.screen.dispatch_key(frame, "post_click_key", 4), ActionOutcome.DEFERRED)
        self.assertIs(self.screen.dispatch_box(frame, (0, 0, 2, 2), refresh=True), ActionOutcome.DEFERRED)
        self.controller.post_click.assert_not_called()
        self.controller.post_swipe.assert_not_called()
        self.controller.post_click_key.assert_not_called()

    def test_blocked_input_uses_session_error_and_failed_capture_does_not_latch(self):
        screen = FrameSession(self.context, _ControllerActionFailed, clock=lambda: self.now)
        self.image = self.blue
        with self.assertRaises(_ControllerActionFailed) as caught:
            screen.click_at(screen.capture(), 1, 1)
        self.assertIsInstance(caught.exception, FrameBlocked)
        plain = Session(self.context, clock=lambda: self.now)
        self.image = self.clean
        frame = plain.capture()
        plain.net.classify(self.context, None)
        self.assertTrue(plain.net.budget.last_blocked)
        self.assertTrue(plain.click(frame, 3, 4))
        self.controller.post_click.assert_called_once_with(3, 4)

    def test_blue_negative_cache_expires_on_change_or_time(self):
        self.image, self.banner_text = self.blue, False
        self.assertFalse(self.screen.capture().blocked)
        self.now = 2.9
        clean = next(self.screen.poll_frames(1, 0.1))
        self.screen.click_at(clean, 5, 5)
        self.assertEqual(self.context.run_recognition.call_count, 1)
        self.image = self.blue.copy()
        self.image[:450] = 200
        self.assertFalse(self.screen.capture().blocked)
        self.assertEqual(self.context.run_recognition.call_count, 2)
        self.now += 3
        self.banner_text = True
        self.assertTrue(self.screen.capture().blocked)

    def test_poll_pauses_deadline_invalidates_old_frame_and_resumes_receipt(self):
        self.controller.post_screencap.return_value.wait.return_value.get.side_effect = (
            lambda: self.blue if self.now < 4 else self.clean)
        frames = list(self.screen.poll_frames(1, 0.2))
        self.assertGreaterEqual(len(frames), 4)
        self.assertTrue(all(f.image is self.clean and f.generation == 1 for f in frames))
        checks = [c.args[0] for c in self.context.run_recognition.call_args_list]
        self.assertEqual(checks.count("OCR_NetReconnectBanner"), 1)
        self.assertEqual(self.screen.net.recoveries, 1)
        self.assertFalse(self.screen.is_current(frames[0]))

    def test_home_event_consumed_once(self):
        self.image = self.blue
        self.controller.post_screencap.return_value.wait.return_value.get.side_effect = (
            self.blue, self.clean, self.clean)
        self.context.run_recognition.side_effect = lambda node, img, *args: SimpleNamespace(
            hit=node in ("HomeFlag", "OCR_NetReconnectBanner"), box=None)
        self.assertEqual(list(self.screen.poll_frames(1, 0.1)), [])
        self.assertEqual(list(self.screen.poll_frames(1, 0.1)), [])
        self.assertTrue(self.screen.take_home())
        self.assertFalse(self.screen.take_home())

    def test_banner_to_title_and_body_to_banner(self):
        capture = self.controller.post_screencap.return_value.wait.return_value.get
        title, home = {"OCR_NetTitleScreen"}, {"HomeFlag"}
        capture.side_effect = [title, home, home]
        def recognize(node, image, *args):
            hit = node in image if isinstance(image, set) else node == "OCR_NetReconnectBanner"
            return SimpleNamespace(hit=hit, box=None)
        self.context.run_recognition.side_effect = recognize
        result = self.episode(self.blue)
        self.assertEqual(result.status, Status.RETURNED_HOME)
        self.assertEqual(result.kind, "title")
        self.controller.post_screencap.return_value.wait.return_value.get.side_effect = (
            self.blue, self.blue, self.clean, self.clean)
        self.context.run_recognition.side_effect = self.recognize
        evidence = net._PopupEvidence(self.clean, "ingame", None)
        result = self.episode(self.clean, evidence=evidence)
        self.assertTrue(result.verified)
        self.assertEqual(result.status, Status.RECOVERED_IN_PLACE)
        self.controller.post_click.assert_not_called()

    def test_reappearing_banner_and_failed_captures_are_bounded(self):
        for missing in (False, True):
            self.now = 0
            capture = self.controller.post_screencap.return_value.wait.return_value
            capture.get.side_effect = cycle((self.blue, self.clean, self.blue))
            capture.succeeded = not missing
            result = self.episode(self.blue, blocked=True)
            self.assertEqual(result.status, Status.FAILED)
            self.assertLessEqual(result.elapsed, 22)
        self.context.tasker.stopping = True
        self.assertEqual(self.episode(self.blue).status, Status.STOPPED)

    def test_unverified_releases_input_and_expires_once(self):
        self.context.run_recognition.side_effect = lambda *args: None
        self.image = self.clean
        guard = self.screen.net
        guard.check(self.context, self.blue, blocked=True)
        self.assertAlmostEqual(self.now, 6.5)
        self.assertEqual(guard.budget.verify_by, 12.5)
        self.screen.click_at(self.screen.capture(), 10, 10)
        for self.now in (12.5, 13):
            self.screen.capture()
            self.assertEqual(guard.budget.failures, 1)

    def test_counters_require_clean_progress_and_sequence_never_resets(self):
        budget = NetBudget()
        failed = RecoveryResult(Status.FAILED, False, "banner", 15)
        success = RecoveryResult(Status.RECOVERED_IN_PLACE, True, "popup", 1)
        for index in range(5):
            budget.on_episode(failed, self.now)
            budget.last_blocked = True
            budget.mark_progress()
            self.assertEqual(budget.failures, 1)
            budget.on_episode(success, self.now)
            self.assertFalse(budget.exhausted)
            self.assertEqual(budget.recoveries, index + 1)
        budget.on_episode(success, self.now)
        budget.mark_progress()
        self.assertTrue(budget.exhausted)
        budget.last_blocked = False
        budget.mark_progress()
        self.assertFalse(budget.exhausted)
        self.assertEqual(budget.recoveries, 6)

    def test_guard_retries_three_failures_and_can_stop_during_backoff(self):
        failed = RecoveryResult(Status.FAILED, False, "banner", 15)
        with patch.object(net, "recover_episode", return_value=failed) as recover:
            with self.assertRaisesRegex(net._NetRecoveryFailed, "三次"):
                self.screen.net.check(self.context, self.clean)
            self.assertEqual(recover.call_count, 3)
            self.assertAlmostEqual(self.now, 3)
            guard = net._NetGuard(clock=self.screen.clock)
            def stop(delay):
                self.advance(delay)
                self.context.tasker.stopping = True
            with patch.object(net.time, "sleep", side_effect=stop):
                self.assertEqual(guard.check(self.context, self.clean), Status.STOPPED)
            self.assertLessEqual(self.now, 3.2)
            self.assertEqual(recover.call_count, 4)

    def restart_guard(self, **options):
        self.controller.post_start_app = Mock()
        self.controller.post_stop_app = Mock()
        for method in (self.controller.post_start_app, self.controller.post_stop_app):
            method.return_value.wait.return_value.succeeded = True
        return net._NetGuard(clock=self.screen.clock, **options)

    def test_l2_warm_start_recovers_business_without_replaying_input(self):
        guard = self.restart_guard(restart_backoff=(1,))
        guard.budget.uncertain_actions = 1
        guard.budget.unproductive = 2
        epoch = guard.input_epoch
        failed = RecoveryResult(Status.FAILED, False, "banner", 15)
        with patch.object(net, "recover_episode", return_value=failed) as recover:
            status = guard.check(self.context, self.blue, blocked=True, expected_node=_REFRESH)
        self.assertIs(status, Status.RECOVERED_IN_PLACE)
        self.assertEqual(recover.call_count, 3)
        self.controller.post_start_app.assert_called_once_with("com.stove.epic7.google")
        self.controller.post_stop_app.assert_not_called()
        self.controller.post_click.assert_not_called()
        self.assertFalse(guard.input_allowed(epoch))
        self.assertTrue(guard.input_allowed(guard.input_epoch))
        self.assertEqual((guard.budget.failures, guard.budget.relogin_seq, guard.budget.unproductive,
                          guard.budget.uncertain_actions), (0, 0, 3, 1))

    def test_l2_cold_start_uses_region_package_and_relogs_through_title(self):
        guard = self.restart_guard(restart_backoff=(1,), warm_start_window=6)
        package = "com.zlongame.cn.epicseven.bilibili"
        self.context.get_node_data.side_effect = lambda node: (
            {"action": {"param": {"package": package}}} if node == "LaunchGame" else self.rules.get(node)
        )
        self.image = None
        title = {"OCR_NetTitleScreen", "Find_StartupLobbyUncovered", "OCR_NetTitleTapToStart"}
        announcement = {"CloseAnnouncement"}
        home = {"HomeFlag"}
        commands = []

        def start(pkg):
            commands.append(("start", pkg, self.now))
            if len(commands) == 3:
                self.image = announcement
            return self.controller.post_start_app.return_value

        def stop(pkg):
            commands.append(("stop", pkg, self.now))
            return self.controller.post_stop_app.return_value

        def recognize(node, image, *args):
            matched = node in image
            return SimpleNamespace(hit=matched, box=(10, 20, 12, 10) if matched else None)

        def click(x, y):
            self.image = title if self.image is announcement else home
            return self.controller.post_click.return_value

        self.controller.post_start_app.side_effect = start
        self.controller.post_stop_app.side_effect = stop
        self.controller.post_click.side_effect = click
        self.context.run_recognition.side_effect = recognize
        guard.budget.failures = 3
        guard.budget.uncertain_actions = 1
        self.assertIs(guard.check(self.context), Status.RETURNED_HOME)
        self.assertEqual(commands, [("start", package, 1), ("stop", package, 7), ("start", package, 9)])
        self.assertEqual([call.args for call in self.controller.post_click.call_args_list],
                         [(16, 25), (960, 540)])
        self.assertEqual((guard.recovery_seq, guard.budget.relogin_seq, guard.budget.failures,
                          guard.budget.uncertain_actions), (1, 1, 0, 1))

    def test_l2_warm_home_only_confirms_fresh_frames_and_rejects_nested_check(self):
        guard = self.restart_guard(restart_backoff=(0,))
        guard.budget.failures = 3
        seen = []

        def recognize(node, image, *args):
            if node == "HomeFlag":
                seen.append(image)
            return SimpleNamespace(hit=node == "HomeFlag", box=None)

        def start(pkg):
            with self.assertRaisesRegex(net._NetRecoveryFailed, "正在进行"):
                guard.check(self.context)
            return self.controller.post_start_app.return_value

        self.context.run_recognition.side_effect = recognize
        self.controller.post_start_app.side_effect = start
        self.assertIs(guard.check(self.context, self.blue), Status.RETURNED_HOME)
        self.assertEqual(self.controller.post_screencap.call_count, 2)
        self.assertEqual(len(seen), 3)
        self.assertTrue(all(image is self.clean for image in seen))
        self.controller.post_stop_app.assert_not_called()
        self.assertEqual(guard.budget.relogin_seq, 1)

    def test_l2_stop_during_backoff_or_cold_start_wait(self):
        for in_cold_wait in (False, True):
            with self.subTest(in_cold_wait=in_cold_wait):
                self.now = 0
                self.context.tasker.stopping = False
                guard = self.restart_guard(restart_backoff=(0 if in_cold_wait else 15,), warm_start_window=0)
                guard.budget.failures = 3
                self.image = None

                def stop_after_slice(delay):
                    self.advance(delay)
                    self.context.tasker.stopping = True

                with patch.object(net.time, "sleep", side_effect=stop_after_slice):
                    self.assertIs(guard.check(self.context), Status.STOPPED)
                self.assertEqual(self.now, 0.5)
                self.assertEqual(self.controller.post_start_app.call_count, int(in_cold_wait))
                self.assertEqual(self.controller.post_stop_app.call_count, int(in_cold_wait))
                self.assertFalse(guard._restart_lock.locked())

    def test_l2_controller_failure_is_terminal(self):
        for action, raises in (("start", False), ("stop", True)):
            with self.subTest(action=action):
                guard = self.restart_guard(restart_backoff=(0, 0), warm_start_window=0)
                guard.budget.failures = 3
                self.image = None
                operation = getattr(self.controller, f"post_{action}_app")
                if raises:
                    operation.side_effect = RuntimeError("permission denied")
                else:
                    operation.return_value.wait.return_value.succeeded = False
                for _ in range(2):
                    with self.assertRaisesRegex(net._NetRecoveryFailed, "控制器.*游戏失败"):
                        guard.check(self.context)
                operation.assert_called_once()
                self.assertEqual(self.controller.post_start_app.call_count, 1)

    def test_l2_is_bounded_after_l1_deadline(self):
        guard = self.restart_guard(restart_backoff=(15, 30, 60, 90, 120), warm_start_window=0)
        self.image = None
        starts = []

        def start(pkg):
            starts.append(self.now)
            return self.controller.post_start_app.return_value

        def fail(*args, **kwargs):
            if not starts:
                self.now = kwargs["hard_deadline"]
            return RecoveryResult(Status.FAILED, False, "title", 75)

        self.controller.post_start_app.side_effect = start
        with patch.object(net, "recover_episode", side_effect=fail) as recovery:
            for _ in range(2):
                with self.assertRaisesRegex(net._NetRecoveryFailed, "长时间断网重登失败"):
                    guard.check(self.context, retry_kind="title")
        self.assertEqual(starts, [90, 92, 122, 124, 184, 186, 276, 278, 398, 400])
        self.assertEqual(self.controller.post_stop_app.call_count, 5)
        self.assertEqual(recovery.call_count, 6)

    def test_explicitly_disabled_l2_keeps_l1_failure(self):
        guard = self.restart_guard(restart_enabled=False)
        guard.budget.failures = 3
        with self.assertRaisesRegex(net._NetRecoveryFailed, "三次"):
            guard.check(self.context)
        self.controller.post_start_app.assert_not_called()

    def test_late_dialog_uses_new_frame_after_probe_without_second_entry(self):
        core = SecretShopRunner()
        state = _Run(("covenant",), net=self.screen.net)
        original = self.screen.capture()
        capture = self.controller.post_screencap.return_value.wait.return_value.get
        inspected = []
        probed = []
        def find(frame, node):
            if node == _BUY_CONFIRM:
                inspected.append(frame.seq)
                if self.now >= 8.4:
                    return (100, 100, 20, 20)
            return None
        def probe(*args, **kwargs):
            probed.append(self.screen._frame.seq)
            self.advance(0.6)
            return False
        with patch.object(state.net, "check_or_raise", side_effect=probe), patch.object(
                self.screen, "find_box", side_effect=find), patch.object(core, "_buy_details", return_value=True):
            frame, box, _ = core._dialog(self.screen, state, original, (50, 60), "covenant")
        self.controller.post_click.assert_called_once_with(50, 60)
        self.assertEqual(len(probed), 1)
        self.assertIn(probed[0] + 1, inspected)
        self.assertGreaterEqual(self.now, 8.4)
        self.assertLessEqual(self.now, 10.1)
        core._send_confirm(self.screen, state, frame, box, "圣约书签", "covenant")
        self.assertIsNotNone(state.pending)
        self.assertEqual(self.controller.post_click.call_count, 2)
        self.assertGreater(capture.call_count, len(inspected))

    def test_refresh_receipt_after_banner_charges_once(self):
        state = _Run((), net=self.screen.net, stones=100)
        core = SecretShopRunner()
        shelf_frame = self.screen.capture()
        self.controller.post_screencap.return_value.wait.return_value.get.side_effect = (
            lambda: self.blue if self.now < 12 else self.clean)
        with patch.object(core, "_shop_button", return_value=(10, 10, 20, 20)), patch.object(
                core, "_dialog", return_value=(shelf_frame, (30, 30, 20, 20), False)), patch.object(
                core, "_shop_clear", return_value=True), patch.object(core, "_stones", return_value=97):
            core._refresh(self.screen, state, shelf_frame, shelf_frame)
        self.controller.post_click.assert_called_once_with(40, 40)
        self.assertEqual((state.refreshes, state.stones, state.pending), (1, 97, None))
        self.assertEqual(state.net.budget.unproductive, 0)
        self.assertGreater(self.now, 12)

    def test_negative_probe_backoff_resets_after_progress(self):
        guard = self.screen.net
        checked = []
        def observe(*args, **kwargs):
            checked.append(self.now)
            return RecoveryResult(Status.OK, False, "none", 0)
        with patch.object(net, "recover_episode", side_effect=observe):
            for self.now in (0, 2.49, 2.5, 7.49, 7.5, 17.49, 17.5):
                guard.check(self.context, self.clean)
            guard.mark_progress()
            self.now = 20
            guard.check(self.context, self.clean)
        self.assertEqual(checked, [0, 2.5, 7.5, 17.5, 20])

    def test_unverified_anchor_within_grace_cancels_failure(self):
        budget = self.screen.net.budget
        budget.on_episode(RecoveryResult(Status.RECOVERED_IN_PLACE, False, "banner", 6), 0)
        self.now = 5.9
        self.screen.capture()
        self.now = 12
        self.screen.capture()
        self.assertIsNone(budget.verify_by)
        self.assertEqual((budget.failures, budget.unproductive, budget.recoveries), (0, 0, 1))

    def test_observe_network_uses_merged_button_gate_and_routes_body(self):
        frame = self.screen.adopt(self.clean, classify=False)
        calls = []

        def empty_recognize(node, image, *args):
            calls.append(node)
            return SimpleNamespace(hit=False, box=None, best_result=None, filtered_results=[])

        self.context.run_recognition.side_effect = empty_recognize
        self.assertIsNone(net.observe_network(self.screen, frame, full_body=False))
        self.assertEqual(calls, ["OCR_NetNavigationButton"])
        self.assertFalse(net.has_network_popup(self.screen, frame))

        calls.clear()
        frame = self.screen.adopt(self.clean, classify=False)

        def ingame_recognize(node, image, *args):
            calls.append(node)
            if node == "OCR_NetNavigationButton":
                # FrameSession 会对固定 ROI 裁图并在返回后叠加偏移 (640, 560)。
                item = SimpleNamespace(box=(220, 100, 160, 48), text="点击重试")
                return SimpleNamespace(hit=True, box=item.box, best_result=item, filtered_results=[item])
            if node == "OCR_NetInGameDisconnect":
                return SimpleNamespace(hit=True, box=(60, 50, 300, 60))
            return SimpleNamespace(hit=False, box=None, best_result=None, filtered_results=[])

        self.context.run_recognition.side_effect = ingame_recognize
        evidence = net.observe_network(self.screen, frame, full_body=False)
        self.assertIsNotNone(evidence)
        self.assertEqual(evidence.kind, "ingame")
        self.assertNotIn("OCR_NetSystemErrorPopup", calls)
        self.assertNotIn("OCR_NetSystemConfirmBtn", calls)
        self.assertNotIn("OCR_NetPopupActionBtn", calls)
        self.assertTrue(net.has_network_popup(self.screen, frame))

    def test_ingame_disconnect_waits_past_6s_blackout_for_title_relogin(self):
        # 模拟游戏内断线弹窗点击后经历 10s 黑屏才加载出标题页公告，再自动关公告并点标题页回大厅。
        popup = np.full((1080, 1920, 3), 24, dtype=np.uint8)
        blackout = np.zeros((1080, 1920, 3), dtype=np.uint8)
        announce = np.full((1080, 1920, 3), 64, dtype=np.uint8)
        home = self.clean
        clicked_announce = {"done": False}
        clicked_popup = {"done": False}

        def next_frame(_context):
            if not clicked_popup["done"]:
                return popup
            if self.now < 10.0:
                return blackout
            if not clicked_announce["done"]:
                return announce
            return home

        def click(x, y):
            if (x, y) == (900, 660):
                clicked_popup["done"] = True
            elif (x, y) == (1700, 120):
                clicked_announce["done"] = True
            return SimpleNamespace(wait=lambda: SimpleNamespace(succeeded=True))

        def recognize(node, image, *args):
            tag = int(image[0, 0, 0])
            if tag == 24 and node in ("OCR_NetNavigationButton", "OCR_NetPopupActionBtn", "OCR_NetInGameDisconnect"):
                if node == "OCR_NetNavigationButton":
                    item = SimpleNamespace(box=(200, 80, 120, 40), text="确认")
                    return SimpleNamespace(hit=True, box=item.box, best_result=item, filtered_results=[item])
                return SimpleNamespace(hit=True, box=(840, 640, 120, 40))
            if tag == 64 and node in ("WaitAnnouncement", "CloseAnnouncement"):
                return SimpleNamespace(hit=True, box=(1660, 100, 80, 40))
            if tag == 180 and node == "HomeFlag":
                return SimpleNamespace(hit=True, box=(10, 10, 20, 20))
            return SimpleNamespace(hit=False, box=None, best_result=None, filtered_results=[])

        home = np.full((1080, 1920, 3), 180, dtype=np.uint8)

        self.controller.post_click.side_effect = click
        self.context.run_recognition.side_effect = recognize
        with patch.object(net, "_screencap", side_effect=next_frame):
            result = self.episode(popup)
        self.assertEqual((result.status, result.kind, result.verified), (Status.RETURNED_HOME, "title", True))
        self.assertGreaterEqual(self.now, 10.0)

    def test_ingame_disconnect_clean_window_not_truncated_by_21s_deadline(self):
        # 模拟断线弹窗 8s 后才消退，随后黑屏 14s（累计 22s > 初始 21s deadline）才加载出公告。
        popup = np.full((1080, 1920, 3), 24, dtype=np.uint8)
        blackout = np.zeros((1080, 1920, 3), dtype=np.uint8)
        announce = np.full((1080, 1920, 3), 64, dtype=np.uint8)
        home = np.full((1080, 1920, 3), 180, dtype=np.uint8)
        clicked_announce = {"done": False}

        def next_frame(_context):
            if self.now < 8.0:
                return popup
            if self.now < 22.0:
                return blackout
            if not clicked_announce["done"]:
                return announce
            return home

        def click(x, y):
            if (x, y) == (1700, 120):
                clicked_announce["done"] = True
            return SimpleNamespace(wait=lambda: SimpleNamespace(succeeded=True))

        def recognize(node, image, *args):
            tag = int(image[0, 0, 0])
            if tag == 24 and node in ("OCR_NetNavigationButton", "OCR_NetPopupActionBtn", "OCR_NetInGameDisconnect"):
                if node == "OCR_NetNavigationButton":
                    item = SimpleNamespace(box=(200, 80, 120, 40), text="确认")
                    return SimpleNamespace(hit=True, box=item.box, best_result=item, filtered_results=[item])
                return SimpleNamespace(hit=True, box=(840, 640, 120, 40))
            if tag == 64 and node in ("WaitAnnouncement", "CloseAnnouncement"):
                return SimpleNamespace(hit=True, box=(1660, 100, 80, 40))
            if tag == 180 and node == "HomeFlag":
                return SimpleNamespace(hit=True, box=(10, 10, 20, 20))
            return SimpleNamespace(hit=False, box=None, best_result=None, filtered_results=[])

        self.controller.post_click.side_effect = click
        self.context.run_recognition.side_effect = recognize
        with patch.object(net, "_screencap", side_effect=next_frame):
            result = self.episode(popup)
        self.assertEqual((result.status, result.kind, result.verified), (Status.RETURNED_HOME, "title", True))
        self.assertGreaterEqual(self.now, 22.0)
