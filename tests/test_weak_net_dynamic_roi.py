import copy
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from agent.core.weak_net import FrameSession


class DynamicRoiTests(unittest.TestCase):
    def setUp(self):
        self.image = np.zeros((1080, 1920, 3), dtype=np.uint8)
        controller = Mock()
        controller.post_screencap.return_value.wait.return_value.get.return_value = self.image
        item = SimpleNamespace(box=[2, 3, 7, 9])
        self.run_reco = Mock(return_value=SimpleNamespace(
            hit=True, box=(2, 3, 7, 9), best_result=item, all_results=[item], filtered_results=(item,),
        ))
        self.context = SimpleNamespace(tasker=SimpleNamespace(controller=controller, stopping=False),
                                       run_recognition=self.run_reco)
        self.screen = FrameSession(self.context, RuntimeError)
        self.frame = self.screen.capture()

    def test_dynamic_crop_preserves_options_and_maps_every_box(self):
        for kind, options in (("OCR", {"expected": ["123"], "only_rec": True}),
                              ("TemplateMatch", {"template": ["coin.png"], "threshold": [0.9]})):
            with self.subTest(kind=kind):
                param = {**options, "roi": [1260, 15, 220, 60], "order_by": "Score", "index": 1}
                override = {"N": {"recognition": {"type": kind, "param": param}}}
                original = copy.deepcopy(override)
                self.image[15, 1260] = 123
                result = self.screen.recognize(self.frame, "N", override)
                _, crop, local = self.run_reco.call_args.args
                self.assertEqual(crop.nbytes, 39600)
                self.assertTrue((crop[0, 0] == 123).all())
                self.assertFalse(np.shares_memory(self.image, crop))
                self.assertEqual(local, {"N": {"recognition": {
                    "type": kind, "param": {**param, "roi": [0, 0, 220, 60]},
                }}})
                self.assertEqual(override, original)
                self.assertEqual(result.box, (1262, 18, 7, 9))
                for item in (result.best_result, *result.all_results, *result.filtered_results):
                    self.assertEqual(item.box, [1262, 18, 7, 9])
                self.assertIs(self.screen.recognize(self.frame, "N", original), result)
                self.run_reco.assert_called_once()
                self.run_reco.reset_mock()

    def test_expected_only_inherits_static_roi(self):
        self.context.get_node_data = lambda node: {"recognition": {
            "type": "OCR", "param": {"roi": (1910, 1060, 10, 20)},
        }}
        override = {"N": {"recognition": {"param": {"expected": ["coin"]}}}}
        self.screen.recognize(self.frame, "N", override)
        _, image, local = self.run_reco.call_args.args
        self.assertEqual(image.shape, (20, 10, 3))
        self.assertEqual(local, {"N": {"recognition": {"param": {"expected": ["coin"], "roi": [0, 0, 10, 20]}}}})

    def test_explicit_type_can_replace_composite_or_missing_base(self):
        override = {"N": {"recognition": {"type": "OCR", "param": {"roi": [0, 0, 10, 20]}}}}
        for data in ({"recognition": {"type": "Or"}}, None):
            with self.subTest(data=data):
                self.context.get_node_data = Mock(return_value=data)
                self.screen.recognize(self.screen.capture(), "N", override)
                self.assertEqual(self.run_reco.call_args.args[1].shape, (20, 10, 3))

    def test_native_zero_roi_offset_keeps_fixed_template_crop(self):
        self.context.get_node_data = Mock(return_value={"recognition": {
            "type": "TemplateMatch", "param": {"roi": [950, 600, 340, 180], "roi_offset": [0, 0, 0, 0]},
        }})
        self.assertEqual(self.screen.find_box(self.frame, "N"), (952, 603, 7, 9))
        _, image, local = self.run_reco.call_args.args
        self.assertEqual(image.shape, (180, 340, 3))
        self.assertEqual(local, {"N": {"recognition": {"param": {"roi": [0, 0, 340, 180]}}}})
        self.assertTrue(self.screen.visible(self.frame, "N"))
        self.run_reco.assert_called_once()

    def test_unsafe_overrides_keep_original_image_and_arguments(self):
        base = {"recognition": {"type": "OCR", "param": {"roi": [1, 2, 3, 4]}}}

        def change(**param):
            return {"N": {"recognition": {"param": param}}}

        expected = change(expected=["coin"])
        cases = [(base, change(roi=roi)) for roi in (
            [-1, 1, 4, 4], [1, -1, 4, 4], [1, 1, 0, 4], [1, 1, 4, -1],
            [1919, 0, 2, 1], [0, 1079, 1, 2], "Anchor", [True, 1, 1, 1], [1, 2, 3],
            [0, 0, 1728, 1080],
        )]
        cases.extend([
            (base, change(roi_offset=[0, 0, 0, 0])),
            ({"recognition": {"type": "OCR", "param": {"roi_offset": [1, 0, 0, 0]}}},
             change(roi=[1, 2, 3, 4])),
            ({**base, "inverse": True}, expected),
            (base, {**expected, "Other": {}}),
            (base, {"N": {**expected["N"], "inverse": True}}),
            (None, change(roi=[1, 2, 3, 4])),
        ])
        cases.extend(({"recognition": {"type": kind}}, change(roi=[1, 2, 3, 4]))
                     for kind in ("Or", "And", "Custom"))
        for data, override in cases:
            with self.subTest(data=data, override=override):
                self.context.get_node_data = Mock(return_value=data)
                self.screen.recognize(self.screen.capture(), "N", override)
                _, image, passed = self.run_reco.call_args.args
                self.assertIs(image, self.image)
                self.assertIs(passed, override)
