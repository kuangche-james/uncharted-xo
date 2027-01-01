# Telemetry teardown

[Issue #276](https://github.com/kuangche-james/uncharted-xo/issues/276) checks that the
[temporary Jaeger host](telemetry-host.md) stops using resources after a demo.
[trace_teardown.py](../../../tools/evidence/trace_teardown.py) inspects the machine from
outside the demo, so it also works after a crash or a forced stop. It only reads.

## Result

Pending the live run.

## Repeat the check

Run it with Python 3.12 or later in the same session and as the same user as the demo, after
the demo's command has returned. Run it as its own command without a pipe, and not while the
offline tests run, because they create demo folders for a moment. First require the demo's own exit 0 and `verified` result, because this check
can't tell that a demo ever ran. Set `--platform` to the actual session, one of `codex_cloud`,
`claude_code_cloud` or `antigravity_remote_agent`.

```bash
python3 -B tools/evidence/trace_teardown.py --platform claude_code_cloud
```

| State | Exit | Meaning |
| --- | ---: | --- |
| `verified` | 0 | The check read every process visible to this user and both folders, and found nothing from a demo. |
| `partial` | 1 | Something remains. `processes` gives each process ID and how many TCP ports it listens on, and `folders` the count and bytes per kind. `null` means that the number could not be read, and `unread` names any other gap. |
| `unverifiable` | 1 | Nothing was found, but `unread` names what the check could not read. |

It looks for processes with a demo folder or the demo's Jaeger configuration in their
arguments, and for `xo-host`, `xo-replay`, `xo-rebuild` and `xo-demo`
followed by `-` or `.` in `/dev/shm` and `/tmp`. The shells that started the check are left out, because they can quote those paths.

After `partial`, look at each listed process with `ps -p <pid> -o args`, since an editor with
the configuration open is listed too. Stop those that belong to the demo, confirm that they
exited, remove only this run's folders and run the check again until it reports `verified`.

## What can remain

| Part | Where it lives | After teardown |
| --- | --- | --- |
| Jaeger, its receiver and query service | One process, three loopback ports | Checked |
| Queue and stored traces | Memory of that process. The configuration has no persistent queue or volume. | Gone with the process. Nothing persists while the host is stopped, so no independent expiry applies. |
| Credentials and synthetic bundles | Private folders in `/dev/shm` | Checked |
| Jaeger download and browser client | `/tmp/xo-demo.*` or `/tmp/xo-replay.*` | Checked |
| uv's package cache, if the browser check ran | The user's cache folder | Not checked. It holds public packages and no trace data. |
| Folders of an offline test that was killed | `/tmp/tmp*`, or a demo folder | Only demo folders are checked. Both hold synthetic test data. |
| Sanitized receipts | This repository and its pull requests | Kept on purpose, without an end date. They hold measurements, digests and no spans. |
