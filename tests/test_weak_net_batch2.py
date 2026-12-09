import sys
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch, call

import jsonc
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agent.core import network_recovery
from agent.core.agent_common import KEY_BACK, _ControllerActionFailed
from agent.actions.daily_collect_action import _DailyCollectRun
from agent.actions.sanctuary_action import _SanctuaryRun
from agent.core.weak_net import FrameSession
from agent.domains.guild.runner import _GuildRun


class BatchTwoSafetyTests(unittest.TestCase):
    def setUp(self):
        self.controller = Mock()
        self.context = SimpleNamespace(
            tasker=SimpleNamespace(controller=self.controller, stopping=False),
            run_recognition=Mock(side_effect=self.recognize),
        )
        self.now = 100
        self.screen = {}
        self.transitions = {}
        self.controller.post_screencap.return_value.wait.return_value.get.side_effect = lambda: self.screen
        self.controller.post_click.side_effect = self.click
        for name in ("post_press_key", "post_click_key"):
            getattr(self.controller, name).side_effect = self.back
        for target, name, callback in (
            (time, "monotonic", lambda: self.now),
            (time, "sleep", self.sleep),
            (network_recovery, "recover_episode", self.recover),
        ):
            patcher = patch.object(target, name, side_effect=callback)
            patcher.start()
            self.addCleanup(patcher.stop)

    @staticmethod
    def recognize(node, image, override=None):
        if override:
            return None
        value = image.get(node)
        if value is None:
            return None
        if value is True:
            value = ((0, 0, 10, 10), "")
        candidates = value if isinstance(value, list) else [value]
        matches = [SimpleNamespace(box=box, text=label) for box, label in candidates]
        return SimpleNamespace(
            hit=True, box=matches[0].box, best_result=matches[0],
            filtered_results=matches, all_results=matches,
        )

    def sleep(self, delay):
        self.now += delay

    def click(self, x, y):
        transition = self.transitions.get((x, y))
        if transition:
            self.screen, success = transition()
        else:
            success = True
        return Mock(wait=Mock(return_value=SimpleNamespace(succeeded=success)))

    def back(self, key):
        self.screen = self.home
        return Mock(wait=Mock(return_value=SimpleNamespace(succeeded=True)))

    def recover(self, context, image, **kwargs):
        if image.get("disconnect"):
            self.screen = self.home
            status = network_recovery.RecoveryStatus.RETURNED_HOME
        else:
            status = network_recovery.RecoveryStatus.OK
        return network_recovery.RecoveryResult(status, True, "test", 0)

    def run_daily(self, daily, option):
        options = dict.fromkeys(("do_free_summon", "do_reputation", "do_mail", "do_pet_gift"), False)
        options[option] = True
        return daily.run(self.context, SimpleNamespace(custom_action_param=options))

    def test_frame_session_rejects_frames_after_action_and_recovery(self):
        frames = FrameSession(self.context, _ControllerActionFailed)
        frame = frames.capture()
        frames.click_at(frame, 10, 20)
        with self.assertRaises(_ControllerActionFailed):
            frames.click_at(frame, 10, 20)

        frame = frames.capture()
        recovery = Mock(side_effect=network_recovery._NeedReenterHome)
        with self.assertRaises(network_recovery._NeedReenterHome):
            frames.recover(frame, recovery)
        with self.assertRaises(_ControllerActionFailed):
            frames.click_at(frame, 30, 40)
        self.controller.post_click.assert_called_once_with(10, 20)

    def prepare_guild_aid(self):
        guild = _GuildRun()
        self.home = {"HomeFlag": True}
        activity_entry = ((22, 522, 122, 39), "骑士团活动")
        self.screen = {
            "OCR_GuildHeader": True,
            "OCR_GuildActivityEntry": activity_entry,
        }
        aid_page = {
            "OCR_GuildActivityModal": True,
            "OCR_GuildAidPage": True,
            "OCR_GuildAidSupport": ((1500, 300, 60, 20), "捐赠"),
        }
        self.transitions[(83, 506)] = lambda: (aid_page, True)
        args = SimpleNamespace(custom_action_param={"do_aid": True, "do_weekly_task": False})
        return guild, args, aid_page

    def test_guild_waits_for_black_loading_and_closes_support_popup(self):
        self.assert_guild_entry_loading(seconds=7, success=True, lobby_delay=13)

    def test_guild_timeout_closes_late_support_popup_and_returns_home(self):
        self.assert_guild_entry_loading(seconds=12.6, success=False)

    def assert_guild_entry_loading(self, *, seconds, success, lobby_delay=0):
        guild = _GuildRun()
        self.home = {"HomeFlag": True}
        self.screen = {"OCR_GuildLobbyEntry": ((1600, 570, 40, 20), "骑士团")}
        loading = np.zeros((1080, 1920, 3), dtype=np.uint8)
        popup = {
            "OCR_GuildActivityEntry": True,
            "OCR_GuildEntrySupportClose": ((900, 990, 120, 30), "点击关闭"),
        }
        self.transitions[(1620, 535)] = lambda: (loading, True)
        self.transitions[(960, 1005)] = lambda: ({"OCR_GuildActivityEntry": True} if success else {}, True)
        lobby_at = self.now + lobby_delay
        ready_at = lobby_at + seconds

        def capture():
            if self.now < lobby_at:
                return loading
            if self.screen is loading and self.now >= ready_at:
                self.screen = popup
            return self.screen

        self.controller.post_screencap.return_value.wait.return_value.get.side_effect = capture
        args = SimpleNamespace(custom_action_param={
            "do_aid": False, "do_weekly_task": False, "back_to_home": False,
        })
        self.assertIs(guild.run(self.context, args), success)
        self.assertEqual(self.controller.post_click.call_args_list, [call(1620, 535), call(960, 1005)])
        if success:
            self.controller.post_click_key.assert_not_called()
        else:
            self.controller.post_click_key.assert_called_once_with(KEY_BACK)
            self.assertIs(self.screen, self.home)

    def test_guild_main_evidence_and_scan_counts(self):
        guild = _GuildRun()
        guild._frames = FrameSession(self.context, _ControllerActionFailed)
        for other, expected in (
            ({"OCR_GuildActivityEntry": True}, True),
            ({"OCR_GuildActivityEntry": True, "OCR_GuildSigninPopup": True}, False),
            ({"OCR_GuildActivityEntry": True, "OCR_GuildActivityModal": True}, False),
            ({}, False),
        ):
            with self.subTest(other=other):
                self.screen = {"OCR_GuildHeader": True, **other}
                self.assertEqual(guild._visible(guild._frames.capture(), "OCR_GuildMain"), expected)

    def test_guild_entry_retries_once_after_cooldown(self):
        guild = _GuildRun()
        guild._frames = FrameSession(self.context, _ControllerActionFailed)
        guild._net_guard = network_recovery._NetGuard()
        self.screen = {"HomeFlag": True, "OCR_GuildLobbyEntry": ((600, 110, 40, 20), "骑士团")}
        clicks = []

        def swallowed():
            clicks.append(self.now)
            return self.screen, True

        self.transitions[(620, 120)] = swallowed
        self.assertFalse(guild._enter_guild(self.context))
        self.assertEqual(len(clicks), 2)
        self.assertGreaterEqual(clicks[1] - clicks[0], 2.5)

    def test_guild_menu_entry_opens_without_legacy_fallback(self):
        guild = _GuildRun()
        guild._frames = FrameSession(self.context, _ControllerActionFailed)
        guild._net_guard = network_recovery._NetGuard()
        self.screen = {"HomeFlag": True}
        opened = self.now
        menu_ready = {"OCR_GuildLobbyEntry": ((1600, 570, 40, 20), "骑士团")}
        self.controller.post_screencap.return_value.wait.return_value.get.side_effect = (
            lambda: self.screen if self.now - opened < 0.5 or "HomeFlag" not in self.screen else menu_ready
        )
        self.transitions[(1620, 535)] = lambda: ({"OCR_GuildActivityEntry": True}, True)
        self.assertTrue(guild._enter_guild(self.context))
        self.assertEqual(self.controller.post_click.call_args_list, [call(1860, 52), call(1620, 535)])

    def test_guild_donation_row_reverification(self):
        for stale in (False, True):
            for change in ("paid", "row", "quota", "unknown"):
                with self.subTest(stale=stale, change=change):
                    guild, _, page = self.prepare_guild_aid()
                    guild._frames = FrameSession(self.context, _ControllerActionFailed)
                    box = page["OCR_GuildAidSupport"][0]
                    page["OCR_GuildAidPage"] = [((0, 0, 10, 10), "今日支援上限 0/200")]
                    changed = dict(page)
                    if change == "row":
                        changed["OCR_GuildAidSupport"] = ((1500, 440, 60, 20), "捐赠")
                    if change == "quota":
                        changed["OCR_GuildAidPage"] = [((0, 0, 10, 10), "今日支援上限 1/200")]
                    if change == "paid":
                        changed["paid"] = True
                    def recognize(node, image, override=None):
                        if override:
                            return self.recognize("paid", image)
                        return self.recognize(node, image)
                    self.context.run_recognition.side_effect = recognize
                    self.screen = page if stale else changed
                    frame = guild._frames.capture()
                    self.screen = changed
                    if stale:
                        self.sleep(1)
                    self.controller.post_click.reset_mock()
                    self.transitions[(1530, 310)] = lambda: (changed, False)
                    self.assertEqual(guild._send_aid(self.context, frame, box, "捐赠", None,
                                                     quota=(0, 200)), ("deferred", None))
                    if change == "unknown":
                        self.controller.post_click.assert_called_once_with(1530, 310)
                    else:
                        self.controller.post_click.assert_not_called()

    def test_guild_daily_requests_aid_by_default(self):
        pipeline = Path(__file__).resolve().parents[1] / "assets/resource/pipeline/guild.json"
        with pipeline.open(encoding="utf-8-sig") as source:
            guild_daily = jsonc.load(source)["GuildDaily"]
        params = guild_daily["action"]["param"]["custom_action_param"]
        self.assertIs(params["do_request_aid"], True)

    def test_guild_requests_aid_before_supporting_members(self):
        for quota in (200, 0):
            with self.subTest(quota=quota):
                guild, args, aid_page = self.prepare_guild_aid()
                self.controller.post_click.reset_mock()
                args.custom_action_param["do_request_aid"] = True
                aid_page["OCR_GuildAidPage"] = [
                    ((471, 110, 169, 48), "资源支援"),
                    ((1240, 140, 120, 35), f"{quota}/200"),
                    ((1240, 100, 150, 35), "今日支援上限"),
                ]
                aid_page["OCR_GuildRequestEntry"] = ((1500, 120, 120, 40), "请求支援")
                request = {
                    "OCR_GuildRequestTitle": True,
                    "Find_GuildInitialPenguin": ((420, 400, 80, 80), ""),
                }
                selected = {
                    **request,
                    "OCR_GuildSelectedPenguin": True,
                    "OCR_GuildRequestSubmit": ((1400, 880, 120, 40), "请求支援"),
                }
                returned = {
                    "OCR_GuildAidPage": aid_page["OCR_GuildAidPage"],
                    "OCR_GuildAidSupport": ((1616, 470, 124, 42), "支援2个"),
                }
                confirm = {
                    **returned, "OCR_GuildAidConfirm": True,
                    "OCR_GuildAidSubmit": ((950, 620, 40, 30), "确认"),
                }
                self.transitions[(1560, 140)] = lambda: (request, True)
                self.transitions[(460, 440)] = lambda: (selected, True)
                self.transitions[(1460, 900)] = lambda: (returned, True)
                self.transitions[(1678, 491)] = lambda: (confirm, True)
                self.transitions[(970, 635)] = lambda: ({"OCR_GuildAidPage": True}, True)

                self.assertTrue(guild.run(self.context, args))
                self.assertTrue(guild._request_attempted)
                self.assertIs(self.screen, self.home)
                expected = [call(83, 506), call(1560, 140), call(460, 440), call(1460, 900)]
                if quota == 0:
                    expected.extend((call(1678, 491), call(970, 635)))
                self.assertEqual(self.controller.post_click.call_args_list, expected)

    def test_guild_request_checks_selection_and_overlays_before_submit(self):
        for overlay in ("OCR_NetInGameDisconnect", "付费", None):
            with self.subTest(overlay=overlay):
                guild = _GuildRun()
                guild._frames = FrameSession(self.context, _ControllerActionFailed)
                guild._net_guard = network_recovery._NetGuard()
                guild._request_attempted = False
                self.screen = {"OCR_GuildRequestEntry": True, "OCR_GuildAidPage": True}
                request = {"OCR_GuildRequestTitle": True, "Find_GuildInitialPenguin": ((20, 0, 10, 10), "")}
                selected = {**request, "OCR_GuildSelectedPenguin": True,
                            "OCR_GuildRequestSubmit": ((40, 0, 10, 10), "")}
                if overlay:
                    selected[overlay] = True

                def recognize(node, image, override=None):
                    if overlay is None and node == "OCR_GuildRequestSubmit" and image is selected:
                        self.sleep(1)
                        self.screen = {**request, node: selected[node]}
                    return self.recognize(node, image, override)

                self.context.run_recognition.side_effect = recognize
                self.transitions[(5, 5)] = lambda: (request, True)
                self.transitions[(25, 5)] = lambda: (selected, True)
                self.controller.post_click.reset_mock()
                with patch.object(guild, "_guild_spend_prompt", side_effect=lambda f: "付费" in f.image):
                    guild._request_aid(self.context, guild._frames.capture())
                self.assertFalse(guild._request_attempted)
                self.assertEqual(self.controller.post_click.call_args_list, [call(5, 5), call(25, 5)])

    def test_guild_donation_succeeds_when_button_disappears(self):
        guild, args, _ = self.prepare_guild_aid()
        self.transitions[(1530, 310)] = lambda: ({"OCR_GuildAidPage": True}, True)

        self.assertTrue(guild.run(self.context, args))
        self.assertEqual(self.controller.post_click.call_args_list, [call(83, 506), call(1530, 310)])

    def test_guild_donation_timeout_skips_without_retry(self):
        guild, args, aid_page = self.prepare_guild_aid()
        self.transitions[(1530, 310)] = lambda: (aid_page, True)

        self.assertTrue(guild.run(self.context, args))
        self.assertIs(self.screen, self.home)
        self.assertEqual(self.controller.post_click.call_args_list, [call(83, 506), call(1530, 310)])
        self.controller.post_click_key.assert_called_once_with(KEY_BACK)

    def test_guild_uses_support_confirmation_once(self):
        guild, args, aid_page = self.prepare_guild_aid()
        aid_page["OCR_GuildAidSupport"] = ((1500, 300, 60, 20), "支援")
        dialog = {
            **aid_page, "OCR_GuildAidConfirm": True,
            "OCR_GuildAidSubmit": ((950, 620, 40, 30), "确认"),
        }
        result = {
            "OCR_GuildAidPage": True, "OCR_GuildAidSuccess": True,
            "OCR_GuildAidRewardClose": ((960, 720, 40, 30), "点击关闭"),
        }
        self.transitions[(1530, 310)] = lambda: (dialog, True)
        self.transitions[(970, 635)] = lambda: (result, True)
        self.transitions[(980, 735)] = lambda: ({"OCR_GuildAidPage": True}, True)

        self.assertTrue(guild.run(self.context, args))
        self.assertEqual(self.controller.post_click.call_args_list, [
            call(83, 506), call(1530, 310), call(970, 635), call(980, 735),
        ])

    def test_fresh_guild_donation_confirm_defers_on_paid_overlay(self):
        guild, _, page = self.prepare_guild_aid()
        guild._frames = FrameSession(self.context, _ControllerActionFailed)
        self.screen = page
        dialog = {"OCR_GuildAidConfirm": ((800, 250, 100, 30), "确认捐赠"),
                  "OCR_GuildAidSubmit": ((950, 620, 40, 30), "确认")}
        self.transitions[(1530, 310)] = lambda: (dialog, True)

        def recognize(node, image, override=None):
            if override and image is not dialog:
                return None
            return self.recognize(node, image)

        self.context.run_recognition.side_effect = recognize
        box = page["OCR_GuildAidSupport"][0]
        self.assertEqual(guild._send_aid(self.context, guild._frames.capture(), box, "捐赠", None),
                         ("deferred", None))
        self.controller.post_click.assert_called_once_with(1530, 310)

    def test_stale_guild_donation_confirm_defers_on_paid_overlay(self):
        guild, _, page = self.prepare_guild_aid()
        guild._frames = FrameSession(self.context, _ControllerActionFailed)
        self.screen = page
        box = page["OCR_GuildAidSupport"][0]
        dialog = {"OCR_GuildAidConfirm": ((800, 250, 100, 30), "确认捐赠"),
                  "OCR_GuildAidSubmit": ((950, 620, 40, 30), "确认")}
        overlay = dialog | {"cost": True}
        self.transitions[(1530, 310)] = lambda: (dialog, True)

        def recognize(node, image, override=None):
            if override:
                self.assertEqual(node, "OCR_GuildAidConfirm")
                return self.recognize(node, image) if image.get("cost") else None
            if node == "OCR_GuildAidSubmit" and image is dialog:
                self.sleep(1.0)
                self.screen = overlay
            return self.recognize(node, image)

        self.context.run_recognition.side_effect = recognize
        self.assertEqual(guild._send_aid(self.context, guild._frames.capture(), box, "捐赠", None),
                         ("deferred", None))
        self.controller.post_click.assert_called_once_with(1530, 310)

    def test_guild_closes_rewards_and_reuses_same_button_until_quota_is_full(self):
        guild, args, aid_page = self.prepare_guild_aid()
        aid_page["OCR_GuildAidSupport"] = ((1500, 300, 60, 20), "支援2个")
        quotas = iter((30, 200))

        def show_reward():
            quota = next(quotas)
            return {
                **aid_page,
                "OCR_GuildAidSuccess": ((750, 250, 420, 40), f"成功支援，已获得下列的奖励。 (今日支援上限：{quota}/200)"),
                "OCR_GuildAidRewardClose": ((897, 776, 126, 36), "点击关闭"),
                "OCR_GuildAidConfirm": True,
                "OCR_GuildAidSubmit": ((950, 620, 40, 30), "确认"),
            }, True

        self.transitions[(1530, 310)] = show_reward

        returning = {"OCR_GuildAidConfirm": True}
        ready_at = None

        def close_reward():
            nonlocal ready_at
            if ready_at is None:
                ready_at = self.now + 5.5
                return returning, True
            return aid_page, True

        def capture():
            if self.screen is returning and self.now >= ready_at:
                self.screen = aid_page
            return self.screen

        self.controller.post_screencap.return_value.wait.return_value.get.side_effect = capture
        self.transitions[(960, 794)] = close_reward

        self.assertTrue(guild.run(self.context, args))
        self.assertIs(self.screen, self.home)
        self.assertEqual(self.controller.post_click.call_args_list, [
            call(83, 506), call(1530, 310), call(960, 794), call(1530, 310), call(960, 794),
        ])
        self.assertFalse(any(
            args[0].startswith("OCR_Net") and args[1] is not aid_page
            for args, _ in self.context.run_recognition.call_args_list
        ))

    def test_guild_aid_stops_immediately_when_page_quota_is_full(self):
        guild, args, aid_page = self.prepare_guild_aid()
        aid_page["OCR_GuildAidPage"] = [
            ((471, 110, 169, 48), "资源支援"),
            ((1240, 140, 120, 35), "200/200"),
            ((1240, 100, 150, 35), "今日支援上限"),
        ]
        aid_page["OCR_GuildAidSupport"] = ((1616, 470, 124, 42), "支援2个")

        self.assertTrue(guild.run(self.context, args))
        self.assertIs(self.screen, self.home)
        self.assertEqual(self.controller.post_click.call_args_list, [call(83, 506)])

    def test_guild_aid_stops_after_first_member_when_remaining_quota_is_insufficient(self):
        guild, args, aid_page = self.prepare_guild_aid()
        aid_page["OCR_GuildAidPage"] = [
            ((471, 110, 169, 48), "资源支援"),
            ((1240, 140, 120, 35), "180/200"),
            ((1240, 100, 150, 35), "今日支援上限"),
        ]
        aid_page["OCR_GuildAidSupport"] = [
            ((1616, 470, 124, 42), "支援2个"),
            ((1616, 664, 124, 42), "支援2个"),
            ((1616, 860, 124, 42), "支援2个"),
        ]
        self.transitions[(1678, 491)] = lambda: (aid_page, True)

        self.assertTrue(guild.run(self.context, args))
        self.assertIs(self.screen, self.home)
        self.assertEqual(self.controller.post_click.call_args_list, [call(83, 506), call(1678, 491)])

    def test_guild_aid_reads_quota_from_reward_all_results(self):
        guild, args, aid_page = self.prepare_guild_aid()
        aid_page["OCR_GuildAidSupport"] = ((1500, 300, 60, 20), "支援2个")
        reward_page = {
            **aid_page,
            "OCR_GuildAidSuccess": [
                ((767, 332, 370, 31), "成功支援，已获得下列的奖励。"),
                ((790, 370, 320, 30), "(今日支援上限：200/200)"),
            ],
            "OCR_GuildAidRewardClose": ((894, 769, 131, 41), "点击关闭"),
        }
        self.transitions[(1530, 310)] = lambda: (reward_page, True)
        self.transitions[(959, 789)] = lambda: (aid_page, True)

        self.assertTrue(guild.run(self.context, args))
        self.assertIs(self.screen, self.home)
        self.assertEqual(self.controller.post_click.call_args_list, [
            call(83, 506), call(1530, 310), call(959, 789),
        ])

    def test_guild_recheck_aid_row_reuses_center_ocr_and_blocks_overlays(self):
        guild, _, aid_page = self.prepare_guild_aid()
        guild._frames = FrameSession(self.context, _ControllerActionFailed)
        box = aid_page["OCR_GuildAidSupport"][0]
        for center_text, extra, expected_box in (
            ("英雄升等材料", {}, box),
            ("消耗天空石", {}, None),
            ("网络错误", {}, None),
            ("获得奖励", {}, None),
            ("英雄升等材料", {"OCR_GuildSpendBottom": True}, None),
            ("英雄升等材料", {"OCR_NetPopupActionBtn": True, "OCR_NetInGameDisconnect": True}, None),
        ):
            with self.subTest(center_text=center_text, extra=extra):
                self.screen = dict(aid_page) | extra
                self.context.run_recognition.reset_mock()

                def recognize(node, image, override=None):
                    if node == "OCR_GuildAidConfirm" and override is None:
                        return SimpleNamespace(
                            hit=False, box=None, best_result=None, filtered_results=[],
                            all_results=[SimpleNamespace(box=(600, 260, 120, 36), text=center_text)],
                        )
                    return self.recognize(node, image)

                self.context.run_recognition.side_effect = recognize
                result = guild._recheck_aid_row(guild._frames.capture(), box, "捐赠", None, None)
                self.assertEqual(result, expected_box)
                called_nodes = [c.args[0] for c in self.context.run_recognition.call_args_list]
                if not extra.get("OCR_NetPopupActionBtn"):
                    self.assertNotIn("OCR_NetSystemErrorPopup", called_nodes)
                    self.assertNotIn("OCR_NetInGameDisconnect", called_nodes)
                self.assertFalse(any(len(c.args) >= 3 and c.args[2] for c in self.context.run_recognition.call_args_list))

    def prepare_summon(self, covenant):
        self.home = {"Find_DailyHome": True, "OCR_DailySummonEntry": ((1650, 500, 80, 20), "召唤")}
        self.screen = self.home
        tab = {"OCR_DailyCovenantTab": ((120, 350, 80, 20), "圣约召唤")}
        self.transitions[(1690, 510)] = lambda: (tab, True)
        for page in (tab, covenant):
            page.setdefault("OCR_DailyCovenantTab", tab["OCR_DailyCovenantTab"])
        self.transitions[(160, 360)] = lambda: (covenant, True)
        panel = patch.object(_DailyCollectRun, "_summon_panel", return_value=np.zeros((2, 2), dtype=np.uint8))
        panel.start()
        self.addCleanup(panel.stop)

    def test_summon_requires_quota_and_button_in_the_same_frame(self):
        quota_only = {"OCR_DailyCovenantTitle": True, "OCR_DailyFreeQuota": True}
        button_only = {
            "OCR_DailyCovenantTitle": True,
            "OCR_DailyCovenantTab": True,
            "OCR_DailyFreeSingle": ((1200, 960, 80, 20), "免费"),
        }
        self.prepare_summon(quota_only)
        next_frame = iter([quota_only, button_only] * 20)
        capture = self.controller.post_screencap.return_value.wait.return_value.get
        capture.side_effect = lambda: next(next_frame) if self.screen is quota_only else self.screen
        daily = _DailyCollectRun()

        self.assertTrue(self.run_daily(daily, "do_free_summon"))
        self.assertEqual(self.controller.post_click.call_args_list, [call(1690, 510), call(160, 360)])

    def test_failed_summon_click_is_not_repeated(self):
        covenant = {
            "OCR_DailyCovenantTitle": True, "OCR_DailyFreeQuota": True,
            "OCR_DailyFreeSingle": ((1200, 960, 80, 20), "免费"),
        }
        self.prepare_summon(covenant)
        self.transitions[(1240, 970)] = lambda: (covenant, False)
        daily = _DailyCollectRun()

        self.assertFalse(self.run_daily(daily, "do_free_summon"))
        self.assertEqual(self.controller.post_click.call_args_list, [
            call(1690, 510), call(160, 360), call(1240, 970),
        ])
        checked = {c.args[0] for c in self.context.run_recognition.call_args_list if c.args[1] is covenant}
        self.assertIn("OCR_DailySummonCost", checked)
        self.assertTrue(checked.isdisjoint({"OCR_NetSystemErrorPopup", "OCR_NetInGameDisconnect"}))
        self.controller.post_click_key.assert_not_called()

    def test_summon_cost_prompt_preserves_scene(self):
        self.prepare_summon({
            "OCR_DailyCovenantTitle": True, "OCR_DailyFreeQuota": True,
            "OCR_DailyFreeSingle": ((1200, 960, 80, 20), "免费"),
        })
        cost = {"OCR_DailySummonCost": True, "OCR_DailyFreeSummonPrompt": True, "OCR_DailyDialogConfirm": True}
        self.transitions[(1240, 970)] = lambda: (cost, True)
        daily = _DailyCollectRun()

        self.assertFalse(self.run_daily(daily, "do_free_summon"))
        self.assertIs(self.screen, cost)
        self.assertEqual(self.controller.post_click.call_count, 3)
        self.controller.post_click_key.assert_not_called()

    def test_stale_free_summon_confirmation_rejects_paid_prompt(self):
        self.prepare_summon({
            "OCR_DailyFreeQuota": True,
            "OCR_DailyFreeSingle": ((1200, 960, 80, 20), "免费"),
        })
        prompt = {"OCR_DailyFreeSummonPrompt": True, "OCR_DailyDialogConfirm": ((1100, 620, 80, 20), "确认")}
        self.transitions[(1240, 970)] = lambda: (prompt, True)
        paid = prompt | {"OCR_DailySummonCost": True}

        def recognize(node, image):
            if node == "OCR_DailyDialogConfirm" and image is prompt:
                self.sleep(1.0)
                self.screen = paid
            return self.recognize(node, image)

        self.context.run_recognition.side_effect = recognize
        daily = _DailyCollectRun()
        daily._frames = FrameSession(self.context, _ControllerActionFailed)
        daily._net_guard = network_recovery._NetGuard()
        self.assertIn("无法复核免费确认", daily._free_summon(self.context)[0])
        self.assertEqual(self.controller.post_click.call_args_list, [
            call(1690, 510), call(160, 360), call(1240, 970),
        ])
        checked = {c.args[0] for c in self.context.run_recognition.call_args_list if c.args[1] is prompt}
        self.assertIn("OCR_DailySummonCost", checked)
        self.assertTrue(checked.isdisjoint({"OCR_NetSystemErrorPopup", "OCR_NetInGameDisconnect"}))

    def prepare_sanctuary(self):
        sanctuary = _SanctuaryRun()
        sanctuary._frames = FrameSession(self.context, _ControllerActionFailed)
        sanctuary._net_guard = network_recovery._NetGuard(min_interval=2.5)
        return sanctuary

    def test_sanctuary_return_waits_on_unknown_frame_without_back(self):
        sanctuary = self.prepare_sanctuary()
        self.home = {"HomeFlag": True}
        self.controller.post_screencap.return_value.wait.return_value.get.side_effect = [{}, self.home]

        self.assertTrue(sanctuary._return_to(self.context, "HomeFlag"))
        self.controller.post_press_key.assert_not_called()

    def test_sanctuary_building_entry_uses_captured_box(self):
        sanctuary = self.prepare_sanctuary()
        main, entry, page = "OCR_SanctuaryMain", "OCR_SanctuaryForestEntry", "OCR_SanctuaryForestPage"
        self.screen = {main: True, entry: ((0, 0, 10, 10), "精灵之森")}
        initial = sanctuary._frames.capture()
        self.sleep(0.81)
        self.screen = {main: True, entry: ((20, 0, 10, 10), "精灵之森")}
        self.transitions[(5, 5)] = lambda: ({page: True}, True)

        self.assertIsNotNone(sanctuary._open_building(self.context, entry, page, initial))
        self.controller.post_click.assert_called_once_with(5, 5)

    def test_sanctuary_return_backs_again_immediately_after_page_changes(self):
        sanctuary = self.prepare_sanctuary()
        self.screen = {"OCR_SanctuaryForestPage": True}
        self.home = {"HomeFlag": True}
        pages = iter([{"OCR_SanctuaryMain": True}, self.home])
        back_times = []

        def back(key):
            back_times.append(self.now)
            self.screen = next(pages)
            return Mock(wait=Mock(return_value=SimpleNamespace(succeeded=True)))

        self.controller.post_press_key.side_effect = back
        self.assertTrue(sanctuary._return_to(self.context, "HomeFlag"))
        self.assertEqual(self.controller.post_press_key.call_args_list, [call(KEY_BACK)] * 2)
        self.assertAlmostEqual(back_times[1] - back_times[0], 0.2)

    def test_sanctuary_return_limits_back_retries_on_same_page(self):
        sanctuary = self.prepare_sanctuary()
        self.screen = {"OCR_SanctuaryForestPage": True}
        back_times = []

        def back(key):
            back_times.append(self.now)
            return Mock(wait=Mock(return_value=SimpleNamespace(succeeded=True)))

        self.controller.post_press_key.side_effect = back
        self.assertFalse(sanctuary._return_to(self.context, "OCR_SanctuaryMain"))
        self.assertEqual(self.controller.post_press_key.call_args_list, [call(KEY_BACK)] * 4)
        for previous, current in zip(back_times, back_times[1:]):
            self.assertGreaterEqual(current - previous, 2.5)
            self.assertLessEqual(current - previous, 2.71)

    def test_sanctuary_reward_waits_for_close_button_without_back(self):
        sanctuary = self.prepare_sanctuary()
        popup = {"OCR_SanctuaryRewardPopup": True}
        closable_popup = {**popup, "OCR_SanctuaryRewardClose": ((900, 800, 60, 20), "关闭")}
        forest = {"OCR_SanctuaryForestPage": True}
        get_frame = self.controller.post_screencap.return_value.wait.return_value.get
        get_frame.side_effect = lambda: popup if get_frame.call_count == 1 else self.screen
        self.screen = closable_popup
        self.transitions[(930, 810)] = lambda: (forest, True)

        self.assertTrue(sanctuary._collect(self.context))
        self.controller.post_press_key.assert_not_called()
        self.controller.post_click.assert_called_once_with(930, 810)

    def test_sanctuary_prioritizes_collect_all_and_reentry_collects_only_remaining_items(self):
        self.home = {"HomeFlag": True, "OCR_SanctuaryLobbyEntry": ((100, 500, 60, 20), "圣域")}
        self.screen = self.home
        main = {"OCR_SanctuaryMain": True, "OCR_SanctuaryForestEntry": ((300, 400, 60, 20), "精灵之森")}
        both_buttons = {
            "OCR_SanctuaryForestPage": True,
            "OCR_SanctuaryForestHarvest": [((900, 800, 60, 20), "收取"), ((600, 800, 60, 20), "全部收取")],
        }
        remaining = iter([
            both_buttons,
            {"OCR_SanctuaryForestPage": True, "OCR_SanctuaryForestHarvest": ((900, 800, 60, 20), "收取")},
        ])
        self.transitions[(130, 510)] = lambda: (main, True)
        self.transitions[(330, 410)] = lambda: (next(remaining), True)
        self.transitions[(630, 810)] = lambda: ({"disconnect": True}, True)
        self.transitions[(930, 810)] = lambda: ({"OCR_SanctuaryForestPage": True}, True)

        self.assertTrue(_SanctuaryRun().run(self.context, SimpleNamespace(custom_action_param={})))
        self.assertEqual(self.controller.post_click.call_args_list, [
            call(130, 510), call(330, 410), call(630, 810),
            call(130, 510), call(330, 410), call(930, 810),
        ])
        harvest_call = call("OCR_SanctuaryForestHarvest", both_buttons)
        self.assertEqual(self.context.run_recognition.call_args_list.count(harvest_call), 1)

    def test_sanctuary_does_not_click_growth_altar(self):
        self.home = {"HomeFlag": True, "OCR_SanctuaryLobbyEntry": ((100, 500, 60, 20), "圣域")}
        self.screen = self.home
        main = {"OCR_SanctuaryMain": True, "OCR_SanctuaryForestEntry": ((300, 400, 60, 20), "精灵之森")}
        forest = {
            "OCR_SanctuaryForestPage": True,
            "OCR_SanctuaryForestAltar": ((1400, 900, 300, 60), "成长祭坛"),
        }
        self.transitions[(130, 510)] = lambda: (main, True)
        self.transitions[(330, 410)] = lambda: (forest, True)

        self.assertTrue(_SanctuaryRun().run(self.context, SimpleNamespace(custom_action_param={})))
        self.assertEqual(self.controller.post_click.call_args_list, [
            call(130, 510), call(330, 410),
        ])

    def test_sanctuary_no_harvest_skips_reward_popup_and_net_recovery_on_normal_path(self):
        self.home = {"HomeFlag": True, "OCR_SanctuaryLobbyEntry": ((100, 500, 60, 20), "圣域")}
        self.screen = self.home
        main = {"OCR_SanctuaryMain": True, "OCR_SanctuaryForestEntry": ((300, 400, 60, 20), "精灵之森")}
        forest = {"OCR_SanctuaryForestPage": True}
        self.transitions[(130, 510)] = lambda: (main, True)
        self.transitions[(330, 410)] = lambda: (forest, True)

        self.assertTrue(_SanctuaryRun().run(self.context, SimpleNamespace(custom_action_param={})))
        called_nodes = [c.args[0] for c in self.context.run_recognition.call_args_list]
        self.assertNotIn("OCR_SanctuaryRewardPopup", called_nodes)
        self.assertNotIn("OCR_NetSystemErrorPopup", called_nodes)
        self.assertEqual(called_nodes.count("OCR_SanctuaryForestHarvest"), 2)

    def test_sanctuary_dismisses_occluding_reward_and_collects_remaining_slot(self):
        sanctuary = self.prepare_sanctuary()
        state = {"stage": "first_ready"}

        def make_res(hit, filtered=(), all_items=()):
            best = filtered[0] if filtered else None
            return SimpleNamespace(hit=hit, box=best.box if best else None, best_result=best, filtered_results=list(filtered), all_results=list(all_items))

        def item(box, text):
            return SimpleNamespace(box=box, text=text)

        def recognize(node, image, override=None):
            stage = image["stage"]
            if node == "OCR_SanctuaryForestPage":
                return make_res(True, [item((60, 20, 160, 50), "精灵之森")], [item((60, 20, 160, 50), "精灵之森")])
            if node == "OCR_SanctuaryForestHarvest":
                if stage == "first_ready":
                    btn = item((1500, 380, 120, 30), "领取奖励+")
                    return make_res(True, [btn], [item((1500, 340, 110, 30), "企鹅巢穴"), btn, item((1500, 510, 110, 30), "精灵之泉"), item((1460, 688, 188, 31), "魔罗戈拉种植地")])
                if stage in ("occluded_1", "occluded_2"):
                    return make_res(False, [], [item((0, 0, 380, 440), "福")])
                if stage == "second_ready":
                    btn = item((1500, 550, 130, 30), "领取奖励+")
                    return make_res(True, [btn], [item((1500, 340, 110, 30), "企鹅巢穴"), item((1484, 372, 146, 36), "09:59:13"), item((1500, 510, 110, 30), "精灵之泉"), btn])
                if stage == "all_done":
                    return make_res(False, [], [item((1500, 340, 110, 30), "企鹅巢穴"), item((1484, 372, 146, 36), "09:59:13"), item((1500, 510, 110, 30), "精灵之泉"), item((1484, 552, 146, 36), "01:59:59")])
            return make_res(False)

        def click(x, y):
            if (x, y) == (1560, 395):
                state["stage"] = "occluded_1"
            elif (x, y) == (1565, 565):
                state["stage"] = "occluded_2"
            return Mock(wait=Mock(return_value=SimpleNamespace(succeeded=True)))

        def back(key):
            if state["stage"] == "occluded_1":
                state["stage"] = "second_ready"
            elif state["stage"] == "occluded_2":
                state["stage"] = "all_done"
            return Mock(wait=Mock(return_value=SimpleNamespace(succeeded=True)))

        self.controller.post_screencap.return_value.wait.return_value.get.side_effect = lambda: {"stage": state["stage"]}
        self.context.run_recognition.side_effect = recognize
        self.controller.post_click.side_effect = click
        self.controller.post_press_key.side_effect = back

        self.assertIsNotNone(sanctuary._collect(self.context))
        self.assertEqual(self.controller.post_click.call_args_list, [call(1560, 395), call(1565, 565)])
        self.assertEqual(self.controller.post_press_key.call_args_list, [call(KEY_BACK), call(KEY_BACK)])

    def test_mail_does_not_reopen_inbox_when_claim_result_is_unknown_after_disconnect(self):
        self.home = {"Find_DailyHome": True}
        self.screen = self.home
        inbox = {"OCR_DailyMailReady": True, "OCR_DailyMailClaimAll": ((1500, 900, 80, 20), "全部领取")}
        self.transitions[_DailyCollectRun.MAIL_ICON] = lambda: (inbox, True)
        self.transitions[(1540, 910)] = lambda: ({"disconnect": True}, True)

        self.assertTrue(self.run_daily(_DailyCollectRun(), "do_mail"))
        self.assertEqual(self.controller.post_click.call_args_list, [
            call(*_DailyCollectRun.MAIL_ICON), call(1540, 910),
        ])

    def test_reputation_reentry_rechecks_tabs_after_disconnect(self):
        self.home = {"Find_DailyHome": True}
        self.screen = self.home
        menu = {"OCR_DailyReputationEntry": ((1500, 450, 60, 20), "声望")}
        empty = {"OCR_DailyReputationPage": True}
        first = {**empty, "OCR_DailyReputationClaim": ((1300, 350, 60, 20), "领取")}
        second = {**empty, "tab": 1, "OCR_DailyReputationClaim": ((1300, 450, 60, 20), "领取")}
        entries = iter([first, empty])
        self.transitions[_DailyCollectRun.QUICK_MENU] = lambda: (menu, True)
        self.transitions[(1530, 415)] = lambda: (next(entries), True)
        self.transitions[(1330, 360)] = lambda: ({"disconnect": True}, True)
        self.transitions[_DailyCollectRun.REPUTATION_ICON_TABS[1]] = lambda: (second, True)
        self.transitions[(1330, 460)] = lambda: ({**empty, "tab": 1}, True)
        for index, tab in enumerate(_DailyCollectRun.REPUTATION_ICON_TABS[2:], start=2):
            self.transitions[tab] = lambda index=index: ({**empty, "tab": index}, True)

        with patch.object(_DailyCollectRun, "_reputation_panel", side_effect=lambda frame: np.full(
            (2, 2), 10 * frame.image.get("tab", 0), dtype=np.uint8,
        )):
            self.assertTrue(self.run_daily(_DailyCollectRun(), "do_reputation"))
        self.assertEqual(self.controller.post_click.call_args_list, [
            call(*_DailyCollectRun.QUICK_MENU), call(1530, 415), call(1330, 360),
            call(*_DailyCollectRun.QUICK_MENU), call(1530, 415), call(85, 285),
            call(1330, 460), call(85, 405), call(85, 520), call(85, 640),
        ])

    def test_guild_aid_center_reuses_same_roi_ocr_results(self):
        guild = _GuildRun()
        guild._frames = FrameSession(self.context, _ControllerActionFailed)
        item_limit = SimpleNamespace(box=(700, 300, 320, 40), text="今日已达到次数上限！")
        item_other = SimpleNamespace(box=(700, 360, 200, 40), text="团员列表")
        self.context.run_recognition.side_effect = None
        self.context.run_recognition.return_value = SimpleNamespace(
            hit=False, box=None, all_results=[item_other, item_limit], filtered_results=[], best_result=None,
        )
        frame = guild._frames.capture()
        self.assertFalse(guild._aid_center_visible(frame, "OCR_GuildAidConfirm"))
        self.assertTrue(guild._aid_center_visible(frame, "OCR_GuildLimit"))
        self.assertFalse(guild._aid_center_visible(frame, "OCR_GuildAidSuccess"))
        self.assertEqual(self.context.run_recognition.call_count, 1)
        self.assertEqual(self.context.run_recognition.call_args_list[0].args[0], "OCR_GuildAidConfirm")


if __name__ == '__main__':
    unittest.main()
