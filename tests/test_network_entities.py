"""Tests for `aperta.network_entities` — canonical entities + decision ledger.

Covers spec §16.1 serializer determinism and §6.9 ledger shape: a decision
record round-trips to a stable dict with enum values flattened to strings so a
``decisions.jsonl`` ledger is diff-friendly and JSON-serializable.

Run with:
    python -m unittest tests.test_network_entities
"""

from __future__ import annotations

import json
import unittest

from aperta.network_entities import (
    ApprovalStatus,
    CarriagewayClass,
    CarriagewayGroup,
    DecisionRecord,
    DecisionType,
    JunctionCluster,
    JunctionType,
    MedianEvidence,
    ledger_to_dicts,
)


class CarriagewayGroupTest(unittest.TestCase):
    def test_to_dict_flattens_enums(self) -> None:
        group = CarriagewayGroup(
            group_id="cwg:1",
            member_segment_ids=["seg:1", "seg:2"],
            classification=CarriagewayClass.DIVIDED_PAIR,
            median_evidence=MedianEvidence.SOURCE,
            pairing_confidence=0.9,
        )
        data = group.to_dict()
        self.assertEqual(data["classification"], "divided_pair")
        self.assertEqual(data["median_evidence"], "source")
        # Fully JSON-serializable.
        self.assertEqual(json.loads(json.dumps(data))["group_id"], "cwg:1")


class JunctionClusterTest(unittest.TestCase):
    def test_to_dict_flattens_type_and_serializes(self) -> None:
        cluster = JunctionCluster(
            junction_id="jct:1",
            member_source_nodes=["node:1", "node:2"],
            junction_type=JunctionType.ROUNDABOUT,
        )
        data = cluster.to_dict()
        self.assertEqual(data["junction_type"], "roundabout")
        self.assertEqual(json.loads(json.dumps(data))["junction_id"], "jct:1")


class DecisionRecordTest(unittest.TestCase):
    def _record(self) -> DecisionRecord:
        return DecisionRecord(
            decision_id="dec:1",
            decision_type=DecisionType.COLLAPSE,
            inputs=["seg:1", "seg:2"],
            outputs=["seg:1"],
            rule_id="LOGICAL_DUP_V1",
            evidence_refs=["geometry_overlap", "direction_semantics"],
            confidence=1.0,
            approval_status=ApprovalStatus.PROPOSED,
        )

    def test_to_dict_flattens_enums(self) -> None:
        data = self._record().to_dict()
        self.assertEqual(data["decision_type"], "collapse")
        self.assertEqual(data["approval_status"], "proposed")

    def test_ledger_serialization_is_deterministic(self) -> None:
        records = [self._record(), self._record()]
        first = json.dumps(ledger_to_dicts(records), sort_keys=True)
        second = json.dumps(ledger_to_dicts(records), sort_keys=True)
        self.assertEqual(first, second)

    def test_ledger_row_is_jsonl_safe(self) -> None:
        line = json.dumps(self._record().to_dict())
        self.assertIn('"rule_id": "LOGICAL_DUP_V1"', line)


if __name__ == "__main__":
    unittest.main()
