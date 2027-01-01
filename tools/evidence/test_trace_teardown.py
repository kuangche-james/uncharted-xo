"""Check the teardown report against real stand-ins for what a demo can leave behind."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import trace_rebuild
import trace_replay
import trace_teardown
from host import check

LISTEN = """
import socket, sys
sock = socket.create_server(("127.0.0.1", 0))
peer = socket.create_connection(sock.getsockname())
print("up", flush=True)
sys.stdin.read()
"""


class Teardown(unittest.TestCase):
    def setUp(self):
        self.temp = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def check(self, **paths):
        paths.setdefault("roots", [self.temp])
        with redirect_stdout(StringIO()) as out:
            status = trace_teardown.main(["--platform", "claude_code_cloud"], **paths)
        return status, json.loads(out.getvalue())

    def add_process(self, proc, pid, *args, parent=1):
        (proc / str(pid)).mkdir()
        (proc / str(pid) / "cmdline").write_bytes("\0".join(args).encode())
        (proc / str(pid) / "status").write_text(f"PPid:\t{parent}\n")

    def quiet_host(self):
        """A /proc that holds only this test's own process."""
        proc = self.temp / "proc"
        shutil.rmtree(proc, ignore_errors=True)
        proc.mkdir()
        self.add_process(proc, os.getpid(), "python3", "trace_teardown.py", parent=0)
        return proc

    def leave_running(self, *args):
        process = subprocess.Popen([sys.executable, "-c", LISTEN, *args], text=True,
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.enterContext(process)
        self.assertEqual(process.stdout.readline(), "up\n")
        return process

    def test_running_jaeger_and_its_listener_are_residual(self):
        jaeger = self.leave_running("--config", str(check.CONFIG))
        status, result = self.check()
        self.assertEqual((status, result["state"]), (1, "partial"))
        self.assertIn({"pid": jaeger.pid, "listeners": 1}, result["processes"])

    def test_every_demo_folder_is_counted_with_the_bytes_it_keeps(self):
        for name, size in (("xo-host-a", 0), ("xo-replay-b", 5), ("xo-rebuild-c", 7),
                           ("xo-rebuild-d", 11), ("xo-demo.e", 13), ("unrelated", 100)):
            (self.temp / name / "bundle").mkdir(parents=True)
            (self.temp / name / "bundle" / "data").write_bytes(b"x" * size)
        status, result = self.check(proc=self.quiet_host())
        self.assertEqual((status, result["state"]), (1, "partial"))
        self.assertEqual(result["folders"], [
            {"kind": "xo-demo", "count": 1, "bytes": 13},
            {"kind": "xo-host", "count": 1, "bytes": 0},
            {"kind": "xo-rebuild", "count": 2, "bytes": 18},
            {"kind": "xo-replay", "count": 1, "bytes": 5},
        ])

    def test_clean_host_is_verified(self):
        status, result = self.check(proc=self.quiet_host())
        self.assertEqual(status, 0)
        self.assertEqual(result, {"state": "verified", "platform": "claude_code_cloud",
                                  "processes": [], "folders": [], "unread": []})

    def test_shell_that_ran_the_demo_and_this_check_is_not_residual(self):
        proc = self.quiet_host()
        (proc / str(os.getpid()) / "status").write_text("PPid:\t7\n")
        self.add_process(proc, 7, "bash", "-c", "rm -rf /tmp/xo-demo.a", parent=3)
        self.add_process(proc, 3, "sh", "-c", "bash /tmp/xo-demo.a/run", parent=0)
        status, result = self.check(proc=proc)
        self.assertEqual((status, result["processes"]), (0, []))

    def test_process_that_exits_during_the_check_is_not_residual(self):
        proc = self.quiet_host()
        (proc / "12").symlink_to("gone")
        status, result = self.check(proc=proc)
        self.assertEqual((status, result["unread"]), (0, []))

    def test_process_that_exits_while_its_sockets_are_read_is_not_residual(self):
        proc = self.quiet_host()
        self.add_process(proc, 12, "jaeger", "--config", str(check.CONFIG))
        measure = trace_teardown._listeners

        def exit_first(folder):
            shutil.rmtree(folder)
            return measure(folder)

        with patch.object(trace_teardown, "_listeners", exit_first):
            status, result = self.check(proc=proc)
        self.assertEqual((status, result["processes"]), (0, []))

    def test_unreadable_parent_does_not_hide_a_running_demo(self):
        proc = self.quiet_host()
        (proc / str(os.getpid()) / "status").write_text("PPid:\t7\n")
        self.add_process(proc, 12, "jaeger", "--config", str(check.CONFIG))
        status, result = self.check(proc=proc)
        self.assertEqual((status, result["state"]), (1, "partial"))
        self.assertEqual(result["processes"], [{"pid": 12, "listeners": None}])
        self.assertEqual(result["unread"], ["process 7"])

    def test_folder_that_cannot_be_measured_is_still_counted(self):
        for name in ("xo-host-a", "xo-host-b"):
            (self.temp / name).mkdir()

        def unreadable(path, on_error):
            on_error(PermissionError())
            return []

        def unsearchable(path):
            raise PermissionError

        for name, failure in (("walk", unreadable), ("is_symlink", unsearchable)):
            with (self.subTest(name), patch.object(Path, name, failure),
                  patch("os.path.lexists", return_value=False)):
                status, result = self.check(proc=self.quiet_host())
            self.assertEqual(status, 1)
            self.assertEqual(result["folders"], [{"kind": "xo-host", "count": 2, "bytes": None}])

    def test_process_known_only_by_its_demo_folder_is_residual(self):
        proc = self.quiet_host()
        self.add_process(proc, 12, "chromium", "--user-data-dir=/dev/shm/xo-host-a/profile")
        self.add_process(proc, 13, "python3", "check.py", "/tmp/xo-demo.b/jaeger")
        self.add_process(proc, 14, "vi", "xo-host.md")
        status, result = self.check(proc=proc)
        self.assertEqual(status, 1)
        self.assertEqual([row["pid"] for row in result["processes"]], [12, 13])

    def test_command_finds_what_the_demos_really_create_on_this_host(self):
        def kinds():
            command = [sys.executable, "-B", trace_teardown.__file__, "--platform", "codex_cloud"]
            run = subprocess.run(command, capture_output=True, text=True, timeout=30,
                                 check=False)
            self.assertEqual(run.returncode, 1, run.stderr)
            return {row["kind"] for row in json.loads(run.stdout)["folders"]}

        seen = []

        def during(*args, **kwargs):
            seen.append(kinds())
            raise ValueError("stop the demo here")

        store = SimpleNamespace(instance="a", namespace="demo", ledger=[], submit=during)
        trace_replay.demonstrate(store, "codex_cloud", "a" * 40)
        with patch.object(check, "run", during), self.assertRaisesRegex(ValueError, "stop the demo"):
            trace_rebuild.demonstrate(Path("jaeger"), "codex_cloud", "a" * 40)
        with tempfile.TemporaryDirectory(dir="/tmp", prefix="xo-demo."):
            seen.append(kinds())
        for kind, found in zip(("xo-replay", "xo-rebuild", "xo-demo"), seen, strict=True):
            self.assertIn(kind, found)

    def test_unreadable_entry_is_named_and_never_reads_as_clean(self):
        proc = self.quiet_host()
        (proc / "12" / "cmdline").mkdir(parents=True)
        status, result = self.check(proc=proc)
        self.assertEqual((status, result["state"]), (1, "unverifiable"))
        self.assertEqual(result["unread"], ["process 12"])

        # A gap costs only itself. Proven leftovers still show.
        (self.temp / "xo-host-a").mkdir()
        status, result = self.check(proc=proc, roots=[self.temp / "missing", self.temp])
        self.assertEqual((status, result["state"]), (1, "partial"))
        self.assertEqual(result["folders"], [{"kind": "xo-host", "count": 1, "bytes": 0}])
        self.assertEqual(result["unread"], ["process 12", f"folder {self.temp / 'missing'}"])

    def test_process_with_unreadable_sockets_is_still_residual(self):
        proc = self.quiet_host()
        self.add_process(proc, 12, "jaeger", "--config", str(check.CONFIG))
        (proc / "12" / "fd").write_text("")
        status, result = self.check(proc=proc)
        self.assertEqual((status, result["state"]), (1, "partial"))
        self.assertEqual(result["processes"], [{"pid": 12, "listeners": None}])

    def test_check_that_cannot_see_itself_proves_nothing(self):
        proc = self.temp / "empty"
        proc.mkdir()
        status, result = self.check(proc=proc)
        self.assertEqual((status, result["state"]), (1, "unverifiable"))
        self.assertEqual(result["unread"], [f"process {os.getpid()}"])

    def test_folder_removed_during_the_check_is_not_residual(self):
        (self.temp / "xo-host-a").mkdir()
        measure = trace_teardown._size

        def remove_first(path):
            path.rmdir()
            return measure(path)

        with patch.object(trace_teardown, "_size", remove_first):
            status, result = self.check(proc=self.quiet_host())
        self.assertEqual((status, result["folders"]), (0, []))

    def test_link_with_a_demo_name_is_counted_without_following_it(self):
        (self.temp / "real").mkdir()
        (self.temp / "real" / "data").write_bytes(b"x" * 500)
        (self.temp / "xo-host-a").symlink_to(self.temp / "real")
        _, result = self.check(proc=self.quiet_host())
        self.assertEqual(result["folders"][0]["count"], 1)
        self.assertLess(result["folders"][0]["bytes"], 500)


if __name__ == "__main__":
    unittest.main()
