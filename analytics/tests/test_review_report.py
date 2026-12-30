"""Tests for the M6 Polars review report calculation, parity, and CLI (#258)."""

from __future__ import annotations

import json
import shutil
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
FROZEN_DIRS = ("docs/evidence/m6", "docs/reviews/m4", "docs/reviews/m5")


def _copy_frozen(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    for rel in FROZEN_DIRS:
        shutil.copytree(REPO / rel, root / rel)
    return root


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


def test_build_report_refuses_symlink_and_path_traversal_in_manifest(tmp_path: Path) -> None:
    root = _copy_frozen(tmp_path)
    outside = tmp_path / "outside.jsonl"
    outside.write_text("", encoding="utf-8")
    target = root / "docs/reviews/m5/pr-313.jsonl"
    target.unlink()
    target.symlink_to(outside)

    with pytest.raises(ReviewReportError, match="symlink"):
        build_report(root)

    root2 = _copy_frozen(tmp_path / "traversal")
    manifest_path = root2 / MANIFEST_REL
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["files"][0]["path"] = "../outside.jsonl"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    with pytest.raises(ReviewReportError, match="unsafe path"):
        build_report(root2)


@pytest.mark.parametrize(
    "bad_text",
    [
        '{"version": NaN}',
        '{"version": 1, "version": 1}',
        "[" * 200_000,
    ],
    ids=["nan-constant", "duplicate-key", "deep-nesting"],
)
def test_build_report_refuses_invalid_manifest_json(tmp_path: Path, bad_text: str) -> None:
    root = _copy_frozen(tmp_path)
    (root / MANIFEST_REL).write_text(bad_text, encoding="utf-8")

    with pytest.raises(ReviewReportError, match=MANIFEST_REL):
        build_report(root)


def _refreeze_file(root: Path, rel: str, content: bytes) -> None:
    import hashlib

    (root / rel).write_bytes(content)
    manifest_path = root / MANIFEST_REL
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    entry = next(item for item in manifest["files"] if item["path"] == rel)
    entry["size"] = len(content)
    entry["sha256"] = hashlib.sha256(content).hexdigest()
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")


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


def test_build_report_refuses_bad_pull_records(tmp_path: Path) -> None:
    root = _copy_frozen(tmp_path)
    pulls_rel = "docs/evidence/m6/pulls.jsonl"
    lines = (root / pulls_rel).read_text(encoding="utf-8").splitlines()
    first = json.loads(lines[0])
    first["merged_at"] = "2020-01-01T00:00:00Z"
    lines[0] = json.dumps(first)
    _refreeze_file(root, pulls_rel, ("\n".join(lines) + "\n").encode("utf-8"))

    with pytest.raises(ReviewReportError, match="merged before it was created"):
        build_report(root)

    root2 = _copy_frozen(tmp_path / "dup")
    lines2 = (root2 / pulls_rel).read_text(encoding="utf-8").splitlines()
    lines2.append(lines2[0])
    _refreeze_file(root2, pulls_rel, ("\n".join(lines2) + "\n").encode("utf-8"))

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

    closing = {row["milestone"]: row for row in report["milestone_closing_reviews"]}
    assert closing[4] == {"milestone": 4, "signoff_rows": 15, "audit_rows": 7}
    assert closing[5] == {"milestone": 5, "signoff_rows": 30, "audit_rows": 1}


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


def test_build_report_refuses_bad_finding_record(tmp_path: Path) -> None:
    root = _copy_frozen(tmp_path)
    rel = "docs/reviews/m5/pr-313.jsonl"
    lines = (root / rel).read_text(encoding="utf-8").splitlines()
    row = json.loads(lines[0])
    row["same_as"] = row["id"]
    lines[0] = json.dumps(row)
    _refreeze_file(root, rel, ("\n".join(lines) + "\n").encode("utf-8"))

    with pytest.raises(ReviewReportError, match="same_as cycle"):
        build_report(root)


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


def test_build_report_distinguishes_retry_empty_attempt_file_and_missing_attempt_file(
    tmp_path: Path,
) -> None:
    retry_root = _copy_frozen(tmp_path / "retry")
    rel = "docs/reviews/m5/pr-313.attempts.jsonl"
    rows = [json.loads(line) for line in (retry_root / rel).read_text(encoding="utf-8").splitlines()]
    base = next(r for r in rows if r["status"] == "completed" and r["reviewer"] == "codex")
    retry_event = {
        **base,
        "event_id": "11111111-1111-4111-8111-111111111111",
        "attempt_id": "22222222-2222-4222-8222-222222222222",
        "attempt_number": 2,
        "retry_of": base["attempt_id"],
        "captured_at": "2026-12-27T04:00:00Z",
        "started_at": "2026-12-27T03:59:00Z",
        "ended_at": "2026-12-27T04:00:00Z",
        "status": "completed",
    }
    rows.append(retry_event)
    _refreeze_file(retry_root, rel, ("\n".join(json.dumps(r) for r in rows) + "\n").encode("utf-8"))
    retry_att = next(r for r in build_report(retry_root)["milestones"] if r["milestone"] == 5)[
        "attempts"
    ]
    assert retry_att["started"] == 34
    assert retry_att["retries"] == 4
    assert retry_att["assignments_total"] == 30
    assert retry_att["assignments_final_head"] == 24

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
    manifest_path = empty_all / MANIFEST_REL
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    for item in list(manifest["files"]):
        if item["path"].endswith(".attempts.jsonl"):
            _refreeze_file(empty_all, item["path"], b"")
    att = next(r for r in build_report(empty_all)["milestones"] if r["milestone"] == 5)["attempts"]
    assert att["started"] == 0
    assert att["timeout_rate"]["rate"] is None
    assert att["stale_rate"]["rate"] is None
    assert att["attempt_completion_rate"]["rate"] is None
    assert att["final_head_completion_rate"]["rate"] is None

    bad = _copy_frozen(tmp_path / "bad_attempt")
    rel = "docs/reviews/m5/pr-313.attempts.jsonl"
    lines = (bad / rel).read_text(encoding="utf-8").splitlines()
    lines.append(lines[0])
    _refreeze_file(bad, rel, ("\n".join(lines) + "\n").encode("utf-8"))
    with pytest.raises(ReviewReportError, match="repeated event_id"):
        build_report(bad)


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
    assert m4_only["distinct_historical_real_findings"]["post_pr_only"] == 14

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
    assert m4_codex["distinct_historical_real_findings"]["post_pr_only"] == 81
    assert m4_codex["distinct_historical_real_findings"]["agent_assessed_groups"] == 315
    assert m4_codex["distinct_historical_real_findings"]["owner_confirmed_groups"] == 1
    assert len(m4_codex["distinct_historical_real_findings"]["conflicting_groups"]) == 6

    assert policies["m5_pre_bootstrap"]["distinct_confirmed_defects"]["all_stages"] == 0
    assert 202 in policies["m5_pre_bootstrap"]["findings"]["empty_record_prs"]
    assert policies["m5_two_reviewers"]["distinct_confirmed_defects"]["all_stages"] == 0
    assert policies["m5_two_reviewers"]["distinct_confirmed_defects"]["post_pr_only"] == 0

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
        "m6_promptfoo_pilot_355",
    }
    for row in pending.values():
        assert row["status"] == "pending"
        assert row["coverage"] == "unavailable"
        assert row["distinct_confirmed_defects"] is None


def test_build_report_flags_disputed_owner_verdict_and_isolates_m6_policy(
    tmp_path: Path,
) -> None:
    root = _copy_frozen(tmp_path)
    rel = "docs/reviews/m5/pr-313.jsonl"
    rows = [json.loads(line) for line in (root / rel).read_text(encoding="utf-8").splitlines()]
    rows[0]["verdict"] = "real code bug"
    rows[0]["verdict_by"] = "owner"
    rows[1]["same_as"] = rows[0]["id"]
    rows[1]["verdict"] = "design note or accepted risk"
    rows[1]["verdict_by"] = "owner"
    _refreeze_file(root, rel, ("\n".join(json.dumps(r) for r in rows) + "\n").encode("utf-8"))

    # Add a synthetic M6 milestone and PR to prove forward policy isolation.
    manifest_path = root / MANIFEST_REL
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["milestones"].append({"milestone": 6, "closed_at": "2026-12-30T00:00:00Z"})
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    pulls_rel = "docs/evidence/m6/pulls.jsonl"
    pulls_lines = (root / pulls_rel).read_text(encoding="utf-8").splitlines()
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
    _refreeze_file(root, pulls_rel, ("\n".join(pulls_lines) + "\n").encode("utf-8"))

    report = build_report(root)
    policies = {row["policy_id"]: row for row in report["policies"]}
    assert policies["m5_two_reviewers"]["merged_prs"] == 27
    assert policies["m5_two_reviewers"]["distinct_confirmed_defects"]["all_stages"] == 0
    assert rows[0]["id"] in policies["m5_two_reviewers"]["findings"]["disputed_owner_groups"]
    assert policies["m6_one_reviewer"]["merged_prs"] == 1
    cohorts = {row["cohort_id"]: row for row in report["cohorts"]}
    for cid in ("m5_production_sample", "m5_later_eligible", "m5_other_reviewed"):
        assert 400 not in cohorts[cid]["pull_requests"]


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
    assert med17["source_file"] == "docs/evidence/m6/pulls.jsonl"
    assert med17["sorted_prs"][8] == {"pull_request": 166, "elapsed_seconds": 5998.0}


def test_render_markdown_and_verify_report_agreement_detect_every_drift(tmp_path: Path) -> None:
    report = build_report(_copy_frozen(tmp_path))
    json_text = json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n"
    md_text = render_markdown(report)

    assert verify_report_agreement(json_text, md_text) == []

    # Integer count changed
    bad_count = md_text.replace("| M1 | 10 | 0 |", "| M1 | 11 | 0 |", 1)
    assert bad_count != md_text
    assert verify_report_agreement(json_text, bad_count)

    # Numerator/denominator changed
    bad_ratio = md_text.replace("24/26 (0.9231)", "23/26 (0.9231)", 1)
    assert bad_ratio != md_text
    assert verify_report_agreement(json_text, bad_ratio)

    # null replaced by 0
    bad_null = md_text.replace("| M1 | 10 | 0 | 3135.0 | 52.25 | 20850.7 | 347.51 | null |",
                               "| M1 | 10 | 0 | 3135.0 | 52.25 | 20850.7 | 347.51 | 0 |", 1)
    assert bad_null != md_text
    assert verify_report_agreement(json_text, bad_null)

    # Float shifted past tolerance
    bad_float = md_text.replace("5998.0", "5998.5", 1)
    assert bad_float != md_text
    assert verify_report_agreement(json_text, bad_float)

    # Missing row
    lines = [line for line in md_text.splitlines() if not line.startswith("| m1_pre_coderabbit |")]
    bad_row = "\n".join(lines) + "\n"
    assert bad_row != md_text
    assert verify_report_agreement(json_text, bad_row)

    # Extra row injected into a table
    extra_row = md_text.replace(
        "| m5_two_reviewers | 27 |",
        "| m5_extra_policy | 0 | 0 | 0 | 0 | 0 | 0 | 0 | null | null |\n| m5_two_reviewers | 27 |",
        1,
    )
    assert extra_row != md_text
    assert verify_report_agreement(json_text, extra_row)

    # Duplicate row injected into a table
    dup_row = md_text.replace(
        "| m1_pre_coderabbit | 2 |",
        "| m1_pre_coderabbit | 2 | null | null | null | null | null | null | null | null |\n"
        "| m1_pre_coderabbit | 2 |",
        1,
    )
    assert dup_row != md_text
    assert verify_report_agreement(json_text, dup_row)

    # Mutated cell in Findings per Review
    bad_fpr = md_text.replace(
        "| M4_retro_27 | coderabbit | 68 | 65 | 3 | 50 | 13 | 2 |",
        "| M4_retro_27 | coderabbit | 68 | 65 | 3 | 51 | 13 | 2 |",
        1,
    )
    assert bad_fpr != md_text
    assert verify_report_agreement(json_text, bad_fpr)

    # Mutated cell in M5 Attempts by Reviewer
    bad_att_rev = md_text.replace(
        "| antigravity | 16 | 3 | 12 | 11 | 4 | 1 | 0 |",
        "| antigravity | 16 | 3 | 12 | 11 | 5 | 1 | 0 |",
        1,
    )
    assert bad_att_rev != md_text
    assert verify_report_agreement(json_text, bad_att_rev)

    # Mutated Worked Trace summary bullets
    bad_conf_bullet = md_text.replace(
        "- m4_owner_confirmed_defects: count=1",
        "- m4_owner_confirmed_defects: count=2",
        1,
    )
    assert bad_conf_bullet != md_text
    assert verify_report_agreement(json_text, bad_conf_bullet)

    bad_stale_bullet = md_text.replace(
        "- m5_attempts_made_stale: count=5",
        "- m5_attempts_made_stale: count=4",
        1,
    )
    assert bad_stale_bullet != md_text
    assert verify_report_agreement(json_text, bad_stale_bullet)

    # Invalid JSON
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
    saved_json = json_path.read_text(encoding="utf-8")
    saved_md = md_path.read_text(encoding="utf-8")
    assert json.loads(saved_json) == report
    assert verify_report_agreement(saved_json, saved_md) == []

    # Corrupt frozen file: existing outputs must stay untouched.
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

    # Symlinked target file refused.
    sym_out = tmp_path / "sym_target"
    sym_out.mkdir()
    outside = tmp_path / "outside.json"
    outside.write_text("keep", encoding="utf-8")
    (sym_out / "report.json").symlink_to(outside)
    with pytest.raises(ReviewReportError, match="symlink"):
        write_reports(_copy_frozen(tmp_path / "clean3"), sym_out)
    assert outside.read_text(encoding="utf-8") == "keep"


def test_cli_generates_reports_refuses_corruption_and_checks_without_overwriting(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    import subprocess
    import sys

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
    assert (out_dir / "report.json").is_file()
    assert (out_dir / "report.md").is_file()

    assert main([str(root), "--out-dir", str(out_dir), "--check"]) == 0
    capsys.readouterr()

    # Drift in report.md fails --check without overwriting either file.
    md_path = out_dir / "report.md"
    original_md = md_path.read_text(encoding="utf-8")
    drifted_md = original_md.replace("24/26 (0.9231)", "23/26 (0.9231)", 1)
    assert drifted_md != original_md
    md_path.write_text(drifted_md, encoding="utf-8")

    assert main([str(root), "--out-dir", str(out_dir), "--check"]) == 1
    captured = capsys.readouterr()
    assert "report.md" in captured.err
    assert md_path.read_text(encoding="utf-8") == drifted_md

    # Drift in report.json (denominator change) fails --check without overwriting.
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

    # Missing output file fails --check without recreating it.
    json_path.unlink()
    assert main([str(root), "--out-dir", str(out_dir), "--check"]) == 1
    captured = capsys.readouterr()
    assert "report.json" in captured.err
    assert not json_path.exists()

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
