"""Loopback HTTP control plane for the HUD and the Omarchy theme-set hook."""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path

import polars as pl
import pytest

from analytics.engine import (
    MAX_BODY_BYTES,
    PulseConfig,
    PulseEngine,
    dispatch_http,
    publish_pulse,
    serve_http,
)
from conftest import FIXTURES_DIR, T0, FlakySource

NESTED_TOO_DEEPLY = b"[" * MAX_BODY_BYTES  # json.loads raises RecursionError, not ValueError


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


def test_get_kpi_stays_valid_json_when_live_airbox_records_are_malformed(tmp_path: Path) -> None:
    def record(device_id: str, lat: float, lon: float, pm25: object) -> dict[str, object]:
        return {
            "device_id": device_id, "area": "taipei", "gps_lat": lat, "gps_lon": lon, "s_d0": pm25
        }  # fmt: skip

    source = FlakySource()
    source.payloads["AirBox"] = json.dumps(
        {
            "version": "2026-12-06T07:59:00Z",
            "feeds": [
                record("a", 25.0267, 121.5436, 10.0),  # 大安區
                record("b", 25.1324, 121.5014, 20.0),  # 北投區
                # Six usable readings keep this Feed live alongside the five bad records.
                *(record(str(i), 25.0267, 121.5436, 15.0) for i in range(4)),
                record("nan", 25.0267, 121.5436, float("nan")),
                record("inf", 25.0267, 121.5436, float("inf")),
                record("huge", 25.0267, 121.5436, 1e200),
                record("text", 25.0267, 121.5436, "N/A"),
                {"area": "taipei", "gps_lat": 25.0267, "gps_lon": 121.5436, "s_d0": 99.0},
            ],
        }
    ).encode()
    engine = PulseEngine.open(
        config=PulseConfig(data_dir=tmp_path / "data", fixtures_dir=FIXTURES_DIR),
        source=source,
        clock=lambda: T0,
    )
    engine.capture_snapshot()
    engine.set_state(layer="AirBox")

    body = dispatch_http(engine, "GET", "/kpi").body

    json.dumps(body, allow_nan=False)  # raises on NaN or an infinity
    assert body["layer_origins"]["AirBox"] == "live"
    assert "AirBox" not in body["degraded_layers"]
    assert body["citywide_avg_pm25"] == 15.0


@pytest.mark.parametrize("stored", [float("nan"), float("inf"), 1e200])
def test_get_kpi_ignores_an_unusable_reading_stored_by_an_older_writer(
    tmp_path: Path, stored: float
) -> None:
    engine = PulseEngine.from_fixtures(tmp_path / "data", fixtures_dir=FIXTURES_DIR, clock=lambda: T0)
    for minute in range(3):
        engine.capture_snapshot(now=T0 + timedelta(minutes=minute))
    pulse_path, _ = engine.watch_paths
    one_sensor = pl.col("entity_id") == "74DA38F7C616"
    publish_pulse(
        pl.read_parquet(pulse_path).with_columns(
            pl.when(one_sensor).then(stored).otherwise("pm25").alias("pm25")
        ),
        pulse_path,
    )
    engine.set_state(layer="AirBox")

    body = dispatch_http(engine, "GET", "/kpi").body

    json.dumps(body, allow_nan=False)  # raises on NaN or an infinity
    # The other 23 sensors' readings, which sum to 47 (this one read 0.0).
    assert body["citywide_avg_pm25"] == pytest.approx(47 / 23)
    assert body["sparkline"] == pytest.approx([47 / 23] * 3)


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
        NESTED_TOO_DEEPLY,
    ],
    ids=["unknown-district", "unknown-layer", "invalid-json", "not-an-object", "nested-too-deeply"],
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


def published_state(engine: PulseEngine) -> dict[str, object]:
    return json.loads(engine.watch_paths[1].read_text(encoding="utf-8"))


def test_every_filter_is_a_new_surface_commit_even_one_that_changes_nothing(
    engine: PulseEngine,
) -> None:
    first = dispatch_http(engine, "POST", "/filter", filter_body(district="大安區"))
    again = dispatch_http(engine, "POST", "/filter", filter_body(district="大安區"))

    first_id, again_id = first.body["state"]["state_id"], again.body["state"]["state_id"]
    assert first_id and again_id
    assert first_id != again_id
    assert published_state(engine)["state_id"] == again_id


def test_a_theme_reload_is_a_new_surface_commit_that_get_kpi_also_carries(
    engine: PulseEngine,
) -> None:
    before = dispatch_http(engine, "GET", "/kpi").body["state"]["state_id"]

    reload = dispatch_http(engine, "POST", "/theme/reload")

    state_id = reload.body["state"]["state_id"]
    assert state_id and state_id != before
    assert dispatch_http(engine, "GET", "/kpi").body["state"]["state_id"] == state_id
    assert published_state(engine)["state_id"] == state_id


def ack_body(state_id: object, session_id: object = "s-1", **extra: object) -> bytes:
    fields = {"state_id": state_id, "session_id": session_id, "applied_at": APPLIED_AT}
    return json.dumps(fields | extra, ensure_ascii=False).encode("utf-8")


APPLIED_AT = "2026-12-06T08:00:01.250000+00:00"  # the Workbench's clock


def current_state_id(engine: PulseEngine) -> str:
    return dispatch_http(engine, "GET", "/kpi").body["state"]["state_id"]


def test_a_first_acknowledgement_is_recorded_and_served_at_get_acks(
    engine: PulseEngine,
) -> None:
    state_id = current_state_id(engine)

    response = dispatch_http(engine, "POST", "/ack", ack_body(state_id))

    assert (response.status, response.body["first"]) == (200, True)
    assert dispatch_http(engine, "GET", "/acks").body == {
        "acks": [
            {
                "state_id": state_id,
                "session_id": "s-1",
                "applied_at": APPLIED_AT,
                "received_at": T0.isoformat(),
            }
        ]
    }


def surface_log_text(engine: PulseEngine) -> str:
    return (engine.watch_paths[1].parent / "surface_log.jsonl").read_text(encoding="utf-8")


def test_only_the_first_acknowledgement_per_session_counts(engine: PulseEngine) -> None:
    state_id = current_state_id(engine)
    dispatch_http(engine, "POST", "/ack", ack_body(state_id, "s-1"))
    log_before = surface_log_text(engine)

    repeat = dispatch_http(engine, "POST", "/ack", ack_body(state_id, "s-1"))

    assert (repeat.status, repeat.body["first"]) == (200, False)
    assert surface_log_text(engine) == log_before
    other_session = dispatch_http(engine, "POST", "/ack", ack_body(state_id, "s-2"))
    assert other_session.body["first"] is True
    acks = dispatch_http(engine, "GET", "/acks").body["acks"]
    assert [ack["session_id"] for ack in acks] == ["s-1", "s-2"]


def test_an_acknowledgement_of_an_unknown_state_id_is_404_and_writes_nothing(
    engine: PulseEngine,
) -> None:
    log_before = surface_log_text(engine)

    response = dispatch_http(engine, "POST", "/ack", ack_body("not-a-commit"))

    assert response.status == 404
    assert surface_log_text(engine) == log_before
    assert dispatch_http(engine, "GET", "/acks").body["acks"] == []


def test_an_older_commit_can_still_be_acknowledged(engine: PulseEngine) -> None:
    older = current_state_id(engine)
    dispatch_http(engine, "POST", "/filter", filter_body(district="大安區"))

    response = dispatch_http(engine, "POST", "/ack", ack_body(older))

    assert (response.status, response.body["first"]) == (200, True)


@pytest.mark.parametrize(
    "body",
    [
        json.dumps({"state_id": "{id}", "applied_at": APPLIED_AT}).encode(),
        ack_body("{id}", ""),
        ack_body("{id}", "s" * 65),
        ack_body("{id}", 7),
        json.dumps({"state_id": "{id}", "session_id": "s-1"}).encode(),
        ack_body("{id}", applied_at="yesterday"),
        ack_body("{id}", applied_at=None),
        ack_body("{id}", applied_at="2026-12-06T08:00:01"),
        ack_body(None),
        b"{not json",
        json.dumps(["{id}"]).encode(),
        NESTED_TOO_DEEPLY,
    ],
    ids=[
        "no-session-id",
        "empty-session-id",
        "session-id-over-64",
        "session-id-not-text",
        "no-applied-at",
        "applied-at-not-a-time",
        "applied-at-null",
        "applied-at-without-offset",
        "state-id-not-text",
        "invalid-json",
        "not-an-object",
        "nested-too-deeply",
    ],
)
def test_a_malformed_acknowledgement_is_400_and_writes_nothing(
    engine: PulseEngine, body: bytes
) -> None:
    body = body.replace(b"{id}", current_state_id(engine).encode())
    log_before = surface_log_text(engine)

    response = dispatch_http(engine, "POST", "/ack", body)

    assert response.status == 400
    assert surface_log_text(engine) == log_before
    assert dispatch_http(engine, "GET", "/acks").body["acks"] == []


def test_a_session_id_of_64_characters_is_accepted(engine: PulseEngine) -> None:
    response = dispatch_http(engine, "POST", "/ack", ack_body(current_state_id(engine), "s" * 64))

    assert response.status == 200
