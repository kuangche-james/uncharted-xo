# Research Note: What Exact's Test Driver Can Do at the Pin

> **Research note for [#116](https://github.com/kuangche-james/uncharted-xo/issues/116); superseded where it differs from the code.** Written 2026-12-16 for the M4 wayfinder map [#115](https://github.com/kuangche-james/uncharted-xo/issues/115). What gets built for M4's end-to-end driver test is decided in [#123](https://github.com/kuangche-james/uncharted-xo/issues/123) and the spike [#119](https://github.com/kuangche-james/uncharted-xo/issues/119), not here.

> **Scope:** which operations `bun exact.mjs test linux` accepts in a `.test.contract` at the pin, and whether a test can wait on an outside condition (for example the Writer on `127.0.0.1:8787` showing an acknowledgement), read HTTP, or record timings, and what `perf` outputs.
>
> **Pinned source:** `expo/exact@e525fdb` (`e525fdb8735f6fc44e4e97eb7c538ee1a2301853`, `exact-app/exact.pin`), fetched by SHA. Citations are `path:line` at that commit. Exact's default branch is now Exact 3, with a separate history: none of this was read there.
>
> **Labels:** **run** = verified by a run in the sandbox (below). **read** = read at the pin, not run. **inferred** = follows from what was read or run, not checked directly.
>
> **Where it ran (2026-12-16, about 13:55–14:15 UTC):** the agent sandbox (4 vCPU), in the Arch root from `exact-app/scripts/sandbox-root.sh`. Exact was built at the pin by `exact-app/scripts/check.sh` (lean setup and Linux build, 11 min 49 s for the whole script from a fresh Arch root). The Writer ran on fixtures (`python -m analytics.poller --serve --fixtures`). Another session's Writer already held the sandbox's port 8787, so `check.sh` correctly refused at its Writer step. Every run below used a private network namespace instead (`unshare -n`, then `ip link set lo up` inside), so that the probe's Writer owned `127.0.0.1:8787` there. The throwaway files lived in a copy of the repo and are not merged; the probe contract and harness are quoted in § 5.

## 1. Answer

- **Steps:** an authored test has about 70 step kinds (`Step::KINDS`, `contract/syntax/src/test_steps.rs:186`). For the HUD, the ones that matter are `tap`, `type … key`, `clock data|settle|+N|+N real|until state …|held`, `expect tree has|missing`, `expect state`, `expect text`, `expect layout`, `expect sample`, `screenshot`, `perf` + `expect perf`, `request`, `answer|fail|pass|hold|release fetch`, `expect fetch`, `expect no failures` (§ 2). **run** for each of these except `type … key` (M3 ran it), `clock held`, `hold|release fetch` and `expect fetch`, which are **read**.
- **`tree` and `state` are not steps in a test.** A test reads them only through `expect tree …` and `expect state …`. A bare `tree` or `state` line is a compile error (**run**). As bare operations they belong to the agent drive (`bun exact.mjs agent linux …`), which is where the plan's list (`tree`, `tap`, `state`, `screenshot`, `perf`) comes from.
- **Waiting on an outside condition:** `clock until state <path> == <literal> within <ms>` polls the app's own state every 50 ms on real time, **with the virtual clock frozen**. So the HUD's `every(5000)` poll never fires, and a change made only on the Writer is never seen (**run**: a miss after 8000 ms). Two forms do see it. `clock +N real` lets N ms of real time pass with timers firing, and was seen after `clock +6000 real` + `clock data` (**run**). `clock +5000` (virtual) followed by `clock until state …` or `clock data` was also seen (**run**). The wait has a fixed bound and no early exit. Nothing in a test polls an HTTP endpoint itself.
- **HTTP reads:** `request METHOD "<url>" [json] [as …] [expect <status>]` is the driver, not the app, calling a server. It checks only the status (any 2xx, or the `expect` status) and cannot assert on the body (**run**). `expect fetch` asserts on the requests *the app* sent, but only those an `answer fetch` fixture answered (**read**).
- **Timings:** no step records or asserts a time. The test report (text or `--json`) has no durations (**run**). `perf` counts work, not time. Wall times exist in two places outside a test: the agent drive's `logs` journal (`fulfil 3 (k) [HTTP 200, 2569 bytes; wall 43 ms; delivery wait 1 ms]`) and an outside harness's own clock (**run**).
- **`perf` output:** in a test, `perf` + an indented block counts the block's work, and `expect perf query <resource>|built "<x>"|evaluated "<x>" ==|<= N` reads three counts. A miss prints the count and the top sites by source line (**run**). In the agent drive, `perf` returns JSON per plan site (`created`, `evaluated`, `unchanged`, `authored`, `inherited`, `moved`, row counters, `source.file:line`), plus `work` (timer firings), `resources` and `handlers` (**run**). `perf frames` on Linux answers `{"virtual":true}`, with no frame timings under the agent's clock (**run**).
- **Outside harness:** `bun exact.mjs agent linux --stdin --json` takes one op per line and answers one JSON line per op. A Python harness drove it op by op, POSTed to the Writer between ops, and saw the change after one virtual 5 s poll (**run**). This is the shape an end-to-end test that waits on the Writer can take (§ 6).

## 2. Operations in a `.test.contract` at the pin

The grammar is `docs/contract-grammar.md:1079–1210` ("Authored tests"). The step enum, with a doc comment for each step, is `contract/syntax/src/test_steps.rs:186–950`. The parser is `contract/syntax/src/parser/steps.rs` (`clock` at :727, `request` at :1089, `perf` at :1115, `screenshot` at :1116, `expect` at :1120). The runner that executes a compiled test is `scripts/agent-test.mjs` (`runStep`, :1016–1350). `bun exact.mjs test --help` names `docs/recipes/tests.md` (`scripts/help.mjs:173–196`).

### Launch lines (lead a test, or the file for every test)

| Line | What it does | Cite | Label |
| --- | --- | --- | --- |
| `size 960x1080` | viewport | `test_steps.rs:252` | run (HUD) |
| `epoch "<ISO>"\|<ms>\|now`, `time-zone`, `locale`, `seed`, `at "<path>"` | session clock zero, zone, locale, seed, start route | `test_steps.rs:262–290, 508`, grammar :1086–1091 | read |
| `before data` | first step does not wait for the first data load | `test_steps.rs:319` | read |
| `stored`, `fresh`, `signed-in`, `secret`, `prefer …` | seeded store, Snapback reset, auth fixture, secret, media and permission preferences | `test_steps.rs:292–505` | read |
| `fail fetch "<prefix>" [times N]` (leading) | armed before the first load | `test_steps.rs:328` | run (HUD) |

### Inputs

| Step | Semantics | Cite | Label |
| --- | --- | --- | --- |
| `tap "<testId>"` (+ `at x y`, `dblclick`, `contextmenu`, `hover`, `swipe`, `wheel`, `pinch`, `into`, `modifiers`, `drop`, …) | press the node with that `testId`, label or text | grammar :1098–1113, `agent-test.mjs:1058` | run (`tap`) |
| `tap "<id>" drag dx dy …` with `during "tree"\|"state"\|"layout"\|"logs"\|"screenshot"\|"clock …"` | a drag; quoted reads only inside `during` | `test_steps.rs:218`, `steps.rs:1406–1415` | read |
| `type "<id>" "<text>" [append]`, `type "<id>" key "<Key>" [down\|up\|for ms]`, `copy\|cut\|paste` | text, keys, clipboard | `test_steps.rs:515–600` | `key` run in M3; rest read |
| `scroll`, `resize WxH`, `reload`, `back`, `close`, `session <label>` | as named (Linux performs `resize`; `close` is refused on Linux) | grammar :1765–1906 | read |

### Clock and waits

| Step | Semantics | Cite | Label |
| --- | --- | --- | --- |
| `clock data` | lands replies in flight and answer timers already due; does not move the clock; 20 s bound | `agent-session.mjs:699–716`, `docs/testing.md:107–118` | run |
| `clock settle` | advances to a fixed point (motion, `after(1, …)` tasks) | `docs/testing.md:107–118` | run (HUD) |
| `clock +N` / `clock N` | moves the **virtual** clock; timers due on the way fire (the HUD's 5 s `/kpi` poll); replies are not awaited (`inflight` in the reply) | `agent-session.mjs:717–760` | run |
| `clock +N real` | N ms of **real** time pass with the clock stepping along, so the network and the app's timers both run | `agent-session.mjs:731–758`, `steps.rs:771–783` | run |
| `clock until state <path> == <literal> within <ms>` | every 50 ms: land what arrived, read `state`, compare; **clock frozen**, so no timer fires; a miss names the last value | `scripts/agent-held.mjs:108–156`, grammar :1139–1141 | run |
| `clock held [<resource>…] [<n>s\|ms]` | real time, clock frozen, until held requests reply (default 20 s) | `steps.rs:733–762` | read |
| `clock +N real until <file>` | **agent drive only**: ends early once a file exists (a harness's signal). The test parser refuses it ("expected end of line, found `until`") | `agent-session.mjs:669–690` | run (both) |

### Network faults and fixtures (what the app's fetches get)

| Step | Semantics | Cite | Label |
| --- | --- | --- | --- |
| `fail fetch "<prefix>" [times N]` / `pass fetch` | matching fetches fail as a refused connection | `test_steps.rs:328, 384` | run |
| `answer fetch "<prefix>" [method M] with <status> [header …] [body] [after ms]` | immediate HTTP fixture, no request reaches the service | grammar :1585–1600 | run (HUD) |
| `hold fetch` / `release fetch` | park matching fetches until released | `test_steps.rs:392–415` | read |
| `expect fetch "<prefix>" [method M] times\|method\|body[.path]\|has header\|header …` | asserts on requests an `answer fetch` fixture matched; never on requests that reached the real Writer | grammar :1984–2010 | read |
| `fail source`, `answer source`, `hold\|release source`, `answer stream`, `drop stream` | the same at the declared-source and stream level | `test_steps.rs:339–450` | read |

### Driver-side HTTP

| Step | Semantics | Cite | Label |
| --- | --- | --- | --- |
| `request METHOD "<path or URL>" [json] [as <persona>] [expect <status>]` | the **driver** calls the server (a whole `http://` URL works with no server declared). Passes on 2xx, or on exactly the `expect` status. The body is read only to quote its start in a failure. No body assertion (`… body "x"` is a parse error) | `agent-test.mjs:478–492`, grammar :1719–1745 | run |

### Reads, captures and expectations

| Step | Semantics | Cite | Label |
| --- | --- | --- | --- |
| `screenshot "<file.png>"` | PNG of the window, path from the current directory | `agent-test.mjs:1179–1183` | run |
| `expect tree has\|missing "<testId>"` | the node is in or out of the tree | `agent-test.mjs:1184–1192` | run |
| `expect state <path> ==\|!=\|>=\|<=\|in …` | a slot, derive or resource of the app (`k.state.district`), or `.record` of the state reply | grammar :1173–1182, :1969–1998 | run |
| `expect text`, `expect name`, `expect layout`, `expect sample`, `expect screenshot … matches …` | text, accessible name (Linux headless: unavailable), boxes, a pixel, a reference PNG | `test_steps.rs:654–760` | text, layout and sample run (HUD); others read |
| `expect sent <source> …` | the last arguments sent to a mutation source, or `times` | grammar :1999–2010 | read |
| `expect refusal`, `expect disabled\|enabled\|open\|closed\|focused`, media, sound, MIDI, drag, wakelock | as named | `test_steps.rs:660–920` | read |
| `expect no failures` | nothing failed that the test did not arrange | grammar :1235–1243 | run |

### `perf`

| Step | Semantics | Cite | Label |
| --- | --- | --- | --- |
| `perf` + indented steps | reads `perf` before and after; the difference is the window. Refused: `clock … real`, `clock held`, `clock until`, `rotate`, `fold`, `background`, `await keyboard` inside. Refused under platform timing | grammar :1158, :1218–1234; `steps.rs:185`; `agent-test.mjs:1321–1337` | run |
| `expect perf query <resource> ==\|<= N` | how often the resource's data source was asked | `agent-test.mjs:319–346` | run |
| `expect perf built "<component or testId>" ==\|<= N` | views created and virtual rows constructed there | same | run |
| `expect perf evaluated "<component or testId>" ==\|<= N` | bindings evaluated there (per-runtime: name one host) | same | run |

## 3. The sub-questions

**Can a test wait on an outside condition?** Only through the app. A test can wait until the app's state reads a value (`clock until state`). It can also let real time run (`clock +N real`). It cannot poll a URL itself, loop, or branch (grammar :1079–1210 has no loop). `clock until state` freezes the virtual clock (`agent-held.mjs:108–112`: "real time passes, the clock frozen (no timer fires)"). An app that learns of the outside change only from its own timer (the HUD's `every(5000, refreshNow)`) therefore never sees it during the wait. **run**: P5 below missed after 8000 ms of real time, "the clock frozen at 0 ms". `clock until` is meant for a stream's later messages, which arrive without a timer (`docs/testing.md:110–112`). For a polled Writer, two forms work (**run**, P3 and P4):

- `clock +6000 real`, then `clock data`, then `expect state …`: a fixed real-time wait that lets the app's poll run.
- `clock +5000` (virtual: the poll fires and its fetch reaches the real Writer), then `clock until state … within <ms>` or `clock data`: no real-time wait beyond the fetch itself.

Neither ends early on a condition at the Writer. A state that only the Writer holds (for example an acknowledgement the HUD never reads) is out of reach of a test. To wait on it, the HUD must read it into its state, or an outside harness must do the waiting (§ 6).

**Can a test read HTTP?** Partly. `request` lets the driver call any `http://` URL and assert the status: `request GET "http://127.0.0.1:8787/kpi"` passed, and `request GET "…/no-such-route" expect 404` passed (**run**). It cannot assert on a JSON field. A Writer endpoint that answers 2xx only once a condition holds (and 404/409 before) could be checked once, but not polled. `expect fetch` reads only requests that an `answer fetch` fixture answered, never live traffic (grammar :1984–1988, **read**). `request` POST also works as a stand-in "other writer": the probe used it to change the Writer's Surface State behind the HUD's back (**run**).

**Can a test record timings?** No. No step takes or checks a time. The report has per-test `name`, `index`, `failures` and `notes` and no durations (`--json`: `{"passed":1,"failed":0,"skipped":0,"results":[{"name":"P6b …","index":6,"failures":[],"notes":[]}]}`, **run**). A test that runs past 30 s prints a heartbeat line (`help.mjs:189`, **read**). For timings, use the agent drive: `logs` gives per-request wall times from the runner (`runner/src/runner/reply.rs:1093`, **run**), and an outside harness can time each op (§ 5.3, **run**).

**What does `perf` output?** Counts of work, never times (`runner/src/perf.rs:1–9`: "the work a subtree's plan sites did"). In a test it is visible only through `expect perf` lines. A miss prints the count and the heaviest sites, for example `evaluated "zone2" counted 75 … (app.contract:166 24, app.contract:164 16, app.contract:167 16)` (**run**). In the agent drive, `perf [<target>]` returns `{target, epoch, incarnation, clock, seq, plan, sites:[{site, instances, live, created, retired, evaluated, unchanged, authored, inherited, rowConstructed, rowRebound, rowRetired, moved, source:{file, line, col, component}}], work:{scope, since, timebase:"runner-clock-ms", counts:{timers…}}, resources, handlers, truncated, walked}` (**run**; `perf.rs:190–360`). `perf frames` (presented frames, LLP 1079 D4) answers `{"virtual":true}` on Linux under the agent's clock (**run**; `host/painted/src/frame_health.rs:443`). `--live`, the wall-clock mode that `perf frames live <ms>` measures in, is refused on Linux (`agent.mjs:198–200`, **read**).

**`tree` and `state`?** In a test, only as `expect tree has|missing` and `expect state <path> …` (and as quoted `during` reads in a drag). A bare `tree` or `state` step is refused at compile time, listing the steps it expected (**run**). In the agent drive, `tree [<target>]` and `state [<name>]` are operations that return JSON (`help.mjs:205–214`, **run** for `state k`).

## 4. Run: the probe contract

`bun exact.mjs test linux probe/probe.test.contract`, in the Arch root and the private network namespace, against the Writer on fixtures. The app's own `app.test.contract` ran first: **12 passed, 0 failed** in 213 s, which includes building the Contract compiler once. The probe took 22.6 s.

```
// MISS tests are expected to fail: their message is the evidence.
size 960x1080

test "P1 tap, state, tree, text, screenshot"
  expect tree has "zone1"
  expect state k.state.layer == "YouBike"
  tap "layer-Parking"
  clock data
  expect state k.state.layer == "Parking"
  expect text "title" == "Parking · All Taipei"
  screenshot "probe-parking.png"
  tap "layer-YouBike"
  clock data
  expect state k.state.layer == "YouBike"

test "P2 request reads the Writer's HTTP status (driver-side, not the app)"
  request GET "http://127.0.0.1:8787/kpi"
  request GET "http://127.0.0.1:8787/no-such-route" expect 404

test "P3 an outside write is seen after real time lets the app's 5 s poll run"
  request POST "http://127.0.0.1:8787/filter" {"district": "大安區"}
  expect state k.state.district == none
  clock +6000 real
  clock data
  expect state k.state.district == "大安區"
  request POST "http://127.0.0.1:8787/filter" {"district": null}

test "P4 an outside write is seen after a virtual-clock step past the poll"
  request POST "http://127.0.0.1:8787/filter" {"district": "信義區"}
  clock +5000
  clock until state k.state.district == "信義區" within 5000
  request POST "http://127.0.0.1:8787/filter" {"district": null}

test "MISS P5 clock until state with the clock frozen does not re-poll the Writer"
  request POST "http://127.0.0.1:8787/filter" {"district": "中山區"}
  clock until state k.state.district == "中山區" within 8000
  request POST "http://127.0.0.1:8787/filter" {"district": null}

test "MISS P6 perf counts, printed by a failing expect perf"
  perf
    tap "layer-AirBox"
    clock data
  expect perf query k == 999
  expect perf built "zone2" == 999
  expect perf evaluated "zone2" == 999

test "P6b perf bounds that hold"
  perf
    tap "layer-YouBike"
    clock data
  expect perf query k <= 3
  expect perf built "zone2" <= 10000

test "P7 expect no failures, then a fail fetch"
  expect no failures
  fail fetch "http://127.0.0.1:8787/kpi"
  clock +5000
  clock data
  expect text "writer-unreachable" == "Writer unreachable on 127.0.0.1:8787"
  pass fetch "http://127.0.0.1:8787/kpi"
```

Output (**run**, verbatim apart from a repeated test-name prefix cut):

```
test "P1 tap, state, tree, text, screenshot": ok
test "P2 request reads the Writer's HTTP status (driver-side, not the app)": ok
test "P3 an outside write is seen after real time lets the app's 5 s poll run": ok
test "P4 an outside write is seen after a virtual-clock step past the poll": ok
test "MISS P5 clock until state with the clock frozen does not re-poll the Writer": FAIL
  line 37: clock until state k.state.district == "中山區" within 8000: k.state.district was null after 8000 ms of real time, the clock frozen at 0 ms
test "MISS P6 perf counts, printed by a failing expect perf": FAIL
  line 44: query k counted 1 in the `perf` block at line 41, expected == 999
  line 45: built "zone2" counted 10 in the `perf` block at line 41, expected == 999 (app.contract:163 2, app.contract:164 2, app.contract:165 2)
  line 46: evaluated "zone2" counted 75 in the `perf` block at line 41, expected == 999 (app.contract:166 24, app.contract:164 16, app.contract:167 16)
test "P6b perf bounds that hold": ok
test "P7 expect no failures, then a fail fetch": ok
6 passed, 2 failed
```

Compile-time refusals (**run**, one file each):

| Line | Message |
| --- | --- |
| `tree` | `[syntax-expected-step] expected `tap`, `scroll`, `type`, `pick`, `authorize`, `presence`, `clock`, `fold`, `rotate`, `keyboard`, `await`, `resize`, `reload`, `close`, `back`, `session`, `screenshot`, `prefer`, `request`, `expect`, or a launch line (…), found `tree`` |
| `state k` | same, `found `state`` |
| `clock +1000 real until "/tmp/ack"` | `[syntax-expected-newline] expected end of line, found `until`` |
| `request GET "…/kpi" expect 200 body "x"` | `[syntax-expected-newline] expected end of line, found `body`` |
| `perf` block holding `clock +1000 real` | `` `clock +1000 real` lets the wall clock run, so the counts would depend on the machine's speed; step the agent's clock (`clock +N`, `clock data`, `clock settle`) `` |

(The error list omits steps parsed elsewhere, such as `fail`, `answer`, `perf` and `type`; they parse, as P6 and P7 show.)

## 5. Run: the agent drive and an outside harness

### 5.1 One-shot ops

`bun exact.mjs agent linux --json "state k" "perf" "tap layer-Parking" "clock data" "perf frames" "screenshot probe/agent.png" "logs"` (**run**):

- The first `state k` came back as the empty default (`captured_at: null`). Unlike a test, a drive does not wait for the first data before its first op, so start a drive with `clock data`.
- `perf`: the per-site JSON in § 3.
- `perf frames`: `{"virtual":true,…}`.
- `screenshot`: `{"screenshot":"/src/exact-app/probe/agent.png","w":420,"h":900,…}`. With no `--size`, the drive used its default viewport, not the test's 960×1080.
- `logs`: the runner journal on the virtual clock, with wall times per request, for example `t=0 fulfil 1 (k) [HTTP 200, 2562 bytes; wall 42 ms] → epoch 3 (+63 −1 ~3)` and `t=0 request 3 (filterSent): POST http://127.0.0.1:8787/filter`.

`agent linux --json "clock +20000 real until /tmp/ack" "state k"`, with `/tmp/ack` touched by a background `sleep 3`: `{"clock":1403.8,…,"real":1409,"until":"met"}`, so the wait ended when the file appeared (**run**). This is the drive's way for a harness to end a real-time wait early.

### 5.2 `--stdin` needs a harness that waits for each reply

Piping a fixed list of ops into `--stdin` with `sleep` and `curl` between them raced. The shell ran the last `curl` before the drive had run the ops queued ahead of it, so the result proved nothing (**run**). A harness must write one op, read its one reply line, and only then act.

### 5.3 The harness (Python, inside the Arch root)

```python
p = subprocess.Popen(["bun", "exact.mjs", "agent", "linux", "--stdin", "--json",
                      "--storage", "probe", "--reset-storage"],
                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1)
def op(line):                       # one op in, one JSON line out
    p.stdin.write(line + "\n"); p.stdin.flush()
    return json.loads(p.stdout.readline())
op("clock data")                    # launch + first data
post({"district": "中正區", "layer": "YouBike"})   # the outside writer, straight to the Writer
for i in range(5):
    op("clock +5000"); op("clock data")
    if op("state k")["state"]["district"] == "中正區": break
op("tap district-all"); op("clock data")           # the HUD writes back through POST /filter
```

Output (**run**):

```
op 'clock data': 3317 ms wall            (launch + first data)
HUD district before: None
Writer answers POST /filter: {'district': '中正區', 'layer': 'YouBike', 'theme_version': 0, …}
op 'clock +5000': 11 ms wall
op 'clock data': 50 ms wall
op 'state k': 3 ms wall
poll 0: HUD district = '中正區'
seen after 83 ms wall, 1 virtual 5 s polls
op 'tap district-all': 23 ms wall
after tap district-all, Writer says: {'district': None, 'layer': 'YouBike', …}
timed journal lines: ['t=5000 fulfil 3 (k) [HTTP 200, 2569 bytes; wall 43 ms; delivery wait 1 ms] …', …]
perf reply keys: ['clock', 'epoch', 'generation', 'handlers', 'incarnation', 'plan', 'resources', 'seq', 'sites', 'target', 'truncated', 'walked', 'work']
agent exit 0
```

So an outside process can interleave HUD ops, its own HTTP reads of the Writer, and its own timers, with one live app session and wall times per op.

## 6. Implications

**For the end-to-end driver test ([#123](https://github.com/kuangche-james/uncharted-xo/issues/123)):**

- A `.test.contract` alone can do the HUD half: tap a District or Layer, `clock data`, `expect state k.state…`, `expect text`, `screenshot`, and confirm with `request` that the Writer answers. It can see a change made elsewhere only once the HUD reads it: `clock +5000` (or `clock +N real`), then `clock data`, then `expect state`. It cannot read a field of a Writer response, poll the Writer until something appears, or record how long that took (inferred from § 2–4).
- Waiting for a Workbench acknowledgement of a committed `state_id` therefore needs one of these:
  - (a) An outside harness (Python or Bash) that drives the HUD through `agent linux --stdin --json` and polls the Writer between ops, with its own deadline and timings. Proven in § 5.3.
  - (b) The HUD reads the acknowledgement into its state (a field on `/kpi`, for example), so `clock +5000` + `clock until state k.<ack field> == … within <ms>` works inside a test. That adds HUD scope for a test's sake.
  - (c) A status-coded Writer endpoint (2xx only once acknowledged) checked once by `request` after a fixed `clock +N real`. This is a fixed wait, not a poll, so it is flaky by nature.

  Recommendation (inferred): (a) for the gate's end-to-end test, with the HUD-only assertions kept in `app.test.contract`.
- Timings for evidence (tap to Writer update, Writer to HUD repaint) come from the harness's clock and the drive's `logs` (`wall N ms` per request), not from `test` or `perf`. Under the agent's clock, `perf` counts work and `perf frames` is `virtual` on Linux.
- The HUD's `test` and `agent` runs use the virtual clock, so the 5 s poll is a `clock +5000`, not 5 real seconds. A real-time end-to-end run with Chromium writing on its own schedule needs either `clock +N real` steps or the harness's waits.

**For the spike ([#119](https://github.com/kuangche-james/uncharted-xo/issues/119)):**

- The Exact build at the pin still works in the sandbox's Arch root as of 2026-12-16 (`check.sh` up to its Writer step, 11 min 49 s from a fresh root, all 12 app tests passing when run in the private namespace). The spike can reuse `sandbox-root.sh` and `check.sh`.
- **Port 8787 is shared across sessions in the sandbox.** Another agent's Writer held it during this run, and `check.sh` refused, as designed. Running inside `unshare -n` (loopback brought up with the root's `ip`) isolates the port with no change to `exact-app/`. Pre-sync the Writer's venv with the network first, because the namespace has none.
- A drive (`agent linux`) does not wait for first data: begin with `clock data`. A `--stdin` harness must read each reply before acting.
- `agent linux` without `--size` screenshots at its default viewport (420×900 here), not the HUD's 960×1080.

## 7. Sources

- `expo/exact@e525fdb8735f6fc44e4e97eb7c538ee1a2301853`: `docs/contract-grammar.md` (§ Authored tests, :1079–2088), `docs/testing.md` (§ Waiting, :88–145), `contract/syntax/src/test_steps.rs`, `contract/syntax/src/parser/steps.rs`, `scripts/agent-test.mjs`, `scripts/agent-session.mjs`, `scripts/agent-held.mjs`, `scripts/agent.mjs`, `scripts/help.mjs`, `runner/src/perf.rs`, `runner/src/runner/reply.rs`, `host/painted/src/frame_health.rs`.
- This repo: `exact-app/app.contract`, `exact-app/app.test.contract`, `exact-app/scripts/check.sh`, `exact-app/scripts/sandbox-root.sh`, `analytics/src/analytics/engine.py` (`dispatch_http`: `GET /kpi`, `POST /filter`, `GET /theme`, `POST /theme/reload`).
- Runs: § 4–5, in the agent sandbox on 2026-12-16.
