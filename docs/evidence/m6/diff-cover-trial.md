# M6 · Diff-cover follow-up trial: demonstration

[Issue #341](https://github.com/kuangche-james/uncharted-xo/issues/341) · [Procedure](../../../tools/evidence/diff-cover-trial.md) · Run on 2026-12-30 by Claude Code (Opus 5.6) in a Linux cloud session

No PR is enrolled yet. These three cases are demonstrations and never count.

| Case | What `check` says | What follows |
| --- | --- | --- |
| **#307**, impossible AirBox date | `misses`: 59 of 61, `transforms.py` 214–215, as on GitHub's own report | A useful test. The mutation run below shows that it adds protection. |
| **#156**, Marimo cells | `misses`: 35 of 39, `workbench.py` 186, 217, 224 and 270 | No test is warranted. Each line is the `return` of a cell, which Marimo never runs as a function. |
| **Stale report** | `stale`: #307's report with another head, or with one line more in the code | Skipped. It gives no counts, so nobody can mistake it for coverage. |

The first two use the changed files of the real merges. #307's XML is GitHub's own file. #156 is older than the coverage step, so its XML was rebuilt from its merge `a4b7dda` with the pinned plugin (256 tests passed).

## #307's mutation run

- **Behavior:** an AirBox `version` with an impossible date, such as month 13, falls back to the newest sensor time.
- **New test:** `test_an_impossible_version_date_falls_back_to_the_sensor_time`, tried in a throwaway checkout and not merged.
- **Regression:** the `try`/`except` in `_airbox_time` is removed. **Expected failure:** `ValueError: month must be in 1..12`.

| Run, on #307's tested merge `5f5b031` | Result |
| --- | --- |
| Correct code, existing suite | 395 passed |
| Correct code, `test_airbox.py` with the new test | 14 passed |
| Changed code, existing suite | 395 passed: nothing noticed |
| Changed code, `test_airbox.py` with the new test | 1 failed, with the expected error, and 13 passed |
| Code restored, `test_airbox.py` with the new test | 14 passed |

This is a missing test, not a defect: the code is right.

```python
def test_an_impossible_version_date_falls_back_to_the_sensor_time() -> None:
    payload = json.loads(airbox_payload(sensor("a", 25.03, 121.54)))
    payload["version"] = "2026-13-06T07:58:00Z"

    frame = parse_airbox(json.dumps(payload).encode(), T0)

    assert frame["feed_at"].to_list() == [datetime(2026, 12, 6, 7, 58, tzinfo=UTC)]
```

## Repeat it

From the repository root, offline. The tests rebuild all three cases in a temporary repository:

```sh
python3 -B -m unittest discover -s tools/evidence -p test_diff_cover_trial.py -v
python3 -B tools/evidence/diff_cover_trial.py report tools/evidence/examples/diff-cover/cohort.json
```
