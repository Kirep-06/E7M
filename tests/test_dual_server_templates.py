import subprocess
import sys
import unittest
from pathlib import Path

import cv2
import jsonc
import numpy as np
from maa.controller import CustomController
from maa.library import Library
from maa.pipeline import JAnd, JRecognitionType
from maa.resource import Resource
from maa.tasker import Tasker


RESOURCE = Path(__file__).resolve().parents[1] / "assets/resource"


class RecognitionController(CustomController):
    def connect(self):
        return True

    def request_uuid(self):
        return "arena-recognition-test"


class DualServerTemplateTests(unittest.TestCase):
    def assert_template_pairs(self, pipeline, templates):
        with (RESOURCE / "pipeline" / f"{pipeline}.json").open(encoding="utf-8") as source:
            nodes = jsonc.load(source)
        for name, template in templates.items():
            with self.subTest(node=name):
                recognition = nodes[name]["recognition"]
                self.assertEqual(recognition["type"], "TemplateMatch")
                pair = [template, template.replace(".png", "_cn.png")]
                self.assertEqual(recognition["param"]["template"], pair)
                for image in pair:
                    self.assertTrue((RESOURCE / "image" / image).is_file(), image)

    def test_arena_templates_prefer_asia(self):
        self.assert_template_pairs("arena", {
            "Find_BattleStartBtn": "arena/battle_start_btn.png",
            "Find_BuyCancelBtn": "arena/buy_cancel_btn.png",
            "Find_ArenaConfirm": "arena/challenge_btn.png",
            "Find_ArenaConfirmReadyShape": "arena/challenge_btn.png",
            "Find_BuyFlagBtn": "arena/buy_flag_btn.png",
        })

    def test_daily_shop_active_templates_prefer_asia(self):
        self.assert_template_pairs("daily_shop", {
            "Find_DailyShopGeneralActive": "daily_shop/general_active.png",
            "Find_DailyShopArenaActive": "daily_shop/arena_active.png",
        })

    def test_labyrinth_shop_templates_prefer_asia(self):
        self.assert_template_pairs("labyrinth_shop", {
            "Find_LabShopTitle": "labyrinth_shop/shop_title.png",
            "Find_LabBuyButton": "labyrinth_shop/buy_button.png",
            "Find_LabPauseTitle": "labyrinth_shop/pause_title.png",
            "Find_LabGiveupButton": "labyrinth_shop/giveup_button.png",
            "Find_LabGiveupDialogFinish": "labyrinth_shop/giveup_dialog_finish.png",
            "Find_LabTeleportTitle": "labyrinth_shop/teleport_title.png",
            "Find_LabTeleportConfirmButton": "labyrinth_shop/teleport_confirm_button.png",
            "Find_LabTeleportCancelButton": "labyrinth_shop/teleport_cancel_button.png",
            "Find_LabBuyDialogTitle": "labyrinth_shop/buy_dialog_title.png",
            "Find_LabBuyDialogConfirm": "labyrinth_shop/buy_dialog_confirm.png",
            "Find_LabBuyDialogCancel": "labyrinth_shop/buy_dialog_cancel.png",
        })

    def test_arena_list_accepts_dim_button_but_challenge_requires_bright_green(self):
        # 全量发现会载入 AgentServer，原生识别需要独立的 Framework 进程。
        if Library.is_agent_server():
            test = f"tests.{Path(__file__).stem}.{type(self).__name__}.{self._testMethodName}"
            result = subprocess.run(
                [sys.executable, "-m", "unittest", test], cwd=RESOURCE.parents[1],
                capture_output=True, text=True, timeout=20,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            return
        template_dir = RESOURCE / "image/arena"
        controller = RecognitionController()
        self.assertTrue(controller.post_connection().wait().status.succeeded)
        resource = Resource()
        self.assertTrue(resource.post_bundle(RESOURCE).wait().status.succeeded)
        tasker = Tasker()
        self.assertTrue(tasker.bind(resource, controller))

        for name in ("challenge_btn.png", "challenge_btn_cn.png"):
            button = cv2.imread(str(template_dir / name), cv2.IMREAD_COLOR)
            h, w = button.shape[:2]
            for x, y, brightness in ((770, 930, 1.0), (787, 943, 0.95), (787, 943, 0.9), (770, 930, 0.55)):
                with self.subTest(template=name, x=x, y=y, brightness=brightness):
                    frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
                    frame[y:y + h, x:x + w] = (button * brightness).astype(np.uint8)
                    for node, expected in (
                        ("Find_ArenaConfirm", True),
                        ("Find_ArenaConfirmReadyShape", True),
                        ("Find_ArenaConfirmReady", brightness >= 0.95),
                    ):
                        job = tasker.post_recognition(JRecognitionType.And, JAnd(all_of=[node]), frame)
                        result = job.wait().get().nodes[-1].recognition
                        self.assertEqual(result.hit, expected, node)
                        if expected:
                            self.assertEqual(tuple(result.box), (x, y, w, h), node)
