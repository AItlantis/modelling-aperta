"""Tests for `aperta.insee_helpers`.

Run with:
    python -m unittest tests.test_insee_helpers
"""

import os
import unittest

import pandas as pd

from aperta.insee_helpers import (
    fetch_melodi_dataset,
    fetch_melodi_dataset_paginated,
    melodi_geo_code_parts,
    melodi_geo_range_to_frame,
    melodi_observations_to_frame,
)


def _population_response():
    return {
        "identifier": "DS_POPULATIONS_REFERENCE",
        "title": {"fr": "Populations de reference"},
        "publisher": {"name": "INSEE"},
        "paging": {"count": 3},
        "observations": [
            {
                "dimensions": {
                    "GEO": "2025-DEP-44",
                    "FREQ": "A",
                    "TIME_PERIOD": "2023",
                    "POPREF_MEASURE": "PTOT",
                },
                "measures": {"OBS_VALUE_NIVEAU": {"value": 1517043.0}},
            },
            {
                "dimensions": {
                    "GEO": "2025-DEP-44",
                    "FREQ": "A",
                    "TIME_PERIOD": "2023",
                    "POPREF_MEASURE": "PCAP",
                },
                "measures": {"OBS_VALUE_NIVEAU": {"value": 29473.0}},
            },
            {
                "dimensions": {
                    "GEO": "2025-DEP-44",
                    "FREQ": "A",
                    "TIME_PERIOD": "2023",
                    "POPREF_MEASURE": "PMUN",
                },
                "measures": {"OBS_VALUE_NIVEAU": {"value": 1487570.0}},
            },
        ],
    }


class MelodiObservationsToFrameTestCase(unittest.TestCase):
    def test_flattens_population_observation_dimensions_and_measure(self):
        response = {
            "observations": [
                {
                    "dimensions": {
                        "GEO": "2025-DEP-44",
                        "FREQ": "A",
                        "TIME_PERIOD": "2023",
                        "POPREF_MEASURE": "PTOT",
                    },
                    "measures": {"OBS_VALUE_NIVEAU": {"value": 1517043.0}},
                }
            ]
        }
        out = melodi_observations_to_frame(response)
        self.assertEqual(len(out), 1)
        self.assertEqual(
            list(out.columns),
            ["GEO", "FREQ", "TIME_PERIOD", "POPREF_MEASURE", "OBS_VALUE_NIVEAU"],
        )
        self.assertEqual(out.loc[0, "GEO"], "2025-DEP-44")
        self.assertEqual(out.loc[0, "OBS_VALUE_NIVEAU"], 1517043.0)

    def test_multiple_population_measures_remain_long_form(self):
        out = melodi_observations_to_frame(_population_response())
        self.assertEqual(len(out), 3)
        self.assertEqual(out["GEO"].nunique(), 1)
        self.assertCountEqual(out["POPREF_MEASURE"].tolist(), ["PTOT", "PCAP", "PMUN"])

    def test_multiple_measures_create_separate_columns(self):
        response = {
            "observations": [
                {
                    "dimensions": {"GEO": "2025-DEP-44"},
                    "measures": {
                        "OBS_VALUE_NIVEAU": {"value": 1517043.0},
                        "OBS_STATUS": {"value": "A"},
                    },
                }
            ]
        }
        out = melodi_observations_to_frame(response)
        self.assertEqual(out.loc[0, "OBS_VALUE_NIVEAU"], 1517043.0)
        self.assertEqual(out.loc[0, "OBS_STATUS"], "A")

    def test_missing_measure_value_becomes_missing_not_error(self):
        response = {
            "observations": [
                {
                    "dimensions": {"GEO": "2025-DEP-44"},
                    "measures": {"OBS_VALUE_NIVEAU": {}},
                }
            ]
        }
        out = melodi_observations_to_frame(response)
        self.assertIn("OBS_VALUE_NIVEAU", out.columns)
        self.assertTrue(pd.isna(out.loc[0, "OBS_VALUE_NIVEAU"]))

    def test_optional_observation_attributes_preserved(self):
        response = {
            "observations": [
                {
                    "dimensions": {"GEO": "2025-DEP-44"},
                    "attributes": {"UNIT_MEASURE": {"value": "persons"}},
                    "measures": {"OBS_VALUE_NIVEAU": {"value": 1517043.0}},
                }
            ]
        }
        out = melodi_observations_to_frame(response)
        self.assertEqual(out.loc[0, "UNIT_MEASURE"], "persons")

    def test_empty_observations_returns_empty_frame(self):
        out = melodi_observations_to_frame({"observations": [], "paging": {"count": 0}})
        self.assertEqual(len(out), 0)
        self.assertEqual(out.attrs["paging"], {"count": 0})

    def test_response_metadata_copied_to_attrs(self):
        out = melodi_observations_to_frame(_population_response())
        self.assertEqual(out.attrs["identifier"], "DS_POPULATIONS_REFERENCE")
        self.assertEqual(out.attrs["paging"], {"count": 3})
        self.assertIn("publisher", out.attrs)

    def test_missing_observations_field_raises(self):
        with self.assertRaisesRegex(ValueError, "observations"):
            melodi_observations_to_frame({"paging": {"count": 0}})

    def test_measure_collision_raises(self):
        response = {
            "observations": [
                {
                    "dimensions": {"GEO": "2025-DEP-44"},
                    "measures": {"GEO": {"value": 1}},
                }
            ]
        }
        with self.assertRaisesRegex(ValueError, "overwrite"):
            melodi_observations_to_frame(response)


class MelodiGeoCodePartsTestCase(unittest.TestCase):
    def test_valid_geo_codes(self):
        cases = {
            "2025-DEP-44": {"year": 2025, "geo_type": "DEP", "code": "44"},
            "2025-DEP-02": {"year": 2025, "geo_type": "DEP", "code": "02"},
            "2025-COM-01053": {"year": 2025, "geo_type": "COM", "code": "01053"},
            "2025-COM-75056": {"year": 2025, "geo_type": "COM", "code": "75056"},
            "2025-ARM-75101": {"year": 2025, "geo_type": "ARM", "code": "75101"},
            "2025-DEP-2A": {"year": 2025, "geo_type": "DEP", "code": "2A"},
            "2025-COM-2B025": {"year": 2025, "geo_type": "COM", "code": "2B025"},
            "2025-FRANCE-FM": {"year": 2025, "geo_type": "FRANCE", "code": "FM"},
            "COM-01053": {"year": None, "geo_type": "COM", "code": "01053"},
            "IRIS": {"year": None, "geo_type": "IRIS", "code": None},
        }
        for value, expected in cases.items():
            with self.subTest(value=value):
                out = melodi_geo_code_parts(value)
                self.assertEqual(out, expected)
                self.assertTrue(out["code"] is None or isinstance(out["code"], str))

    def test_invalid_geo_codes(self):
        for value in ["", "2025-COM", "2025-COM-", "2025--44", "2025-COM-01053-extra"]:
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    melodi_geo_code_parts(value)

    def test_non_string_geo_code_raises(self):
        with self.assertRaises(TypeError):
            melodi_geo_code_parts(2025)  # type: ignore[arg-type]


class MelodiGeoRangeToFrameTestCase(unittest.TestCase):
    def test_preserves_structured_geo_range_fields(self):
        response = {
            "range": [
                {
                    "concept": {"code": "GEO"},
                    "type": "geo",
                    "values": [
                        {
                            "code": "01053",
                            "id": "2025-COM-01053",
                            "iri": "http://id.insee.fr/geo/commune/example",
                            "label": {"fr": "Bourg-en-Bresse", "en": "Bourg-en-Bresse"},
                            "type": {"code": "COM", "fr": "Commune", "en": "Commune"},
                        }
                    ],
                }
            ]
        }
        out = melodi_geo_range_to_frame(response)
        self.assertEqual(
            list(out.columns),
            ["id", "code", "geo_type", "label_fr", "label_en", "iri"],
        )
        self.assertEqual(out.loc[0, "id"], "2025-COM-01053")
        self.assertEqual(out.loc[0, "code"], "01053")
        self.assertEqual(out.loc[0, "geo_type"], "COM")
        self.assertEqual(out.loc[0, "label_fr"], "Bourg-en-Bresse")
        self.assertEqual(out.loc[0, "iri"], "http://id.insee.fr/geo/commune/example")

    def test_leading_zero_and_corsica_codes_remain_strings(self):
        values = [
            {"id": "2025-COM-01053", "code": "01053", "type": {"code": "COM"}},
            {"id": "2025-DEP-2A", "code": "2A", "type": {"code": "DEP"}},
            {"id": "2025-COM-2B025", "code": "2B025", "type": {"code": "COM"}},
        ]
        out = melodi_geo_range_to_frame(values)
        self.assertEqual(out["code"].tolist(), ["01053", "2A", "2B025"])
        for code in out["code"]:
            self.assertIsInstance(code, str)

    def test_malformed_range_object_raises_clear_error(self):
        with self.assertRaisesRegex(ValueError, "id"):
            melodi_geo_range_to_frame([{"code": "01053", "type": {"code": "COM"}}])
        with self.assertRaisesRegex(ValueError, "type.code"):
            melodi_geo_range_to_frame([{"id": "2025-COM-01053", "code": "01053"}])


class FakeResponse:
    def __init__(self, payload=None, error=None):
        self.payload = payload if payload is not None else {"observations": []}
        self.error = error
        self.raise_for_status_called = False

    def raise_for_status(self):
        self.raise_for_status_called = True
        if self.error is not None:
            raise self.error

    def json(self):
        return self.payload


class FakeSession:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def get(self, url, params=None, timeout=None):
        self.calls.append({"url": url, "params": params, "timeout": timeout})
        return self.response


class MelodiRequestConstructionTestCase(unittest.TestCase):
    def test_repeated_filter_values_are_repeated_params(self):
        response = FakeResponse()
        session = FakeSession(response)
        fetch_melodi_dataset(
            "DS_POPULATIONS_REFERENCE",
            {"GEO": ["DEP-44", "DEP-75"]},
            session=session,
        )
        self.assertEqual(session.calls[0]["params"], [("GEO", "DEP-44"), ("GEO", "DEP-75")])

    def test_scalar_filters_are_params(self):
        response = FakeResponse()
        session = FakeSession(response)
        fetch_melodi_dataset(
            "DS_POPULATIONS_REFERENCE",
            {"FREQ": "A", "TIME_PERIOD": "2023"},
            session=session,
        )
        self.assertEqual(session.calls[0]["params"], [("FREQ", "A"), ("TIME_PERIOD", "2023")])

    def test_comma_separated_filter_value_rejected(self):
        with self.assertRaisesRegex(ValueError, "comma"):
            fetch_melodi_dataset(
                "DS_POPULATIONS_REFERENCE",
                {"POPREF_MEASURE": "PTOT,PCAP"},
                session=FakeSession(FakeResponse()),
            )

    def test_max_result_total_count_page_params(self):
        response = FakeResponse()
        session = FakeSession(response)
        fetch_melodi_dataset(
            "DS_POPULATIONS_REFERENCE",
            {"GEO": "DEP-44"},
            max_result=10,
            total_count=True,
            page=2,
            session=session,
        )
        self.assertEqual(
            session.calls[0]["params"],
            [
                ("GEO", "DEP-44"),
                ("maxResult", "10"),
                ("totalCount", "true"),
                ("page", "2"),
            ],
        )

    def test_custom_base_url_honored(self):
        response = FakeResponse()
        session = FakeSession(response)
        fetch_melodi_dataset(
            "DS_POPULATIONS_REFERENCE",
            {"GEO": "DEP-44"},
            session=session,
            base_url="https://example.test/melodi/",
        )
        self.assertEqual(
            session.calls[0]["url"],
            "https://example.test/melodi/data/DS_POPULATIONS_REFERENCE",
        )

    def test_timeout_forwarded(self):
        response = FakeResponse()
        session = FakeSession(response)
        fetch_melodi_dataset(
            "DS_POPULATIONS_REFERENCE",
            {"GEO": "DEP-44"},
            session=session,
            timeout=12,
        )
        self.assertEqual(session.calls[0]["timeout"], 12)

    def test_http_error_raised_before_json(self):
        error = RuntimeError("429 rate limit")
        response = FakeResponse(error=error)
        session = FakeSession(response)
        with self.assertRaisesRegex(RuntimeError, "429"):
            fetch_melodi_dataset(
                "DS_POPULATIONS_REFERENCE",
                {"GEO": "DEP-44"},
                session=session,
            )
        self.assertTrue(response.raise_for_status_called)

    def test_paginated_fetch_combines_pages_and_preserves_completeness(self):
        responses = [
            FakeResponse({"paging": {"count": 3}, "observations": [{"id": 1}, {"id": 2}]}),
            FakeResponse({"paging": {"count": 3}, "observations": [{"id": 3}]}),
        ]

        class Pages(FakeSession):
            def get(self, url, params=None, timeout=None):
                self.calls.append({"url": url, "params": params, "timeout": timeout})
                return responses.pop(0)

        session = Pages(responses[0])
        out = fetch_melodi_dataset_paginated("DS_TEST", max_result=2, session=session)
        self.assertEqual([item["id"] for item in out["observations"]], [1, 2, 3])
        self.assertTrue(out["pagination"]["complete"])
        self.assertEqual(out["pagination"]["stop_reason"], "total_count")
        self.assertEqual([call["params"][-1] for call in session.calls], [("page", "1"), ("page", "2")])

    def test_paginated_fetch_empty_page_is_complete(self):
        session = FakeSession(FakeResponse({"paging": {"count": 0}, "observations": []}))
        out = fetch_melodi_dataset_paginated("DS_TEST", session=session)
        self.assertTrue(out["paging"]["complete"])
        self.assertEqual(out["paging"]["stop_reason"], "empty_page")

    def test_paginated_fetch_http_failure_reports_page_and_partial_metadata(self):
        from aperta.insee_helpers import MelodiPaginationError

        session = FakeSession(FakeResponse(error=RuntimeError("429 rate limit")))
        with self.assertRaises(MelodiPaginationError) as caught:
            fetch_melodi_dataset_paginated("DS_TEST", session=session)
        self.assertEqual(caught.exception.page, 1)
        self.assertEqual(caught.exception.pages, [])


@unittest.skipUnless(
    os.environ.get("APERTA_RUN_INSEE_INTEGRATION") == "1",
    "Set APERTA_RUN_INSEE_INTEGRATION=1 to run live INSEE API tests.",
)
class MelodiIntegrationTestCase(unittest.TestCase):
    def test_population_reference_small_commune_slice(self):
        response = fetch_melodi_dataset(
            "DS_POPULATIONS_REFERENCE",
            {
                "GEO": ["COM-44109", "COM-44143", "COM-44190"],
                "FREQ": "A",
                "TIME_PERIOD": "2023",
                "POPREF_MEASURE": "PMUN",
            },
            max_result=20,
            total_count=True,
        )
        frame = melodi_observations_to_frame(response)
        self.assertEqual(response["paging"]["count"], 3)
        self.assertEqual(len(frame), 3)
        self.assertSetEqual(
            set(frame["GEO"]),
            {"2025-COM-44109", "2025-COM-44143", "2025-COM-44190"},
        )
        self.assertTrue((frame["POPREF_MEASURE"] == "PMUN").all())
        self.assertFalse(frame["OBS_VALUE_NIVEAU"].isna().any())
        self.assertTrue(pd.api.types.is_numeric_dtype(frame["OBS_VALUE_NIVEAU"]))


if __name__ == "__main__":
    unittest.main()
