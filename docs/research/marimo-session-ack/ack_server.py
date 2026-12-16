"""THROWAWAY ack sink for #117: logs every POST body with its receive time, as JSON lines.

    python ack_server.py <port> <log.jsonl>
"""

import datetime as dt
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT, LOG = int(sys.argv[1]), sys.argv[2]


class Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        body["received_at"] = dt.datetime.now(dt.UTC).isoformat()
        with open(LOG, "a") as f:
            f.write(json.dumps(body, ensure_ascii=False) + "\n")
        self.send_response(204)
        self.end_headers()

    def log_message(self, *args: object) -> None:
        pass


ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
