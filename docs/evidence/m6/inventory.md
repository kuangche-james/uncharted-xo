# The frozen M1–M5 evidence

Printed by [`tools/evidence/frozen.py`](../../../tools/evidence/README.md#frozen-m1m5-evidence) from the files in [manifest.json](manifest.json). Don't edit it by hand.

## Merged PRs

112 of 112 PRs merged to `main` have a milestone.

| Milestone | Merged PRs | Carried over from an earlier one |
| --- | ---: | ---: |
| M1 | 10 | 0 |
| M2 | 20 | 4 |
| M3 | 13 | 1 |
| M4 | 31 | 0 |
| M5 | 38 | 2 |

| Evidence that decided | PRs |
| --- | ---: |
| Decision | 1 |
| PR milestone | 22 |
| Linked issue | 68 |
| Committed record | 19 |
| Date window | 2 |

### Conflicts

- **#20**, counted under M1: PR milestone says M1 (set on the PR before the merge); Date window says M2 (merged before M2 closed).
- **#202**, counted under M5: Decision says M5 (Decided by an agent: Merged after M4 closed, and it sets a rule for M5. #210 calls it M4 origin with likely M5 delivery.); Committed record says M4 (docs/reviews/m4/pr-202.jsonl); Date window says M5 (merged before M5 closed).
- **#352**, counted under M5: Committed record says M5 (only changes docs/reviews/m5/); merged after M5 closed.

### Excluded

- #22, closed without a merge to `main`: [replay] #11: YouBike tracer bullet (do not merge)
- #23, closed without a merge to `main`: [replay] #12: Parking and AirBox Layers, per-Layer fallback, poller (do not merge)
- #24, closed without a merge to `main`: [replay] #14: Marimo Workbench (do not merge)
- #148, closed without a merge to `main`: [replay, do not merge] Codex on #147 at 496d71a

### Every PR

| PR | Title | Merged | Delivered | Origin | Rule | Evidence | Confidence |
| --- | --- | --- | --- | --- | --- | --- | --- |
| [#6](https://github.com/kuangche-james/uncharted-xo/pull/6) | feat(analytics): seed uv environment and Taipei fixtures (#2) | 2026-12-02T01:07:38Z | M1 | M1 | Linked issue | closes #2 | high |
| [#7](https://github.com/kuangche-james/uncharted-xo/pull/7) | docs(agents): drop Jules references; run CI on every PR | 2026-12-06T04:11:45Z | M1 | M1 | Committed record | docs/retros/m1.md | medium |
| [#8](https://github.com/kuangche-james/uncharted-xo/pull/8) | chore(github): add CodeRabbit config | 2026-12-06T05:33:12Z | M1 | M1 | Committed record | docs/retros/m1.md | medium |
| [#9](https://github.com/kuangche-james/uncharted-xo/pull/9) | docs(agents): document the Linear mirror and filing step | 2026-12-06T06:36:59Z | M1 | M1 | Committed record | docs/retros/m1.md | medium |
| [#10](https://github.com/kuangche-james/uncharted-xo/pull/10) | docs(agents): add the issue-to-merge SDLC | 2026-12-06T07:13:09Z | M1 | M1 | Committed record | docs/retros/m1.md | medium |
| [#11](https://github.com/kuangche-james/uncharted-xo/pull/11) | feat(analytics): YouBike tracer bullet — Pulse Snapshot, Spatial Anomaly & loopback HUD control plane | 2026-12-06T09:26:57Z | M1 | M1 | Linked issue | closes #3 | high |
| [#12](https://github.com/kuangche-james/uncharted-xo/pull/12) | feat(analytics): Parking & AirBox Layers, per-Layer fallback and 60s poller | 2026-12-06T13:07:12Z | M1 | M1 | Linked issue | closes #4 | high |
| [#14](https://github.com/kuangche-james/uncharted-xo/pull/14) | feat(analytics): reactive Marimo Workbench with linked map brushing | 2026-12-06T14:36:07Z | M1 | M1 | Linked issue | closes #5 | high |
| [#19](https://github.com/kuangche-james/uncharted-xo/pull/19) | fix(analytics): Milestone 1 close-out — Bike Fill clamp, District humidity, docs | 2026-12-07T01:03:07Z | M1 | M1 | Linked issue | part of #1 | high |
| [#20](https://github.com/kuangche-james/uncharted-xo/pull/20) | docs: Milestone 1 retro and the SDLC rules it agreed | 2026-12-07T06:30:05Z | M1 | M1 | PR milestone | set on the PR before the merge | high |
| [#21](https://github.com/kuangche-james/uncharted-xo/pull/21) | chore(review): tune CodeRabbit, add cubic, record the M1 review baseline | 2026-12-07T06:50:28Z | M2 | M2 | PR milestone | set on the PR before the merge | high |
| [#26](https://github.com/kuangche-james/uncharted-xo/pull/26) | docs(retro): record the M1 review replay of cubic and CodeRabbit | 2026-12-07T11:58:30Z | M2 | M2 | Date window | merged before M2 closed | low |
| [#51](https://github.com/kuangche-james/uncharted-xo/pull/51) | refactor(analytics): one Layer table and shared test setup (#18) | 2026-12-10T07:16:26Z | M2 | M1 | Linked issue | closes #18 | high |
| [#52](https://github.com/kuangche-james/uncharted-xo/pull/52) | fix(analytics): four bugs from the M1 review replay (#25) | 2026-12-10T10:33:55Z | M2 | M2 | PR milestone | set on the PR before the merge | high |
| [#54](https://github.com/kuangche-james/uncharted-xo/pull/54) | Keep Pulse queries under 100 ms at live scale (#16) | 2026-12-10T12:54:08Z | M2 | M1 | Linked issue | part of #16 | high |
| [#55](https://github.com/kuangche-james/uncharted-xo/pull/55) | feat(analytics): one Writer process runs the poller and the HUD HTTP API | 2026-12-10T13:53:28Z | M2 | M1 | PR milestone | set on the PR before the merge | high |
| [#56](https://github.com/kuangche-james/uncharted-xo/pull/56) | feat(infra): APIs and NTD 100 budget wizard, with a fake-gcloud test harness | 2026-12-10T14:21:24Z | M2 | M2 | PR milestone | set on the PR before the merge | high |
| [#57](https://github.com/kuangche-james/uncharted-xo/pull/57) | feat(infra): build-image.sh builds arch-base-xo from a pinned, verified arch-boxes image | 2026-12-11T00:02:34Z | M2 | M2 | PR milestone | set on the PR before the merge | high |
| [#58](https://github.com/kuangche-james/uncharted-xo/pull/58) | feat(infra): up.sh creates or starts the Spot VM and hands it a commit | 2026-12-11T01:28:44Z | M2 | M2 | PR milestone | set on the PR before the merge | high |
| [#59](https://github.com/kuangche-james/uncharted-xo/pull/59) | feat(omarchy): vendor Omarchy's theme engine with stand-ins and an offline test | 2026-12-11T02:02:59Z | M2 | M2 | Linked issue | closes #45 | high |
| [#60](https://github.com/kuangche-james/uncharted-xo/pull/60) | feat(omarchy): setup.sh turns arch-base-xo into Omarchy-Lite (#46) | 2026-12-12T01:16:20Z | M2 | M2 | PR milestone | set on the PR before the merge | high |
| [#61](https://github.com/kuangche-james/uncharted-xo/pull/61) | feat(infra): stop.sh proves the VM is off, teardown.sh deletes what up.sh made (#44) | 2026-12-12T01:39:20Z | M2 | M2 | PR milestone | set on the PR before the merge | high |
| [#62](https://github.com/kuangche-james/uncharted-xo/pull/62) | feat(omarchy): gate-report.sh prints the M2 gate and bring-up checks | 2026-12-12T02:35:35Z | M2 | M2 | Linked issue | closes #48 | high |
| [#63](https://github.com/kuangche-james/uncharted-xo/pull/63) | feat(infra): vnc.sh opens the IAP tunnel to the VM's VNC server (#47) | 2026-12-12T03:09:01Z | M2 | M2 | PR milestone | set on the PR before the merge | high |
| [#64](https://github.com/kuangche-james/uncharted-xo/pull/64) | feat(infra): cloudshell-vnc.sh shows the VM desktop through Cloud Shell's Web Preview | 2026-12-12T06:15:46Z | M2 | M2 | PR milestone | set on the PR before the merge | high |
| [#66](https://github.com/kuangche-james/uncharted-xo/pull/66) | fix(omarchy): give headless Hyprland a vkms display and a seatd seat (#65) | 2026-12-12T08:34:17Z | M2 | M2 | Linked issue | refers to #65 | medium |
| [#67](https://github.com/kuangche-james/uncharted-xo/pull/67) | fix(analytics): refetch Parking metadata after a live parse yields no rows (#53) | 2026-12-12T12:16:51Z | M2 | M2 | Linked issue | closes #53 | high |
| [#69](https://github.com/kuangche-james/uncharted-xo/pull/69) | docs: apply the M2 research corrections | 2026-12-12T12:38:29Z | M2 | M2 | PR milestone | set on the PR before the merge | high |
| [#70](https://github.com/kuangche-james/uncharted-xo/pull/70) | docs: record the M2 gate results in the plan | 2026-12-12T12:54:19Z | M2 | M1 | Linked issue | closes #16 | high |
| [#71](https://github.com/kuangche-james/uncharted-xo/pull/71) | docs(retro): record the Milestone 2 retro and the rules it agreed | 2026-12-12T13:17:36Z | M2 | M2 | PR milestone | set on the PR before the merge | high |
| [#72](https://github.com/kuangche-james/uncharted-xo/pull/72) | chore(skills): vendor Addy Osmani's code-review and security skills | 2026-12-12T13:34:05Z | M3 | M3 | Date window | merged before M3 closed | low |
| [#96](https://github.com/kuangche-james/uncharted-xo/pull/96) | docs: apply the M3 decisions to the docs | 2026-12-14T11:37:13Z | M3 | M3 | Linked issue | closes #85 | high |
| [#97](https://github.com/kuangche-james/uncharted-xo/pull/97) | feat(exact-app): HUD skeleton, smoke test and check.sh | 2026-12-14T14:56:13Z | M3 | M3 | Linked issue | closes #87 | high |
| [#98](https://github.com/kuangche-james/uncharted-xo/pull/98) | feat(omarchy): build Exact and exact-app in setup.sh, add exact-app.service | 2026-12-14T23:53:06Z | M3 | M3 | Linked issue | closes #90 | high |
| [#99](https://github.com/kuangche-james/uncharted-xo/pull/99) | feat(omarchy): count a running setup.sh as activity in the idle check | 2026-12-15T03:50:20Z | M3 | M3 | Linked issue | closes #89 | high |
| [#100](https://github.com/kuangche-james/uncharted-xo/pull/100) | feat(omarchy): add the HUD window and keyboard check for Hyprland | 2026-12-15T05:28:07Z | M3 | M3 | Linked issue | closes #92 | high |
| [#101](https://github.com/kuangche-james/uncharted-xo/pull/101) | ci(exact-app): add the exact-app check running check.sh in archlinux:latest | 2026-12-15T07:19:12Z | M3 | M3 | Linked issue | closes #91 | high |
| [#102](https://github.com/kuangche-james/uncharted-xo/pull/102) | feat(analytics): live Pulse Snapshot count per Layer, and each Layer's stored origin | 2026-12-15T09:09:22Z | M3 | M1 | Linked issue | closes #13 | high |
| [#103](https://github.com/kuangche-james/uncharted-xo/pull/103) | feat(exact-app): Zone 2 trend and top 8, thin-data lines and rail origin tags | 2026-12-15T12:06:00Z | M3 | M3 | PR milestone | set on the PR before the merge | high |
| [#104](https://github.com/kuangche-james/uncharted-xo/pull/104) | fix(analytics): break top-8 ties by District name in the HUD readout | 2026-12-16T03:31:36Z | M3 | M3 | Linked issue | closes #86 | high |
| [#105](https://github.com/kuangche-james/uncharted-xo/pull/105) | feat(omarchy): add the M3 section to the gate report | 2026-12-16T03:32:07Z | M3 | M3 | Linked issue | closes #93 | high |
| [#106](https://github.com/kuangche-james/uncharted-xo/pull/106) | docs: record the M3 gate results in the plan | 2026-12-16T09:31:39Z | M3 | M3 | Linked issue | closes #95 | high |
| [#110](https://github.com/kuangche-james/uncharted-xo/pull/110) | docs: M3 retro, CODING_STANDARDS.md, and cubic dropped from the SDLC | 2026-12-16T11:01:50Z | M3 | M3 | PR milestone | set on the PR before the merge | high |
| [#112](https://github.com/kuangche-james/uncharted-xo/pull/112) | docs(sdlc): adopt five pstack and Ponytail skills for M4 | 2026-12-16T11:42:41Z | M4 | M4 | PR milestone | set on the PR before the merge | high |
| [#129](https://github.com/kuangche-james/uncharted-xo/pull/129) | docs(adr): record the state_id and acknowledgement contract | 2026-12-17T08:14:53Z | M4 | M4 | Committed record | docs/retros/m4.md | medium |
| [#141](https://github.com/kuangche-james/uncharted-xo/pull/141) | docs(sdlc): record every review finding per PR from M4 (#128) | 2026-12-19T02:52:02Z | M4 | M4 | Linked issue | closes #128 | high |
| [#142](https://github.com/kuangche-james/uncharted-xo/pull/142) | docs: align docs with stopping and keeping the VM at M4 close (#114) | 2026-12-19T08:06:04Z | M4 | M4 | Linked issue | closes #114 | high |
| [#145](https://github.com/kuangche-james/uncharted-xo/pull/145) | docs(sdlc): require remote Linux/cloud session for pre-PR code and shell work (#144) | 2026-12-20T03:21:46Z | M4 | M4 | Linked issue | closes #144 | high |
| [#146](https://github.com/kuangche-james/uncharted-xo/pull/146) | chore(skills): vendor all project skills under .agents/skills | 2026-12-21T01:21:58Z | M4 | M4 | Committed record | docs/reviews/m4/pr-146.jsonl | medium |
| [#147](https://github.com/kuangche-james/uncharted-xo/pull/147) | feat(analytics): Writer state_id, Surface Log, /ack and /acks, and the Commit Verdict | 2026-12-21T06:15:43Z | M4 | M4 | Linked issue | closes #130 | high |
| [#151](https://github.com/kuangche-james/uncharted-xo/pull/151) | docs(sdlc): add Codex as a post-PR reviewer and run ponytail-review before the PR | 2026-12-21T06:10:33Z | M4 | M4 | PR milestone | set on the PR before the merge | high |
| [#152](https://github.com/kuangche-james/uncharted-xo/pull/152) | fix(omarchy): clear SC2337 and pin shellcheck 0.12 in CI (#109) | 2026-12-21T08:25:03Z | M4 | M4 | Linked issue | closes #109 | high |
| [#153](https://github.com/kuangche-james/uncharted-xo/pull/153) | fix(analytics): say why the Workbench trend is off once the city has 3 live snapshots | 2026-12-21T10:31:36Z | M4 | M4 | Linked issue | closes #108 | high |
| [#155](https://github.com/kuangche-james/uncharted-xo/pull/155) | feat(omarchy): bring the Console up at boot and back after every Hyprland restart | 2026-12-21T13:55:06Z | M4 | M4 | Linked issue | closes #131 | high |
| [#156](https://github.com/kuangche-james/uncharted-xo/pull/156) | feat(analytics): the Workbench acknowledges each Surface Commit it drew (#132) | 2026-12-21T16:45:40Z | M4 | M4 | Linked issue | closes #132 | high |
| [#157](https://github.com/kuangche-james/uncharted-xo/pull/157) | feat(analytics): end-to-end driver test and a HUD perf check (#134) | 2026-12-22T00:53:12Z | M4 | M4 | Linked issue | closes #134 | high |
| [#160](https://github.com/kuangche-james/uncharted-xo/pull/160) | docs(agents): match the agent docs to CI and cloud sessions | 2026-12-22T22:01:18Z | M4 | M4 | Linked issue | closes #158 | high |
| [#161](https://github.com/kuangche-james/uncharted-xo/pull/161) | feat(tools): fail CI on the shell mistakes CODING_STANDARDS.md names (#113) | 2026-12-22T04:27:24Z | M4 | M4 | Linked issue | closes #111 | high |
| [#162](https://github.com/kuangche-james/uncharted-xo/pull/162) | chore(deps): bump docutils from 0.23 to 0.23.1 in /analytics | 2026-12-23T01:09:15Z | M4 | M4 | PR milestone | set on the PR before the merge | high |
| [#163](https://github.com/kuangche-james/uncharted-xo/pull/163) | feat(omarchy): tell the Writer about every theme switch | 2026-12-22T06:17:00Z | M4 | M4 | Linked issue | closes #133 | high |
| [#164](https://github.com/kuangche-james/uncharted-xo/pull/164) | fix(omarchy): point the gate report's monitor checks at the live Hyprland | 2026-12-22T07:47:38Z | M4 | M4 | Linked issue | closes #107 | high |
| [#165](https://github.com/kuangche-james/uncharted-xo/pull/165) | feat(omarchy): give the gate report its M4 section and Console restore (#137) | 2026-12-22T10:18:22Z | M4 | M4 | Linked issue | closes #137 | high |
| [#166](https://github.com/kuangche-james/uncharted-xo/pull/166) | feat(analytics): assemble the M4 evidence folder (#136) | 2026-12-22T12:28:44Z | M4 | M4 | Linked issue | closes #136 | high |
| [#171](https://github.com/kuangche-james/uncharted-xo/pull/171) | docs(sdlc): add a failure-path check to the self-reviews before a code PR | 2026-12-22T13:25:18Z | M4 | M4 | Linked issue | closes #170 | high |
| [#172](https://github.com/kuangche-james/uncharted-xo/pull/172) | feat(omarchy): add m4-bench, M4's cold-start, steady-state and painter measurements | 2026-12-22T21:58:02Z | M4 | M4 | Linked issue | closes #135 | high |
| [#174](https://github.com/kuangche-james/uncharted-xo/pull/174) | fix(omarchy): fail the gate when the Console's HUD stops mid-run (#168) | 2026-12-22T15:48:16Z | M4 | M4 | Linked issue | closes #168 | high |
| [#176](https://github.com/kuangche-james/uncharted-xo/pull/176) | fix(shell): run a script's cleanup when its output pipe closes | 2026-12-22T21:59:35Z | M4 | M4 | Linked issue | closes #167 | high |
| [#177](https://github.com/kuangche-james/uncharted-xo/pull/177) | feat(omarchy): capture M4's evidence and record each setup.sh run | 2026-12-23T00:59:40Z | M4 | M4 | Linked issue | closes #138 | high |
| [#178](https://github.com/kuangche-james/uncharted-xo/pull/178) | fix(omarchy): refuse overlapping gate runs, and settle the M4 close docs | 2026-12-23T03:26:03Z | M4 | M4 | Linked issue | closes #143 | high |
| [#181](https://github.com/kuangche-james/uncharted-xo/pull/181) | fix(omarchy): let seatd write its socket in /run under systemd 262.3 | 2026-12-23T11:36:38Z | M4 | M4 | PR milestone | set on the PR before the merge | high |
| [#188](https://github.com/kuangche-james/uncharted-xo/pull/188) | docs: close out M4 with the PoC report, gate results and stamped evidence | 2026-12-23T13:19:27Z | M4 | M4 | Linked issue | closes #140 | high |
| [#190](https://github.com/kuangche-james/uncharted-xo/pull/190) | docs(reviews): record the M4 sign-off review and fix the docs it found stale | 2026-12-23T14:01:38Z | M4 | M4 | Committed record | docs/reviews/m4/pr-190.jsonl | medium |
| [#196](https://github.com/kuangche-james/uncharted-xo/pull/196) | docs(reviews): record the M4 ponytail audit | 2026-12-23T14:17:18Z | M4 | M4 | Linked issue | part of #115 | high |
| [#200](https://github.com/kuangche-james/uncharted-xo/pull/200) | docs(retros): add the M4 retro and the rules it agreed | 2026-12-23T15:21:44Z | M4 | M4 | Linked issue | part of #115 | high |
| [#202](https://github.com/kuangche-james/uncharted-xo/pull/202) | docs(exact): keep the Exact pin through M5 | 2026-12-23T15:36:52Z | M5 | M4 | Decision | Decided by an agent: Merged after M4 closed, and it sets a rule for M5. #210 calls it M4 origin with likely M5 delivery. | medium |
| [#291](https://github.com/kuangche-james/uncharted-xo/pull/291) | feat(tools): add a check that says what a cloud session can run | 2026-12-26T05:54:55Z | M5 | M5 | Linked issue | closes #231 | high |
| [#293](https://github.com/kuangche-james/uncharted-xo/pull/293) | test(evidence): demonstrate metadata-only first capture offline | 2026-12-26T06:22:38Z | M5 | M5 | Linked issue | closes #234 | high |
| [#294](https://github.com/kuangche-james/uncharted-xo/pull/294) | ci(review): add an owner-triggered Claude PR review | 2026-12-26T06:28:38Z | M5 | M5 | Linked issue | part of #150 | high |
| [#295](https://github.com/kuangche-james/uncharted-xo/pull/295) | docs(sdlc): leave Codex review requests to the owner | 2026-12-26T06:20:15Z | M5 | M5 | Committed record | docs/reviews/m5/pr-295.jsonl | medium |
| [#296](https://github.com/kuangche-james/uncharted-xo/pull/296) | ci: add advisory diff-cover and Groma summaries to pull requests | 2026-12-26T07:22:11Z | M5 | M5 | Linked issue | closes #292 | high |
| [#297](https://github.com/kuangche-james/uncharted-xo/pull/297) | fix(tools): document session repair and test the repairs check.sh prints | 2026-12-26T07:25:11Z | M5 | M5 | Linked issue | closes #232 | high |
| [#298](https://github.com/kuangche-james/uncharted-xo/pull/298) | feat(evidence): define the version 1 review-attempt record | 2026-12-26T07:30:05Z | M5 | M5 | Linked issue | closes #235 | high |
| [#302](https://github.com/kuangche-james/uncharted-xo/pull/302) | docs(cloud): verify a browser-supervised handoff for #233 | 2026-12-26T11:40:10Z | M5 | M5 | Linked issue | refers to #233 | medium |
| [#303](https://github.com/kuangche-james/uncharted-xo/pull/303) | feat(evidence): fix which merges the production sample counts | 2026-12-26T12:10:00Z | M5 | M5 | PR milestone | set on the PR before the merge | high |
| [#304](https://github.com/kuangche-james/uncharted-xo/pull/304) | feat(review-checks): show two owner-started agent reviews as advisory checks | 2026-12-26T14:53:06Z | M5 | M5 | PR milestone | set on the PR before the merge | high |
| [#306](https://github.com/kuangche-james/uncharted-xo/pull/306) | docs(reviews): archive the review record of PR 304 | 2026-12-27T01:06:16Z | M5 | M5 | PR milestone | set on the PR before the merge | high |
| [#307](https://github.com/kuangche-james/uncharted-xo/pull/307) | fix(analytics): show old feed dates on the HUD and Workbench | 2026-12-27T02:45:08Z | M5 | M4 | Linked issue | closes #183 | high |
| [#308](https://github.com/kuangche-james/uncharted-xo/pull/308) | fix(analytics): keep New Taipei air sensors out of Taipei's averages and Districts | 2026-12-27T03:02:51Z | M5 | M5 | Linked issue | closes #192 | high |
| [#310](https://github.com/kuangche-james/uncharted-xo/pull/310) | fix(analytics): map non-District YouBike sarea to nearest District | 2026-12-27T03:32:20Z | M5 | M5 | Linked issue | closes #193 | high |
| [#312](https://github.com/kuangche-james/uncharted-xo/pull/312) | docs(reviews): archive the review record of PR 308 | 2026-12-27T03:11:04Z | M5 | M5 | Committed record | only changes docs/reviews/m5/ | medium |
| [#313](https://github.com/kuangche-james/uncharted-xo/pull/313) | fix(analytics): keep a malformed AirBox record from spoiling the Layer | 2026-12-27T03:30:02Z | M5 | M5 | Linked issue | closes #309 | high |
| [#314](https://github.com/kuangche-james/uncharted-xo/pull/314) | feat(reviews): let Antigravity submit its advisory review in one comment | 2026-12-27T03:50:55Z | M5 | M5 | Linked issue | closes #311 | high |
| [#315](https://github.com/kuangche-james/uncharted-xo/pull/315) | docs(reviews): archive the review record of PR 313 | 2026-12-27T03:55:23Z | M5 | M5 | Committed record | only changes docs/reviews/m5/ | medium |
| [#316](https://github.com/kuangche-james/uncharted-xo/pull/316) | feat(ci): run the same fast checks locally and in CI (#289) | 2026-12-27T07:24:42Z | M5 | M5 | Linked issue | closes #289 | high |
| [#320](https://github.com/kuangche-james/uncharted-xo/pull/320) | docs(reviews): archive the review record of PR 316 | 2026-12-27T07:35:07Z | M5 | M5 | Committed record | only changes docs/reviews/m5/ | medium |
| [#324](https://github.com/kuangche-james/uncharted-xo/pull/324) | docs(evidence): replay two Major M4 defects against today's fast checks | 2026-12-27T08:20:12Z | M5 | M5 | Linked issue | closes #290 | high |
| [#326](https://github.com/kuangche-james/uncharted-xo/pull/326) | docs(reviews): archive the review record of PR 324 | 2026-12-27T08:25:55Z | M5 | M5 | Committed record | only changes docs/reviews/m5/ | medium |
| [#327](https://github.com/kuangche-james/uncharted-xo/pull/327) | docs(reviews): archive the review records of PRs 307 and 310 | 2026-12-27T08:28:07Z | M5 | M5 | Committed record | only changes docs/reviews/m5/ | medium |
| [#328](https://github.com/kuangche-james/uncharted-xo/pull/328) | feat(reviews): audit who reviewed whom on the merge revision (#242) | 2026-12-27T08:44:38Z | M5 | M5 | Linked issue | closes #242 | high |
| [#329](https://github.com/kuangche-james/uncharted-xo/pull/329) | docs(reviews): archive the review record of PR 328 | 2026-12-27T08:54:05Z | M5 | M5 | Committed record | only changes docs/reviews/m5/ | medium |
| [#330](https://github.com/kuangche-james/uncharted-xo/pull/330) | test(analytics): verify the HUD and Workbench together on recorded Feeds | 2026-12-27T09:09:44Z | M5 | M5 | Linked issue | closes #243 | high |
| [#331](https://github.com/kuangche-james/uncharted-xo/pull/331) | fix(pr-analysis): evaluate Groma and diff-cover, and name files the coverage report lacks (#305) | 2026-12-27T09:23:51Z | M5 | M5 | Linked issue | closes #305 | high |
| [#332](https://github.com/kuangche-james/uncharted-xo/pull/332) | docs(reviews): archive the review record of PR 330 | 2026-12-27T09:14:33Z | M5 | M5 | Committed record | only changes docs/reviews/m5/ | medium |
| [#333](https://github.com/kuangche-james/uncharted-xo/pull/333) | docs(reviews): archive the review record of PR 331 | 2026-12-27T09:26:46Z | M5 | M5 | Committed record | only changes docs/reviews/m5/ | medium |
| [#334](https://github.com/kuangche-james/uncharted-xo/pull/334) | docs(evidence): record the live diff-cover confirmation for #305 | 2026-12-27T09:45:41Z | M5 | M5 | Linked issue | about #305 | medium |
| [#335](https://github.com/kuangche-james/uncharted-xo/pull/335) | feat(skills): vendor three risk-assessment skills for the M5 trial | 2026-12-27T09:54:25Z | M5 | M5 | Linked issue | closes #323 | high |
| [#336](https://github.com/kuangche-james/uncharted-xo/pull/336) | docs(reviews): archive the review record of PR 335 | 2026-12-27T10:01:03Z | M5 | M5 | Committed record | only changes docs/reviews/m5/ | medium |
| [#337](https://github.com/kuangche-james/uncharted-xo/pull/337) | docs(evidence): record that Antigravity finds the three trial skills | 2026-12-27T10:14:38Z | M5 | M5 | Linked issue | about #323 | medium |
| [#339](https://github.com/kuangche-james/uncharted-xo/pull/339) | fix(review-checks): release both reviews when a new seal shows late (#319) | 2026-12-27T10:32:20Z | M5 | M5 | Linked issue | closes #319 | high |
| [#340](https://github.com/kuangche-james/uncharted-xo/pull/340) | docs(reviews): archive the review record of PR 339 | 2026-12-27T10:38:54Z | M5 | M5 | Committed record | only changes docs/reviews/m5/ | medium |
| [#350](https://github.com/kuangche-james/uncharted-xo/pull/350) | docs(retros): close M5 with the retro and the review policy for M6 (#244) | 2026-12-27T12:29:30Z | M5 | M5 | Linked issue | closes #244 | high |
| [#352](https://github.com/kuangche-james/uncharted-xo/pull/352) | docs(reviews): archive the review records of PRs 314 and 350 | 2026-12-27T12:34:35Z | M5 | M5 | Committed record | only changes docs/reviews/m5/ | medium |

## Missing records and fields

No finding record: #334, #337.

No attempt record: #350.

| Records | Files | Rows | Empty fields |
| --- | ---: | ---: | --- |
| M4 findings | 31 | 727 | `base_sha` 7, `fixed_in` 208, `link` 564, `same_as` 636, `severity_raw` 127 |
| M5 attempts | 12 | 66 | `cached_tokens` 62, `ended_at` 33, `environment` 55, `expires_at` 66, `input_tokens` 62, `issue` 66, `major_findings` 38, `minor_findings` 38, `model` 62, `operator_id` 66, `output_tokens` 62, `quota_resets_at` 66, `requests` 66, `retry_of` 60, `session_id` 66, `subscription_basis` 58, `trivial_findings` 38 |
| M5 findings | 25 | 450 | `base_sha` 1, `fixed_in` 111, `link` 397, `same_as` 412, `severity_raw` 147 |

## M4's published numbers

| Number | Published | Counted again |
| --- | ---: | ---: |
| Record files | 27 | 27 |
| Rows | 687 | 687 |
| Distinct findings (groups) | 598 | 598 |
| Judged real | 330 | 330 |
| Real code bugs | 159 | 159 |
| Real doc errors | 136 | 136 |
| Real test gaps | 35 | 35 |
| Code PRs | 17 | 17 |
| Median minutes from opening to merge | 100 | 100 |

The 27 files: pr-141.jsonl, pr-142.jsonl, pr-145.jsonl, pr-146.jsonl, pr-147.jsonl, pr-151.jsonl, pr-152.jsonl, pr-153.jsonl, pr-155.jsonl, pr-156.jsonl, pr-157.jsonl, pr-160.jsonl, pr-161.jsonl, pr-163.jsonl, pr-164.jsonl, pr-165.jsonl, pr-166.jsonl, pr-171.jsonl, pr-172.jsonl, pr-174.jsonl, pr-176.jsonl, pr-177.jsonl, pr-178.jsonl, pr-181.jsonl, pr-188.jsonl, pr-190.jsonl, pr-196.jsonl. The code PRs and their times come from pulls.jsonl.

397 rows are marked real: 396 by an agent, 1 by the owner.

6 groups have verdicts that disagree: pr147-7, pr147-37, pr157-21, pr166-6, pr174-1, pr177-34. Each is counted by its first verdict, as the retro did.
