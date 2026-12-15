"""Loopback HTTP control plane for the HUD and the Omarchy theme-set hook."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from analytics.engine import PulseEngine, dispatch_http, serve_http
from conftest import FIXTURES_DIR, T0


@pytest.fixture
def engine(tmp_path: Path) -> PulseEngine:
    engine = PulseEngine.from_fixtures(
        tmp_path / "data",
        fixtures_dir=FIXTURES_DIR,
        clock=lambda: T0,
    )
    engine.capture_snapshot()
    return engine


def test_get_kpi_returns_the_hud_readout_as_json(engine: PulseEngine) -> None:
    response = dispatch_http(engine, "GET", "/kpi")

    assert response.status == 200
    assert response.body["captured_at"] == "2026-12-06T08:00:00+00:00"
    assert response.body["citywide_bikes"] == 936
    assert response.body["top_districts"][0]["district"] == "中正區"
    assert response.body["state"]["layer"] == "YouBike"
    json.dumps(response.body)  # serializable as-is for the loopback server


def test_get_kpi_reports_the_live_count_and_each_layers_origin(engine: PulseEngine) -> None:
    body = dispatch_http(engine, "GET", "/kpi").body

    # The HUD's "n/3" and rail tags read these (#88). A fixtures Writer's own captures are
    # not fallbacks, so they count as live and no Layer is degraded.
    assert body["live_snapshot_count"] == 1
    assert body["layer_origins"] == {"YouBike": "fixture", "Parking": "fixture", "AirBox": "fixture"}
    assert body["degraded_layers"] == []


def filter_body(**fields: object) -> bytes:
    return json.dumps(fields, ensure_ascii=False).encode("utf-8")


def test_post_filter_sets_the_surface_state(engine: PulseEngine) -> None:
    response = dispatch_http(
        engine, "POST", "/filter", filter_body(district="大安區", layer="YouBike")
    )

    assert response.status == 200
    assert response.body["state"]["district"] == "大安區"
    assert engine.hud_readout().state.district == "大安區"


def test_post_filter_with_null_district_returns_to_all_of_taipei(engine: PulseEngine) -> None:
    dispatch_http(engine, "POST", "/filter", filter_body(district="大安區"))

    response = dispatch_http(engine, "POST", "/filter", filter_body(district=None))

    assert response.status == 200
    assert engine.hud_readout().state.district is None


@pytest.mark.parametrize(
    "body",
    [
        filter_body(district="Gotham"),
        filter_body(layer="Metro"),
        b"{not json",
        json.dumps(["大安區"]).encode("utf-8"),
    ],
    ids=["unknown-district", "unknown-layer", "invalid-json", "not-an-object"],
)
def test_post_filter_rejects_bad_input_without_touching_state(
    engine: PulseEngine, body: bytes
) -> None:
    before = engine.hud_readout().state

    response = dispatch_http(engine, "POST", "/filter", body)

    assert response.status == 400
    assert engine.hud_readout().state == before


def test_get_theme_serves_the_theme_palette_tokens(engine: PulseEngine) -> None:
    response = dispatch_http(engine, "GET", "/theme")

    assert response.status == 200
    assert response.body["name"] == "tokyo-night"
    assert response.body["background"] == "#1a1b26"
    assert len(response.body["ansi"]) == 8


def test_post_theme_reload_bumps_theme_version(engine: PulseEngine) -> None:
    first = dispatch_http(engine, "POST", "/theme/reload")
    second = dispatch_http(engine, "POST", "/theme/reload")

    assert (first.status, second.status) == (200, 200)
    assert second.body["state"]["theme_version"] == 2


def test_unknown_routes_return_404(engine: PulseEngine) -> None:
    assert dispatch_http(engine, "GET", "/filter").status == 404
    assert dispatch_http(engine, "DELETE", "/kpi").status == 404


@pytest.mark.parametrize("host", ["0.0.0.0", "localhost", "::", "192.168.1.10"])
def test_serve_http_refuses_any_host_but_ipv4_loopback(engine: PulseEngine, host: str) -> None:
    with pytest.raises(ValueError, match="127.0.0.1"):
        serve_http(engine, host=host, port=0)
