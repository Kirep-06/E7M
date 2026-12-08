import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

import jsonc

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent.actions.altar_action import ALTAR_CONFIG_NODES, ALTAR_NAMES, PARAM_NAMES as ALTAR_PARAMS, resolve_difficulty as resolve_altar_difficulty
from agent.actions.arena_pvp_action import ARENA_PVP_CONFIG_NODES, ArenaPvpOptions
from agent.core.agent_common import parse_strict_param
from agent.domains.battle_common import BattleOptions, merge_config_attach
from agent.actions.hunt_action import HUNT_CONFIG_NODES, HUNT_NAMES, resolve_difficulty as resolve_hunt_difficulty
from agent.actions.rift_action import RIFT_CONFIG_NODES, RIFT_DIFFICULTIES, RIFT_PARAMS
from agent.actions.side_story_action import SIDE_STORY_CONFIG_NODES, parse_options as parse_side_story_options


def _load_all_pipeline_nodes() -> dict:
    nodes = {}
    for path in sorted((ROOT / "assets" / "resource" / "pipeline").glob("*.json")):
        data = jsonc.loads(path.read_text(encoding="utf-8"))
        nodes.update(data)
    return nodes


class _FakeContext:
    def __init__(self, nodes: dict):
        self._nodes = nodes

    def get_node_data(self, name: str):
        return self._nodes.get(name)


class InterfaceOptionsTests(unittest.TestCase):
    def setUp(self):
        self.interface = jsonc.loads((ROOT / "assets" / "interface.json").read_text(encoding="utf-8"))
        self.nodes = _load_all_pipeline_nodes()

    def test_world_boss_lobby_checks_small_regions_before_fallbacks(self):
        title, detail = self.nodes["OCR_WorldBossLobby"]["recognition"]["param"]["all_of"]
        self.assertEqual(title, "OCR_WorldBossLobbyTitle")
        self.assertEqual(detail["recognition"]["param"]["any_of"], [
            "OCR_WorldBossChallenge", "OCR_WorldBossCooldown", "OCR_WorldBossRemainingRatio",
            "OCR_WorldBossStaminaBlocked", "OCR_WorldBossClosedNotice", "OCR_WorldBossExhausted",
            "OCR_WorldBossRemaining", "OCR_WorldBossSupportEntry",
        ])

    def test_parse_strict_param_accepts_json_null(self):
        self.assertEqual(parse_strict_param(None), {})
        self.assertEqual(parse_strict_param(""), {})
        self.assertEqual(parse_strict_param("null"), {})
        self.assertEqual(parse_strict_param("  null  "), {})
        with self.assertRaises(ValueError):
            parse_strict_param("[1, 2]")
        with self.assertRaises(ValueError):
            parse_strict_param("123")

    def test_merge_config_attach_prefers_explicit_param(self):
        ctx = _FakeContext({
            "NodeA": {"attach": {"mode": "epilogue", "max_runs": 10}},
            "NodeB": {"attach": {"refill_mode": "none"}},
        })
        merged = merge_config_attach(ctx, {"mode": "current"}, ("NodeA", "NodeB"))
        self.assertEqual(merged, {"mode": "current", "max_runs": 10, "refill_mode": "none"})

    def test_all_select_and_switch_options_override_existing_config_nodes(self):
        options = self.interface["option"]
        visited = set()

        def check_option(opt_name: str, owner: str):
            self.assertIn(opt_name, options, f"{owner} 引用了未定义选项 {opt_name}")
            if opt_name in visited:
                return
            visited.add(opt_name)
            opt = options[opt_name]
            opt_type = opt.get("type")
            if opt_type in ("select", "switch"):
                case_names = {case["name"] for case in opt["cases"]}
                self.assertIn(opt["default_case"], case_names, f"{opt_name} default_case 无效")
                for case in opt["cases"]:
                    override = case.get("pipeline_override", {})
                    self.assertTrue(override, f"{opt_name}/{case['name']} 缺少 pipeline_override")
                    for node_name in override:
                        self.assertIn(node_name, self.nodes, f"{opt_name} 覆写的节点 {node_name} 不存在")
                    for sub_opt in case.get("option", []):
                        check_option(sub_opt, f"{opt_name}/{case['name']}")
            elif opt_type == "input":
                for node_name in opt.get("pipeline_override", {}):
                    self.assertIn(node_name, self.nodes, f"{opt_name} 覆写的节点 {node_name} 不存在")

        for task in self.interface["task"]:
            for opt_name in task.get("option", []):
                check_option(opt_name, f"任务 {task['name']}")
        self.assertEqual(visited, set(options), "interface.json 存在未被任何任务引用的孤立选项")

    def test_config_nodes_produce_valid_task_options(self):
        ctx = _FakeContext(self.nodes)

        arena_param = merge_config_attach(ctx, {}, ARENA_PVP_CONFIG_NODES)
        arena_opt = ArenaPvpOptions.from_param(arena_param)
        self.assertEqual(arena_opt.max_runs, 1)
        self.assertTrue(arena_opt.buy_flag_with_friendship)

        hunt_param = merge_config_attach(ctx, {}, HUNT_CONFIG_NODES)
        self.assertIn(hunt_param["hunt_type"], HUNT_NAMES)
        self.assertEqual(resolve_hunt_difficulty(hunt_param), "讨伐地狱级")
        self.assertEqual(BattleOptions.from_param(hunt_param).max_runs, 1)

        altar_param = merge_config_attach(ctx, {}, ALTAR_CONFIG_NODES)
        self.assertFalse(altar_param.keys() - ALTAR_PARAMS)
        self.assertIn(altar_param["altar_type"], ALTAR_NAMES)
        self.assertEqual(resolve_altar_difficulty(altar_param["difficulty"]), "地狱级")
        self.assertEqual(BattleOptions.from_param(altar_param).max_runs, 1)

        rift_param = merge_config_attach(ctx, {}, RIFT_CONFIG_NODES)
        self.assertFalse(rift_param.keys() - RIFT_PARAMS)
        self.assertIn(rift_param["difficulty"], RIFT_DIFFICULTIES)
        self.assertEqual(BattleOptions.from_param(rift_param).max_runs, 1)

        side_param = merge_config_attach(ctx, {}, SIDE_STORY_CONFIG_NODES)
        mode, options, return_only = parse_side_story_options(side_param)
        self.assertEqual(mode, "epilogue")
        self.assertEqual(options.max_runs, 1)
        self.assertFalse(return_only)

    def test_every_select_case_value_is_accepted_by_agent(self):
        options = self.interface["option"]
        self.assertEqual(resolve_hunt_difficulty({"difficulty": "hell"}, "ogre"), "讨伐异界")
        self.assertEqual(resolve_hunt_difficulty({"difficulty": "intermediate"}, "ogre"), "讨伐异界")
        self.assertEqual(resolve_altar_difficulty("beginner"), "初级")
        self.assertEqual(resolve_altar_difficulty("初级"), "初级")
        self.assertEqual(resolve_altar_difficulty("精灵祭坛初级"), "初级")

        if "讨伐类型" in options:
            for case in options["讨伐类型"]["cases"]:
                self.assertIn(case["pipeline_override"]["HuntTypeConfig"]["attach"]["hunt_type"], HUNT_NAMES)
                if case["name"] == "食人魔":
                    self.assertNotIn("讨伐难度", case.get("option", []))
                    self.assertEqual(
                        case["pipeline_override"]["HuntDifficultyConfig"]["attach"]["difficulty"],
                        "otherworldly",
                    )
                else:
                    self.assertIn("讨伐难度", case.get("option", []))
            hunt_type_names = [case["name"] for case in options["讨伐类型"]["cases"]]
            self.assertIn("食人魔", hunt_type_names)
        if "讨伐难度" in options:
            for case in options["讨伐难度"]["cases"]:
                resolve_hunt_difficulty(case["pipeline_override"]["HuntDifficultyConfig"]["attach"])
            hunt_diff_names = [case["name"] for case in options["讨伐难度"]["cases"]]
            self.assertEqual(hunt_diff_names, ["中级", "上级", "地狱级", "异界"])
        if "祭坛属性" in options:
            for case in options["祭坛属性"]["cases"]:
                val = case["pipeline_override"]["AltarTypeConfig"]["attach"]["altar_type"]
                self.assertIn(val, ALTAR_NAMES)
        if "祭坛难度" in options:
            for case in options["祭坛难度"]["cases"]:
                resolve_altar_difficulty(case["pipeline_override"]["AltarDifficultyConfig"]["attach"]["difficulty"])
            altar_diff_names = [case["name"] for case in options["祭坛难度"]["cases"]]
            self.assertEqual(altar_diff_names, ["初级", "中级", "上级", "地狱级"])
        if "异界之隙难度" in options:
            for case in options["异界之隙难度"]["cases"]:
                self.assertIn(
                    case["pipeline_override"]["RiftDifficultyConfig"]["attach"]["difficulty"],
                    RIFT_DIFFICULTIES,
                )
            rift_diff_names = [case["name"] for case in options["异界之隙难度"]["cases"]]
            self.assertEqual(rift_diff_names, ["中级", "上级", "地狱级"])
        if "刷本运行模式" in options:
            for case in options["刷本运行模式"]["cases"]:
                mode, _, _ = parse_side_story_options(case["pipeline_override"]["SideStoryModeConfig"]["attach"])
                self.assertIn(mode, ("epilogue", "current"))
        if "竞技场每周结算奖励" in options:
            reward_names = [case["name"] for case in options["竞技场每周结算奖励"]["cases"]]
            self.assertEqual(reward_names, ["天空石", "神秘奖牌"])


if __name__ == "__main__":
    unittest.main()
