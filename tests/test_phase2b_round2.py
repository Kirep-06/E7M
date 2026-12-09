import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from agent.actions.daily_collect_action import DailyCollectCore, _DailyCollectRun
from agent.actions.daily_shop_action import _DailyShopRun, _frames as shop_frames
from agent.actions.pet_daily_action import _PetDailyRun
from agent.core.action_lifecycle import run_session_action
from agent.core.network_recovery import _NeedReenterHome, _NetRecoveryFailed
from agent.core.polling import abort_from_home, confirmed_after_close, recover_after_miss, reenter_from_home
from agent.core.weak_net import ActionOutcome, FrameSession, RecoveryStatus
from agent.domains.battle import BattleError, BattleStopped, run_battle_action
from agent.domains.labyrinth_shop import navigation, runner
from agent.domains.labyrinth_shop.frame import frames
from agent.domains.labyrinth_shop.runner import LabyrinthShopRun
from agent.domains.lobby_common import GIFT_BUBBLE, MENU_ENTRY, claim_lobby_pet_gift, open_quick_menu


class Round2Tests(unittest.TestCase):
    def setUp(self):
        self.context = SimpleNamespace(tasker=SimpleNamespace(stopping=False))
        self.screen = Mock(context=self.context)

    def test_miss_threshold_pending_state_and_stop_skip_recovery(self):
        frame = object()
        can_recover = Mock(return_value=False)
        on_home = Mock()
        args = dict(miss_threshold=1.2, can_recover=can_recover, on_returned_home=on_home, expected_node="Page")

        self.assertFalse(recover_after_miss(self.screen, frame, elapsed=1.19, **args))
        can_recover.assert_not_called()
        self.assertFalse(recover_after_miss(self.screen, frame, elapsed=1.2, **args))
        self.context.tasker.stopping = True
        self.assertFalse(recover_after_miss(self.screen, frame, elapsed=2, **args))
        can_recover.assert_called_once_with()
        self.screen.recover.assert_not_called()
        self.context.tasker.stopping = False
        can_recover.return_value = True
        self.screen.recover.return_value = True
        self.assertTrue(recover_after_miss(self.screen, frame, elapsed=1.2, **args))
        self.screen.recover.assert_called_once_with(frame, self.screen.net.check_or_raise, expected_node="Page")
        on_home.assert_not_called()

    def test_returned_home_can_reenter_or_abort(self):
        error = _NeedReenterHome("returned")
        self.screen.recover.side_effect = error
        for callback, expected in ((reenter_from_home, _NeedReenterHome), (abort_from_home, _NetRecoveryFailed)):
            with self.subTest(callback=callback), self.assertRaises(expected) as raised:
                recover_after_miss(self.screen, object(), elapsed=1, miss_threshold=1,
                                   can_recover=lambda: True, on_returned_home=callback)
            self.assertIs(raised.exception if callback is reenter_from_home else raised.exception.__cause__, error)

    def test_blocked_frame_does_not_recover_during_pending_purchase(self):
        screen = FrameSession(self.context, RuntimeError, clock=lambda: 0)
        with (
            patch.object(screen, "capture", return_value=SimpleNamespace(blocked=True)),
            patch.object(screen, "recover_blocked", return_value=RecoveryStatus.RETURNED_HOME) as recover,
        ):
            self.assertEqual(list(screen.poll_frames(1, 0.1, can_recover=lambda: False)), [])
            recover.assert_not_called()
            self.assertFalse(screen.take_home())
            self.assertEqual(list(screen.poll_frames(1, 0.1, can_recover=lambda: True)), [])
            recover.assert_called_once()
            self.assertTrue(screen.take_home())

    def test_lifecycle_runs_policy_and_cleanup_after_handled_error(self):
        error = RuntimeError("failed")
        events = Mock()
        execute = Mock(side_effect=error)
        self.assertFalse(run_session_action(execute, errors=(RuntimeError,), on_error=events.error,
                                            fallback_home_policy=events.home, cleanup=events.cleanup))
        self.assertEqual(events.mock_calls, [call.error(error), call.home(False, error), call.cleanup()])
        policy = Mock(side_effect=ValueError("home failed"))
        with self.assertRaisesRegex(ValueError, "home failed"):
            run_session_action(lambda: True, errors=(RuntimeError,), on_error=events.error,
                               fallback_home_policy=policy, cleanup=events.cleanup)
        self.assertEqual(events.cleanup.call_count, 2)

    def test_battle_error_hook_and_home_policy(self):
        session = Mock(context=self.context, can_return_home=True)
        events = Mock()
        error = BattleError("failed")
        with patch("builtins.print"):
            self.assertFalse(run_battle_action(
                session, "Test", Mock(side_effect=error), on_error=events.error,
                fallback_home_policy=lambda: False,
            ))
            session.return_home.assert_not_called()
            self.assertTrue(run_battle_action(
                session, "Test", Mock(side_effect=BattleStopped("stopped")), on_error=events.error,
            ))
        events.error.assert_called_once_with(error)
        session.return_home.assert_called_once_with()

    def test_registered_daily_collect_action_uses_new_run_for_each_invocation(self):
        action = DailyCollectCore()
        argv = object()
        first, second = Mock(), Mock()
        first.run.side_effect = lambda *_: action.run(self.context, argv)
        second.run.return_value = True
        with patch("agent.actions.daily_collect_action._DailyCollectRun", side_effect=(first, second)) as factory:
            self.assertTrue(action.run(self.context, argv))
        self.assertEqual(factory.call_count, 2)
        first.run.assert_called_once_with(self.context, argv)
        second.run.assert_called_once_with(self.context, argv)

    def test_daily_collect_mail_settles_with_six_unclaimable_messages(self):
        run = _DailyCollectRun()
        run._frames = self.screen
        self.screen.capture.side_effect = [SimpleNamespace(captured_at=t) for t in (0.0, 0.4, 1.3)]
        self.screen.visible.side_effect = lambda _, node: node in ("OCR_DailyMailPage", "OCR_DailyMailClaimAll")
        self.screen.recognize.side_effect = lambda _, node: (
            SimpleNamespace(hit=True, best_result=SimpleNamespace(text="限将无法接收新邮件 6/100"))
            if node == "OCR_DailyMailCount" else None
        )
        with (
            patch("agent.actions.daily_collect_action.time.sleep"),
            patch.object(run, "_recover_after_miss", return_value=False),
        ):
            self.assertEqual(run._finish_mail_claim(self.context, 6), "暂无可批量领取邮件")
        self.screen.dispatch_box.assert_not_called()
        self.screen.dispatch_node.assert_not_called()

    def test_daily_collect_mail_count_misses_do_not_prove_stability(self):
        run = _DailyCollectRun()
        run._frames = self.screen
        self.screen.capture.side_effect = [SimpleNamespace(captured_at=t) for t in (0, 2)]
        self.screen.visible.side_effect = lambda _, node: node == "OCR_DailyMailPage"
        self.screen.recognize.return_value = None
        with (
            patch("agent.actions.daily_collect_action.time.sleep"),
            patch("agent.actions.daily_collect_action.time.monotonic", side_effect=[0, 0, 2, 5]),
            patch.object(run, "_recover_after_miss", return_value=False),
        ):
            with self.assertRaisesRegex(_NetRecoveryFailed, "邮件领取结果未确认"):
                run._finish_mail_claim(self.context, None)

    def test_daily_shop_poll_cancels_exit_before_yielding_business_frame(self):
        exit_frame, next_frame = object(), object()
        self.screen.poll_frames.return_value = iter((exit_frame, next_frame))
        self.screen.take_home.return_value = False
        self.screen.recognize.side_effect = lambda frame, node, *_: (
            SimpleNamespace(hit=True) if frame is exit_frame and node == "OCR_ExitGamePrompt" else None
        )
        self.assertEqual([frame.frame for frame in shop_frames(self.screen, 1)], [next_frame])
        self.screen.dispatch_node.assert_called_once_with(exit_frame, "Find_ExitGameCancel", max_age=0.8)
        self.screen.dispatch_key.assert_not_called()

    def test_summon_fallback_verifies_home_only_on_cost_prompt(self):
        argv = SimpleNamespace(custom_action_param={})
        for cost, uncertain in ((False, False), (True, False), (True, True)):
            with self.subTest(cost=cost, uncertain=uncertain):
                run = _DailyCollectRun()

                def pending(_):
                    run._awaiting_summon = True
                    run._summon_cost_prompt = cost
                    run._summon_dispatch_uncertain = uncertain
                    return "pending", True

                with (
                    patch.object(run, "_free_summon", side_effect=pending),
                    patch("agent.actions.daily_collect_action.safe_return_home") as home,
                    patch("builtins.print"),
                ):
                    self.assertFalse(run.run(self.context, argv))
                if cost and not uncertain:
                    home.assert_called_once_with(self.context, max_steps=0)
                else:
                    home.assert_not_called()

    def test_shop_and_pet_share_the_session_budget(self):
        for run_type in (_DailyShopRun, _PetDailyRun):
            with self.subTest(run_type=run_type):
                run = run_type(self.context)
                self.assertIs(run.net_guard, run.screen.net)

    def test_labyrinth_polls_same_session_and_leaves_pending_purchase_in_place(self):
        run = LabyrinthShopRun()

        def pending(run):
            frame = object()
            run.screen.poll_frames.return_value = iter((frame,))
            run.screen.take_home.return_value = False
            self.assertIs(next(frames(run, 1)).screen, run.screen)
            run.awaiting_purchase = True
            run.screen.poll_frames.return_value = iter((frame,))
            self.assertIs(next(frames(run, 1)).screen, run.screen)
            self.assertFalse(run.screen.poll_frames.call_args.kwargs["can_recover"]())
            return True

        with (
            patch.object(runner, "FrameSession", return_value=self.screen) as factory,
            patch.object(navigation, "select_region", side_effect=pending),
            patch.object(navigation, "explore"),
            patch.object(run, "exit_home") as home,
            patch("builtins.print"),
        ):
            self.assertFalse(run.run(self.context, SimpleNamespace(custom_action_param={})))
        factory.assert_called_once()
        home.assert_not_called()

    def test_quick_menu_hands_over_existing_house_frame_immediately(self):
        frame = object()
        self.screen.visible.return_value = False
        capture, early_exit = Mock(return_value=frame), Mock(return_value=True)
        tap, recover = Mock(), Mock()
        with patch("agent.domains.lobby_common.time.sleep") as sleep:
            result = open_quick_menu(
                self.screen, capture=capture, home_node="Home", early_exit_check=early_exit,
                verify_icon_patch=tap, recover_miss=recover, timeout=1, interval=0.15, retry_limit=2, cooldown=0.8,
            )
        self.assertIs(result.handover_frame, frame)
        self.assertFalse(result.tapped)
        capture.assert_called_once_with()
        early_exit.assert_called_once_with(frame)
        tap.assert_not_called()
        recover.assert_not_called()
        sleep.assert_not_called()

    def test_quick_menu_uses_verified_home_then_first_menu_frame(self):
        home, menu = object(), object()
        self.screen.visible.return_value = True
        capture, tap = Mock(return_value=menu), Mock(return_value=object())
        early_exit, recover = Mock(), Mock()
        with patch("agent.domains.lobby_common.time.sleep") as sleep:
            result = open_quick_menu(
                self.screen, capture=capture, home_node="Home", early_exit_check=early_exit, home_frame=home,
                verify_icon_patch=tap, recover_miss=recover, timeout=1, interval=0.15, retry_limit=1, cooldown=0,
            )
        self.assertTrue(result.tapped)
        self.assertIs(result.menu_frame, menu)
        tap.assert_called_once_with(home, None)
        capture.assert_called_once_with()
        early_exit.assert_not_called()
        recover.assert_not_called()
        sleep.assert_not_called()

    def test_delayed_gift_bubble_rechecks_menu_once_and_returns_handover(self):
        initial, fresh, handover = object(), object(), object()
        self.screen.visible.return_value = True
        capture = Mock(return_value=fresh)
        finish = Mock(return_value=handover)
        for outcome, result in (
            (ActionOutcome.DEFERRED, (False, fresh)),
            (ActionOutcome.DISPATCHED, (True, handover)),
        ):
            with self.subTest(outcome=outcome), patch("agent.domains.lobby_common.time.sleep") as sleep:
                self.screen.dispatch_node.reset_mock(side_effect=True)
                self.screen.dispatch_node.side_effect = (ActionOutcome.DEFERRED, outcome)
                self.screen.visible.reset_mock()
                capture.reset_mock()
                finish.reset_mock()
                self.assertEqual(claim_lobby_pet_gift(self.screen, initial, capture=capture, interval=0.15,
                                                      finish=finish), result)
                self.assertEqual(self.screen.dispatch_node.call_args_list,
                                 [call(initial, GIFT_BUBBLE), call(fresh, GIFT_BUBBLE)])
                self.screen.visible.assert_called_once_with(fresh, MENU_ENTRY)
                self.assertEqual(finish.call_count, int(result[0]))
                capture.assert_called_once_with()
                sleep.assert_called_once_with(0.15)

    def test_popup_closure_requires_consecutive_matching_pages(self):
        pages = (None, MENU_ENTRY, None, "Home", MENU_ENTRY, MENU_ENTRY)
        self.assertEqual([confirmed_after_close(a, b) for a, b in zip(pages, pages[1:])],
                         [False, False, False, False, True])
        self.assertFalse(confirmed_after_close(None, None))
