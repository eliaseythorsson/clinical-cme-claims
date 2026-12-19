# SPDX-License-Identifier: MIT
"""tools/quarantine.py (the owner's decision of 2026-12-19 on eliaseythorsson/clinical-cme#688
and #690): a line of the bank the check refuses is set aside, word for word, so that the inbox
merge goes on; more than a handful at once, or a fault that is not a line's, still stops it and
leaves every file as it was. Run: python3 -m unittest discover -s tests"""

import contextlib
import io
import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "tools"))

import bank as B  # noqa: E402 -- tools/ is on the path above
import demote  # noqa: E402
import merge_inbox  # noqa: E402
import quarantine as Q  # noqa: E402
from test_tools import AT, R1, R2, R3, R4, Bank, claim, reading, submission  # noqa: E402

import check  # noqa: E402

FILE = "claims/RHEUM/RHEUM-01b.jsonl"
READINGS = "readings/RHEUM/RHEUM-01b.jsonl"
LONG = "w" * 600  # a statement over the format's length: the line is refused


class Quarantine(Bank):
    def setUp(self):
        super().setUp()
        self.write(
            FILE,
            [claim("b1", standing="signed", signed="2026-12-10"), claim("long", statement=LONG)],
        )
        self.write(
            READINGS,
            [reading("b1", r, "disagree", date="2026-12-13") for r in (R1, R2, R3)]
            + [reading("long", R4)],
        )

    def text(self, rel):
        with open(os.path.join(self.root, *rel.split("/")), encoding="utf-8", newline="") as fh:
            return fh.read()

    def put(self, rel, text):
        path = os.path.join(self.root, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)

    def snapshot(self):
        out = {}
        for folder, _, names in os.walk(self.root):
            for n in names:
                with open(os.path.join(folder, n), "rb") as fh:
                    out[os.path.relpath(os.path.join(folder, n), self.root)] = fh.read()
        return out

    def problems(self):
        folders = [os.path.join(self.root, f) for f in ("claims", "readings")]
        return check.check(folders, root=self.root)[0]

    def run_main(self, *argv):
        with contextlib.redirect_stdout(io.StringIO()) as printed:
            code = Q.main(["--root", self.root, "--at", AT] + list(argv))
        return code, json.loads(printed.getvalue())


class TheMergeGoesOn(Quarantine):
    def test_a_refused_claim_is_set_aside_with_its_readings_and_the_merge_goes_on(self):
        line = self.text(FILE).splitlines(keepends=True)[1]
        out, refusals = self.merge([submission(1, R4, claims=[claim("n1")])])
        self.assertClean(out)
        self.assertEqual(refusals, [])
        self.assertEqual(out["claims"], 1)
        self.assertEqual(sorted(self.claims()), ["b1", "n1"])  # the refused line is out
        self.assertEqual(self.claims()["b1"]["standing"], "signed")  # the others as they were
        self.assertEqual([r["claim"] for r in self.lines(READINGS)], ["b1"] * 3)
        # kept word for word, the claim's reading with it
        self.assertEqual(self.text("quarantine/" + FILE), line)
        self.assertEqual(self.lines("quarantine/" + READINGS), [reading("long", R4)])
        self.assertEqual(
            [(q["file"], q["line"], q["claim"], q["follows"]) for q in out["quarantined"]],
            [(FILE, 2, "long", False), (READINGS, 4, "long", True)],
        )
        self.assertTrue(out["quarantined"][0]["why"][0].startswith("statement is 600"))
        self.assertEqual(
            out["written"],
            [
                FILE,
                "quarantine/" + FILE,
                "quarantine/log.jsonl",
                "quarantine/" + READINGS,
                READINGS,
            ],
        )
        log = self.lines("quarantine/log.jsonl")
        self.assertEqual([x["at"] for x in log], [AT, AT])
        self.assertEqual(
            [{k: v for k, v in x.items() if k != "at"} for x in log], out["quarantined"]
        )
        self.assertEqual(self.problems(), [])

    def test_a_clean_bank_names_nothing_set_aside(self):
        self.write(FILE, [claim("b1"), claim("b2")])
        self.write(READINGS, [])
        out, _ = self.merge([submission(1, R4, claims=[claim("n1")])])
        self.assertEqual(out["quarantined"], [])
        self.assertEqual(out["written"], [FILE])
        self.assertFalse(os.path.exists(os.path.join(self.root, "quarantine")))

    def test_the_command_line_of_the_merge_names_the_lines_and_exits_0(self):
        files = {n: os.path.join(self.root, n + ".json") for n in ("dump", "refused")}
        with open(files["dump"], "w", encoding="utf-8") as fh:
            json.dump({"submissions": [submission(1, R4, claims=[claim("n1")])]}, fh)
        argv = [files["dump"], "--refusals", files["refused"], "--at", AT, "--root", self.root]
        with contextlib.redirect_stdout(io.StringIO()) as printed:
            self.assertEqual(merge_inbox.main(argv + ["--no-resolve"]), 0)
        summary = json.loads(printed.getvalue())
        self.assertEqual([q["claim"] for q in summary["quarantined"]], ["long", "long"])
        self.assertIn("quarantine/log.jsonl", summary["written"])

    def test_the_demote_still_stops_and_runs_once_a_merge_set_the_line_aside(self):
        with self.assertRaises(B.BankUnclean):
            demote.demote(root=self.root)
        self.merge()
        self.assertEqual(demote.demote(root=self.root)["demoted"], ["b1"])


class WhatIsSetAside(Quarantine):
    def test_a_refused_reading_goes_alone_and_its_claim_stays(self):
        rows = [claim("b1", standing="corroborated"), claim("b2", standing="corroborated")]
        self.write(FILE, rows)
        self.write(READINGS, [reading("b1", R1), reading("b1", "anna"), reading("b2", R2)])
        out = Q.quarantine(self.root, at=AT)
        self.assertEqual((out["error"], out["problems"]), (None, []))
        self.assertEqual(
            [(q["file"], q["line"], q["claim"], q["follows"]) for q in out["quarantined"]],
            [(READINGS, 2, "b1", False)],
        )
        self.assertEqual(self.lines(READINGS), [reading("b1", R1), reading("b2", R2)])
        self.assertEqual(self.lines("quarantine/" + READINGS), [reading("b1", "anna")])
        self.assertEqual(sorted(self.claims()), ["b1", "b2"])

    def test_a_reading_of_no_claim_is_a_fault_of_its_own(self):
        self.write(FILE, [claim("b1")])
        self.write(READINGS, [reading("gone", R1)])
        out = Q.quarantine(self.root, at=AT)
        self.assertEqual([q["follows"] for q in out["quarantined"]], [False])
        self.assertEqual(Q.quarantine(self.root, at=AT, limit=1)["quarantined"], [])  # clean now

    def test_the_second_line_of_an_id_goes_and_the_readings_stay_with_the_first(self):
        first = claim("b1", standing="corroborated")
        self.write(FILE, [first, claim("b1", statement="Widgets are tuned twice a week.")])
        self.write(READINGS, [reading("b1", R1), reading("b1", "anna")])
        out = Q.quarantine(self.root, at=AT)
        # the id stays in the file, so its refused reading has a fault of its own and is counted
        self.assertEqual(
            [(q["file"], q["line"], q["follows"]) for q in out["quarantined"]],
            [(FILE, 2, False), (READINGS, 2, False)],
        )
        self.assertEqual(self.claims()["b1"]["statement"], "Widgets are tuned once a week.")
        self.assertEqual(self.lines(READINGS), [reading("b1", R1)])

    def test_a_line_that_is_not_json_and_a_text_cut_by_a_line_separator_move_whole(self):
        good = json.dumps(claim("b1")) + "\n"
        cut = json.dumps(claim("cut", statement="Widgets\u2028are tuned."), ensure_ascii=False)
        self.put(FILE, good + "not json at all\r\n" + cut + "\n")
        self.write(READINGS, [])
        out = Q.quarantine(self.root, at=AT)
        self.assertEqual((out["error"], out["problems"]), (None, []))
        self.assertEqual([q["line"] for q in out["quarantined"]], [2, 3, 4])
        self.assertEqual([q["claim"] for q in out["quarantined"]], [None, None, None])
        self.assertEqual(self.text(FILE), good)
        # as it stood: the line end it had, and the cut text's two pieces one after the other
        self.assertEqual(self.text("quarantine/" + FILE), "not json at all\r\n" + cut + "\n")

    def test_a_last_line_without_its_line_end_gets_one_and_a_later_run_adds_below(self):
        self.put(FILE, json.dumps(claim("b1")) + "\n" + json.dumps(claim("x", statement=LONG)))
        self.write(READINGS, [])
        self.assertEqual(len(Q.quarantine(self.root, at=AT)["quarantined"]), 1)
        self.assertTrue(self.text("quarantine/" + FILE).endswith("}\n"))
        # a quarantine file mended by hand and left without its last line end
        self.put("quarantine/" + FILE, self.text("quarantine/" + FILE)[:-1])
        self.put(FILE, self.text(FILE) + json.dumps(claim("y", statement=LONG)) + "\n")
        later = "2026-12-16T02:00:00Z"
        self.assertEqual(len(Q.quarantine(self.root, at=later)["quarantined"]), 1)
        self.assertEqual([c["id"] for c in self.lines("quarantine/" + FILE)], ["x", "y"])
        self.assertEqual([x["at"] for x in self.lines("quarantine/log.jsonl")], [AT, later])
        self.assertEqual(sorted(self.claims()), ["b1"])

    def test_line_ends_of_the_lines_that_stay_are_kept(self):
        rows = [claim("b1"), claim("x", statement=LONG), claim("b2")]
        self.put(FILE, "".join(json.dumps(r) + "\r\n" for r in rows))
        self.write(READINGS, [])
        Q.quarantine(self.root, at=AT)
        self.assertEqual(
            self.text(FILE), "".join(json.dumps(r) + "\r\n" for r in (rows[0], rows[2]))
        )


class TheLimits(Quarantine):
    def many(self, n):
        self.write(FILE, [claim("b1")] + [claim("x%d" % k, statement=LONG) for k in range(n)])
        self.write(READINGS, [reading("x%d" % k, R1) for k in range(n)])

    def test_five_lines_are_set_aside_and_six_are_not(self):
        self.many(5)
        out = Q.quarantine(self.root, at=AT)
        self.assertEqual((out["error"], out["problems"]), (None, []))
        # their readings follow and are not counted
        self.assertEqual([q["follows"] for q in out["quarantined"]], [False] * 5 + [True] * 5)
        self.many(6)
        before = self.snapshot()
        out = Q.quarantine(self.root, at=AT)
        self.assertIn("6 lines are refused, more than 5 at once", out["error"])
        self.assertEqual((out["quarantined"], out["written"]), ([], []))
        self.assertEqual(len(out["problems"]), 12)  # the six claims and their readings
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(len(Q.quarantine(self.root, at=AT, limit=6)["quarantined"]), 12)

    def test_a_fault_that_is_not_a_lines_puts_every_file_back(self):
        # an id held by two files beside a refused line: the bank is not clean without the line
        self.write("claims/RHEUM/RHEUM-01a.jsonl", [claim("b1", "RHEUM-01a")])
        before = self.snapshot()
        out = Q.quarantine(self.root, at=AT)
        self.assertIn("does not check clean without the refused lines (1 problems)", out["error"])
        self.assertEqual((out["quarantined"], out["written"]), ([], []))
        self.assertIn("an id is one claim's in the whole bank", out["problems"][0])
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(os.path.exists(os.path.join(self.root, "quarantine")))
        with self.assertRaises(B.BankUnclean) as stop:
            self.merge([submission(1, R4, claims=[claim("n1")])])
        self.assertIn("nothing set aside", str(stop.exception))
        self.assertEqual(self.snapshot(), before)

    def test_a_standing_its_readings_do_not_show_is_not_a_lines_fault(self):
        # b2 reads checked and has an agreeing reading: tools/audit.py file settles that, and
        # setting the refused line aside would not, so nothing is set aside
        self.write(FILE, [claim("b2"), claim("long", statement=LONG)])
        self.write(READINGS, [reading("b2", R1)])
        before = self.snapshot()
        out = Q.quarantine(self.root, at=AT)
        self.assertIn("does not check clean without the refused lines", out["error"])
        self.assertIn("apply them: tools/audit.py file", out["problems"][0])
        self.assertEqual(self.snapshot(), before)

    def test_putting_back_keeps_what_an_earlier_run_set_aside(self):
        self.assertEqual(len(Q.quarantine(self.root, at=AT)["quarantined"]), 2)
        self.put(FILE, self.text(FILE) + json.dumps(claim("y", statement=LONG)) + "\n")
        self.write("claims/RHEUM/RHEUM-01a.jsonl", [claim("b1", "RHEUM-01a")])
        before = self.snapshot()
        self.assertTrue(Q.quarantine(self.root, at=AT)["error"])
        self.assertEqual(self.snapshot(), before)

    def test_an_id_in_two_files_alone_is_no_line_to_set_aside(self):
        self.write(FILE, [claim("b1")])
        self.write(READINGS, [])
        self.write("claims/RHEUM/RHEUM-01a.jsonl", [claim("b1", "RHEUM-01a")])
        before = self.snapshot()
        out = Q.quarantine(self.root, at=AT)
        self.assertIn("no line is refused", out["error"])
        self.assertEqual(len(out["problems"]), 1)
        self.assertEqual(self.snapshot(), before)

    def test_a_file_that_is_not_utf8_is_no_line_to_set_aside(self):
        with open(os.path.join(self.root, *FILE.split("/")), "ab") as fh:
            fh.write(b"\xff\xfe\n")
        before = self.snapshot()
        out = Q.quarantine(self.root, at=AT)
        self.assertIn("a file cannot be read (UnicodeDecodeError)", out["error"])
        self.assertTrue(out["problems"])
        self.assertEqual(self.snapshot(), before)


class TheCommandLine(Quarantine):
    def test_a_dry_run_writes_nothing_and_names_what_it_would(self):
        before = self.snapshot()
        code, out = self.run_main("--dry-run")
        self.assertEqual(code, 1)  # the line is still there
        self.assertEqual(self.snapshot(), before)
        self.assertEqual([q["claim"] for q in out["quarantined"]], ["long", "long"])
        self.assertIn("quarantine/" + FILE, out["written"])
        self.assertEqual((out["dry_run"], out["error"]), (True, None))

    def test_exit_0_when_clean_after_or_before_and_1_past_the_limit(self):
        code, out = self.run_main("--max", "1")
        self.assertEqual((code, len(out["quarantined"]), out["problems"]), (0, 2, []))
        self.assertEqual(self.lines("quarantine/log.jsonl")[0]["at"], AT)
        code, out = self.run_main()
        self.assertEqual((code, out["quarantined"], out["written"]), (0, [], []))
        self.write(FILE, [claim("b1")] + [claim("x%d" % k, statement=LONG) for k in range(2)])
        code, out = self.run_main("--max", "1")
        self.assertEqual(code, 1)
        self.assertIn("2 lines are refused, more than 1 at once", out["error"])

    def test_the_options_are_checked(self):
        for argv in (["--max", "0"], ["--at", "2026-99-99T00:00:00Z"]):
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                Q.main(["--root", self.root] + argv)


if __name__ == "__main__":
    unittest.main()
