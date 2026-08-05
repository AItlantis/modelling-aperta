from aperta.source_providers import normalize_chartres_source, normalize_tanger_med_source


def _geo():
    return {
        "type": "FeatureCollection",
        "features": [{
            "type": "Feature",
            "properties": {"code": "z1"},
            "geometry": {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 0]]]},
        }],
    }


def test_chartres_adapter_keeps_caller_selected_finest_geography():
    result = normalize_chartres_source(
        _geo(), geography_type="IRIS", id_field="code", activity_rows=[{"source_id": "z1", "population": 0}],
        activity_fields=("population",), vintage=2022, crs="EPSG:32631",
    )
    assert result["source_snapshot_manifest"]["source"]["provider"] == "INSEE"
    assert result["activity_facts"][0]["population"] == 0.0


def test_tanger_adapter_supports_hcp_or_operational_provider():
    result = normalize_tanger_med_source(
        _geo(), geography_type="douar", id_field="code", activity_rows=[{"source_id": "z1", "population": 4}],
        activity_fields=("population",), vintage=2024, crs="EPSG:32630", provider="HCP",
    )
    assert result["source_snapshot_manifest"]["source"]["geography_type"] == "douar"
    assert result["activity_facts"][0]["population"] == 4.0
