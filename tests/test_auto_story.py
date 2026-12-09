import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent.actions import auto_story_action as mod  # noqa: E402


class FakeJob:
    def __init__(self, succeeded=True, result=None):
        self.succeeded = succeeded
        self._result = result

    def wait(self):
        return self

    def get(self):
        return self._result


class FakeController:
    def __init__(self, frames):
        self._frames = list(frames)
        self._index = 0
        self.events = []

    def post_screencap(self):
        if self._index < len(self._frames):
            frame = self._frames[self._index]
            self._index += 1
            return FakeJob(True, frame)
        return FakeJob(True, self._frames[-1])

    def post_click(self, x, y):
        self.events.append(("click", x, y))
        return FakeJob(True)

    def post_swipe(self, x1, y1, x2, y2, duration):
        self.events.append(("swipe", x1, y1, x2, y2, duration))
        return FakeJob(True)

    def post_touch_down(self, x, y):
        self.events.append(("touch_down", x, y))
        return FakeJob(True)

    def post_touch_move(self, x, y):
        self.events.append(("touch_move", x, y))
        return FakeJob(True)

    def post_touch_up(self):
        self.events.append(("touch_up",))
        return FakeJob(True)

    def post_click_key(self, key):
        self.events.append(("key", key))
        return FakeJob(True)


class FakeContext:
    def __init__(self, frames, recognizer):
        self.controller = FakeController(frames)
        self.tasker = SimpleNamespace(controller=self.controller, stopping=False)
        self._recognizer = recognizer

    def run_recognition(self, node_name, image):
        return self._recognizer(node_name, image)


def hit(box=(100, 100, 40, 40), text=""):
    return SimpleNamespace(hit=True, box=box, best_result=SimpleNamespace(text=text))


def miss():
    return SimpleNamespace(hit=False, box=None, best_result=None)


class FakeClock:
    def __init__(self, start=0.0):
        self.now = start

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class AutoStoryRunnerTests(unittest.TestCase):
    def test_select_stage_swipes_to_target_and_finishes_story(self):
        frames = [
            "cleared_stage",
            "locked_stage",
            "target_story",
            "story_skip",
            "story_confirm",
            "story_reward_close",
            "back_to_chapter",
        ]

        def recognize(node, frame):
            if frame == "cleared_stage":
                if node == "OCR_AutoStoryEpisodeHeader":
                    return hit(text="Episode 1")
                if node == "Find_AutoStoryStageCleared":
                    return hit()
                if node == "OCR_AutoStorySelectedTitle":
                    return hit(text="1.前往贤者之塔的路")
            elif frame == "locked_stage":
                if node == "OCR_AutoStoryEpisodeHeader":
                    return hit(text="Episode 1")
                if node == "Find_AutoStoryStageLocked":
                    return hit()
                if node == "OCR_AutoStorySelectedTitle":
                    return hit(text="3.临时结盟")
            elif frame == "target_story":
                if node == "OCR_AutoStoryEpisodeHeader":
                    return hit(text="Episode 1")
                if node == "OCR_AutoStoryStageActionBtn":
                    return hit(box=(1600, 960, 130, 40), text="观看故事")
            elif frame == "story_skip":
                if node == "OCR_AutoStorySkipBtn":
                    return hit(box=(1769, 26, 123, 60), text="跳过")
            elif frame == "story_confirm":
                if node == "Find_AutoStorySkipConfirm":
                    return hit(box=(1088, 668, 67, 42), text="确认")
            elif frame == "story_reward_close":
                if node == "OCR_AutoStoryClickClose":
                    return hit(box=(899, 702, 123, 36), text="点击关闭")
            elif frame == "back_to_chapter":
                if node == "OCR_AutoStoryEpisodeHeader":
                    return hit(text="Episode 1")
            return miss()

        clock = FakeClock()
        ctx = FakeContext(frames, recognize)
        runner = mod.AutoStoryRunner(ctx, max_stages=1, back_to_home=False, clock=clock, sleep=clock.sleep)
        with mock.patch.object(mod, "_recover_network", return_value="ok"):
            ok = runner.run()

        self.assertTrue(ok)
        self.assertEqual(runner.completed_stages, 1)
        swipes = [e for e in ctx.controller.events if e[0] == "swipe"]
        self.assertEqual(len(swipes), 2)
        self.assertGreater(swipes[0][2], swipes[0][4])  # 已通关 -> 上滑找下一关
        self.assertLess(swipes[1][2], swipes[1][4])     # 未解锁 -> 下滑找上一关

    def test_battle_flow_with_mid_story_and_friend_popup(self):
        frames = [
            "target_battle",
            "supporter",
            "team_prepare",
            "in_battle",
            "mid_story_skip",
            "mid_story_confirm",
            "clear_banner",
            "friend_popup",
            "reward_confirm",
            "click_close",
            "back_to_chapter",
        ]

        def recognize(node, frame):
            if frame == "target_battle":
                if node == "OCR_AutoStoryEpisodeHeader":
                    return hit(text="Episode 1")
                if node == "OCR_AutoStoryStageActionBtn":
                    return hit(box=(1600, 960, 130, 40), text="准备战斗")
            elif frame == "supporter":
                if node == "Find_AutoStorySelectTeam":
                    return hit(box=(1562, 975, 130, 43), text="选择队伍")
            elif frame == "team_prepare":
                if node == "OCR_AutoStoryStartMission":
                    return hit(box=(1659, 972, 129, 45), text="进行任务")
            elif frame == "in_battle":
                if node == "Find_BattlePauseIcon":
                    return hit()
            elif frame == "mid_story_skip":
                if node == "OCR_AutoStorySkipBtn":
                    return hit(box=(1769, 26, 123, 60), text="跳过")
            elif frame == "mid_story_confirm":
                if node == "Find_AutoStorySkipConfirm":
                    return hit(box=(1088, 668, 67, 42), text="确认")
            elif frame == "clear_banner":
                if node == "OCR_AutoStoryClearBanner":
                    return hit(text="CLEAR")
            elif frame == "friend_popup":
                # 好友弹窗覆盖在结算页上，优先点取消而非穿透点确认
                if node == "Find_AutoStoryFriendCancel":
                    return hit(box=(764, 769, 67, 40), text="取消")
                if node == "Find_BattleRewardConfirm":
                    return hit(box=(1650, 960, 120, 40), text="确认")
            elif frame == "reward_confirm":
                if node == "Find_BattleRewardConfirm":
                    return hit(box=(1650, 960, 120, 40), text="确认")
            elif frame == "click_close":
                if node == "OCR_AutoStoryClickClose":
                    return hit(box=(899, 702, 123, 36), text="点击关闭")
            elif frame == "back_to_chapter":
                if node == "OCR_AutoStoryEpisodeHeader":
                    return hit(text="Episode 1")
            return miss()

        clock = FakeClock()
        ctx = FakeContext(frames, recognize)
        runner = mod.AutoStoryRunner(ctx, max_stages=1, back_to_home=False, clock=clock, sleep=clock.sleep)
        with mock.patch.object(mod, "_recover_network", return_value="ok"):
            ok = runner.run()

        self.assertTrue(ok)
        self.assertEqual(runner.completed_stages, 1)
        clicks = [(e[1], e[2]) for e in ctx.controller.events if e[0] == "click"]
        self.assertIn((797, 789), clicks)  # 好友申请点击了取消

    def test_stops_immediately_on_defeat_stamina_or_full_bag(self):
        for stop_node in ("OCR_AutoStoryDefeatBanner", "OCR_BattleStaminaPopup", "OCR_BattleBagFull"):
            with self.subTest(stop_node=stop_node):
                frames = ["target_battle", "team_prepare", "stop_frame"]

                def recognize(node, frame, target=stop_node):
                    if frame == "target_battle":
                        if node == "OCR_AutoStoryEpisodeHeader":
                            return hit(text="Episode 1")
                        if node == "OCR_AutoStoryStageActionBtn":
                            return hit(box=(1600, 960, 130, 40), text="准备战斗")
                    elif frame == "team_prepare":
                        if node == "OCR_AutoStoryStartMission":
                            return hit(box=(1659, 972, 129, 45), text="进行任务")
                    elif frame == "stop_frame" and node == target:
                        return hit()
                    return miss()

                clock = FakeClock()
                ctx = FakeContext(frames, recognize)
                runner = mod.AutoStoryRunner(ctx, max_stages=0, clock=clock, sleep=clock.sleep)
                with mock.patch.object(mod, "_recover_network", return_value="ok"), mock.patch.object(
                    mod, "safe_return_home"
                ) as mock_return_home:
                    self.assertFalse(runner.run())
                    mock_return_home.assert_not_called()

    def test_story_cutscene_without_skip_triggers_long_press(self):
        frames = ["target_story"] + ["cutscene"] * 25 + ["back_to_chapter"]

        def recognize(node, frame):
            if frame == "target_story":
                if node == "OCR_AutoStoryEpisodeHeader":
                    return hit(text="Episode 1")
                if node == "OCR_AutoStoryStageActionBtn":
                    return hit(box=(1600, 960, 130, 40), text="观看故事")
            elif frame == "back_to_chapter":
                if node == "OCR_AutoStoryEpisodeHeader":
                    return hit(text="Episode 1")
            return miss()

        clock = FakeClock()
        ctx = FakeContext(frames, recognize)
        runner = mod.AutoStoryRunner(
            ctx,
            max_stages=1,
            back_to_home=False,
            story_long_press_after=1.0,
            long_press_cooldown=1.0,
            clock=clock,
            sleep=clock.sleep,
        )
        with mock.patch.object(mod, "_recover_network", return_value="ok"):
            ok = runner.run()

        self.assertTrue(ok)
        self.assertIn(("touch_down", mod.LONG_PRESS_X, mod.LONG_PRESS_Y), ctx.controller.events)
        self.assertIn(("touch_up",), ctx.controller.events)

    def test_dimmed_rank_up_and_clear_handled_even_when_pause_icon_hits(self):
        frames = [
            "target_battle",
            "team_prepare",
            "dimmed_rank_up",
            "reward_confirm",
            "back_to_chapter",
        ]

        def recognize(node, frame):
            if frame == "target_battle":
                if node == "OCR_AutoStoryEpisodeHeader":
                    return hit(text="Episode 1")
                if node == "OCR_AutoStoryStageActionBtn":
                    return hit(box=(1600, 960, 130, 40), text="准备战斗")
            elif frame == "team_prepare":
                if node == "OCR_AutoStoryStartMission":
                    return hit(box=(1659, 972, 129, 45), text="进行任务")
            elif frame == "dimmed_rank_up":
                if node == "Find_BattlePauseIcon":
                    return hit()
                if node == "OCR_AccountRankUp":
                    return hit(box=(680, 900, 560, 80), text="账号Rank提升")
            elif frame == "reward_confirm":
                if node == "Find_BattleRewardConfirm":
                    return hit(box=(1650, 960, 120, 40), text="确认")
            elif frame == "back_to_chapter":
                if node == "OCR_AutoStoryEpisodeHeader":
                    return hit(text="Episode 1")
            return miss()

        clock = FakeClock()
        ctx = FakeContext(frames, recognize)
        runner = mod.AutoStoryRunner(ctx, max_stages=1, back_to_home=False, clock=clock, sleep=clock.sleep)
        with mock.patch.object(mod, "_recover_network", return_value="ok"):
            ok = runner.run()

        self.assertTrue(ok)
        clicks = [(e[1], e[2]) for e in ctx.controller.events if e[0] == "click"]
        self.assertIn((960, 940), clicks)

    def test_post_settlement_center_ok_and_leave_arrow(self):
        frames = [
            "target_battle",
            "team_prepare",
            "reward_confirm",
            "unlock_ok_with_dimmed_pause",
            "leave_arrow_page",
            "back_to_chapter",
        ]

        def recognize(node, frame):
            if frame == "target_battle":
                if node == "OCR_AutoStoryEpisodeHeader":
                    return hit(text="Episode 1")
                if node == "OCR_AutoStoryStageActionBtn":
                    return hit(box=(1600, 960, 130, 40), text="准备战斗")
            elif frame == "team_prepare":
                if node == "OCR_AutoStoryStartMission":
                    return hit(box=(1659, 972, 129, 45), text="进行任务")
            elif frame == "reward_confirm":
                if node == "Find_BattleRewardConfirm":
                    return hit(box=(1650, 960, 120, 40), text="确认")
            elif frame == "unlock_ok_with_dimmed_pause":
                if node == "Find_BattlePauseIcon":
                    return hit()
                if node == "OCR_AutoStoryCenterOk":
                    return hit(box=(934, 752, 49, 42), text="OK")
            elif frame == "leave_arrow_page":
                if node == "Find_BattlePauseIcon":
                    return hit()
                if node == "Find_BattleLeaveArrow":
                    return hit(box=(40, 960, 60, 60))
            elif frame == "back_to_chapter":
                if node == "OCR_AutoStoryEpisodeHeader":
                    return hit(text="Episode 1")
            return miss()

        clock = FakeClock()
        ctx = FakeContext(frames, recognize)
        runner = mod.AutoStoryRunner(ctx, max_stages=1, back_to_home=False, clock=clock, sleep=clock.sleep)
        with mock.patch.object(mod, "_recover_network", return_value="ok"):
            ok = runner.run()

        self.assertTrue(ok)
        clicks = [(e[1], e[2]) for e in ctx.controller.events if e[0] == "click"]
        self.assertIn((958, 773), clicks)  # 解锁缘分 OK
        self.assertIn((70, 990), clicks)   # 左下角离开箭头

    def test_enters_episode_from_home_and_returns_home_when_done(self):
        frames = [
            "home_lobby",
            "target_story",
            "story_skip",
            "story_confirm",
            "back_to_chapter",
        ]

        def recognize(node, frame):
            if frame == "home_lobby":
                if node == "OCR_AutoStoryHomeEpisode":
                    return hit(box=(1689, 248, 167, 61), text="Episode")
            elif frame == "target_story":
                if node == "OCR_AutoStoryEpisodeHeader":
                    return hit(text="Episode 1")
                if node == "OCR_AutoStoryStageActionBtn":
                    return hit(box=(1600, 960, 130, 40), text="观看故事")
            elif frame == "story_skip":
                if node == "OCR_AutoStorySkipBtn":
                    return hit(box=(1769, 26, 123, 60), text="跳过")
            elif frame == "story_confirm":
                if node == "Find_AutoStorySkipConfirm":
                    return hit(box=(1088, 668, 67, 42), text="确认")
            elif frame == "back_to_chapter":
                if node == "OCR_AutoStoryEpisodeHeader":
                    return hit(text="Episode 1")
            return miss()

        clock = FakeClock()
        ctx = FakeContext(frames, recognize)
        runner = mod.AutoStoryRunner(ctx, max_stages=1, back_to_home=True, clock=clock, sleep=clock.sleep)
        with mock.patch.object(mod, "_recover_network", return_value="ok"), mock.patch.object(
            mod, "safe_return_home", return_value=True
        ) as mock_return_home:
            ok = runner.run()

        self.assertTrue(ok)
        self.assertEqual(runner.completed_stages, 1)
        clicks = [(e[1], e[2]) for e in ctx.controller.events if e[0] == "click"]
        self.assertIn((1772, 278), clicks)  # 从大厅点击 Episode 入口
        mock_return_home.assert_called_once()

    def test_tutorial_skip_button_clicked_before_stage_action(self):
        frames = [
            "tutorial_overlay",
            "target_story",
            "story_skip",
            "story_confirm",
            "back_to_chapter",
        ]

        def recognize(node, frame):
            if frame == "tutorial_overlay":
                if node == "OCR_AutoStoryTutorialSkip":
                    return hit(box=(1680, 26, 134, 46), text="跳过教学")
                if node == "OCR_AutoStoryEpisodeHeader":
                    return hit(text="Episode 1")
                if node == "OCR_AutoStoryStageActionBtn":
                    return hit(box=(1600, 960, 130, 40), text="准备战斗")
            elif frame == "target_story":
                if node == "OCR_AutoStoryEpisodeHeader":
                    return hit(text="Episode 1")
                if node == "OCR_AutoStoryStageActionBtn":
                    return hit(box=(1600, 960, 130, 40), text="观看故事")
            elif frame == "story_skip":
                if node == "OCR_AutoStorySkipBtn":
                    return hit(box=(1769, 26, 123, 60), text="跳过")
            elif frame == "story_confirm":
                if node == "Find_AutoStorySkipConfirm":
                    return hit(box=(1088, 668, 67, 42), text="确认")
            elif frame == "back_to_chapter":
                if node == "OCR_AutoStoryEpisodeHeader":
                    return hit(text="Episode 1")
            return miss()

        clock = FakeClock()
        ctx = FakeContext(frames, recognize)
        runner = mod.AutoStoryRunner(ctx, max_stages=1, back_to_home=False, clock=clock, sleep=clock.sleep)
        with mock.patch.object(mod, "_recover_network", return_value="ok"):
            ok = runner.run()

        self.assertTrue(ok)
        clicks = [(e[1], e[2]) for e in ctx.controller.events if e[0] == "click"]
        self.assertEqual(clicks[0], (1747, 49))  # 优先点击跳过教学，而不是穿透点准备战斗

    def test_network_recovery_probe_has_cooldown(self):
        clock = FakeClock(start=0.0)
        ctx = FakeContext(["unknown"], lambda node, frame: miss())
        runner = mod.AutoStoryRunner(ctx, max_stages=0, back_to_home=False, clock=clock, sleep=clock.sleep)
        with mock.patch.object(mod, "_recover_network", return_value="ok") as mock_net:
            clock.now = 2.0
            runner._try_network_recovery("unknown")
            clock.now = 3.0
            runner._try_network_recovery("unknown")
            clock.now = 5.4
            runner._try_network_recovery("unknown")
            clock.now = 5.6
            runner._try_network_recovery("unknown")

        self.assertEqual(mock_net.call_count, 2)

    def test_skip_confirm_blocks_skip_btn_and_recovers_from_pause_menu(self):
        frames = [
            "target_battle",
            "team_prepare",
            "mid_story_confirm",
            "skip_btn_residual_right_after_confirm",
            *["wait_gap"] * 7,
            "abort_confirm_popup",
            *["wait_gap"] * 7,
            "pause_menu",
            "reward_confirm",
            "back_to_chapter",
        ]

        def recognize(node, frame):
            if frame == "target_battle":
                if node == "OCR_AutoStoryEpisodeHeader":
                    return hit(text="Episode 1")
                if node == "OCR_AutoStoryStageActionBtn":
                    return hit(box=(1600, 960, 130, 40), text="准备战斗")
            elif frame == "team_prepare":
                if node == "OCR_AutoStoryStartMission":
                    return hit(box=(1659, 972, 129, 45), text="进行任务")
            elif frame == "mid_story_confirm":
                if node == "Find_AutoStorySkipConfirm":
                    return hit(box=(1088, 668, 67, 42), text="确认")
            elif frame == "skip_btn_residual_right_after_confirm":
                if node == "OCR_AutoStorySkipBtn":
                    return hit(box=(1769, 26, 123, 60), text="跳过>")
            elif frame == "abort_confirm_popup":
                if node == "Find_AutoStoryAbortCancel":
                    return hit(box=(763, 668, 72, 41), text="取消")
            elif frame == "pause_menu":
                if node == "Find_AutoStoryPauseResume":
                    return hit(box=(921, 731, 72, 40), text="返回")
            elif frame == "reward_confirm":
                if node == "Find_BattleRewardConfirm":
                    return hit(box=(1650, 960, 120, 40), text="确认")
            elif frame == "back_to_chapter":
                if node == "OCR_AutoStoryEpisodeHeader":
                    return hit(text="Episode 1")
            return miss()

        clock = FakeClock()
        ctx = FakeContext(frames, recognize)
        runner = mod.AutoStoryRunner(ctx, max_stages=1, back_to_home=False, clock=clock, sleep=clock.sleep)
        with mock.patch.object(mod, "_recover_network", return_value="ok"):
            ok = runner.run()

        self.assertTrue(ok)
        clicks = [(e[1], e[2]) for e in ctx.controller.events if e[0] == "click"]
        self.assertNotIn((1830, 56), clicks)  # 跳过确认后 1.8s 内不误点右上角
        self.assertIn((799, 688), clicks)     # 退出/重开确认弹窗点取消
        self.assertIn((957, 751), clicks)     # 暂停菜单点返回恢复战斗


if __name__ == "__main__":
    unittest.main()
