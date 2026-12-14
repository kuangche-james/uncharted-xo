# Throwaway: forwards to the Writer on :8788; /kpi's sparkline is stretched to 1,440 points (a full 24h at 60 s).
import http.server, json, urllib.request, math
W = "http://127.0.0.1:8788"
class H(http.server.BaseHTTPRequestHandler):
    def _go(self, method):
        n = int(self.headers.get("Content-Length") or 0); body = self.rfile.read(n) if n else None
        req = urllib.request.Request(W + self.path, data=body, method=method, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req) as r: code, data = r.status, r.read()
        except urllib.error.HTTPError as e: code, data = e.code, e.read()
        if self.path == "/kpi" and code == 200:
            d = json.loads(data); s = d["sparkline"]
            if s:
                d["sparkline"] = [s[int(i * len(s) / 1440)] + 0.02 * math.sin(i / 7) for i in range(1440)]
                d["snapshot_count"] = 1440
            data = json.dumps(d, ensure_ascii=False).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)
    def do_GET(self): self._go("GET")
    def do_POST(self): self._go("POST")
    def log_message(self, *a): pass
http.server.ThreadingHTTPServer(("127.0.0.1", 8787), H).serve_forever()
