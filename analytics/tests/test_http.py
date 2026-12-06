"""Loopback HTTP control plane for the HUD and the Omarchy theme-set hook."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from analytics.engine import PulseCockpit, dispatch_http, serve_http

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures"
T0 = datetime(2026, 12, 6, 8, 0, tzinfo=UTC)


@pytest.fixture
def cockpit(tmp_path: Path) -> PulseCockpit:
    cockpit = PulseCockpit.from_fixtures(
        tmp_path / "data",
        fixtures_dir=FIXTURES_DIR,
        theme_path=tmp_path / "no-theme" / "colors.toml",
        clock=lambda: T0,
    )
    cockpit.capture_snapshot()
    return cockpit


def test_get_kpi_returns_the_hud_readout_as_json(cockpit: PulseCockpit) -> None:
    response = dispatch_http(cockpit, "GET", "/kpi")

    assert response.status == 200
    assert response.body["captured_at"] == "2026-12-06T08:00:00+00:00"
    assert response.body["citywide_bikes"] == 936
    assert response.body["top_districts"][0]["district"] == "中正區"
    assert response.body["state"]["layer"] == "YouBike"
    json.dumps(response.body)  # serializable as-is for the loopback server


def filter_body(**fields: object) -> bytes:
    return json.dumps(fields, ensure_ascii=False).encode("utf-8")


def test_post_filter_sets_the_cockpit_state(cockpit: PulseCockpit) -> None:
    response = dispatch_http(
        cockpit, "POST", "/filter", filter_body(district="大安區", layer="YouBike")
    )

    assert response.status == 200
    assert response.body["state"]["district"] == "大安區"
    assert cockpit.hud_readout().state.district == "大安區"


def test_post_filter_with_null_district_returns_to_all_of_taipei(cockpit: PulseCockpit) -> None:
    dispatch_http(cockpit, "POST", "/filter", filter_body(district="大安區"))

    response = dispatch_http(cockpit, "POST", "/filter", filter_body(district=None))

    assert response.status == 200
    assert cockpit.hud_readout().state.district is None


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
    cockpit: PulseCockpit, body: bytes
) -> None:
    before = cockpit.hud_readout().state

    response = dispatch_http(cockpit, "POST", "/filter", body)

    assert response.status == 400
    assert cockpit.hud_readout().state == before


def test_get_theme_serves_the_theme_palette_tokens(cockpit: PulseCockpit) -> None:
    response = dispatch_http(cockpit, "GET", "/theme")

    assert response.status == 200
    assert response.body["name"] == "tokyo-night"
    assert response.body["background"] == "#1a1b26"
    assert len(response.body["ansi"]) == 8


def test_post_theme_reload_bumps_theme_version(cockpit: PulseCockpit) -> None:
    first = dispatch_http(cockpit, "POST", "/theme/reload")
    second = dispatch_http(cockpit, "POST", "/theme/reload")

    assert (first.status, second.status) == (200, 200)
    assert second.body["state"]["theme_version"] == 2


def test_unknown_routes_return_404(cockpit: PulseCockpit) -> None:
    assert dispatch_http(cockpit, "GET", "/filter").status == 404
    assert dispatch_http(cockpit, "DELETE", "/kpi").status == 404


@pytest.mark.parametrize("host", ["0.0.0.0", "localhost", "::", "192.168.1.10"])
def test_serve_http_refuses_any_host_but_ipv4_loopback(cockpit: PulseCockpit, host: str) -> None:
    with pytest.raises(ValueError, match="127.0.0.1"):
        serve_http(cockpit, host=host, port=0)
