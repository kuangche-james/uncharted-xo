"""Download one live Feed in a process the Writer can stop even during DNS or TLS."""

import signal
import subprocess
import sys

import httpx

FEED_DEADLINE_SECONDS = 30
HTTP_TIMEOUT = httpx.Timeout(10.0, connect=5.0)


def download(url: str) -> bytes:
    # A thread blocked in HTTPX cannot be cancelled. subprocess.run uses a
    # monotonic timeout and kills and reaps the child before raising.
    try:
        result = subprocess.run(
            [sys.executable, "-I", __file__, url],
            capture_output=True,
            check=False,
            timeout=FEED_DEADLINE_SECONDS,
        )
    except subprocess.TimeoutExpired as error:
        raise httpx.TimeoutException(f"{url} exceeded {error.timeout}s") from error
    if result.returncode:
        detail = result.stderr.decode(errors="replace").strip()
        raise httpx.HTTPError(f"{url} failed (exit {result.returncode}): {detail}")
    status, body = result.stdout.split(b"\n", 1)
    httpx.Response(int(status), request=httpx.Request("GET", url)).raise_for_status()
    return body


if __name__ == "__main__":
    # Bound an orphaned request too if the Writer itself is killed.
    signal.alarm(FEED_DEADLINE_SECONDS)
    try:
        response = httpx.get(sys.argv[1], timeout=HTTP_TIMEOUT)
    except httpx.HTTPError as error:
        sys.exit(str(error))
    # The caller raises for the status. Only a successful response needs a body.
    sys.stdout.buffer.write(f"{response.status_code}\n".encode())
    if response.is_success:
        sys.stdout.buffer.write(response.content)
