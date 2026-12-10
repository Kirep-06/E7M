import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import jsonc

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent.core.agent_common import _ControllerActionFailed
from agent.actions.arena_npc_action import ArenaCore
from agent.actions.daily_collect_action import _DailyCollectRun
from agent.actions.pet_daily_action import _PetDailyRun
from agent.actions.sanctuary_action import _SanctuaryRun
from agent.actions.world_boss_action import _WorldBossRun
from agent.domains.guild.runner import _GuildRun


class NavigationHomeIsolationTests(unittest.TestCase):
    def test_navigation_error_routes_preserve_failed_status(self):
        pipeline_dir = Path(__file__).resolve().parents[1] / "assets/resource/pipeline"
        for file, error in (
            ("arena", "ArenaNavError"),
            ("daily_shop", "DailyShopNavError"),
            ("secret_shop", "SecretShopNavError"),
            ("world_boss", "WorldBossNavigationError"),
            ("labyrinth_shop", "LabyrinthShopNavError"),
        ):
            with self.subTest(pipeline=file):
                with (pipeline_dir / f"{file}.json").open(encoding="utf-8-sig") as source:
                    nodes = jsonc.load(source)
                flagged = nodes[error]
                self.assertIn("color:crimson", flagged["focus"]["Node.Action.Starting"])
                (fallback,) = flagged["next"]
                action = nodes[fallback]["action"]
                self.assertEqual(action["type"], "Custom")
                self.assertEqual(action["param"]["custom_action"], "safe_return_home")
                self.assertIs(action["param"]["custom_action_param"]["fail_after_return"], True)
                self.assertNotIn("next", nodes[fallback])
                self.assertNotIn("on_error", nodes[fallback])
                if file == "labyrinth_shop":
                    for node in ("LabyrinthShop", "LabyrinthOpenBattle", "LabyrinthOpenCard", "LabyrinthOpenCastle"):
                        self.assertIn(error, nodes[node]["on_error"])

    def test_arena_core_error_uses_protected_pipeline_recovery(self):
        path = Path(__file__).resolve().parents[1] / "assets/resource/pipeline/arena.json"
        with path.open(encoding="utf-8-sig") as source:
            nodes = jsonc.load(source)
        self.assertEqual(nodes["ArenaCore"]["on_error"], ["ArenaNavReturnHome"])
        params = nodes["ArenaNavReturnHome"]["action"]["param"]["custom_action_param"]
        self.assertEqual(params["blocked_nodes"], ["Find_InBattleIcon", "Find_BuyFlagPopup", "Find_BuyLimitFlag"])

    def test_terminal_error_nodes_preserve_failed_status(self):
        pipeline_dir = Path(__file__).resolve().parents[1] / "assets/resource/pipeline"
        for file, node in (
            ("startup", "StartupHomeFailed"),
            ("startup", "LaunchGameFailed"),
            ("daily_collect", "DailyCollectHomeError"),
            ("rift", "RiftRunFailed"),
            ("rift", "RiftPowerInsufficientFailed"),
        ):
            with self.subTest(pipeline=file, node=node):
                with (pipeline_dir / f"{file}.json").open(encoding="utf-8-sig") as source:
                    nodes = jsonc.load(source)
                action = nodes[node]["action"]
                self.assertEqual(action["type"], "Custom")
                self.assertEqual(action["param"]["custom_action"], "safe_return_home")
                self.assertEqual(action["param"]["custom_action_param"]["max_steps"], 0)
                self.assertIs(action["param"]["custom_action_param"]["fail_after_return"], True)

    def test_battle_return_home_consumes_reverify_home_and_final_check(self):
        from agent.domains.battle import BattleSession
        from agent.core.weak_net import ActionOutcome

        now = [0.0]

        def clock():
            return now[0]

        def sleep(dt):
            now[0] += dt

        ctx = SimpleNamespace(tasker=SimpleNamespace(stopping=False))
        ui = BattleSession(ctx, clock=clock)
        ui.sleep = sleep
        f1 = SimpleNamespace(image=object(), captured_at=0.0, generation=0, blocked=False)
        f2 = SimpleNamespace(image=object(), captured_at=1.0, generation=0, blocked=False)
        ui._capture_frame = Mock(side_effect=[f1])
        ui._dismiss_on_exit = Mock(return_value=None)
        ui._exit_dialog = Mock(return_value=None)
        ui.screen.visible = Mock(side_effect=lambda frame, node: frame is f2 and node == "HomeFlag")

        def fake_dispatch_key(image, method, key, *, reverify=None):
            self.assertFalse(reverify(f2))
            return ActionOutcome.DEFERRED

        ui.screen.dispatch_key = fake_dispatch_key
        self.assertTrue(ui._return_home())

        # 超时后只读终验命中 HomeFlag 也返回 True
        now[0] = 0.0
        ui2 = BattleSession(ctx, clock=clock)
        ui2.sleep = sleep
        ui2._capture_frame = Mock(side_effect=lambda: (now.__setitem__(0, now[0] + 35.0), f2)[1])
        ui2.screen.visible = Mock(side_effect=lambda frame, node: node == "HomeFlag" and now[0] > 35.0)
        self.assertTrue(ui2._return_home())


class TaskHomeIsolationTests(unittest.TestCase):
    def setUp(self):
        self.context = SimpleNamespace(tasker=SimpleNamespace(stopping=False))
        self.argv = SimpleNamespace(custom_action_param={})

    def test_arena_core_preserves_scene_until_pipeline_error(self):
        self.context.tasker.controller = Mock()
        for stopping, error in ((False, None), (False, _ControllerActionFailed("BACK 失败")), (True, None)):
            with self.subTest(stopping=stopping):
                arena = ArenaCore()
                self.context.tasker.stopping = stopping
                with (
                    patch.object(arena, "_wait_list_ready", return_value=(None, None), side_effect=error) as wait,
                    patch.object(arena, "_back_to_home") as back,
                    patch("builtins.print"),
                ):
                    self.assertFalse(arena._run(self.context, 1))
                back.assert_not_called()
                self.assertEqual(wait.call_count, int(not stopping))
        self.assertEqual(self.context.tasker.controller.mock_calls, [])

    def test_guild_entry_failure_keeps_false_after_recovery(self):
        guild = _GuildRun()
        with (
            patch.object(guild, "_enter_guild", return_value=False),
            patch.object(guild, "_cleanup_failed_entry", return_value=False),
            patch("agent.domains.guild.runner.safe_return_home", return_value=True) as recover,
        ):
            self.assertFalse(guild.run(self.context, self.argv))
        recover.assert_called_once_with(self.context)

    def test_successful_guild_handoff_keeps_the_guild_open(self):
        self.argv.custom_action_param = {"do_aid": False, "do_weekly_task": False, "back_to_home": False}
        guild = _GuildRun()
        with (
            patch.object(guild, "_enter_guild", return_value=True),
            patch.object(guild, "_check_in"),
            patch.object(guild, "_back_until", return_value=True) as back_until,
            patch("agent.domains.guild.runner.safe_return_home") as recover,
        ):
            self.assertTrue(guild.run(self.context, self.argv))
        back_until.assert_called_once_with(self.context, "OCR_GuildMain", 3)
        recover.assert_not_called()

    def test_world_boss_runtime_error_keeps_false_after_recovery(self):
        boss = _WorldBossRun()
        with (
            patch.object(boss, "_run_daily", side_effect=RuntimeError("结算失败")),
            patch("agent.actions.world_boss_action.safe_return_home", return_value=True) as recover,
            patch("builtins.print"),
        ):
            self.assertFalse(boss.run(self.context, self.argv))
        recover.assert_called_once_with(self.context, blocked_nodes=("NetWaitBanner",))

    def test_sanctuary_navigation_failure_attempts_recovery(self):
        sanctuary = _SanctuaryRun()
        with (
            patch.object(sanctuary, "_enter_sanctuary", return_value=None),
            patch("agent.actions.sanctuary_action.safe_return_home", return_value=True) as recover,
            patch("builtins.print"),
        ):
            self.assertFalse(sanctuary.run(self.context, self.argv))
        recover.assert_called_once_with(self.context)

    def test_daily_collect_keeps_original_exception_after_recovery(self):
        collect = _DailyCollectRun()
        error = ValueError("收取数据无效")
        with (
            patch.object(collect, "_free_summon", side_effect=error),
            patch("agent.actions.daily_collect_action.safe_return_home", return_value=False) as recover,
        ):
            with self.assertRaises(ValueError) as raised:
                collect.run(self.context, self.argv)
        self.assertIs(raised.exception, error)
        recover.assert_called_once_with(self.context)

    def test_pet_failure_attempts_recovery(self):
        pet = _PetDailyRun(self.context)
        with (
            patch.object(pet, "_run_daily", return_value=False),
            patch("agent.actions.pet_daily_action.safe_return_home", return_value=True) as recover,
        ):
            self.assertFalse(pet.run({}))
        recover.assert_called_once_with(self.context)
