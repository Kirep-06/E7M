import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import check_resource  # noqa: E402


class CheckResourceRulesTest(unittest.TestCase):
    def _make_bundle(self, tmp: Path, name: str = "resource") -> Path:
        root = tmp / name
        (root / "pipeline").mkdir(parents=True, exist_ok=True)
        (root / "image" / "demo").mkdir(parents=True, exist_ok=True)
        return root

    def test_real_resource_passes_rules(self) -> None:
        errors = check_resource.check_pipeline_rules(REPO_ROOT / "assets" / "resource")
        self.assertEqual(errors, [])

    def test_valid_dual_template_order_passes(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = self._make_bundle(Path(td))
            (root / "image" / "demo" / "btn.png").write_bytes(b"png")
            (root / "image" / "demo" / "btn_cn.png").write_bytes(b"png")
            (root / "pipeline" / "demo.json").write_text(
                json.dumps(
                    {
                        "Find_DemoBtn": {
                            "recognition": {
                                "type": "TemplateMatch",
                                "param": {"template": ["demo/btn.png", "demo/btn_cn.png"]},
                            }
                        }
                    }
                ),
                encoding="utf-8",
            )
            self.assertEqual(check_resource.check_pipeline_rules(root), [])

    def test_cn_before_primary_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = self._make_bundle(Path(td))
            (root / "image" / "demo" / "btn.png").write_bytes(b"png")
            (root / "image" / "demo" / "btn_cn.png").write_bytes(b"png")
            (root / "pipeline" / "demo.json").write_text(
                json.dumps(
                    {
                        "Find_DemoBtn": {
                            "recognition": {
                                "type": "TemplateMatch",
                                "param": {"template": ["demo/btn_cn.png", "demo/btn.png"]},
                            }
                        }
                    }
                ),
                encoding="utf-8",
            )
            errors = check_resource.check_pipeline_rules(root)
            self.assertTrue(any("必须排在" in e for e in errors), errors)

    def test_standalone_cn_template_and_orphan_file_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = self._make_bundle(Path(td))
            (root / "image" / "demo" / "btn_cn.png").write_bytes(b"png")
            (root / "pipeline" / "demo.json").write_text(
                json.dumps(
                    {
                        "Find_DemoBtn": {
                            "recognition": {
                                "type": "TemplateMatch",
                                "param": {"template": "demo/btn_cn.png"},
                            }
                        }
                    }
                ),
                encoding="utf-8",
            )
            errors = check_resource.check_pipeline_rules(root)
            self.assertTrue(any("禁止单独使用" in e for e in errors), errors)
            self.assertTrue(any("孤儿" in e for e in errors), errors)

    def test_or_mixing_template_and_ocr_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = self._make_bundle(Path(td))
            (root / "pipeline" / "demo.json").write_text(
                json.dumps(
                    {
                        "Find_Popup": {
                            "recognition": {
                                "type": "Or",
                                "param": {
                                    "any_of": [
                                        {
                                            "recognition": {
                                                "type": "TemplateMatch",
                                                "param": {"template": "demo/btn.png"},
                                            }
                                        },
                                        {
                                            "recognition": {
                                                "type": "OCR",
                                                "param": {"expected": "确认"},
                                            }
                                        },
                                    ]
                                },
                            }
                        }
                    }
                ),
                encoding="utf-8",
            )
            errors = check_resource.check_pipeline_rules(root)
            self.assertTrue(any("混用 TemplateMatch 与 OCR" in e for e in errors), errors)

    def test_composite_rejects_inverse_children_at_any_depth(self) -> None:
        negative = {"recognition": {"type": "DirectHit"}, "inverse": True}
        composite = {
            "recognition": {"type": "And", "param": {"all_of": [
                "Negative",
                {"recognition": {"type": "Or", "param": {"any_of": ["Negative", negative, "Positive"]}}},
            ]}},
        }
        with tempfile.TemporaryDirectory() as td:
            root = self._make_bundle(Path(td))
            (root / "pipeline" / "children.json").write_text(
                json.dumps({"Negative": negative, "Positive": negative | {"inverse": False}}),
                encoding="utf-8",
            )
            (root / "pipeline" / "parent.json").write_text(
                json.dumps({"Composite": composite}), encoding="utf-8",
            )
            errors = check_resource.check_pipeline_rules(root)
            self.assertEqual([error.split(": ")[0] for error in errors], [
                "pipeline/parent.json::Composite.all_of[0]",
                "pipeline/parent.json::Composite.all_of[1].any_of[0]",
                "pipeline/parent.json::Composite.all_of[1].any_of[1]",
            ])
            self.assertTrue(all("inverse: true" in error for error in errors))


if __name__ == "__main__":
    unittest.main()
