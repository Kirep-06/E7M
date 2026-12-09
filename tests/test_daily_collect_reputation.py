import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from agent.actions.daily_collect_action import _DailyCollectRun, _NetRecoveryFailed
from agent.core.weak_net import ActionOutcome


class _FakeFrames:
    def __init__(self, *, claim_hits, bulk_outcomes, box_outcomes=None):
        self._claim_hits = list(claim_hits)
        self._bulk_outcomes = list(bulk_outcomes)
        self._box_outcomes = list(box_outcomes or [])
        self.calls = []
        self.capture_count = 0

    def recognize(self, frame, node):
        self.calls.append(("recognize", node))
        if node == "OCR_DailyReputationClaim":
            hit = self._claim_hits.pop(0) if self._claim_hits else False
            return SimpleNamespace(hit=hit, box=(1600, 200, 80, 45) if hit else None)
        return SimpleNamespace(hit=False, box=None)

    def dispatch_node(self, frame, node, **kwargs):
        self.calls.append(("dispatch_node", node))
        return self._bulk_outcomes.pop(0) if self._bulk_outcomes else ActionOutcome.DEFERRED

    def dispatch_box(self, frame, box, **kwargs):
        self.calls.append(("dispatch_box", box))
        return self._box_outcomes.pop(0) if self._box_outcomes else ActionOutcome.DISPATCHED

    def capture(self):
        self.capture_count += 1
        return SimpleNamespace(image=None, tag=f"captured-{self.capture_count}")


class DailyReputationClaimAllTest(unittest.TestCase):
    def _make_action(self, frames, finish_results):
        action = _DailyCollectRun.__new__(_DailyCollectRun)
        action._frames = frames
        results = list(finish_results)
        action._finish_rewards = lambda ctx, page, button, **kw: results.pop(0)
        ctx = SimpleNamespace(tasker=SimpleNamespace(stopping=False))
        return action, ctx

    def test_multi_stage_rewards_keep_using_claim_all(self):
        frames = _FakeFrames(
            claim_hits=[True, True, True, False],
            bulk_outcomes=[ActionOutcome.DISPATCHED, ActionOutcome.DISPATCHED, ActionOutcome.DISPATCHED],
        )
        f1, f2, f3 = SimpleNamespace(tag="f1"), SimpleNamespace(tag="f2"), SimpleNamespace(tag="f3")
        action, ctx = self._make_action(frames, [f1, f2, f3])

        final_frame, claimed = action._claim_reputation_page(ctx, SimpleNamespace(tag="f0"))

        self.assertTrue(claimed)
        self.assertIs(final_frame, f3)
        bulk_calls = [c for c in frames.calls if c == ("dispatch_node", "OCR_DailyReputationClaimAll")]
        box_calls = [c for c in frames.calls if c[0] == "dispatch_box"]
        self.assertEqual(len(bulk_calls), 3)
        self.assertEqual(len(box_calls), 0)

    def test_missing_claim_all_falls_back_to_single_and_stops_retrying_bulk(self):
        frames = _FakeFrames(
            claim_hits=[True, True, False],
            bulk_outcomes=[ActionOutcome.DEFERRED],
            box_outcomes=[ActionOutcome.DISPATCHED, ActionOutcome.DISPATCHED],
        )
        f1, f2 = SimpleNamespace(tag="f1"), SimpleNamespace(tag="f2")
        action, ctx = self._make_action(frames, [f1, f2])

        final_frame, claimed = action._claim_reputation_page(ctx, SimpleNamespace(tag="f0"))

        self.assertTrue(claimed)
        self.assertIs(final_frame, f2)
        bulk_calls = [c for c in frames.calls if c == ("dispatch_node", "OCR_DailyReputationClaimAll")]
        box_calls = [c for c in frames.calls if c[0] == "dispatch_box"]
        self.assertEqual(len(bulk_calls), 1)
        self.assertEqual(len(box_calls), 2)

    def test_unresponsive_claim_all_degrades_to_single_claim(self):
        frames = _FakeFrames(
            claim_hits=[True, True, False],
            bulk_outcomes=[ActionOutcome.DISPATCHED],
            box_outcomes=[ActionOutcome.DISPATCHED],
        )
        f_ok = SimpleNamespace(tag="f_ok")
        action, ctx = self._make_action(frames, [None, f_ok])

        final_frame, claimed = action._claim_reputation_page(ctx, SimpleNamespace(tag="f0"))

        self.assertTrue(claimed)
        self.assertIs(final_frame, f_ok)
        self.assertEqual(frames.capture_count, 1)
        bulk_calls = [c for c in frames.calls if c == ("dispatch_node", "OCR_DailyReputationClaimAll")]
        box_calls = [c for c in frames.calls if c[0] == "dispatch_box"]
        self.assertEqual(len(bulk_calls), 1)
        self.assertEqual(len(box_calls), 1)

    def test_unresponsive_single_claim_raises_net_recovery_failed(self):
        frames = _FakeFrames(
            claim_hits=[True],
            bulk_outcomes=[ActionOutcome.DEFERRED],
            box_outcomes=[ActionOutcome.DISPATCHED],
        )
        action, ctx = self._make_action(frames, [None])

        with self.assertRaises(_NetRecoveryFailed):
            action._claim_reputation_page(ctx, SimpleNamespace(tag="f0"))


if __name__ == "__main__":
    unittest.main()
