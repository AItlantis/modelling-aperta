"""Tests for the run result + finding contract (spec §13, §19, Phase 6).

The load-bearing property: status is DERIVED and can never disagree with the
findings/outputs. success = all outputs + no blocking; partial = some outputs +
no blocking; failed = any blocking, or no outputs at all.

Run with:
    python -m unittest tests.test_run_result
"""

from __future__ import annotations

import json
import unittest

from aperta.run_result import (
    RunResult,
    RunStatus,
    Severity,
    advisory,
    blocking,
)


class StatusDerivationTest(unittest.TestCase):
    def test_success_when_all_outputs_present_no_blocking(self):
        r = RunResult(
            expected_outputs=["canonical", "aimsun", "sumo"],
            outputs={"canonical": "c.json", "aimsun": "a.gpkg", "sumo": "s.net.xml"},
        )
        self.assertEqual(r.status, RunStatus.SUCCESS)

    def test_partial_when_some_outputs_missing(self):
        # Aimsun runtime unavailable -> canonical + sumo succeed, aimsun missing.
        r = RunResult(
            expected_outputs=["canonical", "aimsun", "sumo"],
            outputs={"canonical": "c.json", "aimsun": None, "sumo": "s.net.xml"},
        )
        self.assertEqual(r.status, RunStatus.PARTIAL)
        self.assertEqual(r.missing_outputs, ["aimsun"])

    def test_failed_when_no_outputs(self):
        r = RunResult(expected_outputs=["canonical"], outputs={"canonical": None})
        self.assertEqual(r.status, RunStatus.FAILED)

    def test_blocking_finding_forces_failed_even_with_outputs(self):
        r = RunResult(
            expected_outputs=["canonical"],
            outputs={"canonical": "c.json"},
        )
        r.add_finding(blocking("f1", "canonical", "DIGEST_MISMATCH", "digest drift"))
        self.assertEqual(r.status, RunStatus.FAILED)

    def test_advisory_finding_does_not_fail(self):
        r = RunResult(
            expected_outputs=["canonical"], outputs={"canonical": "c.json"},
        )
        r.add_finding(advisory("f1", "differential", "EDGE_DELTA", "16 fewer edges"))
        self.assertEqual(r.status, RunStatus.SUCCESS)


class SerializationTest(unittest.TestCase):
    def test_to_dict_shape_matches_contract(self):
        r = RunResult(
            canonical_digest="sha256:abc",
            source_digest="sha256:def",
            expected_outputs=["canonical", "sumo"],
            outputs={"canonical": "c.json", "sumo": "s.net.xml"},
            tool_versions={"sumo": "1.27.1"},
        )
        r.add_finding(advisory("f1", "sumo", "WARN", "w"))
        d = r.to_dict()
        self.assertEqual(d["status"], "success")
        for key in ("status", "canonical_digest", "source_digest", "outputs",
                    "metrics", "findings", "warnings", "tool_versions"):
            self.assertIn(key, d)
        self.assertEqual(d["metrics"]["total_findings"], 1)
        self.assertEqual(d["metrics"]["blocking_findings"], 0)
        # fully JSON-serializable
        json.dumps(d)

    def test_finding_severity_flattened(self):
        f = blocking("f1", "aimsun", "UNSUPPORTED_VERSION", "needs 27").to_dict()
        self.assertEqual(f["severity"], "blocking")


if __name__ == "__main__":
    unittest.main()
