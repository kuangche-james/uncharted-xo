"""run.py [--base COMMIT] [--list]: the fast checks this branch needs, here and in CI (#289).

Runs the suites that the changes since COMMIT (origin/main) can affect, files not committed
yet included, and says why it skipped the others. If it can't tell, it runs them all.
Exits 1 if a suite failed. Needs the tools that tools/cloud/check.sh looks for.
"""

import argparse
import os
import signal
import subprocess
import sys
import tempfile
import time
from contextlib import suppress
from fnmatch import fnmatchcase
from pathlib import Path
from typing import NamedTuple

REPO = Path(__file__).resolve().parents[2]
sys.path.append(str(REPO / "tools/evidence"))

from docs_only import docs_only, is_doc

SHELLCHECK = "uvx --from shellcheck-py==0.12.0.1 shellcheck"
# Test files side by side, where GNU parallel is installed. Not the tests within a file: with
# bats 1.13 and bash 5.3 those ignore SIGINT, so the ones that send it fail.
JOBS = ('$(parallel --version 2>/dev/null </dev/null | grep -q "^GNU parallel" &&'
        ' echo "--jobs $(nproc) --no-parallelize-within-files")')

# How long one command may take. The slowest takes 4 minutes, or 8 without GNU parallel.
SECONDS = int(os.environ.get("FAST_CHECKS_SECONDS", "900"))
# A suite never gets the Git variables of this command's own caller.
NO_GIT = {name: value for name, value in os.environ.items() if not name.startswith("GIT_")}
SIGNALS = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)

# No suite reads these either, though a change to them is not docs-only.
UNREAD = ("docs/*", ".agents/*")
# Except these docs, which tools/evidence/ (#256, #270, #341) and analytics/review_report.py (#258) check.
FROZEN = ("docs/evidence/m6/*", "docs/reviews/m4/*", "docs/reviews/m5/*")
CHECKED = (
    *FROZEN, "docs/evidence/m7/*", "docs/reviews/m6/diff-cover-trial/*",
    "docs/reviews/README.md", "tools/evidence/diff-cover-trial.md",
)
# The analytics suite runs the offline rebuild with the locked Polars installation.
REBUILD = tuple(f"tools/evidence/{name}.py" for name in (
    "rebuild", "offline", "production_report", "frozen", "production_sample",
    "docs_only", "review_attempts",
))


class Lint(NamedTuple):
    """The hook can run this command. Only the full run prepares dependencies."""
    quick: str
    full: str | None = None


RUFF = "ruff check ."

# Each suite: the paths it depends on, and its commands. `*` crosses folders. A path that no
# suite names, such as this file, runs them all. Quick suites come first.
SUITES = {
    # All workflows, since they take a second. actionlint finds shellcheck on PATH.
    # 1.7.12 doesn't know GitHub's `queue` key.
    "workflows": (
        [".github/workflows/*"],
        [Lint("uvx --from actionlint-py==1.7.12.25 --with shellcheck-py==0.12.0.1 actionlint"
              " -ignore 'unexpected key \"queue\"'")],
    ),
    "fast-checks": (
        ["tools/fast-checks/test_run.py", "tools/evidence/docs_only.py",
         ".github/workflows/fast-checks.yml"],
        ["python3 -B -m unittest discover -s tools/fast-checks"],
    ),
    "git-hooks": (
        ["tools/git-hooks/*", "tools/evidence/*", "tools/shell/shell-lint", *FROZEN],
        ["python3 -B -m unittest discover -s tools/git-hooks"],
    ),
    "review-checks": (
        ["tools/review-checks/*", "tools/evidence/*", *CHECKED, ".gitignore",
         ".github/workflows/claude.yml",
         ".github/workflows/review-checks*.yml"],
        ["python3 -B -m unittest discover -s tools/evidence",
         "python3 -B -m unittest discover -s tools/review-checks"],
    ),
    "pr-analysis": (
        ["tools/pr-analysis/*", ".github/workflows/analytics-ci.yml"],
        [Lint(f"{SHELLCHECK} tools/pr-analysis/test.sh"), "tools/pr-analysis/test.sh"],
    ),
    "shell-standards": (
        ["omarchy/*", "infra/*", "exact-app/scripts/*", "tools/shell/*", "tools/cloud/*"],
        # The lint reads this repository, so it doesn't get the stand-in that run() makes.
        [Lint("env -u GIT_DIR -u GIT_INDEX_FILE tools/shell/shell-lint"),
         Lint(f"{SHELLCHECK} tools/shell/cleanup.sh tools/shell/test/run.sh"
              " tools/cloud/check.sh tools/cloud/test/run.sh"),
         "tools/shell/test/run.sh",
         "tools/cloud/test/run.sh"],
    ),
    "exact-app": (
        ["exact-app/*", "analytics/*"],
        [Lint(f"{SHELLCHECK} exact-app/scripts/*.sh exact-app/test/*.sh exact-app/test/*.bats"),
         "exact-app/test/run.sh"],
    ),
    "infra": (
        ["infra/*", "tools/shell/*"],
        [Lint(f"{SHELLCHECK} infra/gcp/*.sh infra/gcp/test/run.sh infra/gcp/test/*.bash"
              " infra/gcp/test/bin/gcloud infra/gcp/test/curl-bin/curl"),
         # One at a time: some of these tests listen on the real ports 5900 and 6080.
         "infra/gcp/test/run.sh"],
    ),
    "analytics": (
        ["analytics/*", *FROZEN, *REBUILD],
        [Lint(f"cd analytics && .venv/bin/{RUFF} --no-fix --no-fix-only",
              f"cd analytics && uv sync --locked && uv run {RUFF}"),
         "cd analytics && uv run pytest"],
    ),
    # setup.sh and its tests, which use the analytics environment and exact-app/'s files.
    # capture-evidence.sh reads the image pin.
    "omarchy": (
        ["omarchy/*", "tools/shell/*", "analytics/*", "exact-app/*", "infra/gcp/arch-boxes.pin"],
        [Lint(f"{SHELLCHECK} omarchy/setup.sh omarchy/exact-build.sh omarchy/gate-report.sh"
              " omarchy/capture-evidence.sh omarchy/bin/* omarchy/hooks/* omarchy/test/*.sh"
              " omarchy/test/*.bash"),
         Lint(f"{SHELLCHECK} -s sh omarchy/config/profile.sh"),
         "cd analytics && uv sync --locked",
         f"omarchy/test/run.sh {JOBS}"],
    ),
}


def git(*args):
    done = subprocess.run(["git", *args], cwd=REPO, check=True, capture_output=True)
    return done.stdout.decode(errors="backslashreplace")


def why(error):
    return os.fsdecode(getattr(error, "stderr", None) or b"").strip() or error


def changed_paths(base):
    """What differs from where this branch left BASE. A moved file counts at both paths."""
    fork = git("merge-base", base, "HEAD").strip()
    tracked = git("diff", "--name-only", "--no-renames", "-z", fork)
    return (tracked + git("ls-files", "--others", "--exclude-standard", "-z")).split("\0")[:-1]


def matches(path, patterns):
    return any(fnmatchcase(path, pattern) for pattern in patterns)


def quick_lints(paths):
    # Frozen records are analytics test inputs. Changing them alone needs no Python lint.
    paths = [path for path in paths if not matches(path, FROZEN)]
    for patterns, commands in SUITES.values():
        if any(matches(path, patterns) for path in paths):
            for command in commands:
                if isinstance(command, Lint):
                    yield command.quick


def select(base):
    """Why each suite runs: {suite: reason}, and whether the change is docs-only."""
    try:
        paths = changed_paths(base)
    except (OSError, subprocess.CalledProcessError) as error:
        reason = f"can't tell what changed since {base}: {why(error)}"
        return dict.fromkeys(SUITES, reason), False
    code = [
        path for path in paths
        if matches(path, CHECKED) or not (is_doc(path) or matches(path, UNREAD))
    ]
    selected = {}
    for path in code:
        users = [name for name, (patterns, _) in SUITES.items() if matches(path, patterns)]
        for name in users or SUITES:
            selected.setdefault(name, path if users else f"{path} could affect any suite")
    return selected, docs_only(paths)


def contents(folder):
    return {path: path.read_bytes() for path in folder.rglob("*") if path.is_file()}


def run(commands):
    """The first command that fails, and how, or None. Each runs as if from a Git hook, whose
    variables name a throwaway repository here, and fails if that changes (#363)."""
    with tempfile.TemporaryDirectory() as stand_in:
        try:
            make = ["git", "init", "-q", stand_in]
            subprocess.run(make, env=NO_GIT, check=True, capture_output=True)
        except (OSError, subprocess.CalledProcessError) as error:
            return f"can't make a throwaway Git repository: {why(error)}"
        git_dir = Path(stand_in, ".git")
        env = NO_GIT | {"GIT_DIR": str(git_dir), "GIT_INDEX_FILE": str(git_dir / "index")}
        before = contents(git_dir)
        for command in commands:
            if isinstance(command, Lint):
                command = command.full or command.quick
            failure = run_one(command, env)
            if contents(git_dir) != before:
                return (f"{failure or f'`{command}` passes'}, but would change the caller's Git"
                        " repository (CODING_STANDARDS.md, Tests never touch the caller's Git setup)")
            if failure:
                return failure
    return None


def run_one(command, env):
    print(f"$ {command}", flush=True)
    # In a session of its own, so that whatever it started can be stopped with it.
    suite = subprocess.Popen(["bash", "-c", command], cwd=REPO, env=env, start_new_session=True)
    try:
        status = suite.wait(SECONDS)
    except subprocess.TimeoutExpired:
        stop(suite)
        return f"`{command}` still running after {SECONDS} seconds"
    except SystemExit:  # from on_signal
        stop(suite)
        raise
    if status:
        return f"`{command}` exits {status}"
    return None


def stop(suite):
    """Ends all that the suite started: 5 seconds to clean up, then by force."""
    deadline = time.monotonic() + 5
    try:
        with suppress(ProcessLookupError):  # nothing is left
            os.killpg(suite.pid, signal.SIGTERM)
            while time.monotonic() < deadline:
                suite.poll()
                os.killpg(suite.pid, 0)
                time.sleep(0.1)
    finally:  # also when on_signal ends the wait
        with suppress(ProcessLookupError):
            os.killpg(suite.pid, signal.SIGKILL)
        suite.wait()


def on_signal(number, _):
    for again in SIGNALS:
        signal.signal(again, signal.SIG_IGN)
    sys.exit(128 + number)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--base", default="origin/main", help="the commit to compare with")
    parser.add_argument("--list", action="store_true", help="show the choice, run nothing")
    args = parser.parse_args()

    for number in SIGNALS:
        signal.signal(number, on_signal)
    selected, only_docs = select(args.base)
    summary = []
    failed = False
    for name, (patterns, commands) in SUITES.items():
        if name not in selected:
            summary.append(f"skipped   {name:16} no change it checks under {', '.join(patterns)}")
        elif args.list:
            summary.append(f"selected  {name:16} {selected[name]}")
        else:
            print(f"\n== {name}: {selected[name]}", flush=True)
            start = time.monotonic()
            failure = run(commands)
            failed = failed or bool(failure)
            took = f"{time.monotonic() - start:.0f}s"
            label = "FAILED" if failure else "passed"
            summary.append(f"{label:9} {name:16} {took:5} {failure or selected[name]}")
    print("\nFast checks:", *summary, sep="\n")
    if only_docs:
        print("This change is docs-only, as tools/evidence/docs_only.py defines it.")
    print("Never run here, too slow: omarchy/test/container.sh, omarchy/test/systemd.sh and exact-app/scripts/check.sh.")
    if failed:
        print("If a tool is missing, tools/cloud/check.sh names the repair.")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
