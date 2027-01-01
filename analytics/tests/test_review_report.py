"""Tests for the M6 Polars review report calculation, parity, and CLI (#258)."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

from analytics.review_report import (
    ReviewReportError,
    build_report,
    main,
    render_markdown,
    verify_report_agreement,
    write_reports,
)

REPO = Path(__file__).resolve().parents[2]
MANIFEST_REL = "docs/evidence/m6/manifest.json"
PULLS_REL = "docs/evidence/m6/pulls.jsonl"
FROZEN_DIRS = ("docs/evidence/m6", "docs/reviews/m4", "docs/reviews/m5")


def _copy_frozen(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    for rel in FROZEN_DIRS:
        shutil.copytree(REPO / rel, root / rel)
    return root


def _refreeze_file(root: Path, rel: str, content: bytes) -> None:
    target = root / rel
    target.write_bytes(content)
    manifest_path = root / MANIFEST_REL
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    entry = next((item for item in manifest["files"] if item["path"] == rel), None)
    if entry is None:
        manifest["files"].append(
            {"path": rel, "size": len(content), "sha256": hashlib.sha256(content).hexdigest()}
        )
    else:
        entry["size"] = len(content)
        entry["sha256"] = hashlib.sha256(content).hexdigest()
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")


def _make_attempt_event(
    *,
    base: dict,
    event_id: str = "11111111-1111-4111-8111-111111111111",
    attempt_id: str = "22222222-2222-4222-8222-222222222222",
    **overrides,
) -> dict:
    return {
        **base,
        "event_id": event_id,
        "attempt_id": attempt_id,
        **overrides,
    }


def test_build_report_returns_versioned_metadata_for_valid_frozen_evidence(tmp_path: Path) -> None:
    root = _copy_frozen(tmp_path)
    report = build_report(root)

    assert report["schema_version"] == 1
    assert report["calculation_version"] == "1.0.0"
    assert report["quantile_method"] == "linear"
    assert report["tolerances"] == {
        "json_float_abs": 1e-6,
        "markdown_minutes_abs": 0.01,
        "markdown_seconds_abs": 0.1,
        "markdown_rate_abs": 0.0001,
    }
    assert report["manifest"]["version"] == 1
    assert report["manifest"]["file_count"] == 69
    assert report["manifest"]["last_pull_request"] == 352
    assert report["manifest"]["main_at"] == "a550580"
    assert "milestone_closing_reviews" not in report
    assert any("PR 334,337" in w for w in report["warnings"])
    assert any("PR 350" in w for w in report["warnings"])
    assert any("PR 202" in w for w in report["warnings"])


@pytest.mark.parametrize(
    ("mutate", "expected_fragment"),
    [
        (
            lambda root: (root / "docs/reviews/m5/pr-313.jsonl").unlink(),
            "docs/reviews/m5/pr-313.jsonl",
        ),
        (
            lambda root: (root / "docs/reviews/m4/pr-147.jsonl").write_text(
                (root / "docs/reviews/m4/pr-147.jsonl")
                .read_text(encoding="utf-8")
                .replace("real code bug", "real test gap", 1),
                encoding="utf-8",
            ),
            "docs/reviews/m4/pr-147.jsonl",
        ),
        (
            lambda root: (root / "docs/reviews/m4/pr-999.jsonl").write_text("", encoding="utf-8"),
            "docs/reviews/m4/pr-999.jsonl",
        ),
    ],
    ids=["missing-file", "modified-file", "unlisted-file"],
)
def test_build_report_refuses_manifest_mismatches_and_names_file(
    tmp_path: Path, mutate, expected_fragment: str
) -> None:
    root = _copy_frozen(tmp_path)
    mutate(root)

    with pytest.raises(ReviewReportError, match=expected_fragment):
        build_report(root)


def test_build_report_refuses_duplicate_manifest_entry(tmp_path: Path) -> None:
    root = _copy_frozen(tmp_path)
    manifest_path = root / MANIFEST_REL
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["files"].append(manifest["files"][-1])
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ReviewReportError, match="listed twice"):
        build_report(root)


def test_build_report_refuses_symlink_traversal_noncanonical_and_out_of_allowlist(
    tmp_path: Path,
) -> None:
    root = _copy_frozen(tmp_path / "symlink")
    outside = tmp_path / "outside.jsonl"
    outside.write_text("", encoding="utf-8")
    target = root / "docs/reviews/m5/pr-313.jsonl"
    target.unlink()
    target.symlink_to(outside)

    with pytest.raises(ReviewReportError, match="symlink"):
        build_report(root)

    for idx, bad_path in enumerate(
        [
            "../outside.jsonl",
            "docs/reviews/m4//signoff.jsonl",
            "docs/./reviews/m4/signoff.jsonl",
            "docs/reviews/m4/signoff.jsonl/",
            "docs/evidence/m6/report.md",
            "README.md",
        ]
    ):
        root_bad = _copy_frozen(tmp_path / f"bad_{idx}")
        manifest_path = root_bad / MANIFEST_REL
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["files"][0]["path"] = bad_path
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        with pytest.raises(ReviewReportError, match="unsafe path"):
            build_report(root_bad)


@pytest.mark.parametrize(
    "bad_text",
    [
        "[]",
        "{}",
        '{"version": "1"}',
        '{"version": NaN}',
        '{"version": 1e400}',
        f'{{"version": {2**63}}}',
        '{"version": 1, "version": 1}',
        "[" * 200_000,
    ],
    ids=[
        "non-object",
        "missing-field",
        "wrong-type",
        "nan-constant",
        "huge-float",
        "huge-int",
        "duplicate-key",
        "deep-nesting",
    ],
)
def test_build_report_refuses_invalid_manifest_json(tmp_path: Path, bad_text: str) -> None:
    root = _copy_frozen(tmp_path)
    (root / MANIFEST_REL).write_text(bad_text, encoding="utf-8")

    with pytest.raises(ReviewReportError, match=MANIFEST_REL):
        build_report(root)


def test_build_report_refuses_bad_manifest_metadata_and_duplicate_milestones(
    tmp_path: Path,
) -> None:
    mutations = [
        lambda m: m["github"].update({"main_at": "[a550580](https://evil.example)"}),
        lambda m: m["github"].update({"main_at": "a550580\x1b[31m"}),
        lambda m: m["github"].update({"extracted_from": "not-a-date"}),
        lambda m: m["github"].update({"api_version": "2022/11/28"}),
        lambda m: m["files"][0].update({"sha256": "z" * 64}),
        lambda m: m["milestones"].append({"milestone": 5, "closed_at": "2026-12-30T00:00:00Z"}),
    ]
    for idx, mutate in enumerate(mutations):
        root = _copy_frozen(tmp_path / f"meta_{idx}")
        manifest_path = root / MANIFEST_REL
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        mutate(manifest)
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        with pytest.raises(ReviewReportError, match=MANIFEST_REL):
            build_report(root)


def test_build_report_computes_per_milestone_delivery_quantiles_and_populations(
    tmp_path: Path,
) -> None:
    root = _copy_frozen(tmp_path)
    report = build_report(root)

    assert report["population"]["merged_to_main"] == 112
    assert report["population"]["unresolved_milestones"] == 0
    assert report["population"]["excluded_not_merged_to_main"] == [22, 23, 24, 148]

    by_ms = {row["milestone"]: row for row in report["milestones"]}
    assert [row["milestone"] for row in report["milestones"]] == [1, 2, 3, 4, 5]

    expected = {
        1: (10, 0, 3135.0, 20850.7),
        2: (20, 4, 1471.0, 9531.0),
        3: (13, 1, 1989.0, 11820.4),
        4: (31, 0, 5950.0, 53594.0),
        5: (38, 2, 1346.0, 6200.6),
    }
    for ms, (merged, carried, med_s, p90_s) in expected.items():
        row = by_ms[ms]
        assert row["population"]["merged_prs"] == merged
        assert row["population"]["carried_over"] == carried
        delivery = row["delivery_time"]
        all_merged = delivery["all_merged"]
        assert all_merged["population"] == merged
        assert all_merged["excluded_count"] == 0
        assert all_merged["exclusions"] == {}
        assert all_merged["median_seconds"] == pytest.approx(med_s, abs=1e-6)
        assert all_merged["median_minutes"] == round(med_s / 60, 2)
        assert all_merged["p90_seconds"] == pytest.approx(p90_s, abs=1e-6)
        assert all_merged["p90_minutes"] == round(p90_s / 60, 2)
        assert all_merged["coverage"] == "complete"
        ndnb = delivery["non_docs_non_bot"]
        assert ndnb["population"] + ndnb["excluded_count"] == merged
        assert ndnb["exclusions"]["bot"] == (1 if ms == 4 else 0)
        assert ndnb["coverage"] == "complete"

    m4_ref = report["m4_reference_cohorts"]
    assert m4_ref["published_17_code_prs"]["count"] == 17
    assert m4_ref["published_17_code_prs"]["median_seconds"] == pytest.approx(5998.0, abs=1e-6)
    assert m4_ref["published_17_code_prs"]["median_minutes"] == 99.97
    assert m4_ref["published_17_code_prs"]["published_median_minutes"] == 100
    assert m4_ref["standardized_18_code_prs"]["count"] == 18
    assert m4_ref["standardized_18_code_prs"]["median_seconds"] == pytest.approx(5974.0, abs=1e-6)
    assert m4_ref["standardized_18_code_prs"]["median_minutes"] == 99.57


def test_build_report_returns_null_delivery_time_for_empty_milestone(tmp_path: Path) -> None:
    root = _copy_frozen(tmp_path)
    manifest_path = root / MANIFEST_REL
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["milestones"].append({"milestone": 6, "closed_at": "2026-12-30T00:00:00Z"})
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    report = build_report(root)
    m6 = next(row for row in report["milestones"] if row["milestone"] == 6)
    assert m6["population"]["merged_prs"] == 0
    for key in ("all_merged", "non_docs_non_bot"):
        assert m6["delivery_time"][key]["median_seconds"] is None
        assert m6["delivery_time"][key]["median_minutes"] is None
        assert m6["delivery_time"][key]["p90_seconds"] is None
        assert m6["delivery_time"][key]["p90_minutes"] is None
        assert m6["delivery_time"][key]["coverage"] == "unavailable"


def test_build_report_single_pr_milestone_and_zero_denominator_completeness(
    tmp_path: Path,
) -> None:
    root = _copy_frozen(tmp_path)
    manifest_path = root / MANIFEST_REL
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["milestones"].append({"milestone": 6, "closed_at": "2026-12-30T00:00:00Z"})
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    lines = (root / PULLS_REL).read_text(encoding="utf-8").splitlines()
    m6_doc_pr = {
        "pull_request": 401,
        "title": "docs(m6): single archive PR",
        "bot": False,
        "base": "main",
        "created_at": "2026-12-28T00:00:00Z",
        "closed_at": "2026-12-28T00:10:00Z",
        "merged_at": "2026-12-28T00:10:00Z",
        "updated_at": "2026-12-28T00:10:00Z",
        "merge_commit": "0" * 40,
        "milestones": [{"at": "2026-12-28T00:00:00Z", "milestone": 6}],
        "issues": [],
        "named_in": None,
        "carried_from": None,
        "decision": None,
        "files": ["docs/reviews/m5/pr-352.jsonl"],
    }
    lines.append(json.dumps(m6_doc_pr))
    _refreeze_file(root, PULLS_REL, ("\n".join(lines) + "\n").encode("utf-8"))

    report = build_report(root)
    m6 = next(row for row in report["milestones"] if row["milestone"] == 6)
    all_m = m6["delivery_time"]["all_merged"]
    assert all_m["median_seconds"] == pytest.approx(600.0, abs=1e-6)
    assert all_m["p90_seconds"] == pytest.approx(600.0, abs=1e-6)
    assert m6["findings"]["completeness"] == {"numerator": None, "denominator": None, "rate": None}
    assert m6["attempts"]["completeness"] == {"numerator": None, "denominator": None, "rate": None}

    # Confirm coderabbit_exclusive_bugs is null (not 0) when pub17 has no observed finding files.
    import polars as pl

    from analytics.review_report import _m4_reference_cohorts, _pub17_frame

    empty_pulls = _pub17_frame(
        pl.DataFrame(
            [
                {
                    "pull_request": 147,
                    "m4_code": True,
                    "elapsed_seconds": 100.0,
                }
            ]
        )
    )
    empty_findings = pl.DataFrame(
        [],
        schema={
            "pull_request": pl.Int64,
            "source_file": pl.String,
            "row_index": pl.Int64,
            "id": pl.String,
            "group_id": pl.String,
            "reviewer": pl.String,
            "stage": pl.String,
            "verdict": pl.String,
            "verdict_by": pl.String,
            "is_real": pl.Boolean,
        },
    )
    assert (
        _m4_reference_cohorts(empty_pulls, empty_pulls, {}, empty_findings)[
            "published_17_code_prs"
        ]["coderabbit_exclusive_bugs"]
        is None
    )


def _valid_pull_row() -> dict:
    return json.loads((REPO / PULLS_REL).read_text(encoding="utf-8").splitlines()[0])


@pytest.mark.parametrize(
    ("bad_line", "pattern"),
    [
        ("[]", "not an object"),
        ("{}", "no pull_request"),
        (json.dumps({**_valid_pull_row(), "pull_request": "bad"}), "invalid pull_request"),
        (json.dumps({**_valid_pull_row(), "merge_commit": []}), "invalid merge_commit"),
        (json.dumps({**_valid_pull_row(), "merge_commit": "bad"}), "invalid merge_commit"),
        ('{"pull_request": NaN}', "nonstandard JSON constant"),
        (json.dumps({**_valid_pull_row(), "pull_request": 2**63}), "invalid pull_request"),
    ],
    ids=["non-object", "missing-field", "wrong-type", "merge-type", "merge-sha", "nan-constant", "huge-int"],
)
def test_build_report_refuses_bad_pull_json_records(
    tmp_path: Path, bad_line: str, pattern: str
) -> None:
    root = _copy_frozen(tmp_path)
    lines = (root / PULLS_REL).read_text(encoding="utf-8").splitlines()
    lines[0] = bad_line
    _refreeze_file(root, PULLS_REL, ("\n".join(lines) + "\n").encode("utf-8"))

    with pytest.raises(ReviewReportError, match=pattern):
        build_report(root)


def test_build_report_refuses_bad_pull_records(tmp_path: Path) -> None:
    root = _copy_frozen(tmp_path)
    lines = (root / PULLS_REL).read_text(encoding="utf-8").splitlines()
    first = json.loads(lines[0])
    first["merged_at"] = "2020-01-01T00:00:00Z"
    lines[0] = json.dumps(first)
    _refreeze_file(root, PULLS_REL, ("\n".join(lines) + "\n").encode("utf-8"))

    with pytest.raises(ReviewReportError, match="merged before it was created"):
        build_report(root)

    root2 = _copy_frozen(tmp_path / "dup")
    lines2 = (root2 / PULLS_REL).read_text(encoding="utf-8").splitlines()
    lines2.append(lines2[0])
    _refreeze_file(root2, PULLS_REL, ("\n".join(lines2) + "\n").encode("utf-8"))

    with pytest.raises(ReviewReportError, match="listed twice"):
        build_report(root2)


def test_build_report_computes_findings_conflicts_and_m4_retro_targets(tmp_path: Path) -> None:
    root = _copy_frozen(tmp_path)
    report = build_report(root)
    by_ms = {row["milestone"]: row for row in report["milestones"]}

    for ms in (1, 2, 3):
        findings = by_ms[ms]["findings"]
        assert findings["coverage"] == "unavailable"
        assert findings["rows"] is None
        assert findings["groups"] is None
        assert findings["distinct_historical_real_findings"] is None
        assert findings["distinct_confirmed_defects"] is None
        assert findings["completeness"]["rate"] is None
        assert findings["by_review"] == []

    m4_findings = by_ms[4]["findings"]
    assert m4_findings["coverage"] == "complete"
    assert m4_findings["observed_files"] == 28
    assert m4_findings["extra_exempt_observed_prs"] == [196]
    assert m4_findings["missing_record_prs"] == []
    assert m4_findings["empty_record_prs"] == []
    assert m4_findings["distinct_historical_real_findings"] == 344
    assert m4_findings["distinct_confirmed_defects"] == 1
    assert m4_findings["conflicting_groups"] == [
        "pr147-7",
        "pr147-37",
        "pr157-21",
        "pr166-6",
        "pr174-1",
        "pr177-34",
    ]

    retro = report["m4_reference_cohorts"]["retro_27_ledgers"]
    assert retro["files"] == 27
    assert retro["rows"] == 687
    assert retro["groups"] == 598
    assert retro["distinct_historical_real_findings"] == 330
    assert retro["historical_buckets"] == {
        "real_code_bug": 159,
        "real_doc_error": 136,
        "real_test_gap": 35,
    }
    assert retro["shared_real_groups"] == 30
    assert retro["raw_real_rows"] == {"total": 397, "agent": 396, "owner": 1}
    assert retro["distinct_confirmed_defects"] == 1
    assert retro["conflicting_groups"] == [
        "pr147-7",
        "pr147-37",
        "pr157-21",
        "pr166-6",
        "pr174-1",
        "pr177-34",
    ]
    retro_revs = {row["reviewer"]: row for row in retro["by_review"]}
    assert retro_revs["coderabbit"]["unique_real"] == 65
    assert retro_revs["coderabbit"]["unique_buckets"]["real_code_bug"] == 50
    assert report["m4_reference_cohorts"]["published_17_code_prs"]["coderabbit_exclusive_bugs"] == 50

    m5_findings = by_ms[5]["findings"]
    assert m5_findings["coverage"] == "partial"
    assert m5_findings["observed_files"] == 24
    assert m5_findings["missing_record_prs"] == [334, 337]
    assert m5_findings["empty_record_prs"] == [202]
    assert m5_findings["completeness"] == {"numerator": 24, "denominator": 26, "rate": 24 / 26}
    assert m5_findings["distinct_historical_real_findings"] == 246
    assert m5_findings["distinct_confirmed_defects"] == 0
    assert m5_findings["shared_real_groups"] == 18
    assert m5_findings["conflicting_groups"] == []
    m5_revs = {row["reviewer"]: row for row in m5_findings["by_review"]}
    assert m5_revs["mattpocock-skills:code-review"]["distinct_real"] == 103
    assert m5_revs["mattpocock-skills:code-review"]["unique_real"] == 99
    assert m5_revs["failure-path-check"]["distinct_real"] == 57
    assert m5_revs["failure-path-check"]["unique_real"] == 44
    assert m5_revs["ponytail-review"]["distinct_real"] == 55
    assert m5_revs["ponytail-review"]["unique_real"] == 41
    assert m5_revs["antigravity"]["distinct_real"] == 27
    assert m5_revs["antigravity"]["unique_real"] == 25
    assert m5_revs["claude"]["distinct_real"] == 4
    assert m5_revs["codex"]["distinct_real"] == 2
    assert m5_revs["codex"]["unique_real"] == 1


def test_build_report_distinguishes_empty_finding_file_from_missing_record(
    tmp_path: Path,
) -> None:
    empty_root = _copy_frozen(tmp_path / "empty")
    _refreeze_file(empty_root, "docs/reviews/m5/pr-313.jsonl", b"")
    empty_m5 = next(r for r in build_report(empty_root)["milestones"] if r["milestone"] == 5)
    assert 313 in empty_m5["findings"]["empty_record_prs"]
    assert 313 not in empty_m5["findings"]["missing_record_prs"]
    assert empty_m5["findings"]["completeness"]["numerator"] == 24
    assert empty_m5["findings"]["completeness"]["denominator"] == 26

    missing_root = _copy_frozen(tmp_path / "missing")
    (missing_root / "docs/reviews/m5/pr-313.jsonl").unlink()
    manifest_path = missing_root / MANIFEST_REL
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["files"] = [
        item for item in manifest["files"] if item["path"] != "docs/reviews/m5/pr-313.jsonl"
    ]
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    missing_m5 = next(r for r in build_report(missing_root)["milestones"] if r["milestone"] == 5)
    assert 313 not in missing_m5["findings"]["empty_record_prs"]
    assert 313 in missing_m5["findings"]["missing_record_prs"]
    assert missing_m5["findings"]["completeness"]["numerator"] == 23
    assert missing_m5["findings"]["completeness"]["denominator"] == 26


def test_build_report_refuses_bad_finding_records_and_scales_same_as(tmp_path: Path) -> None:
    rel = "docs/reviews/m5/pr-313.jsonl"
    for idx, (mutator, pattern) in enumerate(
        [
            (lambda rows: rows.__setitem__(0, "[]"), "not an object"),
            (lambda rows: rows.__setitem__(0, "{}"), "no id"),
            (lambda rows: rows.__setitem__(0, '{"id": NaN}'), "nonstandard JSON constant"),
            (lambda rows: rows.__setitem__(0, json.dumps({**json.loads(rows[0]), "verdict": 123})), "invalid verdict"),
            (
                lambda rows: rows.__setitem__(0, json.dumps({**json.loads(rows[0]), "reviewer": "bad|rev"})),
                "invalid reviewer",
            ),
            (
                lambda rows: rows.__setitem__(0, json.dumps({**json.loads(rows[0]), "same_as": json.loads(rows[0])["id"]})),
                "same_as cycle",
            ),
            (lambda rows: rows.append(rows[0]), "duplicate finding id"),
        ]
    ):
        root = _copy_frozen(tmp_path / f"f_{idx}")
        lines = (root / rel).read_text(encoding="utf-8").splitlines()
        mutator(lines)
        _refreeze_file(root, rel, ("\n".join(lines) + "\n").encode("utf-8"))
        with pytest.raises(ReviewReportError, match=pattern):
            build_report(root)

    # Unicode digit PR filename rejected cleanly (no raw ValueError traceback).
    uni_root = _copy_frozen(tmp_path / "unicode_pr")
    _refreeze_file(uni_root, "docs/reviews/m4/pr-\u00b2.jsonl", b"")
    with pytest.raises(ReviewReportError, match="unrecognized record filename"):
        build_report(uni_root)

    # Large same_as chain resolves in linear time and collapses into exactly 1 group.
    base_root = _copy_frozen(tmp_path / "chain_base")
    _refreeze_file(base_root, rel, b"")
    base_m5 = next(r for r in build_report(base_root)["milestones"] if r["milestone"] == 5)["findings"]

    chain_root = _copy_frozen(tmp_path / "chain")
    chain_rows = [
        {
            "id": f"pr313-{i}",
            "reviewer": "codex",
            "stage": "post-pr",
            "severity": "minor",
            "verdict": "real code bug",
            "verdict_by": "agent",
            "resolution": "fixed",
            "same_as": None if i == 0 else f"pr313-{i - 1}",
        }
        for i in range(4000)
    ]
    _refreeze_file(
        chain_root,
        rel,
        ("\n".join(json.dumps(r) for r in reversed(chain_rows)) + "\n").encode("utf-8"),
    )
    start = time.monotonic()
    chain_report = build_report(chain_root)
    elapsed = time.monotonic() - start
    assert elapsed < 5.0
    m5 = next(r for r in chain_report["milestones"] if r["milestone"] == 5)["findings"]
    assert m5["coverage"] == "partial"
    assert m5["rows"] == base_m5["rows"] + 4000
    assert m5["groups"] == base_m5["groups"] + 1
    assert m5["distinct_historical_real_findings"] == base_m5["distinct_historical_real_findings"] + 1

    # Missing same_as target and 2-node cycle rejected cleanly.
    miss_root = _copy_frozen(tmp_path / "miss_target")
    lines_m = (miss_root / rel).read_text(encoding="utf-8").splitlines()
    r0 = json.loads(lines_m[0])
    r0["same_as"] = "does-not-exist"
    lines_m[0] = json.dumps(r0)
    _refreeze_file(miss_root, rel, ("\n".join(lines_m) + "\n").encode("utf-8"))
    with pytest.raises(ReviewReportError, match="not found"):
        build_report(miss_root)

    cyc_root = _copy_frozen(tmp_path / "two_cycle")
    lines_c = (cyc_root / rel).read_text(encoding="utf-8").splitlines()
    a, b = json.loads(lines_c[0]), json.loads(lines_c[1])
    a["same_as"], b["same_as"] = b["id"], a["id"]
    lines_c[0], lines_c[1] = json.dumps(a), json.dumps(b)
    _refreeze_file(cyc_root, rel, ("\n".join(lines_c) + "\n").encode("utf-8"))
    with pytest.raises(ReviewReportError, match="same_as cycle"):
        build_report(cyc_root)

    # Very long digit suffix in group ID must not crash _group_sort_key with ValueError.
    big_root = _copy_frozen(tmp_path / "big_gid")
    long_id = "pr313-" + "9" * 5000
    big_rows = [
        {
            "id": long_id,
            "reviewer": "codex",
            "stage": "post-pr",
            "severity": "minor",
            "verdict": "real code bug",
            "verdict_by": "agent",
            "resolution": "fixed",
            "same_as": None,
        },
        {
            "id": "pr313-conflict",
            "reviewer": "claude",
            "stage": "post-pr",
            "severity": "minor",
            "verdict": "nit",
            "verdict_by": "agent",
            "resolution": "answered",
            "same_as": long_id,
        },
    ]
    _refreeze_file(
        big_root, rel, ("\n".join(json.dumps(r) for r in big_rows) + "\n").encode("utf-8")
    )
    big_m5 = next(r for r in build_report(big_root)["milestones"] if r["milestone"] == 5)["findings"]
    assert long_id in big_m5["conflicting_groups"]


def test_build_report_reduces_m5_attempts_and_marks_m1_to_m4_unavailable(tmp_path: Path) -> None:
    root = _copy_frozen(tmp_path)
    report = build_report(root)
    by_ms = {row["milestone"]: row for row in report["milestones"]}

    for ms in (1, 2, 3, 4):
        attempts = by_ms[ms]["attempts"]
        assert attempts["coverage"] == "unavailable"
        assert attempts["started"] is None
        assert attempts["completed"] is None
        assert attempts["timed_out"] is None
        assert attempts["made_stale"] is None
        assert attempts["unattributed_reviewer_attempts"] is None
        assert attempts["completeness"]["rate"] is None

    att = by_ms[5]["attempts"]
    assert att["coverage"] == "partial"
    assert att["observed_files"] == 12
    assert att["extra_exempt_observed_prs"] == [324]
    assert att["missing_record_prs"] == [350]
    assert att["empty_record_prs"] == []
    assert att["completeness"] == {"numerator": 11, "denominator": 12, "rate": 11 / 12}
    assert att["started"] == 33
    assert att["retries"] == 3
    assert att["completed"] == 28
    assert att["completed_on_final_head"] == 24
    assert att["timed_out"] == 4
    assert att["made_stale"] == 5
    assert att["made_stale_superseded"] == 1
    assert att["made_stale_invalidated_after_completion"] == 4
    assert att["assignments_total"] == 30
    assert att["assignments_final_head"] == 24
    assert att["unattributed_reviewer_attempts"] == 0
    assert att["other_statuses"] == {
        "pending": 0,
        "failed": 0,
        "quota_exhausted": 0,
        "unavailable": 0,
        "ambiguous": 0,
    }
    assert att["final_head_completion_rate"] == {"numerator": 24, "denominator": 24, "rate": 1.0}
    assert att["attempt_completion_rate"] == {"numerator": 28, "denominator": 33, "rate": 28 / 33}
    assert att["timeout_rate"] == {"numerator": 4, "denominator": 33, "rate": 4 / 33}
    assert att["stale_rate"] == {"numerator": 5, "denominator": 33, "rate": 5 / 33}
    att_revs = {row["reviewer"]: row for row in att["by_reviewer"]}
    assert [row["reviewer"] for row in att["by_reviewer"]] == ["antigravity", "claude", "codex"]
    assert att_revs["antigravity"]["started"] == 16
    assert att_revs["antigravity"]["timed_out"] == 4
    assert att_revs["claude"]["started"] == 4
    assert att_revs["codex"]["started"] == 13
    assert att_revs["codex"]["made_stale_superseded"] == 1


@pytest.mark.parametrize(
    "matches_merge, credited, assignments, rate, displayed",
    [
        pytest.param(True, 1, 2, 0.5, "1/2 (0.5000)", id="merged-head"),
        pytest.param(False, 0, 1, 0.0, "0/1 (0.0000)", id="older-head"),
    ],
)
def test_revision_credit_for_late_completion_after_timeout(
    tmp_path: Path, matches_merge: bool, credited: int, assignments: int, rate: float, displayed: str
) -> None:
    root = _copy_frozen(tmp_path)
    # Isolate one reviewer's attempts on #310. Only the late attempt's revision varies.
    rel = "docs/reviews/m5/pr-310.attempts.jsonl"
    for path in (root / "docs/reviews/m5").glob("*.attempts.jsonl"):
        if path != root / rel:
            _refreeze_file(root, str(path.relative_to(root)), b"")
    rows = [json.loads(line) for line in (root / rel).read_text().splitlines()]
    start, late, merged, timeout = [r for r in rows if r["reviewer"] == "codex"]
    timeout["status"] = "timed_out"
    late["captured_at"] = "2026-12-27T03:26:00Z"
    if matches_merge:
        start["head_sha"] = late["head_sha"] = merged["head_sha"]
    events = [start, merged, timeout, late]
    _refreeze_file(root, rel, "".join(json.dumps(r) + "\n" for r in events).encode())

    report = build_report(root)
    attempts = next(m["attempts"] for m in report["milestones"] if m["milestone"] == 5)
    assert attempts["completed"] == attempts["timed_out"] == 1
    assert attempts["completed_on_final_head"] == credited
    assert attempts["final_head_completion_rate"] == {
        "numerator": credited, "denominator": assignments, "rate": rate,
    }
    stale = report["trace"]["m5_attempts_made_stale"]["items"]
    if matches_merge:
        assert stale == []
    else:
        [item] = stale
        assert item["attempt_id"] == late["attempt_id"]
        assert item["final_head_sha"] == merged["head_sha"]
        assert item["stale_kind"] == "invalidated_after_completion"

    out = tmp_path / "out"
    assert main([str(root), "--out-dir", str(out)]) == 0
    saved = json.loads((out / "report.json").read_text())
    assert next(m["attempts"] for m in saved["milestones"] if m["milestone"] == 5) == attempts
    markdown = (out / "report.md").read_text()
    section = markdown.partition("## Milestone Attempts & Rates\n")[2].partition("\n## ")[0]
    header, _, *rows = section.strip().splitlines()
    [m5] = [line for line in rows if line.startswith("| M5 |")]
    cells = dict(zip(header.split(" | "), m5.split(" | "), strict=True))
    assert cells["Final-head rate"] == displayed
    assert cells["Attempt rate"] == "1/2 (0.5000)"


def test_cli_marks_unverified_merge_head_unknown(tmp_path: Path, capsys) -> None:
    root = _copy_frozen(tmp_path)
    pulls = [json.loads(line) for line in (root / PULLS_REL).read_text().splitlines()]
    # A known PR number with a different merge cannot reuse the pinned head.
    next(p for p in pulls if p["pull_request"] == 310)["merge_commit"] = "a" * 40
    _refreeze_file(root, PULLS_REL, "".join(json.dumps(p) + "\n" for p in pulls).encode())

    out = tmp_path / "out"
    assert main([str(root), "--out-dir", str(out)]) == 0
    report = json.loads((out / "report.json").read_text())
    attempts = next(m["attempts"] for m in report["milestones"] if m["milestone"] == 5)
    assert attempts["completed"] == 28
    assert attempts["final_head_completion_rate"] == {
        "numerator": None, "denominator": None, "rate": None,
    }
    assert attempts["made_stale_invalidated_after_completion"] is None
    assert attempts["stale_rate"]["rate"] is None
    stale = report["trace"]["m5_attempts_made_stale"]
    assert stale["count"] is None
    assert len(stale["items"]) == 3
    assert "m5_attempts_made_stale: count=null" in (out / "report.md").read_text()
    later = next(c for c in report["cohorts"] if c["cohort_id"] == "m5_later_eligible")
    assert later["attempts"]["final_head_completion_rate"]["rate"] == 1.0
    warning = "unknown merge head for PR 310"
    assert warning in capsys.readouterr().err
    assert warning in (out / "report.md").read_text()
    assert main([str(root), "--out-dir", str(out), "--check"]) == 0


def test_build_report_distinguishes_retry_empty_attempt_file_and_missing_attempt_file(
    tmp_path: Path,
) -> None:
    retry_root = _copy_frozen(tmp_path / "retry")
    rel = "docs/reviews/m5/pr-313.attempts.jsonl"
    rows = [json.loads(line) for line in (retry_root / rel).read_text(encoding="utf-8").splitlines()]
    base = next(r for r in rows if r["status"] == "completed" and r["reviewer"] == "codex")
    retry_event = _make_attempt_event(
        base=base,
        attempt_number=2,
        retry_of=base["attempt_id"],
        captured_at="2026-12-27T04:00:00Z",
        started_at="2026-12-27T03:59:00Z",
        ended_at="2026-12-27T04:00:00Z",
        status="completed",
    )
    rows.append(retry_event)
    _refreeze_file(retry_root, rel, ("\n".join(json.dumps(r) for r in rows) + "\n").encode("utf-8"))
    retry_att = next(r for r in build_report(retry_root)["milestones"] if r["milestone"] == 5)[
        "attempts"
    ]
    assert retry_att["started"] == 34
    assert retry_att["retries"] == 4
    assert retry_att["assignments_total"] == 30
    assert retry_att["assignments_final_head"] == 24
    assert retry_att["final_head_completion_rate"] == {"numerator": 24, "denominator": 24, "rate": 1.0}

    empty_root = _copy_frozen(tmp_path / "empty")
    _refreeze_file(empty_root, rel, b"")
    empty_att = next(r for r in build_report(empty_root)["milestones"] if r["milestone"] == 5)[
        "attempts"
    ]
    assert 313 in empty_att["empty_record_prs"]
    assert 313 not in empty_att["missing_record_prs"]
    assert empty_att["completeness"] == {"numerator": 11, "denominator": 12, "rate": 11 / 12}
    assert empty_att["started"] == 31

    missing_root = _copy_frozen(tmp_path / "missing")
    (missing_root / rel).unlink()
    manifest_path = missing_root / MANIFEST_REL
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["files"] = [item for item in manifest["files"] if item["path"] != rel]
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    missing_att = next(r for r in build_report(missing_root)["milestones"] if r["milestone"] == 5)[
        "attempts"
    ]
    assert 313 not in missing_att["empty_record_prs"]
    assert 313 in missing_att["missing_record_prs"]
    assert missing_att["completeness"] == {"numerator": 10, "denominator": 12, "rate": 10 / 12}
    assert missing_att["started"] == 31


def test_build_report_returns_null_rates_for_empty_only_attempts_and_rejects_bad_attempts(
    tmp_path: Path,
) -> None:
    empty_all = _copy_frozen(tmp_path / "empty_all")
    manifest = json.loads((empty_all / MANIFEST_REL).read_text(encoding="utf-8"))
    for item in list(manifest["files"]):
        if item["path"].endswith(".attempts.jsonl"):
            _refreeze_file(empty_all, item["path"], b"")
    att = next(r for r in build_report(empty_all)["milestones"] if r["milestone"] == 5)["attempts"]
    assert att["started"] == 0
    assert att["timeout_rate"]["rate"] is None
    assert att["stale_rate"]["rate"] is None
    assert att["attempt_completion_rate"]["rate"] is None
    assert att["final_head_completion_rate"]["rate"] is None

    rel = "docs/reviews/m5/pr-313.attempts.jsonl"
    raw_lines = (REPO / rel).read_text(encoding="utf-8").splitlines()
    base = json.loads(raw_lines[0])
    bad_cases = [
        ("[]", "not an object"),
        ("{}", "no schema_version"),
        ('{"event_id": NaN}', "nonstandard JSON constant"),
        (json.dumps(_make_attempt_event(base=base, pull_request=2**63)), "invalid pull_request"),
        (json.dumps(_make_attempt_event(base=base, head_sha=None)), "invalid head_sha"),
        (json.dumps(_make_attempt_event(base=base, provenance="bad")), "invalid provenance"),
        (
            json.dumps(
                _make_attempt_event(
                    base=base,
                    attempt_number=3,
                    retry_of=base["attempt_id"],
                )
            ),
            "invalid retry_of target",
        ),
    ]
    for idx, (extra_line, pattern) in enumerate(bad_cases):
        bad = _copy_frozen(tmp_path / f"bad_att_{idx}")
        lines = [*raw_lines, extra_line]
        _refreeze_file(bad, rel, ("\n".join(lines) + "\n").encode("utf-8"))
        with pytest.raises(ReviewReportError, match=pattern):
            build_report(bad)

    # Repeated event_id in same file
    dup_root = _copy_frozen(tmp_path / "dup_eid")
    _refreeze_file(dup_root, rel, ("\n".join([*raw_lines, raw_lines[0]]) + "\n").encode("utf-8"))
    with pytest.raises(ReviewReportError, match="repeated event_id"):
        build_report(dup_root)

    # Cross-file duplicate attempt_id rejected
    xdup = _copy_frozen(tmp_path / "xdup")
    rel_314 = "docs/reviews/m5/pr-314.attempts.jsonl"
    rows_314 = [json.loads(line) for line in (xdup / rel_314).read_text(encoding="utf-8").splitlines()]
    collision = _make_attempt_event(
        base=rows_314[0],
        event_id="99999999-9999-4999-8999-999999999999",
        attempt_id=base["attempt_id"],
        assignment_id=rows_314[0]["assignment_id"],
    )
    rows_314.append(collision)
    _refreeze_file(xdup, rel_314, ("\n".join(json.dumps(r) for r in rows_314) + "\n").encode("utf-8"))
    with pytest.raises(ReviewReportError, match="cross-file duplicate attempt_id"):
        build_report(xdup)


def test_build_report_handles_fractional_timestamps_ambiguous_head_and_null_reviewer(
    tmp_path: Path,
) -> None:
    root = _copy_frozen(tmp_path)
    rel = "docs/reviews/m5/pr-313.attempts.jsonl"
    rows = [json.loads(line) for line in (root / rel).read_text(encoding="utf-8").splitlines()]
    base = next(r for r in rows if r["status"] == "completed" and r["reviewer"] == "codex")

    # Fractional second AFTER whole second in the same second must win (not lexicographic 'Z' > '.').
    whole_event = _make_attempt_event(
        base=base,
        event_id="33333333-3333-4333-8333-333333333333",
        attempt_id=base["attempt_id"],
        captured_at="2026-12-27T04:00:00Z",
        status="completed",
    )
    frac_event = _make_attempt_event(
        base=base,
        event_id="44444444-4444-4444-8444-444444444444",
        attempt_id=base["attempt_id"],
        captured_at="2026-12-27T04:00:00.500Z",
        status="superseded",
    )
    # Late ambiguous receipt with null head_sha must NOT wipe out final_head_sha.
    ambig_event = _make_attempt_event(
        base=base,
        event_id="55555555-5555-4555-8555-555555555555",
        attempt_id="66666666-6666-4666-8666-666666666666",
        assignment_id="77777777-7777-4777-8777-777777777777",
        attempt_number=None,
        retry_of=None,
        head_sha=None,
        captured_at="2026-12-27T05:00:00Z",
        status="ambiguous",
        provenance={
            **base["provenance"],
            "head_sha": {"assurance": "disputed", "declared": base["head_sha"], "method": "github_api", "reference": "pull_request_review/1", "verified_at": "2026-12-27T05:00:00Z"},
        },
    )
    # Disputed superseded attempt with reviewer=None renders as null, never "None".
    null_rev_event = _make_attempt_event(
        base=base,
        event_id="88888888-8888-4888-8888-888888888888",
        attempt_id="aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
        assignment_id="bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
        attempt_number=1,
        retry_of=None,
        reviewer=None,
        captured_at="2026-12-27T04:30:00Z",
        status="superseded",
        provenance={
            **base["provenance"],
            "reviewer": {"assurance": "disputed", "declared": "codex", "method": "github_api", "reference": "pull_request_review/1", "verified_at": "2026-12-27T04:30:00Z"},
        },
    )
    rows.extend([frac_event, whole_event, ambig_event, null_rev_event])
    _refreeze_file(root, rel, ("\n".join(json.dumps(r) for r in rows) + "\n").encode("utf-8"))

    report = build_report(root)
    att = next(r for r in report["milestones"] if r["milestone"] == 5)["attempts"]
    assert att["made_stale_superseded"] == 3
    assert att["completed"] == 27
    # 24 original final-head assignments + 1 new disputed assignment on the final head.
    assert att["assignments_final_head"] == 25
    assert att["completed_on_final_head"] == 23
    assert att["other_statuses"]["ambiguous"] == 1
    assert att["unattributed_reviewer_attempts"] == 1

    md_text = render_markdown(report)
    assert "| 313 | null | aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa | superseded |" in md_text
    assert "| None |" not in md_text
    assert verify_report_agreement(json.dumps(report, indent=2, sort_keys=True) + "\n", md_text) == []


def test_build_report_separates_seven_policies_cohorts_and_confirmed_defects(
    tmp_path: Path,
) -> None:
    root = _copy_frozen(tmp_path)
    report = build_report(root)

    policies = {row["policy_id"]: row for row in report["policies"]}
    expected_counts = {
        "m1_pre_coderabbit": 2,
        "m1_coderabbit": 8,
        "m2_m3_coderabbit_cubic": 33,
        "m4_coderabbit_only": 6,
        "m4_coderabbit_codex": 25,
        "m5_pre_bootstrap": 11,
        "m5_two_reviewers": 27,
    }
    assert list(policies.keys()) == list(expected_counts.keys())
    assert {pid: policies[pid]["merged_prs"] for pid in expected_counts} == expected_counts
    assert sum(row["merged_prs"] for row in report["policies"]) == 112

    m4_only = policies["m4_coderabbit_only"]
    assert m4_only["distinct_confirmed_defects"]["all_stages"] == 0
    assert m4_only["distinct_historical_real_findings"]["all_stages"] == 28
    # Excludes pr142-2 (mixed self-review + post-pr).
    assert m4_only["distinct_historical_real_findings"]["post_pr_only"] == 13

    m4_codex = policies["m4_coderabbit_codex"]
    assert m4_codex["shared_defects_counted_once"] is True
    assert m4_codex["distinct_confirmed_defects"]["all_stages"] == 1
    assert m4_codex["distinct_confirmed_defects"]["post_pr_only"] == 1
    assert m4_codex["distinct_confirmed_defects"]["buckets"] == {
        "real_code_bug": 1,
        "real_doc_error": 0,
        "real_test_gap": 0,
    }
    assert m4_codex["distinct_confirmed_defects"]["post_pr_buckets"] == {
        "real_code_bug": 1,
        "real_doc_error": 0,
        "real_test_gap": 0,
    }
    assert m4_codex["distinct_historical_real_findings"]["all_stages"] == 316
    # Excludes pr155-1 (mixed self-review + post-pr).
    assert m4_codex["distinct_historical_real_findings"]["post_pr_only"] == 80
    assert m4_codex["distinct_historical_real_findings"]["agent_assessed_groups"] == 315
    assert m4_codex["distinct_historical_real_findings"]["owner_confirmed_groups"] == 1
    assert m4_codex["distinct_historical_real_findings"]["owner_disputed_or_overruled_groups"] == 0
    assert len(m4_codex["distinct_historical_real_findings"]["conflicting_groups"]) == 6

    assert policies["m5_pre_bootstrap"]["distinct_confirmed_defects"]["all_stages"] == 0
    assert 202 in policies["m5_pre_bootstrap"]["findings"]["empty_record_prs"]
    assert policies["m5_two_reviewers"]["distinct_confirmed_defects"]["all_stages"] == 0
    assert policies["m5_two_reviewers"]["distinct_confirmed_defects"]["post_pr_only"] == 0
    # Excludes pr316-17 (mixed self-review + post-pr).
    assert policies["m5_two_reviewers"]["distinct_historical_real_findings"]["post_pr_only"] == 3

    cohorts = {row["cohort_id"]: row for row in report["cohorts"]}
    assert cohorts["m5_production_sample"]["pull_requests"] == [307, 308, 313, 310, 314]
    assert cohorts["m5_later_eligible"]["pull_requests"] == [316, 328, 330, 331, 339]
    assert cohorts["m5_other_reviewed"]["pull_requests"] == [324, 335]
    for cid in ("m5_production_sample", "m5_later_eligible", "m5_other_reviewed"):
        assert cohorts[cid]["policy_id"] == "m5_two_reviewers"
        assert cohorts[cid]["shared_defects_counted_once"] is True
        assert cohorts[cid]["distinct_confirmed_defects"]["all_stages"] == 0

    pending = {row["cohort_id"]: row for row in report["pending_cohorts"]}
    assert set(pending.keys()) == {
        "m6_one_reviewer_adr_0007",
        "m6_diff_cover_pilot_341",
    }
    for row in pending.values():
        assert row["status"] == "pending"
        assert row["coverage"] == "unavailable"
        assert row["distinct_confirmed_defects"] is None
        assert row["distinct_historical_real_findings"] is None


def test_build_report_owner_accounting_trace_isolation_and_m6_policy(tmp_path: Path) -> None:
    root = _copy_frozen(tmp_path)
    rel = "docs/reviews/m5/pr-313.jsonl"
    rows = [json.loads(line) for line in (root / rel).read_text(encoding="utf-8").splitlines()]
    # Disputed owner group (real + design note) on rows[0]/rows[1]
    rows[0]["verdict"] = "real code bug"
    rows[0]["verdict_by"] = "owner"
    rows[1]["same_as"] = rows[0]["id"]
    rows[1]["verdict"] = "design note or accepted risk"
    rows[1]["verdict_by"] = "owner"
    # Confirmed owner group in M5 must NOT leak into trace.m4_owner_confirmed_defects.
    rows[2]["verdict"] = "real code bug"
    rows[2]["verdict_by"] = "owner"
    _refreeze_file(root, rel, ("\n".join(json.dumps(r) for r in rows) + "\n").encode("utf-8"))

    # Add finding file for unmerged PR #148 (must not leak into milestones/traces).
    _refreeze_file(
        root,
        "docs/reviews/m4/pr-148.jsonl",
        (
            json.dumps(
                {
                    "id": "pr148-1",
                    "reviewer": "codex",
                    "stage": "post-pr",
                    "severity": "major",
                    "verdict": "real code bug",
                    "verdict_by": "owner",
                    "resolution": "open",
                    "same_as": None,
                }
            )
            + "\n"
        ).encode("utf-8"),
    )

    # Add synthetic M6 milestone and PR to prove forward policy and cohort isolation.
    manifest_path = root / MANIFEST_REL
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["milestones"].append({"milestone": 6, "closed_at": "2026-12-30T00:00:00Z"})
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    pulls_lines = (root / PULLS_REL).read_text(encoding="utf-8").splitlines()
    m6_pr = {
        "pull_request": 400,
        "title": "feat(m6): synthetic forward PR",
        "bot": False,
        "base": "main",
        "created_at": "2026-12-28T00:00:00Z",
        "closed_at": "2026-12-28T00:30:00Z",
        "merged_at": "2026-12-28T00:30:00Z",
        "updated_at": "2026-12-28T00:30:00Z",
        "merge_commit": "0" * 40,
        "milestones": [{"at": "2026-12-28T00:00:00Z", "milestone": 6}],
        "issues": [],
        "named_in": None,
        "carried_from": None,
        "decision": None,
        "files": ["analytics/src/analytics/review_report.py"],
    }
    pulls_lines.append(json.dumps(m6_pr))
    _refreeze_file(root, PULLS_REL, ("\n".join(pulls_lines) + "\n").encode("utf-8"))

    report = build_report(root)
    policies = {row["policy_id"]: row for row in report["policies"]}
    m5_two = policies["m5_two_reviewers"]
    assert m5_two["merged_prs"] == 27
    assert m5_two["distinct_confirmed_defects"]["all_stages"] == 1
    assert rows[0]["id"] in m5_two["findings"]["disputed_owner_groups"]
    hist = m5_two["distinct_historical_real_findings"]
    assert hist["agent_assessed_groups"] + hist["owner_confirmed_groups"] + hist[
        "owner_disputed_or_overruled_groups"
    ] == hist["all_stages"]
    assert hist["owner_disputed_or_overruled_groups"] >= 1
    assert policies["m6_one_reviewer"]["merged_prs"] == 1
    cohorts = {row["cohort_id"]: row for row in report["cohorts"]}
    for cid in ("m5_production_sample", "m5_later_eligible", "m5_other_reviewed"):
        assert 400 not in cohorts[cid]["pull_requests"]
    # Neither M5 PR 313 nor unmerged PR 148 leaked into M4 confirmed trace.
    assert [item["group_id"] for item in report["trace"]["m4_owner_confirmed_defects"]["items"]] == [
        "pr147-37"
    ]


def test_build_report_never_collects_or_emits_owner_time_fields(tmp_path: Path) -> None:
    report = build_report(_copy_frozen(tmp_path))
    forbidden = {
        "owner_time",
        "owner_minutes",
        "owner_seconds",
        "owner_hours",
        "owner_effort",
        "owner_duration",
        "human_time",
    }

    def walk(node: object) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                assert key.lower() not in forbidden, f"forbidden owner-time key: {key}"
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(report)


def test_build_report_includes_worked_source_record_traces(tmp_path: Path) -> None:
    report = build_report(_copy_frozen(tmp_path))
    trace = report["trace"]

    stale = trace["m5_attempts_made_stale"]
    assert stale["count"] == 5
    assert len(stale["items"]) == 5
    assert sum(1 for item in stale["items"] if item["stale_kind"] == "superseded") == 1
    assert (
        sum(1 for item in stale["items"] if item["stale_kind"] == "invalidated_after_completion")
        == 4
    )
    for item in stale["items"]:
        assert set(item.keys()) >= {
            "pull_request",
            "source_file",
            "attempt_id",
            "reviewer",
            "head_sha",
            "final_head_sha",
            "stale_kind",
        }

    confirmed = trace["m4_owner_confirmed_defects"]
    assert confirmed["count"] == 1
    first = confirmed["items"][0]
    assert first["group_id"] == "pr147-37"
    assert first["source_file"] == "docs/reviews/m4/pr-147.jsonl"
    assert first["owner_rows"] == ["pr147-44"]
    assert first["reviewers"] == ["coderabbit", "codex"]
    assert {"pr147-37", "pr147-44", "pr147-52"} <= set(first["contributing_rows"])

    med17 = trace["m4_published_17_code_median"]
    assert med17["count"] == 17
    assert med17["median_seconds"] == pytest.approx(5998.0, abs=1e-6)
    assert med17["median_pr"] == 166
    assert med17["source_file"] == PULLS_REL
    assert med17["sorted_prs"][8] == {"pull_request": 166, "elapsed_seconds": 5998.0}


def test_render_markdown_and_verify_report_agreement_detect_every_drift(tmp_path: Path) -> None:
    report = build_report(_copy_frozen(tmp_path))
    json_text = json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n"
    md_text = render_markdown(report)

    assert verify_report_agreement(json_text, md_text) == []

    mutations = [
        lambda s: s.replace("| M1 | 10 | 0 |", "| M1 | 11 | 0 |", 1),
        lambda s: s.replace("24/26 (0.9231)", "23/26 (0.9231)", 1),
        lambda s: s.replace(
            "| M1 | 10 | 0 | 3135.0 | 52.25 | 20850.7 | 347.51 | null |",
            "| M1 | 10 | 0 | 3135.0 | 52.25 | 20850.7 | 347.51 | 0 |",
            1,
        ),
        lambda s: s.replace("5998.0", "5998.5", 1),
        lambda s: "\n".join(ln for ln in s.splitlines() if not ln.startswith("| m1_pre_coderabbit |")) + "\n",
        lambda s: s.replace(
            "| m5_two_reviewers | 27 |",
            "| m5_extra | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | null | null |\n| m5_two_reviewers | 27 |",
            1,
        ),
        lambda s: s.replace(
            "| m1_pre_coderabbit | 2 |",
            "| m1_pre_coderabbit | 2 | null | null | null | null | null | null | null | null | null | null | null | 41.83 | 55.53 | null | null |\n| m1_pre_coderabbit | 2 |",
            1,
        ),
        lambda s: s.replace(
            "| M4_retro_27 | coderabbit | 68 | 65 | 3 | 50 | 13 | 2 |",
            "| M4_retro_27 | coderabbit | 68 | 65 | 3 | 51 | 13 | 2 |",
            1,
        ),
        lambda s: s.replace(
            "| M5 | antigravity | 16 | 3 | 12 | 11 | 4 | 1 | 0 | 1 |",
            "| M5 | antigravity | 16 | 3 | 12 | 11 | 5 | 1 | 0 | 1 |",
            1,
        ),
        lambda s: s.replace(
            "| M5 | 11/12 (0.9167) | 350 | none | 324 | 33 | 3 | 28 | 24 |",
            "| M5 | 11/12 (0.9167) | 350 | none | 324 | 33 | 3 | 27 | 24 |",
            1,
        ),
        lambda s: s.replace(
            "- m4_owner_confirmed_defects: count=1",
            "- m4_owner_confirmed_defects: count=1\n- m4_owner_confirmed_defects: count=2",
            1,
        ),
        lambda s: s.replace(
            "- m5_attempts_made_stale: count=5",
            "- m5_attempts_made_stale: count=4",
            1,
        ),
        lambda s: s.replace("- M5 missing attempt records: PR 350", "- M5 missing attempt records: PR 351", 1),
        lambda s: s.replace("| Field | Value |", "| Key | Value |", 1),
        lambda s: s.replace("| M1 | 10 | 0 |", "| M1 | 1_0 | 0 |", 1),
        lambda s: s.replace("| M1 | 10 | 0 |", "| M1 | \u0661\u0660 | 0 |", 1),
    ]
    for mutate in mutations:
        mutated = mutate(md_text)
        assert mutated != md_text
        assert verify_report_agreement(json_text, mutated)

    # Tampered tolerance and missing required keys return mismatches cleanly (no exception).
    bad_tol = json.loads(json_text)
    bad_tol["tolerances"]["markdown_seconds_abs"] = 1e9
    assert verify_report_agreement(json.dumps(bad_tol), md_text)
    assert verify_report_agreement(
        json.dumps({"tolerances": report["tolerances"]}),
        md_text,
    )
    assert verify_report_agreement("{bad", md_text)


def test_write_reports_publishes_atomically_and_preserves_existing_on_failure(
    tmp_path: Path,
) -> None:
    root = _copy_frozen(tmp_path)
    out_dir = tmp_path / "out"
    report = write_reports(root, out_dir)
    json_path = out_dir / "report.json"
    md_path = out_dir / "report.md"
    assert json_path.is_file()
    assert md_path.is_file()
    assert stat.S_IMODE(json_path.stat().st_mode) & 0o444 == 0o444
    assert stat.S_IMODE(md_path.stat().st_mode) & 0o444 == 0o444
    saved_json = json_path.read_text(encoding="utf-8")
    saved_md = md_path.read_text(encoding="utf-8")
    assert json.loads(saved_json) == report
    assert verify_report_agreement(saved_json, saved_md) == []

    # Corrupt frozen file: existing outputs stay untouched.
    (root / "docs/reviews/m4/pr-147.jsonl").write_text("corrupt\n", encoding="utf-8")
    with pytest.raises(ReviewReportError):
        write_reports(root, out_dir)
    assert json_path.read_text(encoding="utf-8") == saved_json
    assert md_path.read_text(encoding="utf-8") == saved_md

    # Symlinked output directory refused.
    link_dir = tmp_path / "link_out"
    link_dir.symlink_to(out_dir)
    with pytest.raises(ReviewReportError, match="symlink"):
        write_reports(_copy_frozen(tmp_path / "clean2"), link_dir)

    # Symlinked report.md must refuse BEFORE overwriting existing report.json.
    sym_md_dir = tmp_path / "sym_md"
    sym_md_dir.mkdir()
    keep_json = sym_md_dir / "report.json"
    keep_json.write_text("keep-json", encoding="utf-8")
    outside = tmp_path / "outside.md"
    outside.write_text("keep-outside", encoding="utf-8")
    (sym_md_dir / "report.md").symlink_to(outside)
    with pytest.raises(ReviewReportError, match="symlink"):
        write_reports(_copy_frozen(tmp_path / "clean3"), sym_md_dir)
    assert keep_json.read_text(encoding="utf-8") == "keep-json"
    assert outside.read_text(encoding="utf-8") == "keep-outside"


def test_cli_generates_reports_warns_handles_fifo_and_readonly_dir(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _copy_frozen(tmp_path)
    out_dir = tmp_path / "cli_out"

    done = subprocess.run(
        [sys.executable, "-m", "analytics.review_report", str(root), "--out-dir", str(out_dir)],
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    assert "WARNING:" in done.stderr
    assert "PR 334,337" in done.stderr
    assert "PR 350" in done.stderr
    assert (out_dir / "report.json").is_file()
    assert (out_dir / "report.md").is_file()

    assert main([str(root), "--out-dir", str(out_dir), "--check"]) == 0
    checked = capsys.readouterr()
    assert "WARNING:" in checked.err

    # Drift in report.md fails --check without overwriting either file.
    md_path = out_dir / "report.md"
    original_md = md_path.read_text(encoding="utf-8")
    drifted_md = original_md.replace("24/26 (0.9231)", "23/26 (0.9231)", 1)
    md_path.write_text(drifted_md, encoding="utf-8")
    assert main([str(root), "--out-dir", str(out_dir), "--check"]) == 1
    captured = capsys.readouterr()
    assert "report.md" in captured.err
    assert md_path.read_text(encoding="utf-8") == drifted_md

    # Drift in report.json fails --check without overwriting.
    md_path.write_text(original_md, encoding="utf-8")
    json_path = out_dir / "report.json"
    original_json = json_path.read_text(encoding="utf-8")
    drifted_obj = json.loads(original_json)
    drifted_obj["milestones"][4]["findings"]["completeness"]["denominator"] = 27
    drifted_json = json.dumps(drifted_obj, indent=2, sort_keys=True) + "\n"
    json_path.write_text(drifted_json, encoding="utf-8")
    assert main([str(root), "--out-dir", str(out_dir), "--check"]) == 1
    captured = capsys.readouterr()
    assert "report.json" in captured.err
    assert json_path.read_text(encoding="utf-8") == drifted_json

    # FIFO in --check is refused immediately without hanging.
    fifo_dir = tmp_path / "fifo_out"
    fifo_dir.mkdir()
    os.mkfifo(fifo_dir / "report.json")
    (fifo_dir / "report.md").write_text("", encoding="utf-8")
    fifo_done = subprocess.run(
        [sys.executable, "-m", "analytics.review_report", str(root), "--out-dir", str(fifo_dir), "--check"],
        check=False,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert fifo_done.returncode == 1
    assert "not a regular file" in fifo_done.stderr

    # Read-only / missing parent path returns 1 cleanly with no traceback.
    ro_parent = tmp_path / "ro_file"
    ro_parent.write_text("blocker", encoding="utf-8")
    ro_done = subprocess.run(
        [sys.executable, "-m", "analytics.review_report", str(root), "--out-dir", str(ro_parent / "sub")],
        check=False,
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert ro_done.returncode == 1
    assert "Traceback" not in ro_done.stderr

    # Corrupted manifest writes nothing to a new directory and prints no traceback.
    bad_out = tmp_path / "bad_out"
    (root / "docs/reviews/m4/pr-147.jsonl").unlink()
    bad_done = subprocess.run(
        [sys.executable, "-m", "analytics.review_report", str(root), "--out-dir", str(bad_out)],
        check=False,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert bad_done.returncode == 1
    assert "docs/reviews/m4/pr-147.jsonl" in bad_done.stderr
    assert "Traceback" not in bad_done.stderr
    assert not bad_out.exists()


def test_committed_reports_match_frozen_evidence_and_agree() -> None:
    report = build_report(REPO)
    expected_json = json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n"
    expected_md = render_markdown(report)
    actual_json = (REPO / "docs/evidence/m6/report.json").read_text(encoding="utf-8")
    actual_md = (REPO / "docs/evidence/m6/report.md").read_text(encoding="utf-8")

    assert verify_report_agreement(actual_json, actual_md) == []
    assert actual_json == expected_json
    assert actual_md == expected_md


def test_output_locking_parent_symlinks_umask_cleanup_and_broken_pipe(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import fcntl

    root = _copy_frozen(tmp_path)
    out_dir = tmp_path / "locked_out"
    write_reports(root, out_dir)

    # flock contention refuses both write_reports and --check cleanly.
    lock_fd = os.open(out_dir, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with pytest.raises(ReviewReportError, match="holds the lock"):
            write_reports(root, out_dir)
        assert main([str(root), "--out-dir", str(out_dir), "--check"]) == 1
    finally:
        os.close(lock_fd)

    # Existing symlinked parent refuses new_child BEFORE mkdir and refuses existing_child.
    real_parent = tmp_path / "real_parent"
    real_parent.mkdir()
    existing_child = real_parent / "existing_child"
    existing_child.mkdir()
    sym_parent = tmp_path / "sym_parent"
    sym_parent.symlink_to(real_parent)
    with pytest.raises(ReviewReportError, match="symlink"):
        write_reports(root, sym_parent / "new_child")
    assert not (real_parent / "new_child").exists()
    with pytest.raises(ReviewReportError, match="symlink"):
        write_reports(root, sym_parent / "existing_child")
    assert main([str(root), "--out-dir", str(sym_parent / "existing_child"), "--check"]) == 1

    # Symlinked frozen directory reports "symlink", not "Not a directory".
    sym_root = _copy_frozen(tmp_path / "sym_in")
    real_m4 = tmp_path / "real_m4"
    shutil.move(sym_root / "docs/reviews/m4", real_m4)
    (sym_root / "docs/reviews/m4").symlink_to(real_m4)
    with pytest.raises(ReviewReportError, match="symlink"):
        build_report(sym_root)

    # Output files are 0o644 even under umask 0o077.
    umask_dir = tmp_path / "umask_out"
    old_umask = os.umask(0o077)
    try:
        write_reports(root, umask_dir)
    finally:
        os.umask(old_umask)
    assert stat.S_IMODE((umask_dir / "report.json").stat().st_mode) == 0o644
    assert stat.S_IMODE((umask_dir / "report.md").stat().st_mode) == 0o644

    # Cleanup unlink/fsync failure inside finally must not mask original OSError or leak fd.
    import analytics.review_report as rr

    fail_dir = tmp_path / "fail_cleanup"
    fail_dir.mkdir()
    opened_fds: list[int] = []
    closed_fds: list[int] = []
    real_open = os.open
    real_close = os.close

    def track_open(path, flags, *args, **kwargs):
        fd = real_open(path, flags, *args, **kwargs)
        opened_fds.append(fd)
        return fd

    def track_close(fd):
        closed_fds.append(fd)
        return real_close(fd)

    def boom_replace(*args, **kwargs):
        raise OSError("ENOSPC simulated")

    def boom_unlink(*args, **kwargs):
        raise PermissionError("EPERM simulated")

    monkeypatch.setattr(rr.os, "open", track_open)
    monkeypatch.setattr(rr.os, "close", track_close)
    monkeypatch.setattr(rr.os, "replace", boom_replace)
    monkeypatch.setattr(rr.os, "unlink", boom_unlink)
    with pytest.raises(OSError, match="ENOSPC simulated"):
        write_reports(root, fail_dir)
    monkeypatch.undo()
    assert set(opened_fds) <= set(closed_fds)

    # BrokenPipeError on stdout and piped stderr exits 141 without a traceback.
    for redirect in ("| head -n 0", "2>&1 | head -n 0"):
        pipe_cmd = (
            f"{sys.executable} -m analytics.review_report {root} --out-dir {out_dir} --check"
            f" {redirect}"
        )
        pipe_done = subprocess.run(
            ["bash", "-o", "pipefail", "-c", pipe_cmd],
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
        assert pipe_done.returncode == 141
        assert "BrokenPipeError" not in pipe_done.stderr


def test_pulls_validation_unresolved_warning_and_attempt_hardening(tmp_path: Path) -> None:
    # Unmerged PR with out-of-manifest carried_from rejected (matches frozen.py).
    root_bad_origin = _copy_frozen(tmp_path / "bad_origin")
    lines = (root_bad_origin / PULLS_REL).read_text(encoding="utf-8").splitlines()
    for i, line in enumerate(lines):
        row = json.loads(line)
        if row["merged_at"] is None:
            row["carried_from"] = {"milestone": 99, "path": "docs/x.md"}
            lines[i] = json.dumps(row)
            break
    _refreeze_file(root_bad_origin, PULLS_REL, ("\n".join(lines) + "\n").encode("utf-8"))
    with pytest.raises(ReviewReportError, match="M99 is not in the manifest"):
        build_report(root_bad_origin)

    # Unmerged PR with out-of-manifest linked issue milestone is ignored (matches frozen.py).
    root_unmerged_issue = _copy_frozen(tmp_path / "unmerged_issue")
    lines_ui = (root_unmerged_issue / PULLS_REL).read_text(encoding="utf-8").splitlines()
    for i, line in enumerate(lines_ui):
        row = json.loads(line)
        if row["merged_at"] is None:
            row["issues"] = [
                {
                    "number": 999,
                    "relation": "closes",
                    "milestones": [{"milestone": 99, "at": "2026-12-28T00:00:00Z"}],
                }
            ]
            lines_ui[i] = json.dumps(row)
            break
    _refreeze_file(root_unmerged_issue, PULLS_REL, ("\n".join(lines_ui) + "\n").encode("utf-8"))
    assert build_report(root_unmerged_issue)["population"]["merged_to_main"] == 112

    # Unresolved merged PR emits explicit warning naming count and PR number.
    root_unres = _copy_frozen(tmp_path / "unres")
    lines_u = (root_unres / PULLS_REL).read_text(encoding="utf-8").splitlines()
    late_pr = {
        **_valid_pull_row(),
        "pull_request": 500,
        "created_at": "2027-01-01T00:00:00Z",
        "merged_at": "2027-01-01T00:30:00Z",
        "milestones": [],
        "issues": [],
        "named_in": None,
        "carried_from": None,
        "decision": None,
        "files": ["analytics/src/analytics/review_report.py"],
    }
    lines_u.append(json.dumps(late_pr))
    _refreeze_file(root_unres, PULLS_REL, ("\n".join(lines_u) + "\n").encode("utf-8"))
    unres_report = build_report(root_unres)
    assert unres_report["population"]["unresolved_milestones"] == 1
    assert any("unresolved milestone PRs (1): PR 500" in w for w in unres_report["warnings"])

    # Truncated .attempts.jsonl (missing trailing newline) refused.
    rel_att = "docs/reviews/m5/pr-313.attempts.jsonl"
    trunc_root = _copy_frozen(tmp_path / "trunc")
    raw = (trunc_root / rel_att).read_bytes().rstrip(b"\n")
    _refreeze_file(trunc_root, rel_att, raw)
    with pytest.raises(ReviewReportError, match="cut off"):
        build_report(trunc_root)

    # schema_version != 1, ended_at < started_at, and reviewer == primary_author rejected.
    base_rows = [json.loads(ln) for ln in (REPO / rel_att).read_text(encoding="utf-8").splitlines()]
    base = base_rows[0]
    for idx, (overrides, pattern) in enumerate(
        [
            ({"schema_version": 99}, "invalid schema_version"),
            (
                {
                    "started_at": "2026-12-27T04:05:00Z",
                    "ended_at": "2026-12-27T04:00:00Z",
                },
                "invalid ended_at",
            ),
            (
                {
                    "primary_author": "codex",
                    "reviewer": "codex",
                    "provenance": {
                        **base["provenance"],
                        "primary_author": {
                            "assurance": "verified",
                            "declared": "codex",
                            "method": "github_api",
                            "reference": "pull_request/313",
                            "verified_at": "2026-12-27T04:00:00Z",
                        },
                        "reviewer": {
                            "assurance": "verified",
                            "declared": "codex",
                            "method": "github_api",
                            "reference": "pull_request_review/1",
                            "verified_at": "2026-12-27T04:00:00Z",
                        },
                    },
                },
                "invalid reviewer",
            ),
        ]
    ):
        bad_root = _copy_frozen(tmp_path / f"att_rule_{idx}")
        ev = _make_attempt_event(base=base, **overrides)
        _refreeze_file(
            bad_root, rel_att, ("\n".join(json.dumps(r) for r in [*base_rows, ev]) + "\n").encode("utf-8")
        )
        with pytest.raises(ReviewReportError, match=pattern):
            build_report(bad_root)

    # Late superseded receipt on earlier head and late disputed head/reviewer on final-head codex
    # attempt (d36aca48, f9e909ff) must not corrupt final_head_sha, reviewer, or stale counts.
    rel_310 = "docs/reviews/m5/pr-310.attempts.jsonl"
    disp_root = _copy_frozen(tmp_path / "disp_late")
    rows_310 = [json.loads(ln) for ln in (disp_root / rel_310).read_text(encoding="utf-8").splitlines()]
    early = rows_310[0]
    late_sup = _make_attempt_event(
        base=early,
        event_id="12121212-1212-4212-8212-121212121212",
        attempt_id="13131313-1313-4313-8313-131313131313",
        assignment_id="14141414-1414-4414-8414-141414141414",
        attempt_number=1,
        retry_of=None,
        captured_at="2026-12-28T00:00:00Z",
        status="superseded",
        ended_at="2026-12-28T00:00:00Z",
    )
    comp_310 = next(
        r
        for r in rows_310
        if r["attempt_id"] == "d36aca48-6b4b-4b71-8646-169fb494143d" and r["status"] == "completed"
    )
    late_disp = _make_attempt_event(
        base=comp_310,
        event_id="15151515-1515-4515-8515-151515151515",
        attempt_id=comp_310["attempt_id"],
        head_sha="f" * 40,
        reviewer="claude",
        captured_at="2026-12-28T01:00:00Z",
        status="completed",
        provenance={
            **comp_310["provenance"],
            "head_sha": {
                "assurance": "disputed",
                "declared": comp_310["head_sha"],
                "method": "github_api",
                "reference": "commit/" + comp_310["head_sha"],
                "verified_at": "2026-12-28T01:00:00Z",
            },
            "reviewer": {
                "assurance": "disputed",
                "declared": "codex",
                "method": "github_api",
                "reference": "pull_request_review/2",
                "verified_at": "2026-12-28T01:00:00Z",
            },
        },
    )
    rows_310.extend([late_sup, late_disp])
    _refreeze_file(disp_root, rel_310, ("\n".join(json.dumps(r) for r in rows_310) + "\n").encode("utf-8"))
    disp_report = build_report(disp_root)
    disp_att = next(r for r in disp_report["milestones"] if r["milestone"] == 5)["attempts"]
    baseline_att = next(r for r in build_report(REPO)["milestones"] if r["milestone"] == 5)["attempts"]
    assert disp_att["unattributed_reviewer_attempts"] == 0
    assert disp_att["assignments_final_head"] == 24
    assert disp_att["completed_on_final_head"] == 24
    assert disp_att["made_stale"] == baseline_att["made_stale"] + 1
    assert disp_att["made_stale_superseded"] == baseline_att["made_stale_superseded"] + 1
    assert disp_att["made_stale_invalidated_after_completion"] == 4
    assert disp_att["final_head_completion_rate"] == {"numerator": 24, "denominator": 24, "rate": 1.0}
    disp_rev = {r["reviewer"]: r for r in disp_att["by_reviewer"]}
    base_rev = {r["reviewer"]: r for r in baseline_att["by_reviewer"]}
    assert disp_rev["claude"] == base_rev["claude"]
    assert disp_rev["codex"]["completed_on_final_head"] == base_rev["codex"]["completed_on_final_head"]
    assert (
        disp_rev["codex"]["made_stale_invalidated_after_completion"]
        == base_rev["codex"]["made_stale_invalidated_after_completion"]
    )
    assert disp_rev["codex"]["made_stale_superseded"] == base_rev["codex"]["made_stale_superseded"] + 1


def test_verify_agreement_handles_shared_group_ids_overflow_extra_tables_and_bools(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Two M4 PRs sharing an owner-confirmed group_id must pass write_reports and verify_report_agreement.
    dup_gid_root = _copy_frozen(tmp_path / "dup_gid")
    for rel in ("docs/reviews/m4/pr-147.jsonl", "docs/reviews/m4/pr-151.jsonl"):
        rows = [json.loads(ln) for ln in (dup_gid_root / rel).read_text(encoding="utf-8").splitlines()]
        rows.append(
            {
                "id": "shared-dup-id",
                "reviewer": "codex",
                "stage": "post-pr",
                "severity": "major",
                "verdict": "real code bug",
                "verdict_by": "owner",
                "resolution": "fixed",
                "same_as": None,
            }
        )
        _refreeze_file(dup_gid_root, rel, ("\n".join(json.dumps(r) for r in rows) + "\n").encode("utf-8"))
    dup_rep = write_reports(dup_gid_root, tmp_path / "dup_gid_out")
    assert dup_rep["trace"]["m4_owner_confirmed_defects"]["count"] == 3

    report = build_report(_copy_frozen(tmp_path / "clean"))
    json_text = json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n"
    md_text = render_markdown(report)

    # Huge int tolerance must return mismatch (never OverflowError).
    huge_tol_json = json_text.replace('"markdown_seconds_abs": 0.1', f'"markdown_seconds_abs": {10**400}')
    assert verify_report_agreement(huge_tol_json, md_text)

    # Extra table inside single-table section, duplicate section, and extra unknown section rejected.
    extra_table = md_text.replace(
        "## Milestone Population & Non-Docs Delivery",
        "| Extra | Table |\n| --- | --- |\n| 1 | 2 |\n\n## Milestone Population & Non-Docs Delivery",
        1,
    )
    assert verify_report_agreement(json_text, extra_table)
    assert verify_report_agreement(json_text, md_text + "\n## Milestones\n\n| A | B |\n| --- | --- |\n| 1 | 2 |\n")
    assert verify_report_agreement(json_text, md_text + "\n## Extra\n")

    # JSON bool standing in for int, float, or rate fields rejected.
    bool_obj = json.loads(json_text)
    bool_obj["milestones"][0]["population"]["carried_over"] = False
    assert verify_report_agreement(json.dumps(bool_obj), md_text)

    bool_float_md = md_text.replace(
        f"{report['milestones'][0]['delivery_time']['all_merged']['median_seconds']:.1f}",
        "0.0",
        1,
    )
    bool_float_obj = json.loads(json_text)
    bool_float_obj["milestones"][0]["delivery_time"]["all_merged"]["median_seconds"] = False
    assert any(
        "not a finite number" in m
        for m in verify_report_agreement(json.dumps(bool_float_obj), bool_float_md)
    )

    bool_rate_md = md_text.replace("24/24 (1.0000)", "1/1 (1.0000)", 1)
    bool_rate_int_obj = json.loads(json_text)
    bool_rate_int_obj["milestones"][4]["attempts"]["final_head_completion_rate"] = {
        "numerator": True,
        "denominator": True,
        "rate": 1.0,
    }
    assert any(
        "not integers" in m
        for m in verify_report_agreement(json.dumps(bool_rate_int_obj), bool_rate_md)
    )

    bool_rate_float_obj = json.loads(json_text)
    bool_rate_float_obj["milestones"][4]["attempts"]["final_head_completion_rate"] = {
        "numerator": 1,
        "denominator": 1,
        "rate": True,
    }
    assert any(
        "not a finite number" in m
        for m in verify_report_agreement(json.dumps(bool_rate_float_obj), bool_rate_md)
    )

    # Mismatched trace count vs len(items) rejected.
    bad_trace = json.loads(json_text)
    bad_trace["trace"]["m4_owner_confirmed_defects"]["count"] = 99
    assert verify_report_agreement(json.dumps(bad_trace), md_text)

    # Verifier catches dropped Findings per Review / Attempts by Reviewer rows even if render helpers return [].
    import analytics.review_report as rr

    monkeypatch.setattr(rr, "_fpr_scopes", lambda _rep: [])
    assert verify_report_agreement(json_text, render_markdown(report))
    monkeypatch.undo()
    monkeypatch.setattr(rr, "_attempt_reviewer_rows", lambda _rep: [])
    assert verify_report_agreement(json_text, render_markdown(report))


def test_build_report_validates_complete_attempt_envelope_and_expiry(tmp_path: Path) -> None:
    rel_att = "docs/reviews/m5/pr-313.attempts.jsonl"
    base_rows = [json.loads(ln) for ln in (REPO / rel_att).read_text(encoding="utf-8").splitlines()]
    base = base_rows[0]
    secret_key = "secret_extra_envelope_key"

    bad_cases: list[tuple[dict, str]] = [
        ({k: v for k, v in base.items() if k != "repository"}, "no repository"),
        ({**base, "repository": "other/repo"}, "invalid repository"),
        ({**base, "event_type": "not_a_review"}, "invalid event_type"),
        ({**base, secret_key: "x"}, "unknown field"),
        ({**base, "classification": "raw_logs"}, "invalid classification"),
        (
            {
                **base,
                "classification": "sanitized_history",
                "expires_at": "2027-01-10T00:00:00Z",
            },
            "invalid expires_at",
        ),
        (
            {**base, "classification": "operational_metadata", "expires_at": None},
            "invalid expires_at",
        ),
        (
            {
                **base,
                "classification": "operational_metadata",
                "captured_at": "2026-12-27T04:00:00Z",
                "expires_at": "2026-12-27T04:00:00Z",
            },
            "invalid expires_at",
        ),
        (
            {
                **base,
                "classification": "operational_metadata",
                "captured_at": "2026-12-27T04:00:00Z",
                "expires_at": "2027-02-01T04:00:00Z",
            },
            "invalid expires_at",
        ),
        ({**base, "trigger": "manual"}, "invalid trigger"),
        ({**base, "execution_ref": "https://github.com/evil"}, "invalid execution_ref"),
        ({**base, "session_id": "bad session"}, "invalid session_id"),
        ({**base, "environment": "laptop"}, "invalid environment"),
        ({**base, "operator_id": "octocat"}, "invalid operator_id"),
        ({**base, "major_findings": -1}, "invalid major_findings"),
        ({**base, "quota_resets_at": "2026-99-99T00:00:00Z"}, "invalid quota_resets_at"),
    ]
    for idx, (row, pattern) in enumerate(bad_cases):
        bad_root = _copy_frozen(tmp_path / f"env_bad_{idx}")
        ev = _make_attempt_event(base=row)
        _refreeze_file(
            bad_root,
            rel_att,
            ("\n".join(json.dumps(r) for r in [*base_rows, ev]) + "\n").encode("utf-8"),
        )
        with pytest.raises(ReviewReportError, match=pattern) as exc_info:
            build_report(bad_root)
        if pattern == "unknown field":
            assert secret_key not in str(exc_info.value)

    # Valid operational_metadata event with expires_at 10 days after captured_at is accepted.
    ok_root = _copy_frozen(tmp_path / "env_ok")
    ok_ev = _make_attempt_event(
        base=base,
        assignment_id="91919191-9191-4191-8191-919191919191",
        classification="operational_metadata",
        captured_at="2026-12-27T04:00:00Z",
        expires_at="2027-01-06T04:00:00Z",
        status="timed_out",
        ended_at="2026-12-27T04:15:00Z",
        provenance={
            **base["provenance"],
            "status": {
                "assurance": "verified",
                "declared": None,
                "method": "github_api",
                "reference": "workflow_run/999",
                "verified_at": "2026-12-27T04:15:00Z",
            },
        },
    )
    _refreeze_file(
        ok_root,
        rel_att,
        ("\n".join(json.dumps(r) for r in [*base_rows, ok_ev]) + "\n").encode("utf-8"),
    )
    ok_att = next(r for r in build_report(ok_root)["milestones"] if r["milestone"] == 5)["attempts"]
    assert ok_att["timed_out"] == 5


def test_build_report_excludes_disputed_status_from_authoritative_counts(tmp_path: Path) -> None:
    rel_att = "docs/reviews/m5/pr-313.attempts.jsonl"
    base_rows = [json.loads(ln) for ln in (REPO / rel_att).read_text(encoding="utf-8").splitlines()]
    base = next(r for r in base_rows if r["status"] == "completed")
    baseline_att = next(r for r in build_report(REPO)["milestones"] if r["milestone"] == 5)["attempts"]

    def _disputed_status(declared: str, ref: str = "issue_comment/999") -> dict:
        return {
            **base["provenance"],
            "status": {
                "assurance": "disputed",
                "declared": declared,
                "method": "provider_receipt",
                "reference": ref,
                "verified_at": "2026-12-28T00:00:00Z",
            },
        }

    # Case 1: single-event disputed completed on final head.
    c1_root = _copy_frozen(tmp_path / "disp_single")
    c1_ev = _make_attempt_event(
        base=base,
        event_id="a1a1a1a1-a1a1-4a1a-8a1a-a1a1a1a1a1a1",
        attempt_id="a2a2a2a2-a2a2-4a2a-8a2a-a2a2a2a2a2a2",
        assignment_id="a3a3a3a3-a3a3-4a3a-8a3a-a3a3a3a3a3a3",
        attempt_number=1,
        retry_of=None,
        status="completed",
        captured_at="2026-12-28T00:00:00Z",
        provenance=_disputed_status("failed"),
    )
    _refreeze_file(
        c1_root, rel_att, ("\n".join(json.dumps(r) for r in [*base_rows, c1_ev]) + "\n").encode("utf-8")
    )
    c1_rep = write_reports(c1_root, tmp_path / "disp_single_out")
    c1_att = next(r for r in c1_rep["milestones"] if r["milestone"] == 5)["attempts"]
    assert c1_att["started"] == baseline_att["started"] + 1
    assert c1_att["completed"] == baseline_att["completed"]
    assert c1_att["completed_on_final_head"] == baseline_att["completed_on_final_head"]
    assert c1_att["timed_out"] == baseline_att["timed_out"]
    assert c1_att["made_stale"] == baseline_att["made_stale"]
    assert c1_att["other_statuses"] == baseline_att["other_statuses"]
    assert c1_att["disputed_status_attempts"] == 1
    assert c1_att["final_head_completion_rate"] == {
        "numerator": baseline_att["final_head_completion_rate"]["numerator"],
        "denominator": baseline_att["final_head_completion_rate"]["denominator"] + 1,
        "rate": baseline_att["final_head_completion_rate"]["numerator"]
        / (baseline_att["final_head_completion_rate"]["denominator"] + 1),
    }
    assert c1_att["attempt_completion_rate"] == {
        "numerator": baseline_att["completed"],
        "denominator": baseline_att["started"] + 1,
        "rate": baseline_att["completed"] / (baseline_att["started"] + 1),
    }
    assert any("M5 attempts with disputed status: 1" in w for w in c1_rep["warnings"])

    # Tampering disputed_status_attempts in JSON or Markdown fails verify_report_agreement.
    c1_json = (tmp_path / "disp_single_out" / "report.json").read_text(encoding="utf-8")
    c1_md = (tmp_path / "disp_single_out" / "report.md").read_text(encoding="utf-8")
    assert verify_report_agreement(c1_json, c1_md) == []
    bad_json = json.loads(c1_json)
    bad_json["milestones"][4]["attempts"]["disputed_status_attempts"] = 9
    assert verify_report_agreement(json.dumps(bad_json), c1_md)
    bad_rev_json = json.loads(c1_json)
    bad_rev_json["milestones"][4]["attempts"]["by_reviewer"][0]["disputed_status_attempts"] = 9
    assert verify_report_agreement(json.dumps(bad_rev_json), c1_md)

    # Case 2: multi-event attempt (pending verified -> completed disputed on earlier head).
    c2_root = _copy_frozen(tmp_path / "disp_multi")
    c2_p = _make_attempt_event(
        base=base,
        event_id="b1b1b1b1-b1b1-4b1b-8b1b-b1b1b1b1b1b1",
        attempt_id="b2b2b2b2-b2b2-4b2b-8b2b-b2b2b2b2b2b2",
        assignment_id="b3b3b3b3-b3b3-4b3b-8b3b-b3b3b3b3b3b3",
        head_sha="a" * 40,
        attempt_number=1,
        retry_of=None,
        status="pending",
        started_at="2026-12-27T01:00:00Z",
        ended_at=None,
        captured_at="2026-12-27T01:00:00Z",
        provenance={
            **base["provenance"],
            "head_sha": {
                "assurance": "verified",
                "declared": None,
                "method": "github_api",
                "reference": "commit/" + "a" * 40,
                "verified_at": "2026-12-27T01:00:00Z",
            },
            "status": {
                "assurance": "verified",
                "declared": None,
                "method": "github_api",
                "reference": "workflow_run/111",
                "verified_at": "2026-12-27T01:00:00Z",
            },
        },
    )
    c2_d = _make_attempt_event(
        base=c2_p,
        event_id="b4b4b4b4-b4b4-4b4b-8b4b-b4b4b4b4b4b4",
        attempt_id=c2_p["attempt_id"],
        status="completed",
        ended_at="2026-12-27T01:05:00Z",
        captured_at="2026-12-27T01:05:00Z",
        provenance={**c2_p["provenance"], "status": _disputed_status("failed")["status"]},
    )
    _refreeze_file(
        c2_root, rel_att, ("\n".join(json.dumps(r) for r in [*base_rows, c2_p, c2_d]) + "\n").encode("utf-8")
    )
    c2_att = next(r for r in build_report(c2_root)["milestones"] if r["milestone"] == 5)["attempts"]
    assert c2_att["completed"] == baseline_att["completed"]
    assert c2_att["other_statuses"] == baseline_att["other_statuses"]
    assert c2_att["made_stale_invalidated_after_completion"] == baseline_att[
        "made_stale_invalidated_after_completion"
    ]
    assert c2_att["disputed_status_attempts"] == 1

    # Case 3: disputed superseded is not counted as made_stale / superseded.
    c3_root = _copy_frozen(tmp_path / "disp_sup")
    c3_ev = _make_attempt_event(
        base=base,
        event_id="c1c1c1c1-c1c1-4c1c-8c1c-c1c1c1c1c1c1",
        attempt_id="c2c2c2c2-c2c2-4c2c-8c2c-c2c2c2c2c2c2",
        assignment_id="c3c3c3c3-c3c3-4c3c-8c3c-c3c3c3c3c3c3",
        attempt_number=1,
        retry_of=None,
        status="superseded",
        captured_at="2026-12-28T00:00:00Z",
        provenance=_disputed_status("completed"),
    )
    _refreeze_file(
        c3_root, rel_att, ("\n".join(json.dumps(r) for r in [*base_rows, c3_ev]) + "\n").encode("utf-8")
    )
    c3_att = next(r for r in build_report(c3_root)["milestones"] if r["milestone"] == 5)["attempts"]
    assert c3_att["made_stale"] == baseline_att["made_stale"]
    assert c3_att["made_stale_superseded"] == baseline_att["made_stale_superseded"]
    assert c3_att["disputed_status_attempts"] == 1

    # Case 4: verified completed followed at same captured_at by disputed pending -> disputed wins.
    c4_root = _copy_frozen(tmp_path / "disp_tie")
    c4_v = _make_attempt_event(
        base=base,
        event_id="d1d1d1d1-d1d1-4d1d-8d1d-d1d1d1d1d1d1",
        attempt_id="d2d2d2d2-d2d2-4d2d-8d2d-d2d2d2d2d2d2",
        assignment_id="d3d3d3d3-d3d3-4d3d-8d3d-d3d3d3d3d3d3",
        attempt_number=1,
        retry_of=None,
        status="completed",
        captured_at="2026-12-28T00:00:00Z",
    )
    c4_d = _make_attempt_event(
        base=c4_v,
        event_id="d4d4d4d4-d4d4-4d4d-8d4d-d4d4d4d4d4d4",
        attempt_id=c4_v["attempt_id"],
        status="pending",
        ended_at=None,
        captured_at="2026-12-28T00:00:00Z",
        provenance=_disputed_status("completed"),
    )
    _refreeze_file(
        c4_root, rel_att, ("\n".join(json.dumps(r) for r in [*base_rows, c4_v, c4_d]) + "\n").encode("utf-8")
    )
    c4_att = next(r for r in build_report(c4_root)["milestones"] if r["milestone"] == 5)["attempts"]
    assert c4_att["completed"] == baseline_att["completed"]
    assert c4_att["disputed_status_attempts"] == 1

    # Case 4b: reversed line order at same captured_at still lets disputed status win.
    c4r_root = _copy_frozen(tmp_path / "disp_tie_rev")
    _refreeze_file(
        c4r_root, rel_att, ("\n".join(json.dumps(r) for r in [*base_rows, c4_d, c4_v]) + "\n").encode("utf-8")
    )
    c4r_att = next(r for r in build_report(c4r_root)["milestones"] if r["milestone"] == 5)["attempts"]
    assert c4r_att["completed"] == baseline_att["completed"]
    assert c4r_att["disputed_status_attempts"] == 1

    # Case 5: disputed status followed later by verified completed resolves cleanly.
    c5_root = _copy_frozen(tmp_path / "disp_resolved")
    c5_d = _make_attempt_event(
        base=base,
        event_id="e1e1e1e1-e1e1-4e1e-8e1e-e1e1e1e1e1e1",
        attempt_id="e2e2e2e2-e2e2-4e2e-8e2e-e2e2e2e2e2e2",
        assignment_id="e3e3e3e3-e3e3-4e3e-8e3e-e3e3e3e3e3e3",
        attempt_number=1,
        retry_of=None,
        status="completed",
        captured_at="2026-12-28T00:00:00Z",
        provenance=_disputed_status("failed"),
    )
    c5_v = _make_attempt_event(
        base=c5_d,
        event_id="e4e4e4e4-e4e4-4e4e-8e4e-e4e4e4e4e4e4",
        attempt_id=c5_d["attempt_id"],
        status="completed",
        captured_at="2026-12-28T00:05:00Z",
        provenance=base["provenance"],
    )
    _refreeze_file(
        c5_root, rel_att, ("\n".join(json.dumps(r) for r in [*base_rows, c5_d, c5_v]) + "\n").encode("utf-8")
    )
    c5_att = next(r for r in build_report(c5_root)["milestones"] if r["milestone"] == 5)["attempts"]
    assert c5_att["completed"] == baseline_att["completed"] + 1
    assert c5_att["disputed_status_attempts"] == 0

    # Case 6: later disputed-status event on a new head_sha must not shift final_head_sha.
    c6_root = _copy_frozen(tmp_path / "disp_new_head")
    new_head = "e" * 40
    c6_ev = _make_attempt_event(
        base=base,
        event_id="f1f1f1f1-f1f1-4f1f-8f1f-f1f1f1f1f1f1",
        attempt_id="f2f2f2f2-f2f2-4f2f-8f2f-f2f2f2f2f2f2",
        assignment_id="f3f3f3f3-f3f3-4f3f-8f3f-f3f3f3f3f3f3",
        head_sha=new_head,
        attempt_number=1,
        retry_of=None,
        status="completed",
        captured_at="2026-12-28T02:00:00Z",
        provenance={
            **base["provenance"],
            "head_sha": {
                "assurance": "verified",
                "declared": None,
                "method": "github_api",
                "reference": f"commit/{new_head}",
                "verified_at": "2026-12-28T02:00:00Z",
            },
            "status": _disputed_status("failed")["status"],
        },
    )
    _refreeze_file(
        c6_root, rel_att, ("\n".join(json.dumps(r) for r in [*base_rows, c6_ev]) + "\n").encode("utf-8")
    )
    c6_att = next(r for r in build_report(c6_root)["milestones"] if r["milestone"] == 5)["attempts"]
    assert c6_att["completed_on_final_head"] == baseline_att["completed_on_final_head"]
    assert c6_att["assignments_final_head"] == baseline_att["assignments_final_head"]
    assert (
        c6_att["made_stale_invalidated_after_completion"]
        == baseline_att["made_stale_invalidated_after_completion"]
    )
    assert c6_att["disputed_status_attempts"] == 1




def test_pilot_receipts_stay_separate_and_optional(tmp_path: Path) -> None:
    root = _copy_frozen(tmp_path)
    report = build_report(root)
    assert len(report["offline_pilot"]) == 2
    assert "groma-103" in report["offline_pilot"][0]
    md = render_markdown(report)
    assert not verify_report_agreement(json.dumps(report), md)
    assert verify_report_agreement(json.dumps(report), md.replace("groma-103", "removed"))
    (root / "docs/evidence/m6/promptfoo-history.json").write_text("{}")
    degraded = build_report(root)
    assert degraded["cohorts"] == report["cohorts"]
    assert "unavailable" in degraded["offline_pilot"][0]
    assert any("history unavailable" in warning for warning in degraded["warnings"])
    assert degraded["offline_pilot"][1] == report["offline_pilot"][1]
