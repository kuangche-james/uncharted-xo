"""Offline query responses for #272. The live stack requires separate approval."""

import unittest

from host.check import verify_readback


class HostReadback(unittest.TestCase):
    def test_only_the_child_has_a_reference_to_the_root(self):
        trace = "a" * 32
        root, child = "b" * 16, "c" * 16
        source = {
            "traceId": trace,
            "spanId": root,
            "name": "review",
            "startTimeUnixNano": "10000000",
            "endTimeUnixNano": "15000000",
        }
        reply = dict(source, spanId=child, name="reply", parentSpanId=root)
        stored = {
            "traceID": trace,
            "spanID": root,
            "operationName": "review",
            "references": [],
            "startTime": 10000,
            "duration": 5000,
        }
        link = {"refType": "CHILD_OF", "traceID": trace, "spanID": root}
        result = {
            "traceID": trace,
            "spans": [dict(stored, spanID=child, operationName="reply", references=[link]), stored],
        }
        verify_readback(result, [source, reply])
        for invalid in ("", {}, [{"refType": None}]):
            with self.subTest(invalid=invalid):
                stored["references"] = invalid
                with self.assertRaisesRegex(RuntimeError, "span 2: .*references"):
                    verify_readback(result, [source, reply])
        stored["references"] = []
        result["spans"][0]["references"].append({"refType": None})
        with self.assertRaisesRegex(RuntimeError, "span 1: .*references"):
            verify_readback(result, [source, reply])
