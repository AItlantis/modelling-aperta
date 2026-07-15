"""Tests for Phase 5 imagery evidence scaffold (spec §14).

Covers: hotspot scoring from non-imagery signals, mandatory provenance on
observations, the forbidden-sole-source guard (§14.3), and the review gate that
forbids auto-approving low-confidence observations (DG3).

Run with:
    python -m unittest tests.test_imagery_evidence
"""

from __future__ import annotations

import unittest

from aperta.imagery_evidence import (
    ClaimType,
    EvidenceObservation,
    HotspotSignal,
    ImageryProvenanceError,
    make_observation,
    review_observation,
    score_hotspots,
)
from aperta.network_entities import ApprovalStatus


class ScoreHotspotsTest(unittest.TestCase):
    def test_higher_signal_scores_higher(self):
        signals = [
            HotspotSignal("low", duplicate_ambiguity=0.1),
            HotspotSignal("high", duplicate_ambiguity=0.9, tool_disagreement=0.8),
        ]
        ranked = score_hotspots(signals)
        self.assertEqual(ranked[0].location_id, "high")

    def test_failed_gates_add_score_and_reason(self):
        ranked = score_hotspots([HotspotSignal("x", failed_aimsun_gate=True)])
        self.assertGreaterEqual(ranked[0].score, 1.0)
        self.assertIn("failed_aimsun_gate", ranked[0].reasons)

    def test_min_score_filter(self):
        signals = [HotspotSignal("weak", junction_complexity=0.1)]
        self.assertEqual(score_hotspots(signals, min_score=5.0), [])

    def test_deterministic_order_on_ties(self):
        signals = [
            HotspotSignal("b", duplicate_ambiguity=0.5),
            HotspotSignal("a", duplicate_ambiguity=0.5),
        ]
        ranked = score_hotspots(signals)
        self.assertEqual([h.location_id for h in ranked], ["a", "b"])


class MakeObservationTest(unittest.TestCase):
    def _obs(self, **kw):
        base = dict(
            observation_id="obs:1", hotspot_id="hs:1",
            claim_type=ClaimType.MEDIAN, value={"present": True},
            observed_at="2025-06-01", source="project_ortho",
            licence="client-A", positional_accuracy_m=0.3, confidence=0.8,
        )
        base.update(kw)
        return make_observation(**base)

    def test_valid_observation_is_proposed(self):
        obs = self._obs()
        self.assertEqual(obs.approval_status, ApprovalStatus.PROPOSED)

    def test_missing_provenance_raises(self):
        with self.assertRaises(ImageryProvenanceError):
            self._obs(licence="")
        with self.assertRaises(ImageryProvenanceError):
            self._obs(observed_at="")

    def test_bad_accuracy_raises(self):
        with self.assertRaises(ImageryProvenanceError):
            self._obs(positional_accuracy_m=0.0)

    def test_forbidden_sole_source_claim_raises(self):
        with self.assertRaises(ImageryProvenanceError):
            self._obs(claim_type="legal_turn_restriction")


class ReviewObservationTest(unittest.TestCase):
    def _obs(self, confidence):
        return make_observation(
            "obs:1", "hs:1", ClaimType.ROAD_ENVELOPE, {"width": 12.0},
            observed_at="2025-06-01", source="mapillary", licence="CC-BY-SA",
            positional_accuracy_m=1.0, confidence=confidence,
        )

    def test_approve_high_confidence_records_decision(self):
        dec = review_observation(self._obs(0.9), approve=True, reviewer="modeller")
        self.assertEqual(dec.approval_status, ApprovalStatus.ACCEPTED)
        self.assertEqual(dec.approved_by, "modeller")
        # evidence -> decision, no geometry output mutated
        self.assertEqual(dec.outputs, [])

    def test_cannot_auto_approve_low_confidence(self):
        with self.assertRaises(ImageryProvenanceError):
            review_observation(self._obs(0.3), approve=True, reviewer="modeller")

    def test_reject_is_allowed_at_any_confidence(self):
        dec = review_observation(self._obs(0.2), approve=False, reviewer="modeller")
        self.assertEqual(dec.approval_status, ApprovalStatus.REJECTED)

    def test_observation_serializable(self):
        import json
        json.dumps(self._obs(0.8).to_dict())


if __name__ == "__main__":
    unittest.main()
