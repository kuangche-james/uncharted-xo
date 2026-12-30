"""Rebuild the two M6 reports offline, without writing any reference files (#266)."""

import argparse
import sys
from pathlib import Path

from offline import deny_network


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", nargs="?", type=Path, default=Path(__file__).resolve().parents[2])
    root = parser.parse_args().root.resolve()
    # Install the filter before importing Polars or starting any worker threads.
    deny_network()
    print("Network denied (IPv4 and IPv6 probes passed)", flush=True)
    from analytics import review_report

    # #258 validates the #256 manifest and all its files before calculating anything.
    if review_report.main([str(root), "--check"]):
        return 1

    import production_report

    report = production_report.build_report(root)
    outputs = {
        "production-sample.json": production_report.render_json(report),
        "production-sample.md": production_report.render_markdown(report),
    }
    for name, text in outputs.items():
        path = root / production_report.EVIDENCE / name
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"{path}: expected a regular file")
        expected = text.encode("utf-8")
        with path.open("rb") as stream:
            if stream.read(len(expected) + 1) != expected:
                raise ValueError(f"{path}: differs from frozen calculation")
    if report["coverage"]["ask_owner"]:
        raise ValueError("production sample coverage requires owner review")
    print("OK production-sample.json and production-sample.md")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError, ValueError, KeyError) as error:
        sys.exit(f"Rebuild failed: {error}")
