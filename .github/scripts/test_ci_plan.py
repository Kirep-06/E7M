"""CI matrix must cover the chosen modules without narrowing unknown or shared changes."""

import json
import unittest

import ci_plan as plan


class PlanTest(unittest.TestCase):
    def test_full_and_legacy_suites(self):
        nodes = {"nodes-0", "nodes-1", "nodes-2"}
        flow = {f"flow-{i}" for i in range(12)}
        self.assertEqual(plan.expected("all"), nodes | flow)
        self.assertEqual(plan.expected("nodes"), nodes)
        self.assertEqual(plan.expected("flow"), flow)

    def test_modules_and_both_sides_of_move(self):
        forge = [
            "tests/flow/forge.py",
            "tests/flow/ArtenaForge.json",
            "tests/ArtenaForge/test_home.json",
            "assets/resource/pipeline/ArtenaForge/Flow.json",
            "agent/go-service/forge/home.go",
        ]
        self.assertEqual(plan.coverage(forge), "modules:ArtenaForge")
        self.assertEqual(
            plan.coverage([*forge, "agent/go-service/equipmentenhance/old.go"]), "modules:ArtenaForge,EquipmentEnhance"
        )
        for unknown in (
            "tests/flow/run.py",
            "assets/resource/pipeline/SecretShop/Items.json",
            "assets/resource/pipeline/Arena/Recognition.json",
            "agent/go-service/secretshop/price.go",
            "agent/go-service/forge/unknown/other.go",
            "assets/resource/pipeline/ArtenaForge/unknown/other.json",
            "tests/flow/NewModule.json",
            "agent/go-service/common/network.go",
            "assets/resource/pipeline/SceneManager/SceneForge.json",
            "assets/resource/image/Arena/AutoSkillBlue.png",
            "assets/resource/image/ArtenaForge/Unknown.png",
        ):
            with self.subTest(unknown=unknown):
                self.assertEqual(plan.coverage([*forge, unknown]), "all")

    def test_cross_module_recovery(self):
        forge = set(plan.affected_cases({"ArtenaForge"}))
        self.assertIn("forge-skills-level-finish-video91", forge)
        self.assertIn("explore-forge-resume-clear", forge)
        self.assertNotIn("shop-refresh-31", forge)
        self.assertIn("forge-from-exploration-map", set(plan.affected_cases({"DimensionalExploration"})))
        self.assertIn("mailbox-exit-unknown", set(plan.affected_cases({"ShopEnergy"})))

    def test_dynamic_shards(self):
        for suite in plan.SUITES:
            with self.subTest(suite=suite):
                selection = "modules:" + suite
                names = set(plan.affected_cases({suite}))
                source = json.loads((plan.FLOW / (suite + ".json")).read_text(encoding="utf-8"))
                self.assertTrue({c["name"] for c in source["cases"] if not c.get("local")} <= names)
                count = plan.flow_count(selection)
                self.assertTrue(1 <= count <= min(12, len(names)))
                nodes = {f"nodes-{i}" for i in range(5 if count <= 6 else 3)}
                self.assertEqual(plan.expected(selection), {f"flow-{i}" for i in range(count)} | nodes)

    def test_invalid_selection(self):
        for selection in ("", "modules:", "modules:Unknown", "modules:Arena,Arena", "bad:Arena"):
            with self.subTest(selection=selection), self.assertRaises(ValueError):
                plan.expected(selection)
