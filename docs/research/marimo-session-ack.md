# Research Note: How a Marimo Run-Mode Session Identifies Itself and Acks a Surface State

> **Research note for [#117](https://github.com/kuangche-james/uncharted-xo/issues/117); superseded where it differs from the code.** Part of the M4 map [#115](https://github.com/kuangche-james/uncharted-xo/issues/115). It feeds the `state_id`/ack contract ([#121](https://github.com/kuangche-james/uncharted-xo/issues/121)) and the spike ([#119](https://github.com/kuangche-james/uncharted-xo/issues/119)).

> **Scope.** This note covers marimo **0.26.0**, the version pinned in `analytics/uv.lock`. The source was read at tag [`0.26.0`](https://github.com/marimo-team/marimo/tree/0.26.0) (commit `36cee226`). The `.py` files in the installed wheel match the tag exactly (`diff -rq`).
>
> **Labels.** Each fact carries one label:
> - **[run]**: verified by a run on 2026-12-16.
> - **[tag]**: read in the source at the tag. Paths are relative to the marimo repo and link to the tag.
> - **[inferred]**: reasoned from the two above, not checked directly.
>
> **Where the runs happened.** In the agent sandbox, on uv's managed CPython 3.13.18, because `requires-python` is `>=3.12,<3.14`. Headless Chromium 1243 was driven by Node Playwright. The Writer ran as `python -m analytics.poller --serve --fixtures --interval 3600` with a throwaway data dir, and `HOME` pointed at a fake Omarchy theme folder. `marimo run … --host 127.0.0.1 --port 2718 --headless` served [`probe_workbench.py`](marimo-session-ack/probe_workbench.py). That file is `workbench.py` unchanged plus two probe cells: one that prints identity, and one that appends an ack to a file and POSTs it to a throwaway sink on `:8788`. Scripts and raw logs are in [`marimo-session-ack/`](marimo-session-ack/). Every script there is throwaway, and none of it belongs on `main`.

**The runs.** Each was started as `[PYTHONHASHSEED=…] DRIVER=<driver> docs/research/marimo-session-ack/run.sh analytics <workdir>`, and each folder under `runs/` holds its logs.

| Run | Driver | What it does |
|---|---|---|
| `1-two-tabs` | `two_tabs.mjs` | Two tabs; two `/filter` POSTs and a `/theme/reload`; reload tab B; close B and wait past the TTL; restart marimo with tab A open |
| `2-reconnect` | `one_tab_reconnect.mjs` | One tab; click the switch; a 5 s offline blip; a commit while marimo is down; restart; click again; reload |
| `3-identity` | `identity_facts.mjs` | Two tabs; print each kernel's pid, thread, `altair` module id and request keys |
| `4-reconnect-hashseed` | `one_tab_reconnect.mjs` | Run 2 again with `PYTHONHASHSEED=0` |
| `5-burst` | `burst.mjs` | Three commits about 20 ms apart |

## 1. Answer in one screen

| Question | Answer |
|---|---|
| One kernel per browser tab? | **Yes.** Each page load opens a WebSocket with a fresh `session_id` and gets its own kernel. **[run] [tag]** |
| Process or thread? | **A thread**, in the single `marimo run` process. Edit mode uses a process. Every session therefore shares `sys.modules`, including `altair`. **[run] [tag]** |
| Stable per-session id readable in the notebook? | **Yes, but unofficially:** `mo.app_meta().request.query_params["session_id"][0]` (`s_` + 6 chars). It stays the same across WebSocket reconnects. A page reload gets a new one. A **tab left open across a marimo restart keeps the same id on a brand-new kernel**. `mo.query_params()` hides it, and the server's `stable_id` is not exposed to the kernel. **[run] [tag]** |
| Does every session re-run on `mo.watch.file`? | **Yes, independently.** Each kernel runs its own 1 s mtime-polling thread per watched file. **Orphaned kernels count too**: a reloaded or closed tab's kernel keeps re-running (and acking) until the 120 s session TTL closes it. **[run] [tag]** |
| Can a cell POST (or write a file) once per applied state? | **Yes.** Both worked from every kernel. A cell re-runs on unrelated UI input (switch, brush), so "once" needs a dedupe on `(state, session)`. A burst of commits less than 1 s apart is coalesced: only the last state is acked. **[run]** |
| Latency from commit to ack | 173–1051 ms (median 526 ms, n = 18) from the Writer's `updated_at` to the kernel's ack. The POST arrived 13–34 ms later. The browser showed it 363–883 ms after the Writer's HTTP response. **[run]** |
| Reconnect / restart | A WebSocket blip reattaches to the **same** kernel, with no re-run. After a marimo restart, an open tab reconnects by itself to a **new kernel under its old `session_id`**, re-runs, and acks the current state. Its UI clicks then fail with **401** until the page is reloaded, unless `PYTHONHASHSEED` is fixed. **[run] [tag]** |
| Live re-theme on `POST /theme/reload`? | **Yes, with no restart.** Both tabs re-ran, `alt.theme.active` switched from `omarchy-probe-a` to `omarchy-probe-b`, and the charts turned light about 0.8 s later. **[run]** |

## 2. Sessions and kernels in run mode

- **[tag]** `KernelManager` uses a `multiprocessing` Process in edit mode and a `threading.Thread` in run mode ([`marimo/_session/managers/kernel.py:83-86`](https://github.com/marimo-team/marimo/blob/0.26.0/marimo/_session/managers/kernel.py#L83-L86), [`:171-224`](https://github.com/marimo-team/marimo/blob/0.26.0/marimo/_session/managers/kernel.py#L171-L224)). The source gives the reason: a process "would copy the entire program state … around 150MB".
- **[run]** Two tabs got two kernels, `s_v12aka`/`5dc483db` and `s_o3b3bv`/`48d14cf7`. They had the same `pid` (27493) and different kernel thread idents, and `id(sys.modules["altair"])` was the same in both ([`runs/3-identity/stdout.txt`](marimo-session-ack/runs/3-identity/stdout.txt)).
- **[inferred]** Shared modules make Altair's theme registry process-global. Each session's `apply_altair_theme()` re-enables the theme for everyone. All sessions read the same `colors.toml`, so today this is harmless. It would break if two sessions ever wanted different themes.
- **[tag]** The frontend decides whether a WebSocket gets a new session or an existing one ([`marimo/_server/api/endpoints/ws/ws_session_connector.py:57-100`](https://github.com/marimo-team/marimo/blob/0.26.0/marimo/_server/api/endpoints/ws/ws_session_connector.py#L57-L100)):
  - A live session with the same id → reconnect, `replay=False`.
  - An orphaned run-mode session with the same id → resume ([`marimo/_server/resume_strategies.py:109-134`](https://github.com/marimo-team/marimo/blob/0.26.0/marimo/_server/resume_strategies.py#L109-L134)).
  - Otherwise → `create_session(session_id=<the id the browser sent>)` ([`ws_session_connector.py:162-185`](https://github.com/marimo-team/marimo/blob/0.26.0/marimo/_server/api/endpoints/ws/ws_session_connector.py#L162-L185)).
- **[tag]** Session TTL: when a run-mode socket closes, the session is closed after `ttl_seconds` unless a consumer has come back ([`marimo/_server/api/endpoints/ws/session_handler.py:264-317`](https://github.com/marimo-team/marimo/blob/0.26.0/marimo/_server/api/endpoints/ws/session_handler.py#L264-L317)). The default is 120 s ([`marimo/_session/session.py:80`](https://github.com/marimo-team/marimo/blob/0.26.0/marimo/_session/session.py#L80), [`marimo/_server/start.py:309-311`](https://github.com/marimo-team/marimo/blob/0.26.0/marimo/_server/start.py#L309-L311)). `marimo run --session-ttl` sets it ([`marimo/_cli/cli.py:939-944`](https://github.com/marimo-team/marimo/blob/0.26.0/marimo/_cli/cli.py#L939-L944)). `omarchy/user/workbench.service` does not set it, so the VM gets 120 s.

## 3. Which id the notebook can read

- **[tag]** The browser mints the id: `s_` + a 6-char cuid2 ([`frontend/src/core/kernel/session.ts:23-25`](https://github.com/marimo-team/marimo/blob/0.26.0/frontend/src/core/kernel/session.ts#L23-L25)). In run mode it **ignores and strips** any `session_id` in the page URL, so a link can't attach to someone else's kernel. It mints a new id on every page load ([`session.ts:36-77`](https://github.com/marimo-team/marimo/blob/0.26.0/frontend/src/core/kernel/session.ts#L36-L77)).
- **[tag]** The id travels as `/ws?query_params=…&session_id=s_xxxxxx` ([`frontend/src/core/runtime/runtime.ts:123-148`](https://github.com/marimo-team/marimo/blob/0.26.0/frontend/src/core/runtime/runtime.ts#L123-L148)).
- **[tag]** When the kernel is created, the server hands it `HTTPRequest.from_request(<that WebSocket connection>)` ([`ws_session_connector.py:210-226`](https://github.com/marimo-team/marimo/blob/0.26.0/marimo/_server/api/endpoints/ws/ws_session_connector.py#L210-L226)). That object keeps every query param ([`marimo/_runtime/commands.py:164-197`](https://github.com/marimo-team/marimo/blob/0.26.0/marimo/_runtime/commands.py#L164-L197)) and drops only `marimo*` headers. The public accessor for it is `mo.app_meta().request` ([`marimo/_runtime/app_meta.py:78-110`](https://github.com/marimo-team/marimo/blob/0.26.0/marimo/_runtime/app_meta.py#L78-L110)).
- **[run]** In the kernel, `mo.app_meta().request.query_params` held exactly the keys `["query_params", "session_id"]`, and `url.path` was `/ws`. The ids were distinct per tab (`s_jdqedp`, `s_ejzw9c`), and a reload produced a new one (`s_ejzw9c` → `s_z8yj39`).
- **[tag]** What does not work:
  - `mo.query_params()` drops `session_id` on purpose (`IGNORED_KEYS`, [`marimo/_runtime/params.py:36-40`](https://github.com/marimo-team/marimo/blob/0.26.0/marimo/_runtime/params.py#L36-L40)).
  - The server-minted `Session.stable_id` (`sess_…`, [`session.py:246`](https://github.com/marimo-team/marimo/blob/0.26.0/marimo/_session/session.py#L246)) does not reach the kernel: nothing under `marimo/_runtime` references it.
- **[inferred]** `session_id` inside `request.query_params` is a transport detail, not a documented API, so a later marimo release could drop it. `uv.lock` pins the version. A notebook-minted `uuid4` (the probe's `kernel_id`) is always available and is unique per kernel, even across restarts.

## 4. `mo.watch.file`: who re-runs, and when

- **[tag]** `mo.watch.file(p)` creates a `FileState`. When created inside a kernel, it starts its own `mo.Thread`, which polls `stat().st_mtime` every `WATCHER_SLEEP_INTERVAL = 1.0` s ([`marimo/_runtime/watch/_path.py:26`](https://github.com/marimo-team/marimo/blob/0.26.0/marimo/_runtime/watch/_path.py#L26), [`:75-93`](https://github.com/marimo-team/marimo/blob/0.26.0/marimo/_runtime/watch/_path.py#L75-L93), [`marimo/_runtime/watch/_file.py:25-49`](https://github.com/marimo-team/marimo/blob/0.26.0/marimo/_runtime/watch/_file.py#L25-L49)). On a change it sets the state, and the kernel immediately marks the dependent cells stale and runs them ([`marimo/_runtime/runtime.py:1956-1963`](https://github.com/marimo-team/marimo/blob/0.26.0/marimo/_runtime/runtime.py#L1956-L1963)). The Workbench has two watchers, so it runs **2 polling threads per live kernel**.
- **[run]** Every live kernel re-ran on each commit, including those of tabs that were no longer open:

  | Kernel | Tab | Acks seen |
  |---|---|---|
  | `s_jdqedp` | open (A) | every state |
  | `s_ejzw9c` | B before its reload, now orphaned | still acked 7 s after B reloaded; **not** 135 s later (TTL expired) |
  | `s_z8yj39` | B after reload, then the tab was closed | still acked 5 s after closing; not 135 s later |

  Source: [`runs/1-two-tabs/acks-posted.jsonl`](marimo-session-ack/runs/1-two-tabs/acks-posted.jsonl).
- **[run]** Three commits 20–40 ms apart (`Parking` → `AirBox` → `北投區`) produced **one** ack, for the last state, 965 ms after it was committed ([`runs/5-burst/`](marimo-session-ack/runs/5-burst/driver.jsonl)). The intermediate states were never applied by any kernel.
- **[run]** Toggling the "All twelve Districts" switch re-ran the ack cell with the **same** state (`duplicate_in_kernel: true`). The Workbench's drawn cells depend on UI elements, and anything downstream of them re-runs on clicks and brushes.

## 5. Acking from a cell

- **[run]** A synchronous `httpx.post(..., timeout=2)` from a cell worked in every kernel, and so did appending a JSON line to a file outside `data/`. Both logs agree line for line. The ack cell ran after the drawn cells because it depends on `header`, `map_chart` and `trend_panel`. "Applied" here means *the kernel ran the cells and sent their outputs*. It does not mean the browser painted them: the DOM caught up 363–883 ms after the Writer's HTTP response.
- **[inferred]** A blocking POST to a Writer that is down stalls that kernel's run for the length of the timeout. Keep the timeout short (well under 1 s), or post from a `mo.Thread`.
- **[inferred]** The Workbench must not write the ack into `data/`, because the Writer is the only process that writes there. That leaves an HTTP ack to the Writer (`POST /ack` on 8787) as the natural channel.

## 6. Reconnect, reload and restart

- **[run] WebSocket blip.** With `context.setOffline(true)` for 5 s, the kernel did not change (`7f07bca2` before and after), and later commits were acked by that same kernel. **[inferred]** Playwright's offline mode may not have closed the existing socket. The source path for a real drop is "reconnect to existing session, `replay=False`" (§2), which gives the same outcome.
- **[run] Page reload.** The tab gets a new `session_id` and a new kernel, which acks the current state about 1–2 s after load. The old kernel stays orphaned and keeps acking for up to the TTL (§4).
- **[run] marimo restart with the tab left open** (runs 1, 2 and 4):
  1. The page retried its WebSocket on its own.
  2. It reconnected with its **old** `session_id` (`s_jdqedp`) to a **new** kernel (`7acd5a25` → `4819b9fa`).
  3. That kernel re-ran the notebook and acked the current state again, including a state committed while marimo was down.
  
  So `(state, session_id)` can be acked by two kernel incarnations. A dedupe on `(state_id, session_id)` collapses them correctly.
- **[run] 401 after restart.** In the restarted case, the tab's UI POSTs (`/api/kernel/set_ui_element_value`, `/api/kernel/function_call`) got **401 "Invalid server token"**. The switch click did nothing until the page was reloaded ([`runs/2-reconnect/`](marimo-session-ack/runs/2-reconnect/driver.jsonl)). **[tag]** In run mode the skew-protection token is `str(hash("skew:" + code))` ([`marimo/_server/tokens.py:66-68`](https://github.com/marimo-team/marimo/blob/0.26.0/marimo/_server/tokens.py#L66-L68), [`marimo/_server/token_manager.py:42-56`](https://github.com/marimo-team/marimo/blob/0.26.0/marimo/_server/token_manager.py#L42-L56)), and the middleware checks it on every non-GET request except `/ws` ([`marimo/_server/api/middleware.py:248-290`](https://github.com/marimo-team/marimo/blob/0.26.0/marimo/_server/api/middleware.py#L248-L290)). Python randomizes `str` hashes per process, so the token changes on every restart even though the code is the same. **[run]** With `PYTHONHASHSEED=0` there was no 401, and the post-restart click worked ([`runs/4-reconnect-hashseed/`](marimo-session-ack/runs/4-reconnect-hashseed/driver.jsonl)). The Writer-driven re-runs and acks work in both cases, because they come from the kernel side.

## 7. Re-theme on `POST /theme/reload`

- **[run]** Starting from `colors_a.toml` (background `#101010`), the run swapped in `colors_b.toml` (`#fafafa`) and called `POST /theme/reload`. The Writer bumped `theme_version` from 0 to 1. Each tab's kernel then did the following within 662–690 ms:
  1. Re-ran `base_view`.
  2. Reloaded the palette in `_sync_surface_state` (`theme_version` moved).
  3. Re-enabled Altair as `omarchy-probe-b`.
  4. Redrew the charts.
  
  The screenshot [`runs/1-two-tabs/after-theme-A.png`](marimo-session-ack/runs/1-two-tabs/after-theme-A.png) shows the light chart background. No restart was needed. A tab opened later also came up on theme B.

## 8. Options this opens

**For the `state_id`/ack contract (#121):**

1. **Session key.** Use `session_id = mo.app_meta().request.query_params["session_id"][0]`, plus a notebook-minted `kernel_id` (uuid4) as a diagnostic incarnation id. Dedupe on `(state_id, session_id)`. If the param is ever missing, fall back to `kernel_id`.
2. **Ack payload.** `{state_id, session_id, kernel_id, applied_at}`, POSTed to the Writer (e.g. `POST /ack`) from a cell that runs after the drawn cells. The cell dedupes in the kernel, and the Writer dedupes again.
3. **Superseded is normal.** Commits closer together than about 1 s are coalesced by the mtime poll, so the Writer should treat any un-acked state that a later acked state replaced as *superseded*, not *missing*.
4. **Missing needs liveness.** Orphaned kernels ack for up to the TTL, and a reloaded tab's old `session_id` then goes silent for good. "Missing" should therefore count only sessions seen recently, for example those that acked the previous state, or within a window of TTL plus a margin. A lower `--session-ttl` in `workbench.service` shrinks the ghost window. A dropped socket that outlives the TTL just reconnects to a new kernel under the same `session_id`.
5. **Late.** Compare `applied_at − committed_at` against a budget. The measured median was 526 ms and the maximum 1.05 s, so 2–3 s is a reasonable "late" threshold.

**For the spike (#119):**

- Add `Environment=PYTHONHASHSEED=0` (any fixed value) to `workbench.service`, so tabs survive a Workbench restart without a reload.
- Decide `--session-ttl` (for example 10–30 s).
- Re-run [`run.sh`](marimo-session-ack/run.sh) against the real `POST /ack` once it exists.
- No change is needed for live re-theming.
