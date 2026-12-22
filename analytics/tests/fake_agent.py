"""A stand-in for `bun exact.mjs agent linux --stdin --json` in test_e2e.py: one op per line
on stdin, one JSON line per op on stdout, the way Exact's drive answers at the pin.

Like the HUD, a tap POSTs /filter to the Writer, and `clock data` or `clock +N` re-reads
/kpi, so `state k` answers what the HUD last fetched. Run as a script, never imported:

    python fake_agent.py --writer-url URL [--signal-at OP --signal INT|TERM|HUP] [--error-at OP]
        [--build-lock FILE] [--stale-hud] [--stale-tree] --stdin --json --size WxH --storage NAME --reset-storage
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import signal
import subprocess
import sys
import urllib.request
from pathlib import Path

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # loopback only
PNG_1X1 = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c489"
    "0000000d49444154789c6360000002000154a24f1d0000000049454e44ae426082"
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--writer-url", required=True)
    parser.add_argument("--signal-at", help="send --signal to the parent when this op arrives")
    parser.add_argument("--signal", choices=["INT", "TERM", "HUP"], default="INT")
    parser.add_argument("--build-lock", help="at --signal-at, be in a long build that locks this")
    parser.add_argument("--error-at", help="answer this op with an error, as Exact does")
    parser.add_argument("--stale-hud", action="store_true", help="never re-read /kpi")
    parser.add_argument("--stale-tree", action="store_true", help="a tree that never redraws")
    parser.add_argument("--stdin", action="store_true")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--size")
    parser.add_argument("--storage")
    parser.add_argument("--reset-storage", action="store_true")
    args = parser.parse_args()
    if not (args.stdin and args.json and args.size == "960x1080" and args.reset_storage):
        print(f"fake agent: launched with the wrong flags: {sys.argv[1:]}", file=sys.stderr)
        return 2
    store = Path(os.environ["HOME"]) / ".cache" / "exact" / "app-id" / "agent" / args.storage
    store.mkdir(parents=True, exist_ok=True)  # where Exact keeps a named store on Linux
    lock = Path(os.environ["HOME"]) / ".cache" / "exact" / "agent-store-locks" / "linux"
    (lock / "this_machine" / "app-id" / args.storage).mkdir(parents=True)  # and its lock

    def writer(method: str, path: str, body: dict[str, object] | None = None) -> dict:
        data = None if body is None else json.dumps(body).encode()
        request = urllib.request.Request(args.writer_url + path, data=data, method=method)
        with OPENER.open(request, timeout=5) as response:
            return json.loads(response.read())

    kpi: dict = {"captured_at": None}  # a drive answers before its first data, as Exact's does
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        if line == args.signal_at:
            build = None
            if args.build_lock:  # a child holds the lock, as Exact's automatic build does
                with open(args.build_lock, "w") as lock_file:
                    fcntl.flock(lock_file, fcntl.LOCK_EX)
                    build = subprocess.Popen(["sleep", "60"], pass_fds=[lock_file.fileno()])
            os.kill(os.getppid(), getattr(signal, f"SIG{args.signal}"))
            if build is not None:
                build.wait()
        if line == args.error_at:
            reply: dict = {"error": f"no view matches {line}"}
        elif line.startswith("tap "):
            target = line.removeprefix("tap ")
            kind, _, value = target.partition("-")
            if kind == "district":
                writer("POST", "/filter", {"district": None if value == "all" else value})
            else:
                writer("POST", "/filter", {"layer": value})
            reply = {"tapped": target}
        elif line.startswith("clock"):
            if not args.stale_hud:
                kpi = writer("GET", "/kpi")
            reply = {"clock": 0}
        elif line == "state k":
            reply = kpi
        elif line == "tree":
            state = (None if args.stale_tree else kpi.get("state")) or {
                "district": None,
                "layer": "YouBike",
            }
            title = f"{state['layer']} · {state['district'] or 'All Taipei'}"
            reply = {"nodes": [{"id": 1, "props": {"testId": "title", "text": title}}]}
        elif line.startswith("screenshot "):
            path = Path(line.removeprefix("screenshot ").strip("\"'")).resolve()
            path.write_bytes(PNG_1X1)
            reply = {"screenshot": str(path), "w": 960, "h": 1080}
        elif line == "perf":
            reply = {"sites": [{"site": 1, "evaluated": 3}], "work": {}, "resources": {}}
        elif line == "logs":
            reply = {
                "lines": [
                    "t=0 fulfil 1 (k) [HTTP 200, 2562 bytes; wall 42 ms]",
                    "t=0 request 3 (filterSent): POST http://127.0.0.1:8787/filter",
                ]
            }
        else:
            reply = {"error": f"fake agent: unknown op {line}"}
        print(json.dumps(reply, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
