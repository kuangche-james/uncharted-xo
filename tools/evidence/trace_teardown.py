"""Report what a telemetry demo left on this host. Reads only, and stops or deletes nothing."""

import argparse
import json
import os
import re
from contextlib import suppress
from pathlib import Path

if __package__:
    from . import trace_bundle
else:
    import trace_bundle

# Every demo process names one of these folders or the Jaeger configuration.
DEMO = re.compile(r"/(xo-(?:host|replay|rebuild|demo))[-.]|/evidence/host/jaeger\.yaml$")
GONE = FileNotFoundError, ProcessLookupError


def _fail(error):
    raise error


def _listeners(folder):
    """Count the listening TCP sockets that one process holds."""
    held = set()
    for fd in (folder / "fd").iterdir():
        with suppress(FileNotFoundError):  # Closed since it was listed.
            held.add(os.readlink(fd))
    count = 0
    for name in ("tcp", "tcp6"):
        table = folder / "net" / name
        if name == "tcp6" and not table.exists():
            continue  # The host has IPv6 switched off.
        for row in table.read_text().splitlines()[1:]:
            fields = row.split()
            count += fields[3] == "0A" and f"socket:[{fields[9]}]" in held
    return count


def _callers(proc, unread):
    """This check and the shells that started it, which can quote a demo path."""
    pid, found = str(os.getpid()), set()
    while pid != "0":
        try:
            status = (proc / pid / "status").read_text()
        except OSError:
            # A check that cannot see even itself would also miss the demo.
            unread.append(f"process {pid}")
            break
        found.add(pid)
        pid = re.search(r"^PPid:\s*(\d+)$", status, re.MULTILINE)[1]
    return found


def processes(proc, unread):
    found = []
    callers = _callers(proc, unread)
    try:
        listed = sorted((p for p in proc.iterdir() if p.name.isdecimal()), key=lambda p: int(p.name))
    except OSError:
        unread.append("process list")
        return found
    for folder in listed:
        if folder.name in callers:
            continue
        try:
            args = (folder / "cmdline").read_bytes().decode(errors="replace").split("\0")
        except GONE:
            continue
        except OSError:
            unread.append(f"process {folder.name}")
            continue
        if any(DEMO.search(arg) for arg in args):
            try:
                listeners = _listeners(folder)
            except OSError:
                if not folder.exists():
                    continue
                listeners = None
            found.append({"pid": int(folder.name), "listeners": listeners})
    return found


def _size(path):
    if path.is_symlink() or not path.is_dir():
        return path.lstat().st_size
    return sum((folder / name).lstat().st_size
               for folder, _, names in path.walk(on_error=_fail) for name in names)


def folders(roots, unread):
    """Total the demo folders by kind. Their random suffixes stay out of the report."""
    kinds = {}
    for root in roots:
        try:
            paths = list(root.iterdir())
        except OSError:
            unread.append(f"folder {root}")
            continue
        for path in paths:
            if not (match := DEMO.search(f"/{path.name}")):
                continue
            try:
                size = _size(path)
            except OSError as error:
                if isinstance(error, GONE) and not os.path.lexists(path):
                    continue
                size = None
            row = kinds.setdefault(match[1], {"kind": match[1], "count": 0, "bytes": 0})
            row["count"] += 1
            row["bytes"] = None if None in (size, row["bytes"]) else row["bytes"] + size
    return [kinds[kind] for kind in sorted(kinds)]


def main(argv=None, *, proc=Path("/proc"), roots=(Path("/dev/shm"), Path("/tmp"))):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--platform", required=True, choices=trace_bundle.PLATFORMS)
    args = parser.parse_args(argv)
    unread = []
    found = {"processes": processes(proc, unread), "folders": folders(roots, unread)}
    state = "partial" if any(found.values()) else "unverifiable" if unread else "verified"
    print(json.dumps({"state": state, "platform": args.platform, **found, "unread": unread}))
    return 0 if state == "verified" else 1


if __name__ == "__main__":
    raise SystemExit(main())
