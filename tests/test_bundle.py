# SPDX-License-Identifier: MIT
"""The bank's bundle (tools/build_bundle.py, clinical-cme#801), on made-up banks."""

import gzip
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for folder in (ROOT, os.path.join(ROOT, "tools")):
    if folder not in sys.path:
        sys.path.insert(0, folder)

import build_bundle  # noqa: E402 -- in tools/

import check  # noqa: E402 -- at the repository's root
from tests.test_check import claim  # noqa: E402

ROUND = "ab" * 8


class ABank(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)

    def put(self, folder, rows, sub="RHEUM-01b"):
        path = os.path.join(self.root, folder, sub.split("-")[0], sub + ".jsonl")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("".join(json.dumps(r) + "\n" for r in rows))
        return path

    def checked(self):
        return check.check([os.path.join(self.root, "claims")], root=self.root)[0]


class TheBundle(ABank):
    def bank(self):
        note = {"at": "2026-12-01", "note": "A note for the signing page."}
        self.put("claims", [claim(comments=[note]), claim(id="c2")])
        self.put("claims", [claim(id="c3", point="CARD-01a")], sub="CARD-01a")
        reading = {"claim": "c3", "point": "CARD-01a", "round": ROUND, "date": "2026-12-02"}
        self.put("readings", [dict(reading, verdict="agree")], sub="CARD-01a")

    def run_tool(self):
        out = os.path.join(self.root, "out.gz")
        said = io.StringIO()
        with redirect_stdout(said):
            code = build_bundle.main(
                ["--root", self.root, "--out", out, "--commit", "f" * 40, "--date", "2026-12-23"]
            )
        return code, json.loads(said.getvalue()), out

    def test_it_holds_every_claim_and_reading_and_no_note(self):
        self.bank()
        code, said, out = self.run_tool()
        self.assertEqual((code, said["claims"], said["readings"]), (0, 3, 1))
        with open(out, "rb") as fh:
            data = fh.read()
        head, _, body = gzip.decompress(data).partition(b"\n")
        head, rows = json.loads(head), [json.loads(x) for x in body.splitlines()]
        self.assertEqual(head["sha256"], hashlib.sha256(body).hexdigest())
        self.assertEqual((head["v"], head["commit"], head["claims"]), (1, "f" * 40, 3))
        self.assertEqual([r.get("id") for r in rows], ["c3", "c1", "c2", None])
        self.assertNotIn("comments", rows[1])
        self.assertEqual(rows[3]["claim"], "c3")
        self.assertEqual(build_bundle.build(self.root, "f" * 40, "2026-12-23")[0], data)

    def test_a_bank_that_does_not_check_clean_is_not_bundled(self):
        self.bank()
        self.put("claims", [claim(statement="")])
        code, said, out = self.run_tool()
        self.assertEqual(code, 1)
        self.assertTrue(said["problems"])
        self.assertFalse(os.path.exists(out))


if __name__ == "__main__":
    unittest.main()
