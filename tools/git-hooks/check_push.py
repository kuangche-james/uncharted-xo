"""Bounded checks for the refs on Git's pre-push stdin."""
import json
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "fast-checks"))
from run import quick_lints


def run(args, deadline):
    remaining = min(4, deadline - time.monotonic())
    if remaining <= 0:
        raise TimeoutError("push check budget exhausted")
    with subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, start_new_session=True) as child:
        try:
            out, err = child.communicate(timeout=remaining)
        except subprocess.TimeoutExpired:
            os.killpg(child.pid, signal.SIGKILL)
            raise TimeoutError(f"{args[0]} timed out") from None
    return child.returncode, os.fsdecode(out), os.fsdecode(err)


def git(deadline, *args):
    status, out, err = run(["git", *args], deadline)
    if status:
        raise OSError(err.strip() or "git failed")
    return out


def refuses(command, deadline, *, frozen=False):
    try:
        status, out, err = run(["bash", "-c", command], deadline)
    except OSError as error:
        print(f"pre-push: skipped {command} ({error})", file=sys.stderr)
        return False
    # These lints write findings to stdout. uvx setup errors can also exit 1.
    diagnostic = err.startswith(("docs/", "M4:", "PR ")) if frozen else out.strip()
    if diagnostic and (status == 1 or (status == 2 and command.endswith("tools/shell/shell-lint"))):
        print(f"pre-push: {command} found problems", out, err, sep="\n", file=sys.stderr)
        return True
    if status:
        print(f"pre-push: skipped {command} (exit {status})", err, file=sys.stderr)
    return False


def reviewing(ref, old, deadline):
    """Match the destination, including when gh defaults to a different repository."""
    branch = ref.removeprefix("refs/heads/")
    if branch == ref or not old.strip("0") or os.getenv("ALLOW_STALE_REVIEW") == "1":
        return False
    target = re.fullmatch(
        r"(?:(?:https|ssh)://(?:[^/]+@)?github[.]com(?::[0-9]+)?/|git@github[.]com:)"
        r"([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+?)(?:[.]git)?/?", sys.argv[2], re.I,
    )
    if not target:
        print(f"pre-push: skipped review for {branch} (unknown GitHub destination)", file=sys.stderr)
        return False
    try:
        status, out, _ = run(["gh", "pr", "list", f"--repo=github.com/{target[1]}",
                              f"--head={branch}", "--json",
                              "headRefOid,isCrossRepository,statusCheckRollup"], deadline)
        if status:
            raise OSError(f"gh exited {status}")
        pulls = json.loads(out)
        if not isinstance(pulls, list):
            raise ValueError("expected a list of PRs")
    except (OSError, ValueError, RecursionError) as error:
        print(f"pre-push: skipped review for {branch} ({error})", file=sys.stderr)
        return False

    for index, pr in enumerate(pulls, 1):
        if (not isinstance(pr, dict) or not isinstance(pr.get("headRefOid"), str)
                or not isinstance(pr.get("statusCheckRollup"), list)):
            print(f"pre-push: skipped unreadable PR {index} for {branch}", file=sys.stderr)
            continue
        if pr["headRefOid"] != old or pr.get("isCrossRepository"):
            continue
        for i, check in enumerate(pr["statusCheckRollup"], 1):
            if isinstance(check, dict) and check.get("__typename") == "StatusContext":
                continue
            if (not isinstance(check, dict) or not isinstance(check.get("name"), str)
                    or not isinstance(check.get("status"), str)):
                print(f"pre-push: skipped unreadable check {i} for {branch}", file=sys.stderr)
                continue
            name = check["name"]
            if name.startswith("Review:") and check["status"] == "IN_PROGRESS":
                print(f"pre-push: {name!r} running on {branch}. Wait or use "
                      "ALLOW_STALE_REVIEW=1 git push to override.", file=sys.stderr)
                return True
    return False


# These inputs are enumerated directly by frozen.py, actionlint or shell globs.
# An ignored local file there can change the result even when git status is clean.
FROZEN = ("docs/reviews/m4/", "docs/reviews/m5/")
DIRECT = (*FROZEN, ".github/workflows/", "infra/gcp/", "omarchy/bin/", "omarchy/hooks/",
          "omarchy/test/", "exact-app/scripts/", "exact-app/test/")


def main():
    os.environ.update(UV_OFFLINE="1", RUFF_NO_CACHE="true",
                      GIT_OPTIONAL_LOCKS="0")
    deadline = time.monotonic() + 13
    for number, line in enumerate(sys.stdin, 1):
        # Git separates fields with ASCII spaces. Other whitespace is legal in refs.
        fields = line.rstrip("\n").split(" ")
        if len(fields) != 4 or not all(fields):
            print(f"pre-push: skipped malformed ref {number}", file=sys.stderr)
            continue
        _, tip, ref, old = fields
        if not tip.strip("0"):
            continue
        if reviewing(ref, old, deadline):
            return 3
        try:
            if (git(deadline, "diff", "--no-ext-diff", "--name-only", tip, "--")
                    or git(deadline, "ls-files", "--others", "--exclude-standard")
                    or git(deadline, "ls-files", "--others", "--", *DIRECT)):
                print(f"pre-push: skipped lints and frozen evidence for {ref} "
                      f"(working tree differs from {tip[:10]})", file=sys.stderr)
                continue
            if not old.strip("0"):
                old = git(deadline, "merge-base", "origin/main", tip).strip()
            paths = git(deadline, "diff", "--name-only", "-z", "--no-renames", old, tip, "--")
        except OSError as error:
            print(f"pre-push: skipped lints and frozen evidence for {ref} ({error})", file=sys.stderr)
            continue
        paths = paths.split("\0")
        if any(path.startswith(FROZEN) for path in paths):
            if refuses("python3 -B tools/evidence/frozen.py", deadline, frozen=True):
                return 3
        for command in quick_lints(paths):
            if refuses(command, deadline):
                return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
