"""Serve the recorded Feeds of #243 as if live, for a look at both Surfaces.

    cd analytics && PYTHONPATH=tests uv run python ../docs/evidence/m5/surfaces/replay.py DATA_DIR

Captures three Pulse Snapshots into DATA_DIR, which must not exist yet, then answers the HUD on 127.0.0.1:8787 until
stopped. The payloads are the ones tests/test_surfaces_agree.py checks.
"""

import sys
from pathlib import Path

from analytics.engine import PulseConfig, PulseEngine, serve_http
from conftest import FlakySource
from test_surfaces_agree import CAMPUS, UNFAMILIAR, capture_three, youbike_feed

data_dir = Path(sys.argv[1])
data_dir.mkdir()  # an earlier run's selection or snapshots would change what both Surfaces show
feeds = FlakySource()
feeds.payloads["YouBike"] = youbike_feed(CAMPUS, UNFAMILIAR)
writer = PulseEngine.open(config=PulseConfig(data_dir=data_dir), source=feeds)
capture_three(writer)
serve_http(writer)
