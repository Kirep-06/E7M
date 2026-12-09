import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent.actions import abyss_action as mod  # noqa: E402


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


class AbyssAutoRunnerTests(unittest.TestCase):
    def test_full_flow_from_home_chains_two_floors_and_returns_home(self):
        frames = [
            "home",
            "battle_list_page1",
            "battle_list_page2",
            "abyss_mode",
            "abyss_mode_transition_header_only",
            "abyss_floor",
            "abyss_prepare",
            "in_battle_1",
            "clear_floor_1_with_dimmed_pause",
            "abyss_prepare_2",
            "in_battle_2",
            "clear_floor_2_with_dimmed_pause",
        ]

        def recognize(node, frame):
            if frame == "home" and node == "OCR_AbyssHomeBattle":
                return hit(box=(1770, 460, 90, 50), text="战斗")
            if frame == "battle_list_page1" and node == "Find_AbyssBattleList":
                return hit(box=(90, 30, 90, 45), text="战斗")
            if frame == "battle_list_page2":
                if node == "Find_AbyssBattleList":
                    return hit(box=(90, 30, 90, 45), text="战斗")
                if node == "OCR_AbyssBattleCard":
                    return hit(box=(620, 260, 80, 40), text="深渊")
            if frame == "abyss_mode" and node == "Find_AbyssModeEntry":
                return hit(box=(1570, 380, 90, 40), text="深渊")
            if frame == "abyss_mode_transition_header_only" and node == "OCR_AbyssBattleHeader":
                # 仅有左上角「战斗」而无「一般」页签时，不得误判为战斗列表并横滑
                return hit(box=(90, 30, 90, 45), text="战斗")
            if frame == "abyss_floor" and node == "Find_AbyssSelectTeam":
                return hit(box=(1620, 960, 140, 45), text="选择队伍")
            if frame in ("abyss_prepare", "abyss_prepare_2") and node == "Find_AbyssBattleStart":
                return hit(box=(1670, 960, 140, 45), text="战斗开始")
            if frame in ("in_battle_1", "in_battle_2") and node == "Find_BattlePauseIcon":
                return hit()
            if frame in ("clear_floor_1_with_dimmed_pause", "clear_floor_2_with_dimmed_pause"):
                if node == "Find_BattlePauseIcon":
                    return hit()
                if node == "OCR_AbyssNextFloorBtn":
                    return hit(box=(1720, 960, 110, 45), text="下一层")
                if node == "OCR_AbyssResultBackBtn":
                    return hit(box=(200, 960, 90, 45), text="返回")
            return miss()

        clock = FakeClock()
        ctx = FakeContext(frames, recognize)
        runner = mod.AbyssAutoRunner(ctx, max_floors=2, back_to_home=True, clock=clock, sleep=clock.sleep)
        # 确保第 1、2 次结算帧距上次抽检 >= 1.8s
        orig_step = runner._step_battle

        def step_with_tick(img):
            if img in ("clear_floor_1_with_dimmed_pause", "clear_floor_2_with_dimmed_pause"):
                clock.now += 2.0
            return orig_step(img)

        runner._step_battle = step_with_tick
        with mock.patch.object(mod, "_recover_network", return_value="ok"), mock.patch.object(
            mod, "safe_return_home", return_value=True
        ) as mock_home:
            ok = runner.run()

        self.assertTrue(ok)
        self.assertEqual(runner.completed_floors, 2)
        swipes = [e for e in ctx.controller.events if e[0] == "swipe"]
        self.assertEqual(len(swipes), 1)  # 深渊过渡帧未误触发横滑
        clicks = [(e[1], e[2]) for e in ctx.controller.events if e[0] == "click"]
        self.assertIn((1775, 982), clicks)  # 第 1 层点下一层
        self.assertEqual(clicks.count((1740, 982)), 2)  # 两层都立即点击战斗开始
        self.assertIn((245, 982), clicks)   # 第 2 层达标点返回
        mock_home.assert_called_once()

    def test_stops_immediately_on_defeat_stamina_or_full_bag(self):
        for stop_node in ("OCR_AbyssDefeatBanner", "OCR_BattleStaminaPopup", "OCR_BattleBagFull"):
            with self.subTest(stop_node=stop_node):
                frames = ["abyss_prepare", "stop_frame"]

                def recognize(node, frame, target=stop_node):
                    if frame == "abyss_prepare" and node == "Find_AbyssBattleStart":
                        return hit(box=(1670, 960, 140, 45), text="战斗开始")
                    if frame == "stop_frame" and node == target:
                        return hit()
                    return miss()

                clock = FakeClock()
                ctx = FakeContext(frames, recognize)
                runner = mod.AbyssAutoRunner(ctx, max_floors=0, back_to_home=True, clock=clock, sleep=clock.sleep)
                with mock.patch.object(mod, "_recover_network", return_value="ok"), mock.patch.object(
                    mod, "safe_return_home"
                ) as mock_home:
                    self.assertFalse(runner.run())
                    mock_home.assert_not_called()

    def test_recovers_from_pause_menu_in_battle(self):
        frames = [
            "abyss_prepare",
            *["gap"] * 7,
            "pause_menu",
            "clear_no_next",
        ]

        def recognize(node, frame):
            if frame == "abyss_prepare" and node == "Find_AbyssBattleStart":
                return hit(box=(1670, 960, 140, 45), text="战斗开始")
            if frame == "pause_menu" and node == "Find_AutoStoryPauseResume":
                return hit(box=(921, 731, 72, 40), text="返回")
            if frame == "clear_no_next":
                if node == "OCR_AbyssClearBanner":
                    return hit(text="CLEAR")
                if node == "OCR_AbyssResultBackBtn":
                    return hit(box=(200, 960, 90, 45), text="返回")
            return miss()

        clock = FakeClock()
        ctx = FakeContext(frames, recognize)
        runner = mod.AbyssAutoRunner(ctx, max_floors=0, back_to_home=False, clock=clock, sleep=clock.sleep)
        with mock.patch.object(mod, "_recover_network", return_value="ok"):
            ok = runner.run()

        self.assertTrue(ok)
        self.assertEqual(runner.completed_floors, 1)
        clicks = [(e[1], e[2]) for e in ctx.controller.events if e[0] == "click"]
        self.assertIn((957, 751), clicks)


if __name__ == "__main__":
    unittest.main()
