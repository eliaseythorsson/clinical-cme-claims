# SPDX-License-Identifier: MIT
"""The whole-library run's mark on a reading (clinical-cme#840; FORMAT.md, Readings): the bank's own
files may hold it, and no other way brings one in. Widgets only."""

import gzip
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for folder in (ROOT, os.path.join(ROOT, "tools"), HERE):
    if folder not in sys.path:
        sys.path.insert(0, folder)

import audit  # noqa: E402
import bank as B  # noqa: E402
import build_bundle  # noqa: E402
import quarantine as Q  # noqa: E402
from test_tools import AT, R1, R2, Bank, claim, reading, submission  # noqa: E402

import check  # noqa: E402

FILE, READINGS = "claims/RHEUM/RHEUM-01b.jsonl", "readings/RHEUM/RHEUM-01b.jsonl"
R3 = "%016x" % 3


def run_claim(cid="b3", **fields):
    out = claim(cid, **dict({"standing": "corroborated", "origin": "library"}, **fields))
    out.pop("anchor", None)
    return out


def marked(cid="b3", rnd=R1, mark="a" * 32, **fields):
    return dict(reading(cid, rnd), exact=mark, **fields)


class TheMark(Bank):
    def setUp(self):
        super().setUp()
        self.write(FILE, [claim("b1", standing="corroborated"), run_claim()])
        self.pair = [marked(), marked(rnd=R2)]
        self.write(READINGS, self.pair)

    def problems(self):
        folders = [os.path.join(self.root, f) for f in ("claims", "readings")]
        return check.check(folders, points=check.load_points(), root=self.root)[0]

    def test_the_banks_own_file_may_hold_it(self):
        self.assertEqual(self.problems(), [])
        bank, _, readings = B.read_bank(self.root)
        self.assertEqual(readings["RHEUM-01b"], self.pair)
        (record,) = [c for c in bank["claims"] if c["id"] == "b3"]
        self.assertEqual([x["exact"] for x in record["readings"]], ["a" * 32] * 2)

    def test_the_check_refuses_one_out_of_form_or_out_of_place(self):
        against = dict(reading("b3", R1, "disagree"), exact="a" * 32)
        for bad, says in (
            (marked(mark="a" * 31), "32 hex digits"),
            (marked(mark=True), "32 hex digits"),
            (against, "only on a reading that agrees"),
            (marked("b1"), "only on a claim from the library"),
        ):
            self.write(READINGS, [bad])
            self.assertIn(says, "\n".join(self.problems()))
        self.write(READINGS, self.pair)
        self.write(FILE, [claim("b1", standing="corroborated"), dict(run_claim(), exact="a" * 32)])
        self.assertIn("fields not in the format: exact", "\n".join(self.problems()))

    def test_a_submission_from_the_command_line_is_refused_it(self):
        path = os.path.join(self.root, "sub.jsonl")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(marked(rnd=R3)) + "\n")
        found, count = check.check([], submission=True, readings=[path], root=self.root)
        self.assertEqual(count, 0)
        self.assertIn("exact: the bank's own", found[0])

    def test_the_inbox_is_refused_it_and_the_marks_there_stay(self):
        out, refusals = self.merge([submission(1, R3, readings=[marked(rnd=R3)])])
        self.assertEqual(out["readings"], 0)
        self.assertIn("exact: the bank's own", json.dumps(refusals))
        self.assertEqual(self.lines(READINGS), self.pair)
        out, _ = self.merge([submission(2, R3, readings=[reading("b3", R3)])])
        self.assertEqual((out["readings"], out["problems"]), (1, []))
        self.assertEqual(self.lines(READINGS), self.pair + [reading("b3", R3)])

    def test_an_audits_file_is_refused_it(self):
        out = audit.file_readings(self.root, json.dumps(marked(rnd=R3)) + "\n")
        self.assertEqual(out["filed"], 0)
        self.assertIn("exact: the bank's own", out["refused"][0]["why"][0])
        self.assertEqual(self.lines(READINGS), self.pair)

    def test_the_quarantine_takes_no_marked_line_that_is_sound(self):
        self.write(READINGS, self.pair + [reading("b3", "anna")])
        out = Q.quarantine(self.root, at=AT)
        self.assertEqual([q["line"] for q in out["quarantined"]], [3])
        self.assertEqual(self.lines(READINGS), self.pair)

    def bundled(self):
        data, _ = build_bundle.build(self.root)
        rows = [json.loads(x) for x in gzip.decompress(data).splitlines()[1:]]
        return [r for r in rows if "claim" in r]

    def test_the_bundle_carries_it_but_not_for_a_claim_edited_since(self):
        self.assertEqual(self.bundled(), self.pair)
        before = {"at": "2026-12-20", "statement": "A widget has 4 teeth."}
        edited = run_claim(standing="checked", history=[before])
        self.write(FILE, [claim("b1", standing="corroborated"), edited])
        self.assertEqual(self.problems(), [])
        self.assertEqual(self.bundled(), [reading("b3", R1), reading("b3", R2)])


if __name__ == "__main__":
    unittest.main()
