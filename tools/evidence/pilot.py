"""Replay one sealed Git snapshot with Promptfoo, offline. Print a receipt only on success."""
import argparse
import ctypes as ct
import errno
import json
import shutil
import socket
import subprocess
import tempfile
from hashlib import sha256
from pathlib import Path

from pilot_history import REPORT, historical
from pilot_trial import COHORT, EXAMPLE, INTAKE, trial

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CONFIG = HERE / "promptfoo"
SNAPSHOTS = {
    "history": ("docs/evidence/m6/manifest.json",
                "02381a8421f0bcddea1b68bf4286207d941c544c6acc4f8d6cf106e70c924355"),
    "m6": (COHORT, "7d2f192d4e4e783e03d3027a892f2a8c224abe5e1dba6edef8a9f80240322c2d"),
}


def deny_network():
    """Linux libseccomp. The process and its children can no longer open network sockets."""
    lib = ct.CDLL("libseccomp.so.2")
    lib.seccomp_init.restype = ct.c_void_p
    ctx = ct.c_void_p(lib.seccomp_init(0x7fff0000))  # SCMP_ACT_ALLOW
    if not ctx:
        raise RuntimeError("seccomp init failed")
    try:
        for name in (b"socket", b"connect", b"io_uring_setup"):
            nr = lib.seccomp_syscall_resolve_name(name)
            if nr < 0 or lib.seccomp_rule_add(ctx, 0x50000 | errno.EPERM, nr, 0):
                raise RuntimeError(f"cannot deny {name!r}")
        if lib.seccomp_load(ctx):
            raise RuntimeError("cannot enforce offline execution")
    finally:
        lib.seccomp_release(ctx)
    for family in (socket.AF_INET, socket.AF_INET6):
        try:
            with socket.socket(family):
                raise RuntimeError("network was not denied")
        except PermissionError:
            pass


def snapshot(cohort, root):
    """Only read known paths from one commit. No user paths, worktree overlays or raw PR text."""
    def git(*args):
        return subprocess.run(
            ["git", "--no-replace-objects", *args], cwd=ROOT, env={"PATH": "/usr/bin:/bin"},
            check=True, stdout=subprocess.PIPE, timeout=15,
        ).stdout

    head = git("rev-parse", "--verify", "HEAD").decode().strip()
    manifest, digest = SNAPSHOTS[cohort]

    def copy(path, expected=None):
        data = git("cat-file", "blob", f"{head}:{path}")
        if expected and sha256(data).hexdigest() != expected:
            raise ValueError(f"unexpected {path}, recheck intake before changing versions")
        out = root / path
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(data)  # throwaway input, never a published result
        return data

    source = json.loads(copy(manifest, digest))
    copy(EXAMPLE, "27d24fdac5d61307588e82138f0bd8f19dd48757e1f1b2c71728f6f1aa73330c")
    if cohort == "history":
        for entry in source["files"]:
            copy(entry["path"], entry["sha256"])
        native = json.loads(copy(REPORT))
        if native["manifest"]["sha256"] != digest:
            raise ValueError("native report belongs to another snapshot")
        copy("docs/evidence/m5/defect-replay.md")
        copy("docs/evidence/m5/pr-analysis.md")
        for pr in (156, 307):
            for suffix in ("diff", "xml"):
                copy(f"tools/evidence/examples/diff-cover/pr-{pr}.{suffix}.gz")
    else:
        # An absent sidecar means one unavailable observation. A failed Git
        # command still aborts the snapshot, since its contents are then unknown.
        for pr in INTAKE:
            for path in (f"docs/reviews/m6/pr-{pr}.attempts.jsonl",
                         f"docs/reviews/m6/diff-cover-trial/pr-{pr}.xml.gz"):
                if git("ls-tree", "--name-only", head, "--", path):
                    copy(path)
    return {"manifest": manifest, "version": source["version"], "sha256": digest}


def canonical(value):
    return json.dumps(value, sort_keys=True, allow_nan=False, ensure_ascii=True)


def reconcile(cohort, rows, results):
    # An engine error or a missing negative control would invalidate the whole experiment.
    if len({row["case"] for row in rows}) != len(rows):
        raise ValueError("duplicate case")
    differences = []
    for row, passed in zip(rows, results, strict=True):
        match = canonical(row["actual"]) == canonical(row["expected"])
        if row["cohort"] != cohort or passed is not match or row.get("should_pass", match) is not passed:
            raise ValueError(f"{row['case']}: wrong cohort, control or native verdict")
        if not passed and "should_pass" not in row:
            differences.append(row["case"])
    return differences


def pinned_version(config):
    installed = json.loads((config / "node_modules/promptfoo/package.json").read_bytes())["version"]
    pin = json.loads((config / "package.json").read_text())["dependencies"]["promptfoo"]
    if pin != installed:
        raise ValueError("installed Promptfoo version differs from the pin, repeat npm ci")
    return installed


def replay(cohort):
    deny_network()
    version = pinned_version(CONFIG)
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        metadata = snapshot(cohort, root)
        cases, controls, summary = (historical if cohort == "history" else trial)(root)
        rows = [dict(r, cohort=cohort) for r in cases + controls]
        pairs = [[canonical(r["actual"]), canonical(r["expected"])] for r in rows]
        run = subprocess.run(
            [shutil.which("node") or "node", CONFIG / "assert.mjs"], input=canonical(pairs), text=True,
            cwd=root, stdout=subprocess.PIPE, check=True, timeout=90,
            env={"HOME": tmp, "PROMPTFOO_DISABLE_TELEMETRY": "1", "PROMPTFOO_DISABLE_SHARING": "1",
                 "PROMPTFOO_DISABLE_TEMPLATING": "1", "OTEL_SDK_DISABLED": "true"},
        )
        results = json.loads(run.stdout)
        differences = reconcile(cohort, rows, results)
        for row, passed in zip(rows, results, strict=True):
            row["pass"] = passed
        return {
            "cohort": cohort, "snapshot": metadata, "config_version": 1,
            "promptfoo": version,
            "config_sha256": sha256((CONFIG / "assert.mjs").read_bytes()).hexdigest(),
            "lock_sha256": sha256((CONFIG / "package-lock.json").read_bytes()).hexdigest(),
            "discrepancies": differences, "summary": summary, "cases": rows[:len(cases)],
            "controls": [{"case": r["case"], "pass": r["pass"]} for r in rows[len(cases):]],
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cohort", choices=SNAPSHOTS)
    args = parser.parse_args()
    print(json.dumps(replay(args.cohort), sort_keys=True, indent=2, allow_nan=False))
