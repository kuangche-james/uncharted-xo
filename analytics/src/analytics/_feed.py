"""Download one live Feed in a process the Writer can stop even during DNS or TLS."""

import sys

import httpx

HTTP_TIMEOUT = httpx.Timeout(10.0, connect=5.0)


if __name__ == "__main__":
    response = httpx.get(sys.argv[1], timeout=HTTP_TIMEOUT)
    response.raise_for_status()
    sys.stdout.buffer.write(response.content)
