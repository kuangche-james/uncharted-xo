"""Bounded checks for the refs on Git's pre-push stdin."""
import json
import os
import re
import signal
import subprocess
import sys
import time
from contextlib import suppress
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "fast-checks"))
from run import quick_lints


def run(args, deadline, limit=4):
    remaining = min(limit, deadline - time.monotonic())
    if remaining <= 0:
        raise TimeoutError("push check budget exhausted")
    with subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, start_new_session=True) as child:
        try:
            out, err = child.communicate(timeout=remaining)
        except subprocess.TimeoutExpired:
            raise TimeoutError(f"{args[0]} timed out") from None
        finally:
            if child.returncode is None:
                with suppress(ProcessLookupError):
                    os.killpg(child.pid, signal.SIGKILL)
    return child.returncode, os.fsdecode(out), os.fsdecode(err)


def git(deadline, *args):
    status, out, err = run(["git", *args], deadline)
    if status:
        raise OSError(err.strip() or "git failed")
    return out


def refuses(command, deadline, tip, *, frozen=False):
    try:
        # ShellCheck on the full Omarchy scripts can take over four seconds on a busy VM.
        status, out, err = run(["bash", "-c", command], deadline, limit=8)
    except OSError as error:
        print(f"pre-push: skipped {command} ({error})", file=sys.stderr)
        return False
    # These lints write findings to stdout. uvx setup errors can also exit 1.
    diagnostic = err.startswith(("docs/", "M4:", "PR ")) if frozen else out.strip()
    # Both shell tools exit 2 for an unreadable input even with findings on other files.
    mixed = status == 2 and (command.endswith("tools/shell/shell-lint") or " shellcheck " in command)
    if diagnostic and (status == 1 or mixed):
        verify_checkout(tip, deadline)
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
    repo = target[1]
    try:
        if active_review(repo, repo, branch, old, deadline):
            return True
        # Pushing a fork can also invalidate an authorized review in its parent.
        status, out, _ = run(["gh", "api", "--hostname", "github.com", f"repos/{repo}",
                              "--jq", '.parent.full_name // ""'], deadline)
        if status:
            raise OSError(f"gh parent lookup exited {status}")
        parent = out.strip()
        if parent:
            if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", parent):
                raise ValueError("unreadable GitHub parent")
            return active_review(parent, repo, branch, old, deadline)
    except (OSError, ValueError, RecursionError) as error:
        print(f"pre-push: skipped review for {branch} ({error})", file=sys.stderr)
    return False


def active_review(base, repo, branch, old, deadline):
    fields = "headRefOid,isCrossRepository,headRepositoryOwner,headRepository,statusCheckRollup"
    status, out, _ = run(["gh", "pr", "list", f"--repo=github.com/{base}",
                          f"--head={branch}", "--json", fields], deadline)
    if status:
        raise OSError(f"gh exited {status}")
    pulls = json.loads(out, parse_int=lambda _: None)
    if not isinstance(pulls, list):
        raise ValueError("expected a list of PRs")
    for index, pr in enumerate(pulls, 1):
        if (not isinstance(pr, dict) or not isinstance(pr.get("headRefOid"), str)
                or not isinstance(pr.get("isCrossRepository"), bool)
                or not isinstance(pr.get("statusCheckRollup"), list)):
            print(f"pre-push: skipped unreadable PR {index} for {branch}", file=sys.stderr)
            continue
        if pr["headRefOid"] != old or pr["isCrossRepository"] != (base != repo):
            continue
        if base != repo:
            try:
                source = pr["headRepositoryOwner"]["login"] + "/" + pr["headRepository"]["name"]
            except (KeyError, TypeError):
                print(f"pre-push: skipped unreadable fork on PR {index}", file=sys.stderr)
                continue
            if source.lower() != repo.lower():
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
          "omarchy/test/", "exact-app/scripts/", "exact-app/test/",
          ":(glob)analytics/**/.ruff.toml", ":(glob)analytics/**/ruff.toml",
          ":(glob)analytics/**/pyproject.toml", ":(exclude)analytics/.venv/")


def verify_checkout(tip, deadline):
    # A clean diff can hide sparse or assume-unchanged entries.
    entries = git(deadline, "ls-files", "-v", "-z").split("\0")
    if (any(entry and not entry.startswith("H ") for entry in entries)
            or git(deadline, "diff", "--no-ext-diff", "--name-only", tip, "--")
            or git(deadline, "ls-files", "--others", "--exclude-standard")
            or git(deadline, "ls-files", "--others", "--directory", "--", *DIRECT)):
        raise OSError(f"working tree differs from {tip[:10]} or cannot be verified")


def interrupted(number, _):
    raise SystemExit(128 + number)


def main():
    for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(sig, interrupted)
    os.environ.pop("RUFF_OUTPUT_FILE", None)
    os.environ.update(UV_OFFLINE="1", RUFF_NO_CACHE="true",
                      GIT_OPTIONAL_LOCKS="0")
    deadline = time.monotonic() + 13
    for number, line in enumerate(sys.stdin, 1):
        # Git separates fields with ASCII spaces. Other whitespace is legal in refs.
        fields = line.rstrip("\n").rsplit(" ", 3)
        if len(fields) != 4 or not all(fields):
            print(f"pre-push: skipped malformed ref {number}", file=sys.stderr)
            continue
        _, tip, ref, old = fields
        if not tip.strip("0"):
            continue
        if reviewing(ref, old, deadline):
            return 3
        try:
            verify_checkout(tip, deadline)
            if not old.strip("0"):
                old = git(deadline, "merge-base", "origin/main", tip).strip()
            paths = git(deadline, "diff", "--name-only", "-z", "--no-renames", old, tip, "--")
            paths = paths.split("\0")
            if any(path.startswith(FROZEN) for path in paths):
                if refuses("python3 -B tools/evidence/frozen.py", deadline, tip, frozen=True):
                    return 3
            for command in quick_lints(paths):
                if refuses(command, deadline, tip):
                    return 3
        except OSError as error:
            print(f"pre-push: skipped lints and frozen evidence for {ref} ({error})", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
