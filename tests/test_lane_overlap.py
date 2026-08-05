"""Tests for `aperta.lane_overlap` (lane-level overlap measurement, Â§12.3).

Run with:
    python -m unittest tests.test_lane_overlap
"""

from __future__ import annotations

import unittest

from aperta.lane_overlap import (
    find_duplicate_turns_at_node,
    find_shared_endpoint_duplicates,
    measure_endpoint_lane_overlaps,
    measure_lane_overlaps,
    overlap_qa_findings,
    summarise_overlaps,
)


def _lane(section_id, lane_index, coords, width=3.0):
    return {
        "type": "Feature",
        "geometry": {"type": "LineString", "coordinates": [list(c) for c in coords]},
        "properties": {"section_id": section_id, "lane_index": lane_index, "width": width},
    }


def _section(section_id, o_node, d_node, coords, length=None):
    line_len = length
    if line_len is None:
        from shapely.geometry import LineString as _LS
        line_len = _LS([(c[0], c[1]) for c in coords]).length
    return {
        "type": "Feature",
        "geometry": {"type": "LineString", "coordinates": [list(c) for c in coords]},
        "properties": {"section_id": section_id, "origin_node_id": o_node,
                       "destination_node_id": d_node, "length2d": line_len},
    }


def _turn(turn_id, node_id, origin_sec, dest_sec, coords):
    return {
        "type": "Feature",
        "geometry": {"type": "LineString", "coordinates": [list(c) for c in coords]},
        "properties": {"turn_id": turn_id, "node_id": node_id,
                       "origin_section_id": origin_sec, "dest_section_id": dest_sec,
                       "geometry_type": "bezier"},
    }


class MeasureLaneOverlapsTest(unittest.TestCase):
    def test_coincident_lanes_of_different_sections_overlap_high_iou(self):
        # two sections whose lanes trace the same 100 m line -> near-total overlap
        lanes = [
            _lane(1, 0, [(0, 0), (100, 0)]),
            _lane(2, 0, [(0, 0), (100, 0)]),
        ]
        pairs = measure_lane_overlaps(lanes, default_width_m=3.0)
        self.assertEqual(len(pairs), 1)
        self.assertGreater(pairs[0].iou, 0.9)
        self.assertAlmostEqual(pairs[0].overlap_area_m2, 300.0, delta=5.0)

    def test_same_section_lanes_are_ignored(self):
        # two side-by-side lanes of ONE section must not be flagged
        lanes = [
            _lane(1, 0, [(0, 0), (100, 0)]),
            _lane(1, 1, [(0, 3), (100, 3)]),
        ]
        self.assertEqual(measure_lane_overlaps(lanes, default_width_m=3.0), [])

    def test_far_apart_lanes_do_not_overlap(self):
        lanes = [
            _lane(1, 0, [(0, 0), (100, 0)]),
            _lane(2, 0, [(0, 500), (100, 500)]),
        ]
        self.assertEqual(measure_lane_overlaps(lanes, default_width_m=3.0), [])

    def test_partial_overlap_has_mid_iou(self):
        # perpendicular crossing -> small shared area, low IoU
        lanes = [
            _lane(1, 0, [(0, 0), (100, 0)]),
            _lane(2, 0, [(50, -50), (50, 50)]),
        ]
        pairs = measure_lane_overlaps(lanes, default_width_m=3.0)
        self.assertEqual(len(pairs), 1)
        self.assertLess(pairs[0].iou, 0.1)

    def test_min_area_filter(self):
        # barely-touching lanes below the area floor are dropped
        lanes = [
            _lane(1, 0, [(0, 0), (100, 0)]),
            _lane(2, 0, [(50, 3), (150, 3)]),  # offset by exactly one width -> edge touch
        ]
        pairs = measure_lane_overlaps(lanes, default_width_m=3.0, min_overlap_area_m2=5.0)
        # small sliver overlap should be filtered
        self.assertTrue(all(p.overlap_area_m2 >= 5.0 for p in pairs))


class SummariseOverlapsTest(unittest.TestCase):
    def test_summary_counts_high_iou(self):
        lanes = [
            _lane(1, 0, [(0, 0), (100, 0)]),
            _lane(2, 0, [(0, 0), (100, 0)]),   # duplicate -> high IoU
            _lane(3, 0, [(0, 200), (100, 200)]),
        ]
        pairs = measure_lane_overlaps(lanes, default_width_m=3.0)
        summ = summarise_overlaps(pairs, lane_polygon_count=3, high_iou_threshold=0.5)
        self.assertEqual(summ.overlapping_pairs, 1)
        self.assertEqual(summ.high_iou_pairs, 1)
        self.assertGreater(summ.total_overlap_area_m2, 0)

    def test_empty_is_clean(self):
        summ = summarise_overlaps([], lane_polygon_count=0)
        self.assertEqual(summ.overlapping_pairs, 0)
        self.assertEqual(summ.max_overlap_area_m2, 0.0)


class SharedEndpointDuplicatesTest(unittest.TestCase):
    def test_reverse_twin_sharing_endpoints_flagged(self):
        secs = [
            _section(1, "A", "B", [(0, 0), (100, 0)]),
            _section(2, "B", "A", [(100, 0), (0, 0)]),   # reverse, same nodes
        ]
        lanes = [
            _lane(1, 0, [(0, 0), (100, 0)]),
            _lane(2, 0, [(100, 0), (0, 0)]),
        ]
        dup = find_shared_endpoint_duplicates(secs, lanes, directed=False)
        self.assertEqual(len(dup), 1)
        self.assertFalse(dup[0].same_direction)
        self.assertGreater(dup[0].section_iou, 0.9)

    def test_same_direction_duplicate_flagged(self):
        secs = [
            _section(1, "A", "B", [(0, 0), (100, 0)]),
            _section(2, "A", "B", [(0, 0), (100, 0)]),   # same order, coincident
        ]
        lanes = [_lane(1, 0, [(0, 0), (100, 0)]), _lane(2, 0, [(0, 0), (100, 0)])]
        dup = find_shared_endpoint_duplicates(secs, lanes, directed=False)
        self.assertEqual(len(dup), 1)
        self.assertTrue(dup[0].same_direction)

    def test_different_endpoints_not_flagged(self):
        secs = [
            _section(1, "A", "B", [(0, 0), (100, 0)]),
            _section(2, "C", "D", [(0, 5), (100, 5)]),   # overlapping but diff nodes
        ]
        lanes = [_lane(1, 0, [(0, 0), (100, 0)]), _lane(2, 0, [(0, 5), (100, 5)])]
        self.assertEqual(find_shared_endpoint_duplicates(secs, lanes, directed=False), [])

    def test_shared_nodes_but_no_overlap_not_flagged(self):
        # same endpoint nodes but geometrically distinct (bowed) -> below IoU floor
        secs = [
            _section(1, "A", "B", [(0, 0), (100, 0)]),
            _section(2, "A", "B", [(0, 0), (50, 60), (100, 0)]),
        ]
        lanes = [
            _lane(1, 0, [(0, 0), (100, 0)]),
            _lane(2, 0, [(0, 0), (50, 60), (100, 0)]),
        ]
        dup = find_shared_endpoint_duplicates(secs, lanes, min_section_iou=0.3)
        self.assertEqual(dup, [])


class DuplicateTurnsTest(unittest.TestCase):
    def test_duplicate_turn_same_od_flagged(self):
        turns = [
            _turn(1, 10, 100, 200, [(0, 0), (10, 10)]),
            _turn(2, 10, 100, 200, [(0, 0), (10, 10)]),   # identical movement
        ]
        pairs = find_duplicate_turns_at_node(turns, min_iou=0.5)
        self.assertEqual(len(pairs), 1)
        self.assertEqual(pairs[0].iou, 1.0)

    def test_crossing_movements_in_conflict_area_not_flagged(self):
        # Different origin/dest turns overlapping inside the node ARE the
        # conflict area, by design -- must NOT be flagged even if coincident.
        turns = [
            _turn(1, 10, 100, 200, [(0, 0), (10, 10)]),
            _turn(2, 10, 300, 400, [(0, 0), (10, 10)]),   # same geometry, diff movement
        ]
        self.assertEqual(find_duplicate_turns_at_node(turns, min_iou=0.5), [])

    def test_same_origin_different_dest_not_flagged(self):
        # fan-out from one approach -> different movements -> not a duplicate
        turns = [
            _turn(1, 10, 100, 200, [(0, 0), (10, 10)]),
            _turn(2, 10, 100, 300, [(0, 0), (10, 10)]),
        ]
        self.assertEqual(find_duplicate_turns_at_node(turns, min_iou=0.5), [])

    def test_turns_at_different_nodes_not_compared(self):
        turns = [
            _turn(1, 10, 100, 200, [(0, 0), (10, 10)]),
            _turn(2, 11, 100, 200, [(0, 0), (10, 10)]),
        ]
        self.assertEqual(find_duplicate_turns_at_node(turns, min_iou=0.5), [])


class SectionOverlapExcludingNodesTest(unittest.TestCase):
    def _node(self, node_id, cx, cy, r=10.0):
        # square node polygon around (cx, cy)
        return {
            "type": "Feature",
            "geometry": {"type": "Polygon", "coordinates": [[
                [cx - r, cy - r], [cx + r, cy - r], [cx + r, cy + r],
                [cx - r, cy + r], [cx - r, cy - r]]]},
            "properties": {"node_id": node_id},
        }

    def test_overlap_only_inside_node_is_cleared(self):
        # Two sections meeting head-on ONLY within the node polygon: after
        # subtracting the node, their bodies no longer overlap -> not flagged.
        secs = [
            _section(1, "A", "J", [(0, 0), (100, 0)]),
            _section(2, "B", "J", [(200, 0), (100, 0)]),
        ]
        lanes = [
            _lane(1, 0, [(0, 0), (100, 0)]),
            _lane(2, 0, [(200, 0), (100, 0)]),
        ]
        nodes = [self._node("J", 100, 0, r=8.0)]
        # they only touch near x=100 (the node) -> cleared
        dup = find_shared_endpoint_duplicates(
            secs, lanes, node_features=nodes, directed=False, min_section_iou=0.3,
        )
        self.assertEqual(dup, [])

    def test_body_overlap_outside_node_still_flagged(self):
        # True duplicate: coincident bodies far beyond any node -> still flagged.
        secs = [
            _section(1, "A", "B", [(0, 0), (100, 0)]),
            _section(2, "B", "A", [(100, 0), (0, 0)]),
        ]
        lanes = [_lane(1, 0, [(0, 0), (100, 0)]), _lane(2, 0, [(100, 0), (0, 0)])]
        nodes = [self._node("A", 0, 0, r=5.0), self._node("B", 100, 0, r=5.0)]
        dup = find_shared_endpoint_duplicates(
            secs, lanes, node_features=nodes, directed=False, min_section_iou=0.3,
        )
        self.assertEqual(len(dup), 1)


class OverlapQaFindingsTest(unittest.TestCase):
    def test_real_duplicate_body_is_blocking(self):
        from aperta.run_result import Severity

        secs = [
            _section(1, "A", "B", [(0, 0), (100, 0)]),
            _section(2, "B", "A", [(100, 0), (0, 0)]),   # coincident reverse body
        ]
        lanes = [_lane(1, 0, [(0, 0), (100, 0)]), _lane(2, 0, [(100, 0), (0, 0)])]
        findings = overlap_qa_findings(
            secs, lanes, [], node_features=None,
            blocking_section_iou=0.6, min_body_overlap_m2=10.0,
        )
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].rule_id, "DUPLICATE_SECTION_BODY")
        self.assertEqual(findings[0].severity, Severity.BLOCKING)

    def test_duplicate_turn_flagged_high(self):
        from aperta.run_result import Severity

        turns = [
            _turn(1, 10, 100, 200, [(0, 0), (10, 10)]),
            _turn(2, 10, 100, 200, [(0, 0), (10, 10)]),
        ]
        findings = overlap_qa_findings([], [], turns)
        self.assertEqual(len(findings), 1)
        self.assertEqual(findings[0].rule_id, "DUPLICATE_TURN_OBJECT")
        self.assertEqual(findings[0].severity, Severity.HIGH)

    def test_clean_network_no_findings(self):
        secs = [
            _section(1, "A", "B", [(0, 0), (100, 0)]),
            _section(2, "C", "D", [(0, 500), (100, 500)]),
        ]
        lanes = [_lane(1, 0, [(0, 0), (100, 0)]), _lane(2, 0, [(0, 500), (100, 500)])]
        self.assertEqual(overlap_qa_findings(secs, lanes, []), [])

    def test_findings_feed_run_result(self):
        from aperta.run_result import RunResult, RunStatus

        secs = [
            _section(1, "A", "B", [(0, 0), (100, 0)]),
            _section(2, "B", "A", [(100, 0), (0, 0)]),
        ]
        lanes = [_lane(1, 0, [(0, 0), (100, 0)]), _lane(2, 0, [(100, 0), (0, 0)])]
        result = RunResult(expected_outputs=["aimsun"], outputs={"aimsun": "m.ang"})
        for f in overlap_qa_findings(secs, lanes, []):
            result.add_finding(f)
        # a blocking duplicate-body finding forces the run to failed
        self.assertEqual(result.status, RunStatus.FAILED)


if __name__ == "__main__":
    unittest.main()


class EndpointLaneOverlapTest(unittest.TestCase):
    def node(self, nid, r=2, x=0): return {"type":"Feature","geometry":{"type":"Polygon","coordinates":[[[x-r,-r],[x+r,-r],[x+r,r],[x-r,r],[x-r,-r]]]},"properties":{"node_id":nid}}
    def test_reports_outside_overlap(self):
        s=[_section(1,"J","A",[(0,0),(30,0)]),_section(2,"J","B",[(0,1),(30,1)])]; l=[_lane(1,0,[(0,0),(30,0)]),_lane(2,0,[(0,1),(30,1)])]
        r=measure_endpoint_lane_overlaps(s,l,[self.node("J")])[0]; self.assertGreater(r.outside_node_area_m2,0); self.assertGreater(r.outside_extent_m,0)
    def test_classifies_expected_reverse_pair(self):
        secs=[_section(1,"J","A",[(0,0),(30,0)]),_section(2,"A","J",[(30,0),(0,0)])]
        lanes=[_lane(1,0,[(0,0),(30,0)]),_lane(2,0,[(30,0),(0,0)])]
        result=measure_endpoint_lane_overlaps(secs,lanes,[self.node("J")])[0]
        self.assertEqual(result.classification,"expected_reverse")

    def test_node_grouping_scales_without_cross_node_pairs(self):
        import time
        secs=[]; lanes=[]; nodes=[]
        for i in range(100):
            x=i*100.0; nid=f"J{i}"; nodes.append(self.node(nid,x=x))
            secs.extend([_section(i*2,nid,f"A{i}",[(x,0),(x+30,0)]),_section(i*2+1,nid,f"B{i}",[(x,1),(x+30,1)])])
            lanes.extend([_lane(i*2,0,[(x,0),(x+30,0)]),_lane(i*2+1,0,[(x,1),(x+30,1)])])
        started=time.perf_counter(); result=measure_endpoint_lane_overlaps(secs,lanes,nodes); elapsed=time.perf_counter()-started
        self.assertEqual(len(result),100); self.assertLess(elapsed,2.0)

    def test_subtracts_node_space(self):
        s=[_section(1,"J","A",[(0,0),(10,0)]),_section(2,"J","B",[(0,.5),(10,.5)])]; l=[_lane(1,0,[(0,0),(10,0)]),_lane(2,0,[(0,.5),(10,.5)])]
        r=measure_endpoint_lane_overlaps(s,l,[self.node("J",5,x=5)])[0]; self.assertGreater(r.overlap_area_m2,0); self.assertEqual(r.outside_node_area_m2,0)
