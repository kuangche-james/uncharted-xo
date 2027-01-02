"""Start the pinned disposable Jaeger host for the opt-in acceptance check."""

import argparse
import base64
import errno
import hashlib
import json
import os
import secrets
import signal
import socket
import subprocess
import tempfile
from contextlib import ExitStack
from http.client import HTTPConnection, IncompleteRead
from pathlib import Path
from time import monotonic, sleep, time_ns

BINARY_SHA256 = "c6cea66870096a0af23cce386f35bff5540c21786d71ac6ced3060b754ce4423"
CONFIG = Path(__file__).with_name("jaeger.yaml").resolve()


def credential(folder, name):
    # This opt-in host profile pins CPython 3.12 with system bcrypt support.
    import crypt

    password = secrets.token_urlsafe(32)
    hashed = crypt.crypt(password, crypt.mksalt(crypt.METHOD_BLOWFISH, rounds=1024))
    require(hashed and hashed.startswith("$2"), "bcrypt unavailable")
    (folder / name).write_text(f"{name}:{hashed}\n")
    return "Basic " + base64.b64encode(f"{name}:{password}".encode()).decode()


def ports():
    with ExitStack() as stack:
        sockets = [stack.enter_context(socket.socket()) for _ in range(3)]
        for sock in sockets:
            sock.bind(("127.0.0.1", 0))
        return [sock.getsockname()[1] for sock in sockets]


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def request(port, path, *, auth=None, data=None, timeout=2):
    connection = HTTPConnection("127.0.0.1", port, timeout=timeout)
    headers = {"Content-Type": "application/json"}
    if auth:
        headers["Authorization"] = auth
    # A socket timeout alone restarts for each chunk. This single-threaded
    # Linux runner also bounds the entire request, including slow bodies.
    def expired(*_):
        raise TimeoutError

    previous = signal.signal(signal.SIGALRM, expired)
    try:
        signal.setitimer(signal.ITIMER_REAL, timeout)
        connection.request("GET" if data is None else "POST", path, data, headers)
        response = connection.getresponse()
        body = response.read(1_000_000)
        if response.length or len(body) == 1_000_000:
            raise IncompleteRead(b"")
        return response.status, body
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)
        connection.close()


def round_trip(ingest, query, writer, reader):
    trace = secrets.token_hex(16)
    root, child = secrets.token_hex(8), secrets.token_hex(8)
    start = time_ns() - 10_000_000
    spans = [
        {
            "traceId": trace,
            "spanId": root,
            "name": "synthetic-review",
            "startTimeUnixNano": str(start),
            "endTimeUnixNano": str(start + 9_000_000),
        },
        {
            "traceId": trace,
            "spanId": child,
            "parentSpanId": root,
            "name": "synthetic-reply",
            "startTimeUnixNano": str(start + 2_000_000),
            "endTimeUnixNano": str(start + 5_000_000),
        },
    ]
    batch = {
        "resource": {
            "attributes": [
                {"key": "service.name", "value": {"stringValue": "xo-synthetic"}},
                {"key": "uncharted_xo.observation_kind", "value": {"stringValue": "synthetic"}},
            ]
        },
        "scopeSpans": [{"spans": spans}],
    }
    payload = json.dumps({"resourceSpans": [batch]}).encode()
    route = f"/api/traces/{trace}"
    for credentials in (None, reader):
        status, _ = request(ingest, "/v1/traces", auth=credentials, data=payload)
        require(status == 401, "unauthorized OTLP request was not denied")
    before = monotonic()
    status, body = request(ingest, "/v1/traces", auth=writer, data=payload)
    require(status == 200 and not json.loads(body).get("partialSuccess"), "OTLP rejected")
    for credentials in (None, writer):
        status, _ = request(query, route, auth=credentials)
        require(status == 401, "unauthorized query was not denied")
    body = poll(query, route, 200, before + 5, auth=reader)
    elapsed = monotonic() - before
    require(elapsed <= 5, "readback exceeded five seconds")
    (result,) = json.loads(body)["data"]
    verify_readback(result, spans)
    return trace, round(1000 * elapsed, 1)


def verify_readback(result, spans):
    """Match a Jaeger query result to the synthetic OTLP pair in either order."""
    require(result["traceID"] == spans[0]["traceId"], "wrong trace envelope")
    actual = result["spans"]
    # A partial trace cannot prove linkage or rule out duplicates.
    require(isinstance(actual, list) and len(actual) == 2, "expected exactly two spans")
    expected = {s["spanId"]: s for s in spans}
    for index, span in enumerate(actual, 1):
        try:
            source = expected.pop(span["spanID"], None)
            require(source is not None, "unexpected or duplicate ID")
            check_span(span, source)
        except (TypeError, KeyError, RuntimeError) as exc:
            raise RuntimeError(f"invalid query span {index}: {exc}") from None


def check_span(span, source):
    require(span["traceID"] == source["traceId"], "wrong trace")
    require(span["operationName"] == source["name"], "wrong operation")
    expected = []
    if "parentSpanId" in source:
        expected.append(
            {"refType": "CHILD_OF", "traceID": source["traceId"], "spanID": source["parentSpanId"]}
        )
    require(span["references"] == expected, "invalid references")
    for field in ("startTime", "duration"):
        require(type(span[field]) is int and span[field] > 0, f"invalid {field}")
    for field, us in [
        ("startTimeUnixNano", span["startTime"]),
        ("endTimeUnixNano", span["startTime"] + span["duration"]),
    ]:
        require(abs(int(source[field]) - 1000 * us) <= 1_000_000, "time drift exceeds 1 ms")


def inspect(query, reader, trace):
    from playwright.sync_api import Error, sync_playwright

    base = f"http://127.0.0.1:{query}"
    url = f"{base}/trace/{trace}"
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            executable_path="/usr/bin/chromium",
            timeout=12_000,
            args=["--no-proxy-server"],
            env={"HOME": os.environ["TMPDIR"], "TMPDIR": os.environ["TMPDIR"], "PATH": os.defpath},
        )
        try:
            page = browser.new_page(service_workers="block")
            denied = page.goto(url, timeout=8000)
            require(denied and denied.status == 401, "anonymous browser was not denied")
            page.close()
            page = browser.new_page(service_workers="block")

            # Jaeger returns 401 without a challenge. Attach the reader header
            # preemptively only to this origin. Never forward it on redirects.
            failed = False

            def private_request(route):
                nonlocal failed
                if not route.request.url.startswith(base + "/"):
                    route.abort()
                    return
                try:
                    response = route.fetch(
                        headers={"Authorization": reader}, max_redirects=0, timeout=8000
                    )
                    route.fulfill(response=response)
                    return
                except Error:
                    # A Playwright fetch exception can contain the Authorization header.
                    failed = True
                route.abort()

            page.route("**/*", private_request)
            opened = page.goto(url, timeout=25000)
            require(opened and opened.status == 200, "reader UI failed")
            for name in ("synthetic-review", "synthetic-reply"):
                page.get_by_text(name, exact=True).first.wait_for(timeout=12000)
            require(not failed, "reader request failed")
        except Error:
            raise RuntimeError("browser inspection failed") from None
        finally:
            browser.close()


def usage(supervisor):
    # GNU timeout has one child. Read the server counters before terminating it.
    (pid,) = subprocess.check_output(
        ["ps", "-o", "pid=", "--ppid", str(supervisor)], text=True, timeout=2
    ).split()
    proc = Path("/proc") / pid
    status = (proc / "status").read_text().splitlines()
    peak = next(int(row.split()[1]) for row in status if row.startswith("VmHWM:"))
    counters = (proc / "stat").read_text().split(") ", 1)[1].split()
    cpu = sum(map(int, counters[11:13])) / os.sysconf("SC_CLK_TCK")
    io = (proc / "io").read_text().splitlines()
    writes = next(int(row.split()[1]) for row in io if row.startswith("write_bytes:"))
    return {"cpu_seconds": cpu, "peak_rss_kib": peak, "storage_write_bytes": writes}


class PollError(ValueError):
    """A safe status or connection observation, never the response body."""


def poll(port, path, expected, deadline, *, auth=None, absent=None):
    """Return the body, or None if the last answer before the deadline was a 404 with exactly `absent`."""
    last, empty = "no response", False
    while (remaining := deadline - monotonic()) > 0:
        try:
            status, body = request(port, path, auth=auth, timeout=min(2, remaining))
        except TimeoutError:
            last = "request timed out"
            # Only a full timeout is a stall. The deadline cuts a shorter one.
            empty = empty and remaining < 2
            break
        except ConnectionRefusedError:
            last, empty = "connection refused", False
        else:
            last, empty = f"HTTP {status}", False
            if status == expected and monotonic() <= deadline:
                return body
            if status != 404:
                break
            empty = body == absent
        sleep(max(0, min(0.05, deadline - monotonic())))
    if empty:
        return None
    raise PollError(f"expected HTTP {expected}, last observation: {last}")


def stop(process, listeners):
    start = monotonic()
    process.terminate()
    try:
        process.wait(timeout=15)
    finally:
        # The watchdog can die before its child. This run owns a separate session.
        if process.returncode != 0:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait(timeout=2)
        deadline = monotonic() + 2
        for port in listeners:
            while True:
                with socket.socket() as sock:
                    sock.settimeout(0.2)
                    status = sock.connect_ex(("127.0.0.1", port))
                if status == errno.ECONNREFUSED:
                    break
                require(monotonic() < deadline, f"listener still reachable (status {status})")
                sleep(0.02)
    require(process.returncode == 0, f"unclean shutdown ({process.returncode})")
    return round(1000 * (monotonic() - start))


def interrupted(signum, frame):
    raise SystemExit(128 + signum)


def run(binary, *, exercise=None):
    with binary.open("rb") as stream:
        require(
            hashlib.file_digest(stream, "sha256").hexdigest() == BINARY_SHA256,
            "expected Jaeger 2.23.0 linux-amd64",
        )
    with tempfile.TemporaryDirectory(dir="/dev/shm", prefix="xo-host-") as root:
        folder = Path(root)
        writer = credential(folder, "writer")
        reader = credential(folder, "reader")
        ingest, query, grpc = ports()
        env = {
            "OTLP_PORT": str(ingest),
            "QUERY_PORT": str(query),
            "GRPC_PORT": str(grpc),
            "GOMEMLIMIT": "128MiB",
            "GOMAXPROCS": "2",
            "OTEL_TRACES_SAMPLER": "always_off",
        }
        # Defer cancellation until the child has a cleanup handler.
        pending = []

        def defer(signum, frame):
            pending.append(signum)

        for sig in SIGNALS:
            signal.signal(sig, defer)
        start = monotonic()
        process = subprocess.Popen(
            [
                "timeout",
                "--foreground",
                "-k",
                "12",
                "60",
                "prlimit",
                "--as=2147483648",
                "--core=0",
                "--fsize=0",
                "--cpu=30",
                str(binary),
                "--config",
                str(CONFIG),
            ],
            cwd=folder,
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        try:
            poll(query, "/", 401, start + 10)
            startup = round(1000 * (monotonic() - start))
            for sig in SIGNALS:
                signal.signal(sig, interrupted)
            if pending:
                raise SystemExit(128 + pending[0])
            if exercise is None:
                print("ready", flush=True)
                trace, latency = round_trip(ingest, query, writer, reader)
                # The browser driver also runs as a separate process.
                os.environ.clear()
                os.environ.update(PATH=os.defpath, TMPDIR=root, HOME=root)
                inspect(query, reader, trace)
                result = dict(readback_ms=latency, authenticated_browser=True)
            else:
                result = exercise(ingest, query, writer, reader)
            readings = usage(process.pid)
        finally:
            for sig in SIGNALS:
                signal.signal(sig, defer)
            shutdown = stop(process, (ingest, query, grpc))
    for sig in SIGNALS:
        signal.signal(sig, interrupted)
    if pending:
        raise SystemExit(128 + pending[0])
    require(not folder.exists(), "temporary folder remains")
    result.update(startup_ms=startup, shutdown_ms=shutdown, **readings)
    if exercise is None:
        print(json.dumps(result))
    return result


SIGNALS = (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("jaeger", type=Path, help="verified Jaeger 2.23.0 linux-amd64 executable")
    args = parser.parse_args()
    for sig in SIGNALS:
        signal.signal(sig, interrupted)
    run(args.jaeger.resolve())
