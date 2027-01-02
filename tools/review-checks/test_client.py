"""The parts of the real client that a fake GitHub can't show, against a local server."""

import io
import json
import threading
import unittest
import zipfile
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit

from client import GitHub


def packed(text):
    file = io.BytesIO()
    with zipfile.ZipFile(file, "w") as archive:
        archive.writestr("sealed.json", text)
    return file.getvalue()


def artifact(number):
    return {"id": number, "name": "x", "expired": False, "size_in_bytes": 9}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlsplit(self.path)
        self.server.seen.append((url.path, self.headers.get("Authorization")))
        if url.path == "/repos/o/r/issues/1/comments":
            page = int(parse_qs(url.query)["page"][0])
            self.answer([{"id": n} for n in range(100 if page == 1 else 3)])
        elif url.path == "/repos/o/r/actions/artifacts":
            self.answer({"artifacts": [artifact(3), artifact(1), artifact(2)]})
        elif url.path == "/repos/o/r/actions/runs/7/artifacts":
            kept = {"kept": [1], "gone": [3], "broken": [2], "none": []}
            [name] = parse_qs(url.query)["name"]
            self.answer({"artifacts": [artifact(number) for number in kept[name]]})
        elif url.path.endswith("/3/zip"):
            self.send_error(410)
        elif url.path.endswith("/zip"):
            self.send_response(302)
            self.send_header("Location", "/storage1" if "/1/" in url.path else "/storage2")
            self.end_headers()
        elif url.path == "/storage1":
            self.answer(packed("kept"))
        elif url.path == "/storage2":
            self.answer(packed("kept").replace(b"kept", b"kapt", 1))  # wrong checksum
        elif url.path == "/repos/o/r/pulls/1":
            self.send_response(200)
            self.send_header("Content-Length", "99")
            self.end_headers()
            self.wfile.write(b"{")
        else:
            self.send_error(422)

    def do_POST(self):
        self.send_error(500)

    def answer(self, content):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(content if type(content) is bytes else json.dumps(content).encode())

    def log_message(self, *args):
        pass


class Client(unittest.TestCase):
    def setUp(self):
        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.server.seen = []
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.github = GitHub("o/r", "t0ken", f"http://127.0.0.1:{self.server.server_port}")

    def test_it_reads_every_page(self):
        self.assertEqual(len(self.github.issue_comments(1)), 103)

    def test_a_download_drops_the_token_and_a_broken_file(self):
        self.assertEqual(self.github.artifact_texts("x"), ["kept"])
        tokens = {path: token for path, token in self.server.seen}
        self.assertIsNone(tokens["/storage1"])
        self.assertEqual(tokens["/repos/o/r/actions/artifacts/1/zip"], "Bearer t0ken")

    def test_what_this_run_kept_is_read_whole_or_not_at_all(self):
        """Unlike above, a gap is an error: it must not pass for nothing kept (#338)."""
        self.github.run_id = "7"
        self.assertEqual(self.github.run_artifact_texts("kept"), ["kept"])
        self.assertEqual(self.github.run_artifact_texts("none"), [])
        for name in ("gone", "broken"):
            with self.subTest(name), self.assertRaises(OSError):
                self.github.run_artifact_texts(name)

    def test_an_answer_that_was_cut_off_is_a_connection_error(self):
        with self.assertRaises(OSError):
            self.github.pull_request(1)

    def test_a_commit_that_is_gone_has_no_checks(self):
        self.assertEqual(self.github.check_runs("d" * 40), [])

    def test_a_run_that_cannot_be_cancelled_stops_nothing_else(self):
        self.github.cancel_workflow_run(7)


if __name__ == "__main__":
    unittest.main()
