# SPDX-License-Identifier: MIT
"""A close's candidates (eliaseythorsson/clinical-cme#713, #719): the examiner's live findings and
the claims a dispute put in doubt reach `candidates/` through the nightly merge, never the bank's
claims; the weekly task lists them (the disputed claims first) and files the reader's verdicts,
a finding that passes becoming a checked claim. Run: python3 -m unittest discover -s tests"""

import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import bank as B  # noqa: E402 -- tools/ is on the path above
import candidates as C  # noqa: E402
from test_tools import R1, R2, Bank, reading, submission  # noqa: E402

import check  # noqa: E402


def finding(n, point="RHEUM-01b", **fields):
    out = {
        "id": "exm-%016x" % n,
        "point": point,
        "statement": "Widgets of kind %d are oiled before tuning." % n,
        "kind": "recommendation",
        "tier": 1,
        "source": {"title": "A widget guideline", "body": "A widget society", "year": 2025},
        "url": "https://example.org/f%d" % n,
        "locator": "Section 3",
        "date": "2026-12-14",
    }
    out.update(fields)
    return {k: v for k, v in out.items() if v is not None}


def disputed(cid, rnd, outcome="learner_right"):
    return {
        "claim": cid,
        "point": "RHEUM-01b",
        "round": rnd,
        "date": "2026-12-14",
        "outcome": outcome,
    }


def close_sub(n, rnd, findings=(), disputes=(), readings=()):
    sub = submission(n, rnd, readings=readings)
    sub["data"].update(findings=list(findings), disputed=list(disputes), engine="8.17.0")
    sub["data"]["checksum"] = B.submission_checksum(sub["data"])
    return sub


class Merge(Bank):
    def test_findings_and_disputed_claims_wait_apart_from_the_banks_claims(self):
        sub = close_sub(
            1,
            R1,
            findings=[finding(1), finding(1), finding(2, kind="rumour"), finding(3, id="rnd-3")],
            disputes=[disputed("b2", R1), disputed("zz", R1), disputed("b2", R1, "upheld")],
            readings=[reading("b2", R1)],
        )
        out, refusals = self.merge([sub])
        self.assertClean(out)
        self.assertEqual((out["findings"], out["disputed"], out["readings"]), (1, 1, 1))
        self.assertEqual(out["claims"], 0)
        self.assertNotIn("exm-%016x" % 1, self.claims())  # never a claim while it waits
        held = self.lines(C.FINDINGS)
        self.assertEqual([f["id"] for f in held], ["exm-%016x" % 1])
        self.assertEqual(held[0]["round"], R1)  # the submission's round, whatever the line says
        self.assertEqual(self.lines(C.DISPUTED), [disputed("b2", R1)])
        reasons = " ".join(r["reason"] for r in refusals)
        for word in ("finding exm-%016x" % 2, "finding rnd-3", "disputed zz", "outcome"):
            self.assertIn(word, reasons)
        self.assertIn("candidates/findings.jsonl", out["written"])
        # the same document again: nothing twice
        out, _ = self.merge([sub])
        self.assertEqual((out["findings"], out["disputed"]), (0, 0))
        self.assertEqual(len(self.lines(C.FINDINGS)), 1)

    def test_a_finding_carrying_an_anchor_is_refused(self):
        # words of a page reach the public bank only through the weekly reader (#406)
        sub = close_sub(1, R1, findings=[finding(1, anchor="oil the widget first")])
        out, refusals = self.merge([sub])
        self.assertEqual(out["findings"], 0)
        self.assertEqual(self.lines(C.FINDINGS), [])
        self.assertTrue(any("anchor" in r["reason"] for r in refusals))

    def test_a_line_out_of_form_in_the_candidates_is_a_problem_of_the_merge(self):
        self.write(C.FINDINGS, [dict(finding(1), round=R1, anchor="oil the widget first")])
        out, _ = self.merge([close_sub(1, R1, findings=[finding(2)])])
        self.assertTrue(any(C.FINDINGS in p and "anchor" in p for p in out["problems"]))

    def test_one_close_in_two_documents_or_a_claim_disputed_twice_is_held_once(self):
        # held twice, the line failed the check and stopped every merge after it
        twice = [disputed("b2", R1), disputed("b2", R1, "both_defensible")]
        subs = [
            close_sub(1, R1, findings=[finding(1)], disputes=twice),
            close_sub(
                2, R1, findings=[finding(1)], disputes=[disputed("b2", R1), disputed("b1", R1)]
            ),
        ]
        out, _ = self.merge(subs)
        self.assertClean(out)
        self.assertEqual((out["findings"], out["disputed"]), (1, 2))
        self.assertEqual(self.lines(C.DISPUTED), [disputed("b2", R1), disputed("b1", R1)])
        self.assertClean(self.merge()[0])

    def test_a_candidates_line_that_is_not_json_is_named_and_the_run_still_reports(self):
        # it raised after the bank was written, so the job had no refusals and no summary
        path = os.path.join(self.root, *C.FINDINGS.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("\n{cut off\n")
        out, refusals = self.merge(
            [submission(1, R1, readings=[reading("b2", R1), reading("zz", R1)])]
        )
        self.assertEqual(len(refusals), 1)
        self.assertTrue(any("line 2" in p and "not JSON" in p for p in out["problems"]), out)

    def test_a_date_to_come_becomes_the_runs_day(self):
        sub = close_sub(
            1,
            R1,
            findings=[finding(1, date="2027-06-01")],
            disputes=[dict(disputed("b2", R1), date="2027-06-01")],
        )
        out, refusals = self.merge([sub])
        self.assertClean(out)
        self.assertEqual(refusals, [])
        dates = [x["date"] for x in self.lines(C.FINDINGS) + self.lines(C.DISPUTED)]
        self.assertEqual(dates, ["2026-12-15"] * 2)

    def test_a_finding_whose_host_is_private_is_refused(self):
        sub = close_sub(1, R1, findings=[finding(1, url="https://intranet-mirror.example.com/x")])
        out, refusals = self.merge([sub])
        self.assertEqual(out["findings"], 0)
        self.assertTrue(any("private" in r["reason"] for r in refusals))

    def test_a_document_without_findings_keeps_its_old_checksum(self):
        sub = submission(1, R1, readings=[reading("b2", R1)])
        before = B.submission_checksum(sub["data"])
        sub["data"]["findings"] = []
        self.assertNotEqual(B.submission_checksum(sub["data"]), before)  # held: summed
        del sub["data"]["findings"]
        self.assertEqual(B.submission_checksum(sub["data"]), before)

    def test_findings_count_towards_the_day(self):
        many = [finding(n) for n in range(1, 302)]
        out, refusals = self.merge([close_sub(1, R1, findings=many)])
        self.assertEqual(out["findings"], 0)
        self.assertTrue(any("at most 300 a day" in r["reason"] for r in refusals))


class Weekly(Bank):
    def held(self):
        self.write(
            C.FINDINGS,
            [
                dict(finding(1), round=R1),
                dict(finding(2, point="RHEUM-01b#1"), round=R1),
                dict(finding(3), round=R1),
            ],
        )
        self.write(C.DISPUTED, [disputed("b2", R1), disputed("b1", R2, "both_defensible")])

    def test_list_puts_the_disputed_claims_first(self):
        self.held()
        out, problems = C.listing(self.root)
        self.assertEqual(problems, [])
        self.assertEqual([x["id"] for x in out["disputed"]], ["b2", "b1"])
        self.assertEqual(out["disputed"][0]["outcome"], "learner_right")
        self.assertEqual(
            set(out["disputed"][0]), {"id", "point", "kind", "source", "url", "locator", "outcome"}
        )
        self.assertEqual(len(out["findings"]), 3)
        self.assertNotIn("round", out["findings"][0])

    def test_a_finding_that_passes_becomes_a_checked_claim_and_leaves_the_list(self):
        self.held()
        # b2 read again by the audit after the dispute: it leaves the list. b1 stays: read
        # since only by the round that disputed it, and by another round before the dispute
        self.write(
            "readings/RHEUM/RHEUM-01b.jsonl",
            [
                reading("b2", "a" * 16, date="2026-12-20"),
                reading("b1", R2, date="2026-12-20"),
                reading("b1", "c" * 16, date="2026-12-10"),
            ],
        )
        self.write(
            "claims/RHEUM/RHEUM-01b.jsonl",
            [dict(c, standing="corroborated") for c in self.lines("claims/RHEUM/RHEUM-01b.jsonl")],
        )
        verdicts = "\n".join(
            json.dumps(v)
            for v in (
                {"id": "exm-%016x" % 1, "verdict": "pass", "anchor": "oil the widget first"},
                {"id": "exm-%016x" % 2, "verdict": "fail"},
                {"id": "exm-%016x" % 9, "verdict": "pass"},  # no such finding
            )
        )
        out = C.file_verdicts(self.root, verdicts, "2026-12-21", audit_round="a" * 16)
        self.assertEqual(out["problems"], [])
        self.assertEqual(out["filed"], ["exm-%016x" % 1])
        self.assertEqual(out["failed"], ["exm-%016x" % 2])
        self.assertEqual(out["no_point"], ["exm-%016x" % 1])  # the owner's list: no decision point
        self.assertEqual([r.get("id") for r in out["refused"]], ["exm-%016x" % 9])
        self.assertEqual(out["disputed_read"], ["b2"])
        filed = self.claims()["exm-%016x" % 1]
        self.assertEqual(
            (filed["standing"], filed["checked"], filed["round"]), ("checked", "2026-12-21", R1)
        )
        self.assertEqual((filed["origin"], filed["anchor"]), ("round", "oil the widget first"))
        self.assertEqual([f["id"] for f in self.lines(C.FINDINGS)], ["exm-%016x" % 3])
        self.assertEqual([d["claim"] for d in self.lines(C.DISPUTED)], ["b1"])
        self.assertEqual(check.claim_problems(filed, points=check.load_points()), [])

    def test_a_library_pass_is_filed_without_an_anchor(self):
        self.held()
        out = C.file_verdicts(
            self.root,
            json.dumps({"id": "exm-%016x" % 3, "verdict": "pass", "library": True}),
            "2026-12-21",
        )
        self.assertEqual(out["filed"], ["exm-%016x" % 3])
        filed = self.claims()["exm-%016x" % 3]
        self.assertEqual(filed["origin"], "library")
        self.assertNotIn("anchor", filed)

    def test_a_pass_with_neither_an_anchor_nor_library_or_with_both_is_refused(self):
        self.held()
        verdicts = "\n".join(
            json.dumps(v)
            for v in (
                {"id": "exm-%016x" % 1, "verdict": "pass"},  # a forgotten anchor: never guessed
                {"id": "exm-%016x" % 3, "verdict": "pass", "anchor": "x y", "library": True},
                {"id": "exm-%016x" % 2, "verdict": "pass", "library": "yes"},
            )
        )
        out = C.file_verdicts(self.root, verdicts, "2026-12-21")
        self.assertEqual(out["filed"], [])
        self.assertEqual([r["id"] for r in out["refused"]], ["exm-%016x" % n for n in (1, 3, 2)])
        self.assertNotIn("exm-%016x" % 1, self.claims())
        self.assertEqual(len(self.lines(C.FINDINGS)), 3)  # they stay for the next reading

    def corroborate(self, readings, standing="corroborated"):
        self.write("readings/RHEUM/RHEUM-01b.jsonl", readings)
        self.write(
            "claims/RHEUM/RHEUM-01b.jsonl",
            [dict(c, standing=standing) for c in self.lines("claims/RHEUM/RHEUM-01b.jsonl")],
        )

    def test_an_ordinary_rounds_agreeing_reading_leaves_the_dispute_for_the_weekly_reread(self):
        self.held()
        self.corroborate([reading("b2", "c" * 16, date="2026-12-20")])
        out = C.file_verdicts(self.root, "", "2026-12-21", audit_round="a" * 16)
        self.assertEqual(out["disputed_read"], [])
        self.assertEqual([d["claim"] for d in self.lines(C.DISPUTED)], ["b2", "b1"])
        out = C.file_verdicts(self.root, "", "2026-12-21")  # no audit named: the same
        self.assertEqual(out["disputed_read"], [])

    def test_a_disagreeing_reading_settles_the_dispute(self):
        self.held()
        self.corroborate(
            [reading("b2", "c" * 16, verdict="disagree", date="2026-12-20")], "contested"
        )
        out = C.file_verdicts(self.root, "", "2026-12-21")
        self.assertEqual(out["disputed_read"], ["b2"])

    def test_a_signature_after_the_dispute_settles_it(self):
        self.held()
        self.write(
            "claims/RHEUM/RHEUM-01b.jsonl",
            [
                dict(c, standing="signed", signed="2026-12-20") if c["id"] == "b2" else c
                for c in self.lines("claims/RHEUM/RHEUM-01b.jsonl")
            ],
        )
        out = C.file_verdicts(self.root, "", "2026-12-21")
        self.assertEqual(out["disputed_read"], ["b2"])

    def test_a_dry_run_writes_nothing(self):
        self.held()
        C.file_verdicts(
            self.root,
            json.dumps({"id": "exm-%016x" % 1, "verdict": "pass"}),
            "2026-12-21",
            dry_run=True,
        )
        self.assertNotIn("exm-%016x" % 1, self.claims())
        self.assertEqual(len(self.lines(C.FINDINGS)), 3)


class TheBanksOwn(unittest.TestCase):
    def test_the_banks_candidates_read_clean(self):
        _, _, problems = C.read(ROOT, check.load_points())
        self.assertEqual(problems, [])


if __name__ == "__main__":
    unittest.main()
