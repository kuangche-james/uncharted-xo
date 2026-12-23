## M4 gate report

Commit `ae7d7e1bdd25de8180080550677c14bbe1e7d4b8`, run at 2026-12-23T12:09:00Z.

**Gate: PASS**

### Gate checks

#### M4

- PASS console, exact-app and workbench-window active: active active active
- PASS 50/50 split, HUD left of the Workbench: HUD 941x1056 at 12,12 on workspace 1; Workbench 941x1056 at 967,12 on workspace 1
- PASS Console on tokyo-night, YouBike / All Taipei: ~/m4-stage/screenshots/console-baseline-tokyo-night.png
- PASS live filter to 中正區 / YouBike: ~/m4-stage/screenshots/console-filtered-district.png
- PASS filter back to All Taipei
- PASS live theme switch to catppuccin-latte: ~/m4-stage/screenshots/console-theme-switched.png
- PASS theme back to tokyo-night
- PASS end-to-end baseline: already on YouBike · All Taipei
- PASS end-to-end tap district-中正區: HUD and surface_state.json show YouBike · 中正區 (9fecc2cc47664b80814c45f5f08cde2a); Commit Verdict confirmed
- PASS end-to-end tap district-all: HUD and surface_state.json show YouBike · All Taipei (c218baf76a674c40b49d04f5fd383161); Commit Verdict confirmed
- PASS end-to-end tap district-大安區: HUD and surface_state.json show YouBike · 大安區 (28d2437478c2461183a838debb578ca4); Commit Verdict confirmed
- PASS end-to-end tap district-all: HUD and surface_state.json show YouBike · All Taipei (2bd8555c0a7e4fcbb044b7b472839f1c); Commit Verdict confirmed
- PASS end-to-end tap layer-Parking: HUD and surface_state.json show Parking · All Taipei (23a4bb64a86c47f98d7c42647b607a84); Commit Verdict confirmed
- PASS end-to-end tap layer-YouBike: HUD and surface_state.json show YouBike · All Taipei (153167695a864b29ad6b1935e30c5322); Commit Verdict confirmed
- PASS end-to-end driver ops: tree, tap, state, screenshot, perf and logs answered
- PASS end-to-end restore: the Surface State is back on YouBike · All Taipei
- PASS Surface State restored after the M4 checks
- PASS Console's HUD up through the end-to-end test: still PID 547, with its window
- PASS ~/m4-stage has the 5 screenshots, e2e-summary.json and scripted-window.json
- PASS Console restored after the M3 regression: HUD 941x1056 at 12,12 on workspace 1; Workbench 941x1056 at 967,12 on workspace 1

#### M3 regression

- PASS monitor scale 1.0: Virtual-1 at 1
- PASS exact setup --check --platform linux: SDK tools ready. Build scripts select the pinned stable/nightly without changing rustup default.
- PASS bun exact.mjs test linux (smoke test): 13 passed, 0 failed
- PASS Surface State restored after the smoke test
- PASS headless tiny-skia painter (EXACT_PAINTER=cpu): painter: cpu; boot 31.6 ms; 57 nodes; root 420x860; error none
- PASS headless vello painter (EXACT_PAINTER=gpu): painter: gpu — llvmpipe (LLVM 23.1.7, 256 bits) (Vulkan); device 764.3 ms, shaders 146.4 ms (pipeline cache); boot 6448.9 ms; 57 nodes; root 420x860; error none
- PASS tiny-skia float took effect
- PASS tiny-skia window followed the last resize: 500x400
- PASS tiny-skia re-tile took effect
- PASS Keyboard picks the Parking Layer: via send_shortcut
- PASS Surface State restored after the keyboard check
- PASS tiny-skia unit active after the burst
- PASS tiny-skia window mapped to its PID
- PASS tiny-skia journal has no panic
- PASS vello float took effect
- PASS vello window followed the last resize: 500x400
- PASS vello re-tile took effect
- PASS vello unit active after the burst
- PASS vello window mapped to its PID
- PASS vello journal has no panic

#### M2 regression

- PASS Lavapipe in vulkaninfo: llvmpipe (LLVM 23.1.7, 256 bits)
- PASS Virtual-1 in hyprctl monitors: Monitor Virtual-1 (ID 0):
- PASS wayvnc listens on 127.0.0.1:5900 only: 127.0.0.1:5900
- PASS hyprland-headless and wayvnc active: active active
- PASS live YouBike capture (scratch folder): origins {'YouBike': 'live', 'Parking': 'live', 'AirBox': 'live'}
- PASS hud_readout under 100 ms (synthetic 24h history): best of 5: 60.5 ms over 1440 Pulse Snapshots
- PASS workbench_view under 100 ms (synthetic 24h history): best of 5: 58.6 ms over 1440 Pulse Snapshots
- PASS hud_readout under 100 ms (real window): best of 5: 28.3 ms over 95 Pulse Snapshots
- PASS workbench_view under 100 ms (real window): best of 5: 26.0 ms over 95 Pulse Snapshots
- PASS Writer's latest Pulse Snapshot under 2 minutes old with YouBike live: 37 s old, origins {'YouBike': 'live', 'Parking': 'live', 'AirBox': 'live'}

### Bring-up checks (record only)

#### M4

- RECORD end-to-end acknowledging sessions: s_erzjd4
- RECORD end-to-end summary: /home/arch/m4-stage/e2e-summary.json
- PASS theme-set hook executable: ~/.config/omarchy/hooks/theme-set
- PASS workbench.service sets PYTHONHASHSEED=0

#### M3 regression

- RECORD tiny-skia time to window: 36 ms
- RECORD tiny-skia CPU and RSS: 0.5% CPU, 82804 kB RSS
- RECORD vello time to window: 769 ms
- RECORD vello CPU and RSS: 21.2% CPU, 383196 kB RSS
- PASS Exact checkout at exact.pin: pin e525fdb8735f, ~/exact at e525fdb8735f
- PASS free space in ~ for the next Exact build: 15.9 GiB (5 GiB needed)

#### M2 regression

- PASS writer, hyprland-headless, wayvnc and workbench active: active active active active
- PASS theme.name is tokyo-night: tokyo-night
- PASS GET /theme is not the fallback: "is_fallback": false
- PASS root disk about 30 GB: size 30G, free 16G
- PASS a Traditional Chinese font: 80 fonts, first Noto Sans CJK JP
- PASS last setup line is READY: OMARCHY-LITE READY ae7d7e1bdd25de8180080550677c14bbe1e7d4b8

### Owner checks

Tick them in the bring-up issue.

- OWNER 50/50 split, and both painters in the M3 regression, crisp in noVNC
- OWNER live theme switch (tokyo-night → catppuccin-latte → tokyo-night) visibly restyled the HUD and the Workbench charts (marimo's outer page stays light)
- OWNER owner-operated walkthrough responsive: HUD clicks update the Workbench, and its map brush filters the bar chart and table

### Raw output

<details><summary>console, exact-app and workbench-window active</summary>

```
active
active
active
```
</details>
<details><summary>50/50 split, HUD left of the Workbench</summary>

```
[{
    "address": "0x564a189eb4d0",
    "mapped": true,
    "hidden": false,
    "visible": true,
    "acceptsInput": true,
    "at": [967, 12],
    "size": [941, 1056],
    "workspace": {
        "address": "1",
        "id": 1,
        "type": "normal",
        "name": "1"
    },
    "floating": false,
    "monitor": 0,
    "class": "chrome-127.0.0.1__-Default",
    "title": "Taipei Urban Pulse Workbench",
    "initialClass": "chrome-127.0.0.1__-Default",
    "initialTitle": "127.0.0.1_/",
    "pid": 633,
    "xwayland": false,
    "pinned": false,
    "pinFullscreened": false,
    "fullscreen": 0,
    "fullscreenClient": 0,
    "fullscreenHandler": "default",
    "allowedOverFullscreen": true,
    "grouped": [],
    "tags": [],
    "swallowing": "0x0",
    "focusHistoryID": 1,
    "inhibitingIdle": false,
    "xdgTag": "",
    "xdgDescription": "",
    "contentType": "none",
    "tearingHint": false,
    "stableId": "18000003"
},{
    "address": "0x564a157f71c0",
    "mapped": true,
    "hidden": false,
    "visible": true,
    "acceptsInput": true,
    "at": [12, 12],
    "size": [941, 1056],
    "workspace": {
        "address": "1",
        "id": 1,
        "type": "normal",
        "name": "1"
    },
    "floating": false,
    "monitor": 0,
    "class": "tw.uncharted.taipeipulse",
    "title": "Taipei Pulse",
    "initialClass": "tw.uncharted.taipeipulse",
    "initialTitle": "Taipei Pulse",
    "pid": 547,
    "xwayland": false,
    "pinned": false,
    "pinFullscreened": false,
    "fullscreen": 0,
    "fullscreenClient": 0,
    "fullscreenHandler": "default",
    "allowedOverFullscreen": true,
    "grouped": [],
    "tags": [],
    "swallowing": "0x0",
    "focusHistoryID": 0,
    "inhibitingIdle": false,
    "xdgTag": "",
    "xdgDescription": "",
    "contentType": "none",
    "tearingHint": false,
    "stableId": "18000000"
}]
```
</details>
<details><summary>Console on tokyo-night, YouBike / All Taipei</summary>

```
~/m4-stage/screenshots/console-baseline-tokyo-night.png
```
</details>
<details><summary>live filter to 中正區 / YouBike</summary>

```
~/m4-stage/screenshots/console-filtered-district.png
```
</details>
<details><summary>filter back to All Taipei</summary>

```
confirmed
```
</details>
<details><summary>live theme switch to catppuccin-latte</summary>

```
~/m4-stage/screenshots/console-theme-switched.png
```
</details>
<details><summary>theme back to tokyo-night</summary>

```
confirmed
```
</details>
<details><summary>python -m analytics.e2e</summary>

```
- PASS end-to-end baseline: already on YouBike · All Taipei
- PASS end-to-end tap district-中正區: HUD and surface_state.json show YouBike · 中正區 (9fecc2cc47664b80814c45f5f08cde2a); Commit Verdict confirmed
- PASS end-to-end tap district-all: HUD and surface_state.json show YouBike · All Taipei (c218baf76a674c40b49d04f5fd383161); Commit Verdict confirmed
- PASS end-to-end tap district-大安區: HUD and surface_state.json show YouBike · 大安區 (28d2437478c2461183a838debb578ca4); Commit Verdict confirmed
- PASS end-to-end tap district-all: HUD and surface_state.json show YouBike · All Taipei (2bd8555c0a7e4fcbb044b7b472839f1c); Commit Verdict confirmed
- PASS end-to-end tap layer-Parking: HUD and surface_state.json show Parking · All Taipei (23a4bb64a86c47f98d7c42647b607a84); Commit Verdict confirmed
- PASS end-to-end tap layer-YouBike: HUD and surface_state.json show YouBike · All Taipei (153167695a864b29ad6b1935e30c5322); Commit Verdict confirmed
- PASS end-to-end driver ops: tree, tap, state, screenshot, perf and logs answered
- PASS end-to-end restore: the Surface State is back on YouBike · All Taipei
- RECORD end-to-end acknowledging sessions: s_erzjd4
- RECORD end-to-end summary: /home/arch/m4-stage/e2e-summary.json
```
</details>
<details><summary>Surface State restored after the M4 checks</summary>

```
{"district":"北投區","layer":"YouBike"}
```
</details>
<details><summary>Console's HUD up through the end-to-end test</summary>

```
still PID 547, with its window
```
</details>
<details><summary>~/m4-stage has the 5 screenshots, e2e-summary.json and scripted-window.json</summary>

```
/home/arch/m4-stage:
total 176
-rw-r--r-- 1 arch arch 68556 Dec 23 12:07 e2e-district.png
-rw-r--r-- 1 arch arch 59261 Dec 23 12:07 e2e-layer-Parking.png
-rw-r--r-- 1 arch arch 43592 Dec 23 12:07 e2e-summary.json
drwxr-xr-x 1 arch arch   174 Dec 23 12:07 screenshots
-rw-r--r-- 1 arch arch   124 Dec 23 12:07 scripted-window.json

/home/arch/m4-stage/screenshots:
total 552
-rw-r--r-- 1 arch arch 218712 Dec 23 12:06 console-baseline-tokyo-night.png
-rw-r--r-- 1 arch arch 132524 Dec 23 12:06 console-filtered-district.png
-rw-r--r-- 1 arch arch 207206 Dec 23 12:07 console-theme-switched.png
```
</details>
<details><summary>theme-set hook executable</summary>

```
-rwxr-xr-x 1 arch arch 1131 Dec 23 10:30 /home/arch/.config/omarchy/hooks/theme-set
```
</details>
<details><summary>workbench.service sets PYTHONHASHSEED=0</summary>

```
PYTHONHASHSEED=0
```
</details>
<details><summary>monitor scale 1.0</summary>

```
[{
    "id": 0,
    "name": "Virtual-1",
    "description": "",
    "make": "",
    "model": "",
    "serial": "",
    "width": 1920,
    "height": 1080,
    "physicalWidth": 0,
    "physicalHeight": 0,
    "refreshRate": 60.00000,
    "x": 0,
    "y": 0,
    "activeWorkspace": {
        "address": "1",
        "id": 1,
        "type": "normal",
        "name": "1"
    },
    "specialWorkspace": {
        "address": "",
        "type": "",
        "name": ""
    },
    "reserved": [0, 0, 0, 0],
    "scale": 1,
    "transform": 0,
    "focused": true,
    "dpmsStatus": true,
    "vrr": false,
    "solitary": "0",
    "solitaryBlockedBy": ["WINDOWED","CANDIDATE"],
    "activelyTearing": false,
    "tearingBlockedBy": ["NOT_TORN","USER","CANDIDATE","HW_CURSOR"],
    "directScanoutTo": "0",
    "directScanoutBlockedBy": ["USER","CANDIDATE"],
    "disabled": false,
    "currentFormat": "XRGB8888",
    "mirrorOf": "none",
    "availableModes": ["1024x768@60.00Hz","4096x2160@60.00Hz","4096x2160@59.94Hz","2560x1600@59.99Hz","2560x1600@59.97Hz","1920x1440@60.00Hz","1856x1392@59.99Hz","1792x1344@60.00Hz","2048x1152@60.00Hz","1920x1200@59.88Hz","1920x1200@59.95Hz","1920x1080@60.00Hz","1600x1200@60.00Hz","1680x1050@59.95Hz","1680x1050@59.88Hz","1400x1050@59.98Hz","1400x1050@59.95Hz","1600x900@60.00Hz","1280x1024@60.02Hz","1440x900@59.89Hz","1440x900@59.90Hz","1280x960@60.00Hz","1366x768@59.79Hz","1366x768@60.00Hz","1360x768@60.02Hz","1280x800@59.81Hz","1280x800@59.91Hz","1280x768@59.87Hz","1280x768@59.99Hz","1280x720@60.00Hz","800x600@60.32Hz","800x600@56.25Hz","848x480@60.00Hz","640x480@59.94Hz"],
    "colorManagementPreset": "srgb",
    "sdrBrightness": 1,
    "sdrSaturation": 1,
    "sdrMinLuminance": 0.2,
    "sdrMaxLuminance": 80,
    "hardwareCursorsInUse": true,
    "hardwareDetails": {
        "backend": "drm",
        "hdr": false,
        "chroma": false,
        "bt2020": false,
        "vrrCapable": false
    }
}]
```
</details>
<details><summary>exact setup --check --platform linux</summary>

```
ok      rustup: 1.29.4 (SDK any)
ok      Rust: 1.100.1 (SDK 1.100.1)
ok      Bun: 1.4.5 (SDK >=1.4.2)
ok      node_modules: installed (SDK bun.lock)
ok      Hermes bundle (x86_64-unknown-linux-gnu): verified by hermes-lean-sys (SDK the pinned Ibex release) — for TypeScript apps
ok      Cargo crates: in Cargo cache (SDK exact2's Cargo.lock)
SDK tools ready. Build scripts select the pinned stable/nightly without changing rustup default.
```
</details>
<details><summary>bun exact.mjs test linux (smoke test)</summary>

```
test "zones 1, 2 and 3 are on screen": ok
test "a District tap changes the Surface State on the Writer": ok
test "a Writer that can't be reached says so": ok
  note: line 27: `fail fetch "http://127.0.0.1:8787/kpi"` is armed before the app has loaded its data, so every first load to it fails; a client that must sync once before it works offline (Snapback4's) cannot open its data at all. To test going offline after a load, put `clock data` before it; a launch with no network is what it tests as written
test "one screenshot per Layer": ok
test "a Layer switch stays under its work ceilings": ok
test "the trend is a line through every point, with its range": ok
test "a flat trend is drawn and says its one value": ok
test "a trend whose ends round to the same label is flat": ok
test "under 3 points the trend says how many live snapshots it has": ok
test "the top 8 are rows of District, bar and value; AirBox bars fill at 35 µg/m³": ok
test "a Degraded Layer is tagged in the rail with its origin": ok
test "a Layer on its primary source has no tag, and an unrecorded origin reads unknown": ok
test "a District with too few readings says so once the city has 3 live snapshots": ok
13 passed, 0 failed
```
</details>
<details><summary>Surface State restored after the smoke test</summary>

```
{"district":"北投區","layer":"YouBike"}
```
</details>
<details><summary>headless tiny-skia painter (EXACT_PAINTER=cpu)</summary>

```
boot 31.6 ms; 57 nodes; root 420x860; error none
painter: cpu
phases: fonts 6.2 ms (741 faces, sans-serif "Noto Sans"); runner+layout 11.2 ms of which 32 text measurements (0 cached) 0.9 ms shaping; paint 2.6 ms (render 2.5 ms, readback 0.0 ms) at 420x860
images: none
smoke ok
```
</details>
<details><summary>headless vello painter (EXACT_PAINTER=gpu)</summary>

```
boot 6448.9 ms; 57 nodes; root 420x860; error none
painter: gpu — llvmpipe (LLVM 23.1.7, 256 bits) (Vulkan); device 764.3 ms, shaders 146.4 ms (pipeline cache)
phases: fonts 5.8 ms (741 faces, sans-serif "Noto Sans"); runner+layout 12.2 ms of which 32 text measurements (0 cached) 1.0 ms shaping; paint 13.1 ms (render 11.4 ms, readback 1.0 ms) at 420x860
images: none
smoke ok
```
</details>
<details><summary>hud-window-check</summary>

```
- RECORD tiny-skia time to window: 36 ms
- PASS tiny-skia float took effect
- PASS tiny-skia window followed the last resize: 500x400
- PASS tiny-skia re-tile took effect
- PASS Keyboard picks the Parking Layer: via send_shortcut
- PASS Surface State restored after the keyboard check
- PASS tiny-skia unit active after the burst
- PASS tiny-skia window mapped to its PID
- PASS tiny-skia journal has no panic
- RECORD tiny-skia CPU and RSS: 0.5% CPU, 82804 kB RSS
Running as unit: hud-window-check-vello.service; invocation ID: a123ff3837504562bf8805c6c99787b7
- RECORD vello time to window: 769 ms
- PASS vello float took effect
- PASS vello window followed the last resize: 500x400
- PASS vello re-tile took effect
- PASS vello unit active after the burst
- PASS vello window mapped to its PID
- PASS vello journal has no panic
- RECORD vello CPU and RSS: 21.2% CPU, 383196 kB RSS
```
</details>
<details><summary>Exact checkout at exact.pin</summary>

```
pin e525fdb8735f6fc44e4e97eb7c538ee1a2301853
HEAD e525fdb8735f6fc44e4e97eb7c538ee1a2301853
```
</details>
<details><summary>free space in ~ for the next Exact build</summary>

```
Avail
16356
```
</details>
<details><summary>Lavapipe in vulkaninfo</summary>

```
'DISPLAY' environment variable not set... skipping surface info
==========
VULKANINFO
==========

Vulkan Instance Version: 1.4.370


Instance Extensions: count = 20
-------------------------------
VK_EXT_debug_report                    : extension revision 10
VK_EXT_debug_utils                     : extension revision 2
VK_EXT_headless_surface                : extension revision 1
VK_EXT_layer_settings                  : extension revision 2
VK_EXT_surface_maintenance1            : extension revision 1
VK_EXT_swapchain_colorspace            : extension revision 5
VK_KHR_device_group_creation           : extension revision 1
VK_KHR_external_fence_capabilities     : extension revision 1
VK_KHR_external_memory_capabilities    : extension revision 1
VK_KHR_external_semaphore_capabilities : extension revision 1
VK_KHR_get_physical_device_properties2 : extension revision 2
VK_KHR_get_surface_capabilities2       : extension revision 1
VK_KHR_portability_enumeration         : extension revision 1
VK_KHR_surface                         : extension revision 25
VK_KHR_surface_maintenance1            : extension revision 1
VK_KHR_surface_protected_capabilities  : extension revision 1
VK_KHR_wayland_surface                 : extension revision 6
VK_KHR_xcb_surface                     : extension revision 6
VK_KHR_xlib_surface                    : extension revision 6
VK_LUNARG_direct_driver_loading        : extension revision 1

Instance Layers: count = 1
--------------------------
VK_LAYER_MESA_device_select Linux device selection layer 1.4.303  version 1

Devices:
========
GPU0:
	apiVersion         = 1.4.363
	driverVersion      = 26.3.3
	vendorID           = 0x10005
	deviceID           = 0x0000
	deviceType         = PHYSICAL_DEVICE_TYPE_CPU
	deviceName         = llvmpipe (LLVM 23.1.7, 256 bits)
	driverID           = DRIVER_ID_MESA_LLVMPIPE
	driverName         = llvmpipe
	driverInfo         = Mesa 26.3.3-arch1.1 (LLVM 23.1.7)
	conformanceVersion = 1.3.1.1
	deviceUUID         = 6d657361-3236-2e33-2e33-2d6172636800
	driverUUID         = 6c6c766d-7069-7065-5555-494400000000
```
</details>
<details><summary>Virtual-1 in hyprctl monitors</summary>

```
Monitor Virtual-1 (ID 0):
	1920x1080@60.00000 at 0x0
	description: 
	make: 
	model: 
	physical size (mm): 0x0
	serial: 
	active workspace: 1 (1)
	special workspace:  ()
	reserved: 0 0 0 0
	scale: 1
	transform: 0
	focused: yes
	dpmsStatus: 1
	vrr: false
	solitary: 0
	solitaryBlockedBy: windowed mode,missing candidate
	activelyTearing: false
	tearingBlockedBy: next frame is not torn,user settings,missing candidate,hw cursor
	directScanoutTo: 0
	directScanoutBlockedBy: user settings,screen record/screenshot,missing candidate
	disabled: false
	currentFormat: XRGB8888
	mirrorOf: none
	availableModes: 1024x768@60.00Hz 4096x2160@60.00Hz 4096x2160@59.94Hz 2560x1600@59.99Hz 2560x1600@59.97Hz 1920x1440@60.00Hz 1856x1392@59.99Hz 1792x1344@60.00Hz 2048x1152@60.00Hz 1920x1200@59.88Hz 1920x1200@59.95Hz 1920x1080@60.00Hz 1600x1200@60.00Hz 1680x1050@59.95Hz 1680x1050@59.88Hz 1400x1050@59.98Hz 1400x1050@59.95Hz 1600x900@60.00Hz 1280x1024@60.02Hz 1440x900@59.89Hz 1440x900@59.90Hz 1280x960@60.00Hz 1366x768@59.79Hz 1366x768@60.00Hz 1360x768@60.02Hz 1280x800@59.81Hz 1280x800@59.91Hz 1280x768@59.87Hz 1280x768@59.99Hz 1280x720@60.00Hz 800x600@60.32Hz 800x600@56.25Hz 848x480@60.00Hz 640x480@59.94Hz 
	colorManagementPreset: srgb
	sdrBrightness: 1
	sdrSaturation: 1
	sdrMinLuminance: 0.2
	sdrMaxLuminance: 80
	hardwareCursorsInUse: true
	hardwareDetails:
		backend: drm
		hdr: no
		chroma: no
		bt2020: no
		vrrCapable: no
```
</details>
<details><summary>wayvnc listens on 127.0.0.1:5900 only</summary>

```
LISTEN 0      16     127.0.0.1:5900 0.0.0.0:*
```
</details>
<details><summary>hyprland-headless and wayvnc active</summary>

```
active
active
```
</details>
<details><summary>python -m analytics.gate</summary>

```
- PASS live YouBike capture (scratch folder): origins {'YouBike': 'live', 'Parking': 'live', 'AirBox': 'live'}
- PASS hud_readout under 100 ms (synthetic 24h history): best of 5: 60.5 ms over 1440 Pulse Snapshots
- PASS workbench_view under 100 ms (synthetic 24h history): best of 5: 58.6 ms over 1440 Pulse Snapshots
- PASS hud_readout under 100 ms (real window): best of 5: 28.3 ms over 95 Pulse Snapshots
- PASS workbench_view under 100 ms (real window): best of 5: 26.0 ms over 95 Pulse Snapshots
```
</details>
<details><summary>Writer's latest Pulse Snapshot under 2 minutes old with YouBike live</summary>

```
2026-12-23 12:08:24,108 INFO Pulse Snapshot 2026-12-23T12:08:21.549324+00:00: {'YouBike': 'live', 'Parking': 'live', 'AirBox': 'live'}
```
</details>
<details><summary>writer, hyprland-headless, wayvnc and workbench active</summary>

```
active
active
active
active
```
</details>
<details><summary>theme.name is tokyo-night</summary>

```
tokyo-night
```
</details>
<details><summary>GET /theme is not the fallback</summary>

```
{"name": "tokyo-night", "background": "#1a1b26", "foreground": "#a9b1d6", "accent": "#7aa2f7", "muted": "#414868", "alert": "#f7768e", "ansi": ["#13141c", "#f7768e", "#9ece6a", "#e0af68", "#7aa2f7", "#ad8ee6", "#449dab", "#a9b1d6"], "is_fallback": false}
```
</details>
<details><summary>root disk about 30 GB</summary>

```
1G-blocks Avail
      30G   16G
```
</details>
<details><summary>a Traditional Chinese font</summary>

```
/usr/share/fonts/noto-cjk/NotoSansCJK-Light.ttc: Noto Sans CJK JP,Noto Sans CJK JP Light:style=Light,Regular
/usr/share/fonts/noto-cjk/NotoSerifCJK-ExtraLight.ttc: Noto Serif CJK TC,Noto Serif CJK TC ExtraLight:style=ExtraLight,Regular
/usr/share/fonts/noto-cjk/NotoSansCJK-DemiLight.ttc: Noto Sans CJK HK,Noto Sans CJK HK DemiLight:style=DemiLight,Regular
/usr/share/fonts/noto-cjk/NotoSerifCJK-ExtraLight.ttc: Noto Serif CJK KR,Noto Serif CJK KR ExtraLight:style=ExtraLight,Regular
/usr/share/fonts/noto-cjk/NotoSerifCJK-Medium.ttc: Noto Serif CJK TC,Noto Serif CJK TC Medium:style=Medium,Regular
/usr/share/fonts/noto-cjk/NotoSerifCJK-SemiBold.ttc: Noto Serif CJK TC,Noto Serif CJK TC SemiBold:style=SemiBold,Regular
/usr/share/fonts/noto-cjk/NotoSerifCJK-Medium.ttc: Noto Serif CJK HK,Noto Serif CJK HK Medium:style=Medium,Regular
/usr/share/fonts/noto-cjk/NotoSerifCJK-Medium.ttc: Noto Serif CJK SC,Noto Serif CJK SC Medium:style=Medium,Regular
/usr/share/fonts/noto-cjk/NotoSansCJK-Medium.ttc: Noto Sans CJK KR,Noto Sans CJK KR Medium:style=Medium,Regular
/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc: Noto Sans CJK SC:style=Regular
/usr/share/fonts/noto-cjk/NotoSerifCJK-Light.ttc: Noto Serif CJK JP,Noto Serif CJK JP Light:style=Light,Regular
/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc: Noto Sans CJK TC:style=Regular
/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc: Noto Sans CJK JP:style=Regular
/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc: Noto Sans CJK KR:style=Regular
/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc: Noto Sans CJK HK:style=Regular
/usr/share/fonts/noto-cjk/NotoSansCJK-DemiLight.ttc: Noto Sans CJK KR,Noto Sans CJK KR DemiLight:style=DemiLight,Regular
/usr/share/fonts/noto-cjk/NotoSerifCJK-Black.ttc: Noto Serif CJK JP,Noto Serif CJK JP Black:style=Black,Regular
/usr/share/fonts/noto-cjk/NotoSerifCJK-SemiBold.ttc: Noto Serif CJK SC,Noto Serif CJK SC SemiBold:style=SemiBold,Regular
/usr/share/fonts/noto-cjk/NotoSerifCJK-ExtraLight.ttc: Noto Serif CJK JP,Noto Serif CJK JP ExtraLight:style=ExtraLight,Regular
/usr/share/fonts/noto-cjk/NotoSansCJK-DemiLight.ttc: Noto Sans CJK TC,Noto Sans CJK TC DemiLight:style=DemiLight,Regular
/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc: Noto Sans Mono CJK TC:style=Bold
/usr/share/fonts/noto-cjk/NotoSerifCJK-Black.ttc: Noto Serif CJK SC,Noto Serif CJK SC Black:style=Black,Regular
/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc: Noto Sans Mono CJK SC:style=Bold
/usr/share/fonts/noto-cjk/NotoSansCJK-Thin.ttc: Noto Sans CJK JP,Noto Sans CJK JP Thin:style=Thin,Regular
/usr/share/fonts/noto-cjk/NotoSansCJK-Black.ttc: Noto Sans CJK TC,Noto Sans CJK TC Black:style=Black,Regular
/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc: Noto Sans Mono CJK JP:style=Bold
/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc: Noto Sans Mono CJK HK:style=Bold
/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc: Noto Sans Mono CJK KR:style=Bold
/usr/share/fonts/noto-cjk/NotoSansCJK-Light.ttc: Noto Sans CJK KR,Noto Sans CJK KR Light:style=Light,Regular
/usr/share/fonts/noto-cjk/NotoSansCJK-Thin.ttc: Noto Sans CJK KR,Noto Sans CJK KR Thin:style=Thin,Regular
/usr/share/fonts/noto-cjk/NotoSansCJK-Thin.ttc: Noto Sans CJK HK,Noto Sans CJK HK Thin:style=Thin,Regular
/usr/share/fonts/noto-cjk/NotoSansCJK-Light.ttc: Noto Sans CJK HK,Noto Sans CJK HK Light:style=Light,Regular
/usr/share/fonts/noto-cjk/NotoSansCJK-Light.ttc: Noto Sans CJK TC,Noto Sans CJK TC Light:style=Light,Regular
/usr/share/fonts/noto-cjk/NotoSerifCJK-Medium.ttc: Noto Serif CJK JP,Noto Serif CJK JP Medium:style=Medium,Regular
/usr/share/fonts/noto-cjk/NotoSerifCJK-Light.ttc: Noto Serif CJK SC,Noto Serif CJK SC Light:style=Light,Regular
/usr/share/fonts/noto-cjk/NotoSansCJK-Black.ttc: Noto Sans CJK HK,Noto Sans CJK HK Black:style=Black,Regular
/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc: Noto Sans Mono CJK KR:style=Regular
/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc: Noto Sans Mono CJK HK:style=Regular
/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc: Noto Sans Mono CJK JP:style=Regular
/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc: Noto Sans Mono CJK SC:style=Regular
/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc: Noto Sans Mono CJK TC:style=Regular
/usr/share/fonts/noto-cjk/NotoSansCJK-Black.ttc: Noto Sans CJK KR,Noto Sans CJK KR Black:style=Black,Regular
/usr/share/fonts/noto-cjk/NotoSansCJK-Light.ttc: Noto Sans CJK SC,Noto Sans CJK SC Light:style=Light,Regular
/usr/share/fonts/noto-cjk/NotoSerifCJK-SemiBold.ttc: Noto Serif CJK HK,Noto Serif CJK HK SemiBold:style=SemiBold,Regular
/usr/share/fonts/noto-cjk/NotoSerifCJK-Light.ttc: Noto Serif CJK TC,Noto Serif CJK TC Light:style=Light,Regular
/usr/share/fonts/noto-cjk/NotoSerifCJK-SemiBold.ttc: Noto Serif CJK KR,Noto Serif CJK KR SemiBold:style=SemiBold,Regular
/usr/share/fonts/noto-cjk/NotoSansCJK-Thin.ttc: Noto Sans CJK SC,Noto Sans CJK SC Thin:style=Thin,Regular
/usr/share/fonts/noto-cjk/NotoSansCJK-Thin.ttc: Noto Sans CJK TC,Noto Sans CJK TC Thin:style=Thin,Regular
/usr/share/fonts/noto-cjk/NotoSerifCJK-Bold.ttc: Noto Serif CJK JP:style=Bold
/usr/share/fonts/noto-cjk/NotoSerifCJK-Bold.ttc: Noto Serif CJK KR:style=Bold
/usr/share/fonts/noto-cjk/NotoSerifCJK-Bold.ttc: Noto Serif CJK HK:style=Bold
/usr/share/fonts/noto-cjk/NotoSerifCJK-Bold.ttc: Noto Serif CJK TC:style=Bold
/usr/share/fonts/noto-cjk/NotoSerifCJK-Bold.ttc: Noto Serif CJK SC:style=Bold
/usr/share/fonts/noto-cjk/NotoSerifCJK-Medium.ttc: Noto Serif CJK KR,Noto Serif CJK KR Medium:style=Medium,Regular
/usr/share/fonts/noto-cjk/NotoSerifCJK-Black.ttc: Noto Serif CJK KR,Noto Serif CJK KR Black:style=Black,Regular
/usr/share/fonts/noto-cjk/NotoSerifCJK-Black.ttc: Noto Serif CJK TC,Noto Serif CJK TC Black:style=Black,Regular
/usr/share/fonts/noto-cjk/NotoSansCJK-Medium.ttc: Noto Sans CJK HK,Noto Sans CJK HK Medium:style=Medium,Regular
/usr/share/fonts/noto-cjk/NotoSansCJK-Black.ttc: Noto Sans CJK SC,Noto Sans CJK SC Black:style=Black,Regular
/usr/share/fonts/noto-cjk/NotoSansCJK-DemiLight.ttc: Noto Sans CJK SC,Noto Sans CJK SC DemiLight:style=DemiLight,Regular
/usr/share/fonts/noto-cjk/NotoSerifCJK-Black.ttc: Noto Serif CJK HK,Noto Serif CJK HK Black:style=Black,Regular
/usr/share/fonts/noto-cjk/NotoSansCJK-Medium.ttc: Noto Sans CJK SC,Noto Sans CJK SC Medium:style=Medium,Regular
/usr/share/fonts/noto-cjk/NotoSerifCJK-Regular.ttc: Noto Serif CJK KR:style=Regular
/usr/share/fonts/noto-cjk/NotoSerifCJK-Regular.ttc: Noto Serif CJK HK:style=Regular
/usr/share/fonts/noto-cjk/NotoSerifCJK-Regular.ttc: Noto Serif CJK JP:style=Regular
/usr/share/fonts/noto-cjk/NotoSerifCJK-SemiBold.ttc: Noto Serif CJK JP,Noto Serif CJK JP SemiBold:style=SemiBold,Regular
/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc: Noto Sans CJK HK:style=Bold
/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc: Noto Sans CJK KR:style=Bold
/usr/share/fonts/noto-cjk/NotoSerifCJK-Light.ttc: Noto Serif CJK HK,Noto Serif CJK HK Light:style=Light,Regular
/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc: Noto Sans CJK JP:style=Bold
/usr/share/fonts/noto-cjk/NotoSerifCJK-Regular.ttc: Noto Serif CJK TC:style=Regular
/usr/share/fonts/noto-cjk/NotoSerifCJK-Regular.ttc: Noto Serif CJK SC:style=Regular
/usr/share/fonts/noto-cjk/NotoSerifCJK-ExtraLight.ttc: Noto Serif CJK HK,Noto Serif CJK HK ExtraLight:style=ExtraLight,Regular
/usr/share/fonts/noto-cjk/NotoSansCJK-DemiLight.ttc: Noto Sans CJK JP,Noto Sans CJK JP DemiLight:style=DemiLight,Regular
/usr/share/fonts/noto-cjk/NotoSansCJK-Black.ttc: Noto Sans CJK JP,Noto Sans CJK JP Black:style=Black,Regular
/usr/share/fonts/noto-cjk/NotoSerifCJK-Light.ttc: Noto Serif CJK KR,Noto Serif CJK KR Light:style=Light,Regular
/usr/share/fonts/noto-cjk/NotoSansCJK-Medium.ttc: Noto Sans CJK JP,Noto Sans CJK JP Medium:style=Medium,Regular
/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc: Noto Sans CJK TC:style=Bold
/usr/share/fonts/noto-cjk/NotoSerifCJK-ExtraLight.ttc: Noto Serif CJK SC,Noto Serif CJK SC ExtraLight:style=ExtraLight,Regular
/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc: Noto Sans CJK SC:style=Bold
/usr/share/fonts/noto-cjk/NotoSansCJK-Medium.ttc: Noto Sans CJK TC,Noto Sans CJK TC Medium:style=Medium,Regular
```
</details>
<details><summary>last setup line is READY</summary>

```
OMARCHY-LITE READY ae7d7e1bdd25de8180080550677c14bbe1e7d4b8
```
</details>
<details><summary>Console restored after the M3 regression</summary>

```
[{
    "address": "0x564a189eb4d0",
    "mapped": true,
    "hidden": false,
    "visible": true,
    "acceptsInput": true,
    "at": [967, 12],
    "size": [941, 1056],
    "workspace": {
        "address": "1",
        "id": 1,
        "type": "normal",
        "name": "1"
    },
    "floating": false,
    "monitor": 0,
    "class": "chrome-127.0.0.1__-Default",
    "title": "Taipei Urban Pulse Workbench",
    "initialClass": "chrome-127.0.0.1__-Default",
    "initialTitle": "127.0.0.1_/",
    "pid": 633,
    "xwayland": false,
    "pinned": false,
    "pinFullscreened": false,
    "fullscreen": 0,
    "fullscreenClient": 0,
    "fullscreenHandler": "default",
    "allowedOverFullscreen": true,
    "grouped": [],
    "tags": [],
    "swallowing": "0x0",
    "focusHistoryID": 1,
    "inhibitingIdle": false,
    "xdgTag": "",
    "xdgDescription": "",
    "contentType": "none",
    "tearingHint": false,
    "stableId": "18000003"
},{
    "address": "0x564a157f71c0",
    "mapped": true,
    "hidden": false,
    "visible": true,
    "acceptsInput": true,
    "at": [12, 12],
    "size": [941, 1056],
    "workspace": {
        "address": "1",
        "id": 1,
        "type": "normal",
        "name": "1"
    },
    "floating": false,
    "monitor": 0,
    "class": "tw.uncharted.taipeipulse",
    "title": "Taipei Pulse",
    "initialClass": "tw.uncharted.taipeipulse",
    "initialTitle": "Taipei Pulse",
    "pid": 3075,
    "xwayland": false,
    "pinned": false,
    "pinFullscreened": false,
    "fullscreen": 0,
    "fullscreenClient": 0,
    "fullscreenHandler": "default",
    "allowedOverFullscreen": true,
    "grouped": [],
    "tags": [],
    "swallowing": "0x0",
    "focusHistoryID": 0,
    "inhibitingIdle": false,
    "xdgTag": "",
    "xdgDescription": "",
    "contentType": "none",
    "tearingHint": false,
    "stableId": "18000005"
}]
```
</details>
