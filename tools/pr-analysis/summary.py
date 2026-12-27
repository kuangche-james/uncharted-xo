"""Print an advisory Actions summary for a tested checkout."""

import html
import json
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

SOURCE = "analytics/src/analytics/"
CHANGED = SOURCE + "*.py"


def run(*args, cwd=None):
    return subprocess.check_output(args, cwd=cwd, text=True, timeout=60, stderr=subprocess.DEVNULL)


def log_error(tool, error):
    # Raw stderr and exception text can contain PR data or Actions commands.
    detail = type(error).__name__
    if isinstance(error, subprocess.CalledProcessError):
        detail = f"{error.cmd[0]} exited with status {error.returncode}"
    elif isinstance(error, ET.ParseError):
        line, column = error.position
        detail += f" at line {line}, column {column}"
    print(f"{tool}: {detail}", file=sys.stderr)


def show(output):
    # File names and package names in tool output are untrusted Markdown.
    print("<pre>" + html.escape(output.rstrip()) + "</pre>")


def main(target, head, report):
    try:
        base = run("git", "merge-base", target, head).strip()
    except (OSError, subprocess.SubprocessError) as error:
        log_error("PR history", error)
        print("PR history unavailable. Both reports skipped.")
        return
    print(f"## Advisory PR analysis\n\nMerge base `{base}` → tested `{head}`\n")
    print("### Groma\n")
    config = Path(__file__).with_name("groma.toml")
    try:
        if run("groma", "--version").strip() == "groma 0.8.0":
            output = run("groma", "dry-run", "--config", config, "--base", base, "--head", head)
            show(output.partition("[Planned Comment Action]")[0])
        else:
            print("Groma: expected groma 0.8.0", file=sys.stderr)
            print("Groma error. Check the installed version.\n")
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        log_error("Groma", error)
        print("Groma error. Check the installation, version and tool logs.\n")
    print(
        "Classification uses paths and syntax. Bats and Exact contracts can be misclassified. "
        "Test churn does not establish coverage.\n"
    )
    print("### diff-cover\n")
    try:
        coverage(base, head, report)
    except (OSError, subprocess.SubprocessError, ValueError, KeyError, ET.ParseError) as error:
        log_error("diff-cover", error)
        print("diff-cover error. Check the report and tool logs.")


def coverage(base, head, report):
    diff = run(
        "git",
        "diff",
        "--no-color",
        "--no-ext-diff",
        "-U0",
        base,
        head,
        "--",
        CHANGED,
    )
    if not diff:
        print("No applicable analytics source changes.")
        return
    if not Path(report).is_file():
        print("Coverage XML unavailable.")
        return
    document = ET.parse(report)
    if document.find("packages/package/classes/class/lines") is None:
        print("Coverage XML unavailable (empty or unexpected format).")
        return
    # diff-cover ignores a changed file the report lacks, as if it had no executable lines.
    # The report lists files by their path below SOURCE, never-imported ones included.
    # coverage.py skips a few, such as symlinks and names like `a+b.py`: they end up here too.
    names = run("git", "diff", "--name-only", "--diff-filter=d", "-z", base, head, "--", CHANGED)
    measured = {entry.get("filename") for entry in document.iter("class")}
    absent = [n for n in names.split("\0") if n and n.removeprefix(SOURCE) not in measured]
    if absent:
        print("Coverage XML has no data for:\n")
        show("\n".join(absent))
        return
    with tempfile.TemporaryDirectory() as tmp:
        stats = Path(tmp) / "diff.json"
        patch = Path(tmp) / "changes.diff"
        patch.write_text(diff)
        output = run(
            "diff-cover",
            Path(report).resolve(),
            "--compare-branch",
            base,
            "--diff-file",
            patch,
            "--ignore-staged",
            "--ignore-unstaged",
            "--format",
            f"json:{stats}",
            cwd="analytics/src/analytics",
        )
        counts = json.loads(stats.read_text())
        total = counts["total_num_lines"]
        if total:
            print(
                f"{total - counts['total_num_violations']} of {total} measurable changed lines covered.\n"
            )
        else:
            print("No measurable changed lines.\n")
        show(output)


if __name__ == "__main__":
    main(*sys.argv[1:])
