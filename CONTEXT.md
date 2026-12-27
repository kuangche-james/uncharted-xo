# Taipei Urban Pulse

Real-time urban mobility and environmental monitoring for Taipei City across a live desktop control surface and an interactive analytical surface.

## Language

### Geography & Entities

**District**:
One of Taipei City's twelve administrative districts (`大安區`, `信義區`, `中山區`, etc.). Bike Stations and Parking Lots carry official District assignments; Air Sensors—and any Bike Station or Parking Lot whose feed `sarea` or `area` is not one of the twelve Districts (such as `臺大公館校區`)—inherit a District by nearest district centroid.
_Avoid_: Area, zone, borough, region

**Bike Station**:
A public bicycle dock in Taipei with a fixed dock capacity, current rentable bikes, current open return docks, and geographic coordinates.
_Avoid_: Node, stop, kiosk, point

**Parking Lot**:
A public off-street car and scooter parking facility in Taipei with a fixed capacity, live available space count, and geographic coordinates. Missing or inapplicable vehicle-type counts are excluded rather than treated as zero.
_Avoid_: Garage, site, spot

**Air Sensor**:
A street-level micro-climate sensor that its Feed places in Taipei City, at a coordinate inside the city's bounds, reporting particulate matter (PM2.5), temperature, and relative humidity.
_Avoid_: Weather station, probe, device

**Entity**:
One Bike Station, Parking Lot, or Air Sensor as observed in a Pulse Snapshot; the unit a Layer counts and the Workbench brushes.
_Avoid_: Record, item, feature

**Layer**:
One of the three urban telemetry domains selectable on both Surfaces: YouBike, Parking, or AirBox.
_Avoid_: Feed, tab, mode, channel

**Feed**:
A municipal open-data endpoint that a Layer's observations come from; the Parking Layer draws on two (live availability and lot metadata).
_Avoid_: API, source, stream

**Layer Origin**:
Where a **Layer**'s rows in a **Pulse Snapshot** came from. A **Writer** uses its **Feed** (`live`) or a committed fixture (`fixture` with `--fixtures`) as its primary source, and can fall back to the last payload that parsed in this process (`last_good`), a fixture, or `empty` when nothing is usable.
_Avoid_: Source, provenance, status

**Degraded Layer**:
A **Layer** that lacks rows, uses a fallback, or came from a live **Feed** whose time was missing, unreadable or more than one hour before capture. Old readings retain their **Layer Origin** and remain visible with their date, and a **Writer** running on fixtures ignores age.
_Avoid_: Failed Layer, offline Layer

### Metrics & Snapshots

**Bike Fill**:
The ratio of currently rentable bikes to total dock capacity at a Bike Station (`0` to `1`), where both extremes (`0` bike-starved and `1` dock-starved) represent poor availability.
_Avoid_: Bike occupancy, bike utilization

**Station Stress**:
The critical condition of an active Bike Station whose Bike Fill is at or below `0.10` (bike-starved) or at or above `0.90` (dock-starved).
_Avoid_: Shortage, alert state

**Rebalancing Urgency**:
The fraction (`0` to `1`) of active Bike Stations within a District that are currently experiencing Station Stress.
_Avoid_: Pressure score, imbalance index

**Parking Saturation**:
The occupied fraction (`0` to `1`) of a Parking Lot (`1 - available / total`), where `0` is empty and `1` is full; for a District, the occupied share of all its Parking Lots' spaces combined.
_Avoid_: Parking fill, parking availability

**Spatial Anomaly**:
A cross-district z-score measuring how far a District's current metric deviates from Taipei's twelve-district mean within a single Pulse Snapshot, enabling anomaly detection from the first observation without historical timestamps.
_Avoid_: Drift, spike, temporal z-score

**Pulse Snapshot**:
A single timestamped point-in-time capture of Taipei's Bike Stations, Parking Lots, and Air Sensors retained within a rolling 24-hour window.
_Avoid_: Dump, batch, tick

**Live Pulse Snapshot**:
For one Layer, a Pulse Snapshot whose rows for that Layer came from its primary source, not made up by `--backfill-demo`. The active Layer's temporal history waits for three, unless `--backfill-demo` points fill the gap (ADR-0003).
_Avoid_: Real snapshot, fresh snapshot

**District Pulse**:
The aggregated three-layer summary for one District at a given Pulse Snapshot, combining Rebalancing Urgency, Parking Saturation, average PM2.5, temperature, and humidity, and Spatial Anomaly scores.
_Avoid_: District summary, district row

### Surfaces

**Surface State**:
The active cross-surface selection shared between the HUD and Workbench, consisting of the selected District (or all of Taipei), active Layer, and active Theme Palette version.
_Avoid_: Cockpit State, UI state, filter payload, session

**Theme Palette**:
A named semantic color set (background, foreground, accent, muted, and alert tones) applied uniformly across both Surfaces.
_Avoid_: Skin, stylesheet, color scheme

**HUD**:
The compact, glanceable native desktop surface showing live citywide indicators, district pressure visuals, and District/Layer controls.
_Avoid_: Sidebar, widget, control panel

**Workbench**:
The interactive analytical surface for spatial map brushing, linked multi-chart exploration, and tabular inspection of Pulse Snapshots.
_Avoid_: Notebook, dashboard, web app

**Console**:
The HUD and the Workbench side by side on the remote desktop, the HUD on the left; it comes up with the desktop and comes back whenever the desktop restarts.
_Avoid_: Split, dashboard

### Workbench Acknowledgements

**Surface Commit**:
One publication of the Surface State by the Writer, with its own identifier and a cause: a District or Layer filter, a theme switch, a Writer start, or a theme recovery. A filter that changes nothing is still a new Surface Commit, so each one can be confirmed on its own.
_Avoid_: Update, write, event

**Workbench Session**:
One open Workbench page, from when it loads until it is reloaded or closed; its server side can linger briefly after the page closes. Not the Surface State, which every Workbench Session and the HUD share.
_Avoid_: Tab, kernel, client

**Acknowledgement**:
A Workbench Session's report that it has finished computing its view for one Surface Commit, which attests the computation but not what the screen painted. Only the first per Surface Commit and Workbench Session counts.
_Avoid_: Ack, receipt, confirmation

**Surface Log**:
The Writer's ordered record of every Surface Commit and every first Acknowledgement, kept whole so the evidence outlives any one session.
_Avoid_: Audit log, journal

**Commit Verdict**:
What a Surface Commit came to: **confirmed** (acknowledged within the late budget), **late** (first acknowledged after it), **superseded** (a newer Surface Commit landed within the late budget and before any Acknowledgement), or **missing** (never acknowledged).
_Avoid_: Status, result
