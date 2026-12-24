# SPDX-License-Identifier: MIT
"""tools/merge_inbox.py and tools/demote.py (eliaseythorsson/clinical-cme#426) on a small
synthetic bank in a temporary folder: a submission's claims and readings filed, a round's second
reading dropped, the guards (shape, 1 MB, 300 a day, the resolved-address check), signatures
(sign, withdraw, dispute, edit, comment: a signature's comment is public, and nothing of a signature but its
known fields), and the weekly demote. Run: python3 -m unittest discover -s tests"""

import contextlib
import datetime as dt
import io
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import audit  # noqa: E402 -- tools/ is on the path above
import bank as B  # noqa: E402
import demote  # noqa: E402
import merge_inbox  # noqa: E402

import check  # noqa: E402

WRITER = "f" * 16
R1, R2, R3, R4 = ("%016x" % n for n in range(1, 5))
AT = "2026-12-15T02:00:00Z"
PUBLIC = ["93.184.216.34"]


def resolver(host):
    if host == "intranet-mirror.example.com":
        return ["10.1.2.3"]
    if host == "gone.example.com":
        raise OSError("no such host")
    return PUBLIC


def claim(cid, point="RHEUM-01b", **fields):
    out = {
        "id": cid,
        "point": point,
        "statement": "Widgets are tuned once a week.",
        "kind": "recommendation",
        "tier": 1,
        "source": {"title": "A widget guideline", "body": "A widget society", "year": 2025},
        "url": "https://example.org/" + cid,
        "locator": "Section 2",
        "anchor": "widgets are tuned weekly",
        "standing": "checked",
        "origin": "round",
        "checked": "2026-12-13",
    }
    out.update(fields)
    return {k: v for k, v in out.items() if v is not None}


def reading(cid, rnd, verdict="agree", date="2026-12-14", point="RHEUM-01b"):
    out = {"claim": cid, "point": point, "round": rnd, "date": date, "verdict": verdict}
    if verdict == "disagree":
        out["says"] = "The page says once a month."
    return out


def submission(n, rnd, claims=(), readings=(), created="2026-12-14T20:00:00Z", who="u_anna"):
    return {
        "path": "inbox/%s/submissions/s%d" % (who, n),
        "data": {
            "round": rnd,
            "created": created,
            "claims": list(claims),
            "readings": list(readings),
            "engine": "8.13.0",
        },
    }


def signature(n, cid, action, at=AT, **fields):
    data = {"point": "RHEUM-01b", "claim": cid, "action": action, "note": None, "at": at}
    data.update(fields)
    return {"id": "g%d" % n, "data": data}


class Bank(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)
        for folder in ("claims", "readings"):
            os.makedirs(os.path.join(self.root, folder))
        self.write("claims/RHEUM/RHEUM-01b.jsonl", [claim("b1", round=WRITER), claim("b2")])

    def write(self, rel, rows):
        path = os.path.join(self.root, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("".join(json.dumps(r) + "\n" for r in rows))

    def lines(self, rel):
        path = os.path.join(self.root, *rel.split("/"))
        if not os.path.exists(path):
            return []
        with open(path, encoding="utf-8") as fh:
            return [json.loads(x) for x in fh if x.strip()]

    def claims(self):
        return {c["id"]: c for c in self.lines("claims/RHEUM/RHEUM-01b.jsonl")}

    def merge(self, submissions=(), signatures=()):
        dump = {"submissions": list(submissions), "signatures": list(signatures)}
        return merge_inbox.merge(dump, root=self.root, resolver=resolver, at=AT)

    def assertClean(self, out):
        self.assertEqual(out["problems"], [])


class ReduceOne(Bank):
    """The reducer run on one claim (B.reduce) gives what it gives on the whole bank, for every
    action the merge takes; on a bank of 150,000 the whole one took a tenth of a second an entry."""

    def test_it_is_the_reducer_on_the_whole_bank(self):
        rows = [claim("b%d" % n, fact="tuning") for n in range(5)]
        rows.append(claim("s", standing="signed", signed="2026-12-01"))
        self.write("claims/RHEUM/RHEUM-01b.jsonl", rows)
        bank, _, _ = B.read_bank(self.root)
        whole = {k: v for k, v in bank.items() if k != "at"}
        by = {"who": "owner", "at": AT}
        new = {k: v for k, v in claim("n1").items() if k != "standing"}
        actions = [
            {"type": "submit", "who": R1, "claim": new},
            {"type": "submit", "who": R1, "claim": claim("b1")},  # in the bank already
            {"type": "submit", "who": R1, "claim": claim("n2", kind="rumour")},
            {"type": "read", "reading": reading("n1", R2)},
            {"type": "read", "reading": reading("b1", R2, "disagree")},
            {"type": "read", "reading": reading("b1", R2)},  # a round reads once
            {"type": "read", "reading": reading("gone", R2)},
            dict(by, type="review", id="b2", agree=True, date="2026-12-15"),
            dict(by, type="review", id="b3", agree=False, date="2026-12-15"),
            dict(by, type="dispute", id="s"),
            dict(by, type="edit", id="b4", fields={"locator": "Section 9"}, sign=True),
            dict(by, type="comment", id="b2", note="See the table."),
            dict(by, type="comment", id="gone", note="See the table."),
        ]
        for action in actions:
            before = json.dumps(bank["claims"])
            after = B.reduce(bank, action, clinicians=("owner",), points=check.load_points())
            self.assertEqual(json.dumps(bank["claims"]), before)  # the bank given is not changed
            whole = check.claims_reduce(
                whole, action, clinicians=("owner",), points=check.load_points()
            )
            self.assertEqual(after["claims"], whole["claims"], action)
            self.assertEqual(after["changed"], whole["changed"], action)
            self.assertEqual(after["log"][0], whole["log"][0], action)
            bank = after

    def test_a_claim_of_a_submission_taken_back_is_not_found(self):
        bank, _, _ = B.read_bank(self.root)
        points = check.load_points()
        after = B.reduce(bank, {"type": "submit", "who": R1, "claim": claim("n1")}, points=points)
        self.assertEqual(B.find(after, "n1")["id"], "n1")
        self.assertIsNone(B.find(bank, "n1"))  # what the merge goes back to
        again = B.reduce(bank, {"type": "submit", "who": R1, "claim": claim("n2")}, points=points)
        self.assertEqual((B.find(again, "n1"), B.find(again, "n2")["id"]), (None, "n2"))


class WriteBank(Bank):
    def test_a_readings_file_without_a_last_line_end_keeps_its_lines_apart(self):
        # a reading appended to a file whose last line has no line end joined the two (#700)
        rel = "readings/RHEUM/RHEUM-01b.jsonl"
        path = os.path.join(self.root, *rel.split("/"))
        os.makedirs(os.path.dirname(path))
        held = reading("b2", R1)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(held))
        bank, order, _ = B.read_bank(self.root)
        new = reading("b2", R2, "disagree")
        B.write_bank(bank, order, set(), [new], self.root)
        self.assertEqual(self.lines(rel), [held, new])
        B.write_bank(bank, order, set(), [new], self.root)  # a file that ends a line: as it was
        self.assertEqual(self.lines(rel), [held, new, new])


class Submissions(Bank):
    def test_a_submission_cannot_endorse_a_claim_or_file_a_review_as_a_guideline(self):
        # clinical-cme#794; the merge files only the claim whose type fits its tier
        rows = [
            claim("n1", tier=3, type="review", endorsed=True),
            claim("n2", tier=1, type="review"),
            claim("n3", tier=3, type="review", rests_on=["pmid:12"]),
        ]
        out, _ = self.merge([submission(1, "ab" * 8, rows)])
        self.assertEqual(out["claims"], 1)
        held = self.claims()
        self.assertEqual(sorted(held), ["b1", "b2", "n3"])
        self.assertEqual((held["n3"]["type"], held["n3"]["rests_on"]), ("review", ["pmid:12"]))

    def test_claims_and_readings_are_filed_and_a_second_reading_dropped(self):
        sub = submission(
            1,
            R1,
            claims=[claim("n1"), claim("n2", url="https://intranet-mirror.example.com/x")],
            readings=[
                reading("b1", R1),
                reading("b1", R1, "disagree"),  # the same round again
                reading("zz", R1),  # no such claim
            ],
        )
        out, refusals = self.merge([sub])
        self.assertClean(out)
        self.assertEqual((out["claims"], out["readings"], out["dropped_readings"]), (1, 1, 1))
        claims = self.claims()
        self.assertEqual(list(claims), ["b1", "b2", "n1"])  # the file's order, then the new
        self.assertEqual(claims["n1"]["round"], R1)
        self.assertEqual(claims["b1"]["standing"], "corroborated")
        self.assertEqual(self.lines("readings/RHEUM/RHEUM-01b.jsonl"), [reading("b1", R1)])
        reasons = [r["reason"] for r in refusals]
        self.assertTrue(any("n2" in r and "private" in r for r in reasons), reasons)
        self.assertTrue(any("zz" in r for r in reasons), reasons)
        self.assertTrue(all(r["submission"] == sub["path"] and r["at"] == AT for r in refusals))
        # the same submission again: the claim is passed over, the reading dropped
        out, refusals = self.merge([sub])
        self.assertEqual((out["claims"], out["passed_over"], out["dropped_readings"]), (0, 1, 2))

    def test_two_rounds_read_one_claim_and_one_round_two_claims_in_one_run(self):
        # clinical-cme#691: only the same round's reading of the same claim is a second reading
        out, refusals = self.merge(
            [
                submission(1, R1, readings=[reading("b1", R1), reading("b2", R1)]),
                submission(2, R2, readings=[reading("b1", R2)]),
            ]
        )
        self.assertEqual(refusals, [])
        self.assertEqual((out["readings"], out["dropped_readings"]), (3, 0))
        self.assertEqual(len(self.lines("readings/RHEUM/RHEUM-01b.jsonl")), 3)

    def test_a_claim_takes_its_submissions_round_whatever_its_line_says(self):
        out, refusals = self.merge(
            [
                submission(1, R1, claims=[claim("n1", round=R2)]),
                submission(2, None, claims=[claim("n2", round=R3)]),
            ]
        )
        self.assertEqual((out["claims"], refusals), (2, []))
        self.assertEqual(self.claims()["n1"]["round"], R1)
        self.assertEqual(self.claims()["n2"]["round"], R3)  # no round to the submission: its own

    def test_only_a_submissions_path_is_one(self):
        subs = [
            dict(submission(n, R1, claims=[claim("p%d" % n)]), path=path)
            for n, path in enumerate(
                (
                    "outbox/u_anna/submissions/s1",
                    "inbox/u_anna/signatures/s2",
                    "inbox/u_anna/submissions",
                    "inbox/u_anna/submissions/s4/more",
                    "inbox/u_anna/submissions/s5",
                )
            )
        ]
        out, refusals = self.merge(subs)
        self.assertEqual(out["claims"], 1)
        self.assertEqual(list(self.claims()), ["b1", "b2", "p4"])
        self.assertEqual(
            [r["reason"] for r in refusals], ["refused whole: not a submission's path"] * 4
        )

    def test_a_disagreeing_reading_contests_a_claim_and_the_writer_cannot_read_its_own(self):
        out, refusals = self.merge(
            [
                submission(1, R2, readings=[reading("b2", R2, "disagree")]),
                submission(2, WRITER, readings=[reading("b1", WRITER)]),
            ]
        )
        self.assertEqual(self.claims()["b2"]["standing"], "contested")
        self.assertTrue(any("does not read it" in r["reason"] for r in refusals), refusals)

    def test_a_submission_is_refused_whole_when_out_of_shape_too_big_or_past_the_day(self):
        big = claim("n1", statement="w" * 400)
        many = [dict(big, id="m%d" % i) for i in range(2600)]  # over 1 MB
        subs = [
            submission(1, R1, claims=many),
            dict(submission(2, R1), data={"round": R1, "created": AT, "who": "anna"}),
            dict(submission(3, R1), path="elsewhere/s3"),
            submission(4, R2, claims=[claim("d%d" % i) for i in range(200)]),
            submission(5, R3, claims=[claim("e%d" % i) for i in range(150)]),  # 350 today
            submission(6, R4, claims=[claim("f1")], who="u_bjorn"),
        ]
        out, refusals = self.merge(subs)
        whole = {r["submission"]: r["reason"] for r in refusals if "refused whole" in r["reason"]}
        self.assertIn("1 MB", whole["inbox/u_anna/submissions/s1"])
        self.assertIn("fields not in", whole["inbox/u_anna/submissions/s2"])
        self.assertIn("elsewhere/s3", whole)
        self.assertIn("at most 300 a day", whole["inbox/u_anna/submissions/s5"])
        self.assertEqual(out["claims"], 201)
        self.assertEqual(len(out["submissions"]), 6)
        self.assertClean(out)

    def test_the_day_is_the_databases_not_the_submitters_and_no_signature_comes_in_one(self):
        def at(sub, when):
            return dict(sub, updatedAt=when)

        subs = [
            at(submission(1, R1, claims=[claim("g%d" % i) for i in range(200)]), AT),
            at(
                submission(  # a `created` of another day does not open a new day's 300
                    2,
                    R2,
                    claims=[claim("h%d" % i) for i in range(150)],
                    created="2026-12-31T00:00:00Z",
                ),
                AT,
            ),
            dict(submission(3, R3), data=dict(submission(3, R3)["data"], signatures=[{}])),
            submission(4, R4, claims=[claim("s1", standing="signed", signed="2026-12-01")]),
            submission(5, None, readings=[reading("b2", R1)]),
        ]
        out, refusals = self.merge(subs)
        why = {}
        for r in refusals:
            why.setdefault(r["submission"], r["reason"])
        self.assertIn("at most 300 a day", why["inbox/u_anna/submissions/s2"])
        self.assertIn("fields not in", why["inbox/u_anna/submissions/s3"])
        self.assertIn("signed", why["inbox/u_anna/submissions/s4"])
        self.assertIn("not the submission's round", why["inbox/u_anna/submissions/s5"])
        self.assertNotIn("s1", self.claims())
        self.assertEqual(out["claims"], 200)

    def test_the_resolved_address_check(self):
        cache = {}
        self.assertEqual(B.host_problems("url", "https://example.org/a", resolver, cache), [])
        found = B.host_problems("url", "https://intranet-mirror.example.com/a", resolver, cache)
        self.assertIn("10.1.2.3", found[0])
        self.assertIn(
            "does not resolve", B.host_problems("url", "https://gone.example.com/", resolver)[0]
        )
        self.assertIn("https", B.host_problems("url", "http://example.org/", resolver)[0])
        loop = B.host_problems("url", "https://a.example.net/", lambda h: ["::ffff:127.0.0.1"])
        self.assertTrue(loop)

    def test_an_ipv6_address_that_carries_an_ipv4_address_is_read_as_that_address(self):
        # clinical-cme#691: NAT64, IPv4-mapped, 6to4 and Teredo, private (10.1.2.3) and public
        def found(address):
            return B.host_problems("url", "https://a.example.net/", lambda h: [address])

        for private in (
            "64:ff9b::a01:203",
            "::ffff:10.1.2.3",
            "2002:a01:203::1",
            "2001:0:5db8:d822::f5fe:fdfc",
        ):
            self.assertEqual(len(found(private)), 1, private)
            self.assertIn("address (10.1.2.3)", found(private)[0], private)
        for public in (
            "64:ff9b::5db8:d822",
            "::ffff:93.184.216.34",
            "2002:5db8:d822::1",
            "2001:0:5db8:d822::a247:27dd",
            "2606:2800:220:1:248:1893:25c8:1946",
        ):
            self.assertEqual(found(public), [], public)
        self.assertIn("(fe80::1)", found("fe80::1%eth0")[0])

    def test_the_merge_refuses_a_claim_whose_host_does_not_resolve(self):
        out, refusals = self.merge(
            [submission(1, R1, claims=[claim("n1", fulltext_url="https://gone.example.com/x")])]
        )
        self.assertEqual(out["claims"], 0)
        self.assertIn("does not resolve", refusals[0]["reason"])


class TwoSources(Bank):
    """clinical-cme#796: a reader's judgement that two claims of different files state one fact."""

    def setUp(self):
        super().setUp()
        self.papers = {}
        for cid, point, author in (("a1", "RHEUM-01b", "Berg A"), ("a2", "RENAL-02c", "Dahl C")):
            c = claim(cid, point, tier=3, type="review", kind="mechanism", round=WRITER)
            c.update(
                source={"title": "Widgets, by " + author, "body": "A journal", "year": 2029},
                authors=[author],
                ids=["doi:10.1000/" + cid],
                rests_on=[],
            )
            self.papers[cid] = check.bank_path(point)
            self.write(check.bank_path(point), [c])

    def alike(self):
        out = {}
        for cid, rel in self.papers.items():
            (c,) = [c for c in self.lines(rel) if c["id"] == cid]
            out[cid] = [(e["claim"], e["counts"]) for e in c.get("same_fact") or []]
        return out

    def readings(self):
        two = reading("a2", R1, point="RENAL-02c")
        return [reading("a1", R1), dict(two, same_as="a1@RHEUM-01b")]

    def test_the_merge_keeps_it_on_both_and_takes_it_back_when_one_is_lost(self):
        out, refusals = self.merge([submission(1, R1, readings=self.readings())])
        self.assertClean(out)
        self.assertEqual(refusals, [])
        self.assertEqual(self.alike(), {"a1": [("a2", True)], "a2": [("a1", True)]})
        # the owner rejects one: the other's file is written too, though nothing was sent for it
        out, _ = self.merge(signatures=[signature(1, "a1", "withdraw")])
        self.assertClean(out)
        self.assertIn(self.papers["a2"], out["written"])
        self.assertEqual(self.alike(), {"a1": [("a2", False)], "a2": [("a1", False)]})

    def test_an_edit_of_one_ends_it_on_both(self):
        self.merge([submission(1, R1, readings=self.readings())])
        fields = {"statement": "Widgets are tuned twice a week."}
        out, _ = self.merge(signatures=[signature(1, "a1", "edit", edit=fields)])
        self.assertClean(out)
        self.assertEqual(self.alike(), {"a1": [], "a2": []})

    def test_an_edit_made_before_the_reading_and_merged_with_it_ends_it_too(self):
        # the page dates the edit a day before the readings; both reach the bank in one run
        rows = self.readings()
        day = dt.date.fromisoformat(rows[1]["date"]) - dt.timedelta(days=1)
        fields = {"statement": "Widgets are never tuned."}
        edit = signature(1, "a1", "edit", edit=fields, at=day.isoformat() + "T10:00:00Z")
        out, refusals = self.merge([submission(1, R1, readings=rows)], signatures=[edit])
        self.assertClean(out)
        self.assertEqual(len(refusals), 1)  # the reading that agreed with the old words
        self.assertEqual(self.alike(), {"a1": [], "a2": []})

    def test_two_claims_that_give_different_figures_never_count(self):
        rows = self.lines(self.papers["a2"])
        self.write(self.papers["a2"], [dict(rows[0], statement="Widgets are tuned 5 times.")])
        self.merge([submission(1, R1, readings=self.readings())])
        self.assertEqual(self.alike(), {"a1": [("a2", False)], "a2": [("a1", False)]})

    def test_the_audit_files_it_and_a_lapse_takes_it_back(self):
        text = "".join(json.dumps(r) + "\n" for r in self.readings())
        out = audit.file_readings(self.root, text)
        self.assertEqual((out["filed"], out["refused"], out["problems"]), (2, [], []))
        self.assertEqual(self.alike(), {"a1": [("a2", True)], "a2": [("a1", True)]})
        # a judgement made later, on a claim whose standing it does not move, is written too
        rows = self.lines(self.papers["a2"])
        self.write(
            self.papers["a2"], [{k: v for k, v in c.items() if k != "same_fact"} for c in rows]
        )
        rows = self.lines(self.papers["a1"])
        self.write(
            self.papers["a1"], [{k: v for k, v in c.items() if k != "same_fact"} for c in rows]
        )
        again = dict(reading("a2", R2, point="RENAL-02c"), same_as="a1@RHEUM-01b")
        audit.file_readings(self.root, json.dumps(again))
        self.assertEqual(self.alike(), {"a1": [("a2", True)], "a2": [("a1", True)]})


class Titles(Bank):
    """A submitted claim of a document the bank holds takes the bank's title (clinical-cme#447)."""

    TAG = "ESC endocarditis 2023"
    DOI = "https://doi.org/10.1093/eurheartj/ehad193"

    def setUp(self):
        super().setUp()
        src = {"title": self.TAG, "body": "ESC", "year": 2023}
        rows = [claim("b1", round=WRITER), claim("b2"), claim("b3", url=self.DOI, source=src)]
        rows.append(claim("b4", url="https://www.nice.org.uk/guidance/ng12/chapter/1", source=src))
        two = {"title": "Another tag 2020", "body": "ESC", "year": 2020}
        rows.append(claim("b5", url="https://doi.org/10.1000/two", source=src))
        rows.append(claim("b6", url="https://doi.org/10.1000/TWO", source=two))
        self.write("claims/RHEUM/RHEUM-01b.jsonl", rows)

    def submit(self, *urls):
        long = {"title": "2023 ESC Guidelines for the management of endocarditis", "body": "ESC"}
        rows = [claim("n%d" % i, url=u, source=dict(long, year=2023)) for i, u in enumerate(urls)]
        out, refusals = self.merge([submission(1, R1, claims=rows)])
        self.assertClean(out)
        self.assertEqual(refusals, [])
        return out, {k: v["source"]["title"] for k, v in self.claims().items()}

    def test_the_same_doi_on_a_publishers_page_takes_the_banks_title(self):
        out, titles = self.submit(
            self.DOI,
            "https://academic.oup.com/doi/full/10.1093/EURHEARTJ/ehad193/",
            "https://www.nice.org.uk/guidance/NG12",
        )
        self.assertEqual(out["titled"], 3)
        self.assertEqual([titles[k] for k in ("n0", "n1", "n2")], [self.TAG] * 3)

    def test_another_document_or_one_under_two_titles_keeps_its_own(self):
        out, titles = self.submit(
            "https://doi.org/10.1093/eurheartj/ehad194",  # another DOI
            "https://doi.org/10.1000/two",  # the bank holds it under two titles
            "https://academic.oup.com/eurheartj/article/44/39/3948/7243107",  # no DOI in it
        )
        self.assertEqual(out["titled"], 0)
        self.assertTrue(all(titles[k].startswith("2023 ESC") for k in ("n0", "n1", "n2")))

    def test_a_claim_without_a_title_gives_none_and_a_title_that_matches_is_left(self):
        # clinical-cme#691
        url = "https://doi.org/10.1000/widget.1"
        key = B.document_key(url)
        held = {"claims": [{"url": url, "source": {}}, {"url": url, "source": {"title": "A b"}}]}
        self.assertEqual(B.bank_titles(held), {key: "A b"})
        self.assertEqual(B.bank_titles({"claims": [{"url": url, "source": {}}]}), {})
        mine = {"url": url, "source": {"title": "a  B"}}
        self.assertIsNone(B.bank_title({key: "A b"}, mine))  # the same title, as titles compare
        self.assertIsNone(B.bank_title({}, mine))
        self.assertEqual(B.bank_title({key: "A c"}, mine), "A c")

    def test_document_key(self):
        key = B.document_key
        self.assertEqual(
            key("https://dx.doi.org/10.1056/NEJMoa2302392"), "doi:10.1056/nejmoa2302392"
        )
        self.assertEqual(
            key("https://www.ahajournals.org/doi/pdf/10.1161/CIR.0000000000001123?download=true"),
            "doi:10.1161/cir.0000000000001123",
        )
        self.assertEqual(key("https://www.nice.org.uk/guidance/cg50/chapter/x"), "nice:cg50")
        self.assertEqual(key("https://WWW.uroweb.org/guidelines/x/"), "url:uroweb.org/guidelines/x")
        self.assertIsNone(key("not a url"))


class Checksums(Bank):
    """A submission's checksum (clinical-cme#498, after #505): the document reaches the inbox by
    being retyped into a tool call, so the merge refuses one that did not arrive as written."""

    # the same vector and digest are in clinical-cme's tests (tests/test_claims_submit.py): the
    # two implementations are held to one answer without importing each other
    VECTOR = {
        "round": "ab" * 8,
        "created": "2026-12-16T08:00:00Z",
        "claims": [
            {
                "id": "rnd-0123456789abcdef",
                "point": "RHEUM-01b#1",
                "statement": "Widgets are tuned once a week \u2014 by hand.",
                "tier": 1,
                "source": {"title": "Widget handbook", "body": "Widget society", "year": 2025},
            }
        ],
        "readings": [{"claim": "lib-1-0000000000000001", "verdict": "agree"}],
        "engine": "8.13.0",
    }
    VECTOR_SUM = "sha256:669b3f6425e3075d05c9741b3cfab6804a919a4d4fa96183001d0f4c7a00e279"

    def summed(self, n, rnd, engine="8.14.0", **parts):
        """A submission as an engine that writes checksums sends it."""
        sub = submission(n, rnd, **parts)
        sub["data"]["engine"] = engine
        sub["data"]["checksum"] = B.submission_checksum(sub["data"])
        return sub

    def whole(self, refusals):
        return {r["submission"]: r["reason"] for r in refusals if "refused whole" in r["reason"]}

    def test_the_checksum_of_the_shared_vector(self):
        self.assertEqual(B.submission_checksum(self.VECTOR), self.VECTOR_SUM)
        # key order, layout and the checksum field itself are not part of what is summed
        again = json.loads(json.dumps(self.VECTOR, sort_keys=True, indent=3))
        again["checksum"] = "sha256:" + "0" * 64
        self.assertEqual(B.submission_checksum(again), self.VECTOR_SUM)
        # a field the page's database dropped for being null or empty reads as null or empty
        none = dict(self.VECTOR, round=None, readings=[])
        dropped = {k: v for k, v in none.items() if k not in ("round", "readings")}
        self.assertEqual(B.submission_checksum(dropped), B.submission_checksum(none))

    def test_a_submission_that_matches_its_checksum_is_merged(self):
        sub = self.summed(1, R1, claims=[claim("n1")], readings=[reading("b1", R1)])
        out, refusals = self.merge([sub])
        self.assertClean(out)
        self.assertEqual(refusals, [])
        self.assertEqual((out["claims"], out["readings"], out["unchecked"]), (1, 1, 0))
        self.assertIn("n1", self.claims())

    def test_one_changed_character_refuses_the_whole_submission(self):
        """The slip #505 describes, in each place it can happen: nothing of the submission is
        filed, not even the lines that arrived whole."""

        def statement(d):
            d["claims"][1]["statement"] = d["claims"][1]["statement"].replace("week", "weak")

        def anchor(d):
            d["claims"][0]["anchor"] = d["claims"][0]["anchor"][:-1]

        def year(d):
            d["claims"][0]["source"]["year"] = 2024

        def url(d):
            d["claims"][0]["url"] = d["claims"][0]["url"] + "x"

        def dropped_line(d):
            d["claims"].pop()

        def verdict(d):
            d["readings"][0] = reading("b2", R1, "disagree")

        def says(d):
            d["readings"][1]["says"] = d["readings"][1]["says"].replace("month", "mouth")

        def created(d):
            d["created"] = "2026-12-14T20:00:01Z"

        def the_sum(d):
            d["checksum"] = d["checksum"][:-1] + ("0" if d["checksum"][-1] != "0" else "1")

        slips = (statement, anchor, year, url, dropped_line, verdict, says, created, the_sum)
        for n, slip in enumerate(slips):
            with self.subTest(slip=slip.__name__):
                sub = self.summed(
                    n,
                    R1,
                    claims=[claim("n1"), claim("n2")],
                    readings=[reading("b2", R1), reading("b1", R1, "disagree")],
                )
                slip(sub["data"])
                out, refusals = self.merge([sub])
                self.assertIn("checksum", self.whole(refusals)[sub["path"]])
                self.assertEqual(len(refusals), 1)
                self.assertEqual((out["claims"], out["readings"], out["unchecked"]), (0, 0, 0))
                self.assertEqual(list(self.claims()), ["b1", "b2"])
                self.assertEqual(self.lines("readings/RHEUM/RHEUM-01b.jsonl"), [])
                self.assertEqual(out["written"], [])
                self.assertEqual(out["submissions"], [sub["path"]])
                self.assertEqual(out["retry"], [sub["path"]])  # read again (clinical-cme#577)

    def test_a_submission_refused_for_its_checksum_is_read_again_and_merged(self):
        """clinical-cme#577: the refused path stays out of `merged_ids` and goes into `retry`,
        so the next run reads it whatever its `updatedAt`: a re-post to the same path, or the
        same document copied right by the job this time, is merged then."""
        good = self.summed(1, R1, claims=[claim("n1")], readings=[reading("b1", R1)])
        other = self.summed(2, R2, readings=[reading("b2", R2)])
        slipped = json.loads(json.dumps(good))
        slipped["data"]["claims"][0]["anchor"] = "widgets are tuned weakly"
        state = {"last": "2026-12-14T02:00:00Z", "merged_ids": ["inbox/u_old/submissions/s0"]}
        out, _ = self.merge([slipped, other, slipped])  # twice in one dump: once in retry
        self.assertEqual(out["retry"], [good["path"]])
        state, ended, _ = merge_inbox.next_state(state, out, AT)
        self.assertEqual((state["last"], ended), (AT, []))
        self.assertEqual(state["merged_ids"], ["inbox/u_old/submissions/s0", other["path"]])
        self.assertEqual(state["retry"], {good["path"]: 1})
        self.assertIsNone(merge_inbox.state_problem(state))
        # the same slip again (a document that really does not match): refused, still retried
        out, refusals = self.merge([slipped])
        self.assertIn("checksum", self.whole(refusals)[good["path"]])
        state, ended, _ = merge_inbox.next_state(state, out, "2026-12-16T02:00:00Z")
        self.assertEqual((state["retry"], ended), ({good["path"]: 2}, []))
        self.assertNotIn(good["path"], state["merged_ids"])
        # the intact document at the same path: merged, and handled from then on
        out, refusals = self.merge([good])
        self.assertEqual(refusals, [])
        self.assertEqual((out["claims"], out["readings"], out["retry"]), (1, 1, []))
        self.assertIn("n1", self.claims())
        state, ended, _ = merge_inbox.next_state(state, out, "2026-12-17T02:00:00Z")
        self.assertEqual((state["retry"], ended), ({}, []))
        self.assertEqual(state["merged_ids"][-1], good["path"])

    def test_a_path_refused_in_retry_runs_runs_is_handled_at_last(self):
        bad = self.summed(1, R1, readings=[reading("b1", R1)])
        bad["data"]["created"] = "2026-12-14T20:00:01Z"
        state = {"last": None, "merged_ids": []}  # the first night, as the owner seeds it
        for run in range(1, merge_inbox.RETRY_RUNS + 1):
            out, _ = self.merge([bad])
            state, ended, _ = merge_inbox.next_state(state, out, AT)
            if run < merge_inbox.RETRY_RUNS:
                self.assertEqual((state["retry"], ended), ({bad["path"]: run}, []))
                self.assertNotIn(bad["path"], state["merged_ids"])
        self.assertEqual((state["retry"], ended), ({}, [bad["path"]]))
        self.assertEqual(state["merged_ids"], [bad["path"]])

    def test_the_last_refusal_from_the_command_line(self):
        """A path refused in its RETRY_RUNS-th run: the command line logs its last refusal, at
        the run's time, counts it, and hands the path (steps 10, 11 and 13 rely on all three)."""
        bad = self.summed(1, R1, readings=[reading("b1", R1)])
        bad["data"]["created"] = "2026-12-14T20:00:01Z"
        later = "2030-01-02T03:04:05Z"
        files = {n: os.path.join(self.root, n + ".json") for n in ("dump", "state", "ref")}
        state = {"last": AT, "merged_ids": [], "retry": {bad["path"]: merge_inbox.RETRY_RUNS - 1}}
        for name, data in (("dump", {"submissions": [bad]}), ("state", state)):
            with open(files[name], "w", encoding="utf-8") as fh:
                json.dump(data, fh)
        argv = [files["dump"], "--refusals", files["ref"], "--state", files["state"]]
        with contextlib.redirect_stdout(io.StringIO()) as printed:
            code = merge_inbox.main(argv + ["--at", later, "--root", self.root, "--no-resolve"])
        self.assertEqual(code, 0)
        out = json.loads(printed.getvalue())
        with open(files["ref"], encoding="utf-8") as fh:
            refusals = json.load(fh)
        self.assertEqual([r["submission"] for r in refusals], [bad["path"]] * 2)
        self.assertIn("checksum", refusals[0]["reason"])
        self.assertIn("in %d runs" % merge_inbox.RETRY_RUNS, refusals[1]["reason"])
        self.assertEqual({r["at"] for r in refusals}, {later})
        self.assertEqual((out["refused"], out["retry_ended"]), (2, [bad["path"]]))
        self.assertEqual(out["next_state"]["retry"], {})
        self.assertEqual(out["next_state"]["merged_ids"], [bad["path"]])

    def test_next_state_keeps_the_last_ids_once_each(self):
        old = {"merged_ids": ["p%d" % i for i in range(merge_inbox.MERGED_IDS_MAX)]}
        out = {"submissions": ["p0", "new", "bad"], "retry": ["bad"]}
        state, _, unread = merge_inbox.next_state(dict(old, last=None, retry={"gone": 2}), out, AT)
        self.assertEqual(unread, ["gone"])  # a retry path the run did not read is named
        self.assertEqual(len(state["merged_ids"]), merge_inbox.MERGED_IDS_MAX)
        self.assertEqual(state["merged_ids"][-2:], ["p0", "new"])
        self.assertEqual(state["merged_ids"][0], "p2")  # p1 the oldest left out, p0 moved on
        self.assertEqual(state["retry"], {"bad": 1})
        # the first night: the state the owner seeds
        seed = {"last": None, "merged_ids": []}
        first, _, _ = merge_inbox.next_state(seed, {"submissions": ["a"], "retry": []}, AT)
        self.assertEqual(first, {"last": AT, "merged_ids": ["a"], "retry": {}})

    def test_a_refused_submission_does_not_count_towards_its_submitters_day(self):
        bad = self.summed(1, R1, claims=[claim("x%d" % i) for i in range(200)])
        bad["data"]["claims"][0]["locator"] = "Section 3"
        good = self.summed(2, R2, claims=[claim("g%d" % i) for i in range(200)])
        out, refusals = self.merge([bad, good])
        self.assertEqual(out["claims"], 200)
        self.assertEqual(list(self.whole(refusals)), [bad["path"]])

    def test_without_a_checksum_only_an_engine_that_wrote_none_is_taken_and_counted(self):
        """Engines up to 8.13.0 wrote no checksum (one such submission waited in the inbox when
        this was built): theirs is merged as before and counted `unchecked`. From any later
        engine, or none, a missing checksum is the slip itself."""
        legacy = submission(1, R1, readings=[reading("b1", R1)])
        self.assertEqual(legacy["data"]["engine"], "8.13.0")
        older = submission(2, R2, readings=[reading("b2", R2)])
        older["data"]["engine"] = "8.9.2"
        out, refusals = self.merge([legacy, older])
        self.assertEqual(refusals, [])
        self.assertEqual((out["readings"], out["unchecked"]), (2, 2))
        for n, engine in enumerate(["8.13.1", "8.14.0", "9.0.0", "10.0", "", "8.13", "v8.13.0", 8]):
            with self.subTest(engine=engine):
                sub = submission(10 + n, R3, readings=[reading("b2", R3)])
                sub["data"]["engine"] = engine
                out, refusals = self.merge([sub])
                self.assertIn("checksum", self.whole(refusals)[sub["path"]])
                self.assertEqual((out["readings"], out["unchecked"]), (0, 0))
        sub = submission(30, R4, readings=[reading("b2", R4)])
        del sub["data"]["engine"]
        out, refusals = self.merge([sub])
        self.assertIn("checksum", self.whole(refusals)[sub["path"]])

    def test_the_legacy_door_opens_only_for_a_plain_version(self):
        """The door is read from `engine`, a field the submitter writes, so it takes exactly
        three plain numbers with dots (ASCII digits, no leading zero, at most six digits each)
        and nothing before, after or instead: a slip that leaves a trailing character or line
        end, digits of another script that `int` would read as 8.13.0, or a number long enough
        to stop the merge, is refused like any engine that is not one."""
        for n, engine in enumerate(["8.13.0", "8.9.2", "0.0.0", "7.100.3", "8.12.999999"]):
            with self.subTest(taken=engine):
                sub = submission(n, R1, readings=[reading("b1", R1)])
                sub["data"]["engine"] = engine
                out, refusals = self.merge([sub])
                self.assertEqual((refusals, out["unchecked"]), ([], 1))
        not_versions = [
            "8.13.0x",
            "8.13.0\n",
            "8.13.0\r\n",
            "8.13.0 ",
            " 8.13.0",
            "x8.13.0",
            "8.13.0.1",
            "8.13",
            "8..0",
            "8.13.-1",
            "+8.13.0",
            "8.1_3.0",
            "\u0668.13.0",  # an Arabic-Indic 8
            "8.\uff11\uff13.0",  # a fullwidth 13
            "8.1\uff13.0",  # 13 with a fullwidth 3
            "8.13.\u0966",  # a Devanagari 0
            "08.13.0",
            "8.013.0",
            "8.13.00",
            "8.13." + "0" * 5000,
            "8.12." + "9" * 5000,
            "8.12.1234567",
        ]
        for n, engine in enumerate(not_versions):
            with self.subTest(refused=engine[:20]):
                sub = submission(100 + n, R2, readings=[reading("b2", R2)])
                sub["data"]["engine"] = engine
                out, refusals = self.merge([sub])
                self.assertIn("checksum: missing", self.whole(refusals)[sub["path"]])
                self.assertEqual(len(refusals), 1)
                self.assertEqual((out["readings"], out["unchecked"], out["written"]), (0, 0, []))

    def test_a_null_checksum_is_not_a_missing_one_whatever_the_engine(self):
        """No engine ever wrote `"checksum": null`: those up to 8.13.0 wrote no such field, later
        ones write the sum. So a checksum that is there and empty is a document changed on the
        way, also when it names an old engine: the legacy door is for the field's absence."""
        for n, (engine, value) in enumerate(
            (e, v) for e in ("8.13.0", "8.9.2", "8.14.0") for v in (None, "", "sha256:")
        ):
            with self.subTest(engine=engine, value=value):
                sub = submission(n, R1, readings=[reading("b1", R1)])
                sub["data"].update(engine=engine, checksum=value)
                out, refusals = self.merge([sub])
                why = self.whole(refusals)[sub["path"]]
                self.assertIn("checksum: the document is not the one its engine wrote", why)
                self.assertEqual((out["readings"], out["unchecked"], out["written"]), (0, 0, []))
                self.assertEqual(self.lines("readings/RHEUM/RHEUM-01b.jsonl"), [])

    def test_an_old_engine_that_sends_a_checksum_is_held_to_it(self):
        sub = self.summed(1, R1, engine="8.13.0", readings=[reading("b1", R1)])
        out, refusals = self.merge([sub])
        self.assertEqual((refusals, out["readings"], out["unchecked"]), ([], 1, 0))
        sub = self.summed(2, R2, engine="8.13.0", readings=[reading("b2", R2)])
        sub["data"]["readings"][0]["date"] = "2026-12-13"
        out, refusals = self.merge([sub])
        self.assertIn("checksum", self.whole(refusals)[sub["path"]])

    def test_a_checksum_that_is_not_one_is_refused(self):
        for n, value in enumerate([None, "", 7, "sha256:abc", "md5:" + "0" * 32, ["x"]]):
            with self.subTest(value=value):
                sub = self.summed(n, R1, readings=[reading("b1", R1)])
                sub["data"]["checksum"] = value
                out, refusals = self.merge([sub])
                self.assertIn("checksum", self.whole(refusals)[sub["path"]])
                self.assertEqual(out["readings"], 0)

    def test_the_title_door_takes_a_checked_submission(self):
        """clinical-cme#498's comment, built in #67: a submitted claim of a document the bank
        holds takes the bank's title. The checksum is verified on the document as it was sent,
        before the title is changed, so the door still opens for a submission that carries one;
        and a slip in the title itself is refused, never mended by the door."""
        tag, doi = "ESC endocarditis 2023", "https://doi.org/10.1093/eurheartj/ehad193"
        src = {"title": tag, "body": "ESC", "year": 2023}
        self.write(
            "claims/RHEUM/RHEUM-01b.jsonl",
            [claim("b1", round=WRITER), claim("b2"), claim("b3", url=doi, source=src)],
        )
        long = dict(src, title="2023 ESC Guidelines for the management of endocarditis")
        page = "https://academic.oup.com/doi/full/10.1093/EURHEARTJ/ehad193/"
        sub = self.summed(1, R1, claims=[claim("n1", url=page, source=long)])
        out, refusals = self.merge([sub])
        self.assertClean(out)
        self.assertEqual((refusals, out["claims"], out["titled"]), ([], 1, 1))
        self.assertEqual(self.claims()["n1"]["source"]["title"], tag)
        slipped = self.summed(2, R2, claims=[claim("n2", url=page, source=long)])
        slipped["data"]["claims"][0]["source"]["title"] = long["title"].replace("2023", "2032")
        out, refusals = self.merge([slipped])
        self.assertIn("checksum", self.whole(refusals)[slipped["path"]])
        self.assertEqual((out["claims"], out["titled"]), (0, 0))
        self.assertNotIn("n2", self.claims())


class Signatures(Bank):
    def test_sign_withdraw_and_dispute(self):
        out, refusals = self.merge(
            signatures=[
                signature(1, "b1", "sign"),
                signature(2, "b2", "sign", at="2026-12-14T09:00:00Z"),
                signature(3, "b2", "dispute", at="2026-12-15T09:00:00Z", note="Table 2 says x."),
                signature(4, "nope", "sign"),
                signature(5, "b1", "dispute"),  # a dispute needs its note
            ]
        )
        self.assertClean(out)
        claims = self.claims()
        self.assertEqual(
            (claims["b1"]["standing"], claims["b1"]["signed"]), ("signed", "2026-12-15")
        )
        self.assertEqual(claims["b2"]["standing"], "contested")  # an open dispute
        self.assertNotIn("signed", claims["b2"])
        self.assertNotIn("comments", claims["b2"])  # a dispute's note is not merged
        self.assertEqual([r["submission"] for r in refusals], ["signatures/g4", "signatures/g5"])
        out, _ = self.merge(signatures=[signature(5, "b1", "withdraw")])
        self.assertEqual(self.claims()["b1"]["standing"], "withdrawn")
        # a signed claim rejected kept the date of its signature, which the check refuses: no
        # merge could reach the bank until someone mended the line
        self.assertClean(out)
        self.assertNotIn("signed", self.claims()["b1"])
        out, _ = self.merge(signatures=[signature(6, "b1", "sign", at="2026-12-16T01:00:00Z")])
        self.assertClean(out)
        self.assertEqual(self.claims()["b1"]["signed"], "2026-12-16")

    def test_a_later_objection_stands_however_the_two_times_are_written(self):
        for signed, objected in (
            ("2026-12-14T10:00:00Z", "2026-12-14T10:00:00.500Z"),  # "." sorts before "Z"
            ("2026-12-14T12:00:00+02:00", "2026-12-14T11:00:00Z"),  # 10:00 and 11:00
            ("2026-12-14T10:00Z", "2026-12-14T10:00:30Z"),
            ("2026-12-14T10:00:00Z", "2026-12-14T10:00:00Z"),  # one moment
            ("2026-12-14T10:00:00Z", "2026-12-14"),  # some time that day
        ):
            for action, standing in (("withdraw", "withdrawn"), ("dispute", "contested")):
                with self.subTest(signed=signed, objected=objected, action=action):
                    self.write("claims/RHEUM/RHEUM-01b.jsonl", [claim("b2")])
                    entries = [
                        signature(1, "b2", action, at=objected, note="Table 2 says x."),
                        signature(2, "b2", "sign", at=signed),
                    ]
                    out, refusals = self.merge(signatures=entries)
                    self.assertClean(out)
                    self.assertEqual(refusals, [])
                    self.assertEqual(self.claims()["b2"]["standing"], standing)
        # and a signature made after an objection still settles it
        self.write("claims/RHEUM/RHEUM-01b.jsonl", [claim("b2")])
        self.merge(
            signatures=[
                signature(1, "b2", "sign", at="2026-12-14T10:00:00.500Z"),
                signature(2, "b2", "dispute", at="2026-12-14T10:00:00Z", note="Table 2 says x."),
            ]
        )
        self.assertEqual(self.claims()["b2"]["standing"], "signed")

    def test_an_edit_or_a_comment_read_by_two_runs_is_merged_once(self):
        # made while a run went on: that run read it, and it is after the run's start
        entries = [
            signature(1, "b2", "edit", edit={"statement": "Widgets are tuned twice a week."}),
            signature(2, "b2", "comment", note=" Seen in the 2025 text. "),
        ]
        out, _ = self.merge(signatures=entries)
        self.assertEqual(out["signed"], 2)
        once = self.claims()["b2"]
        out, refusals = self.merge(signatures=entries)
        self.assertEqual((out["signed"], refusals, self.claims()["b2"]), (0, [], once))
        # another edit, and the same words again another time, are new
        later = [
            signature(3, "b2", "edit", edit={"locator": "Table 3"}, at="2026-12-15T03:00:00Z"),
            signature(4, "b2", "comment", note="Seen in the 2025 text.", at="2026-12-15T03:00:00Z"),
        ]
        out, _ = self.merge(signatures=later)
        self.assertEqual(out["signed"], 2)
        now = self.claims()["b2"]
        self.assertEqual((len(now["history"]), len(now["comments"])), (2, 2))

    def test_a_signature_of_a_day_to_come_is_refused_and_a_reading_gets_the_runs_day(self):
        # a day ahead of the run is a learner's own time zone; after it, a reading counts as made
        # after every signature, and a signature keeps every reading from counting (#700). The
        # reading is good whatever the learner's clock says, so it is kept with the run's day
        subs = [
            submission(1, R1, [], [reading("b2", R1, date="2026-12-16")]),
            submission(2, R2, [], [reading("b2", R2, date="2026-12-17")]),
        ]
        entries = [
            signature(1, "b1", "sign", at="2026-12-17T00:00:00Z"),
            signature(2, "b1", "edit", edit={"locator": "Table 3"}, at="2999-01-01"),
        ]
        out, refusals = self.merge(subs, entries)
        self.assertClean(out)
        self.assertEqual(
            [r["date"] for r in self.lines("readings/RHEUM/RHEUM-01b.jsonl")],
            ["2026-12-16", "2026-12-15"],
        )
        self.assertEqual([r["submission"] for r in refusals], ["signatures/g1", "signatures/g2"])
        self.assertTrue(all("more than a day after this run" in r["reason"] for r in refusals))
        self.assertEqual(self.claims()["b1"], claim("b1", round=WRITER))
        # an objection only holds back: taken whatever its time
        self.merge(signatures=[signature(3, "b1", "withdraw", at="2999-01-01")])
        self.assertEqual(self.claims()["b1"]["standing"], "withdrawn")

    def test_a_claim_checked_on_a_day_to_come_gets_the_runs_day(self):
        out, refusals = self.merge(
            [submission(1, R1, [claim("n1", checked="2027-01-14"), claim("n2")])]
        )
        self.assertClean(out)
        self.assertEqual(refusals, [])
        held = self.claims()
        self.assertEqual((held["n1"]["checked"], held["n2"]["checked"]), (AT[:10], "2026-12-13"))

    READ = "readings/RHEUM/RHEUM-01b.jsonl"
    EDIT = {"statement": "Widgets are tuned twice a week."}

    def edit_and_read(self, *readings, **fields):
        """One run with an edit of b2 made at noon on the 14th and these readings of it."""
        entry = signature(1, "b2", "edit", edit=self.EDIT, at="2026-12-14T12:00:00Z", **fields)
        subs = [submission(n, r["round"], [], [r]) for n, r in enumerate(readings, 1)]
        out, refusals = self.merge(subs, [entry])
        self.assertClean(out)
        return out, refusals

    def test_a_reading_of_the_wording_before_an_edit_never_corroborates_the_new_one(self):
        # read before the edit reached the bank, dated after it: it bound the claim as edited, so
        # the bank failed its own check and every merge after it stopped
        out, refusals = self.edit_and_read(reading("b2", R1, date="2026-12-15"))
        self.assertEqual(self.claims()["b2"]["standing"], "checked")
        self.assertEqual((self.lines(self.READ), out["readings"]), ([], 0))
        self.assertEqual(
            [(r["submission"][-2:], "before a physician's edit" in r["reason"]) for r in refusals],
            [("s1", True)],
        )
        self.assertClean(self.merge()[0])
        # the next run's reading is of the new wording
        out, _ = self.merge([submission(2, R2, [], [reading("b2", R2, date="2026-12-16")])])
        self.assertClean(out)
        self.assertEqual(self.claims()["b2"]["standing"], "corroborated")

    def test_a_reading_that_disagreed_before_an_edit_still_holds_the_claim_back(self):
        no = reading("b2", R1, "disagree", date="2026-12-15")
        out, refusals = self.edit_and_read(no, reading("b2", R2, date="2026-12-15"))
        self.assertEqual(self.claims()["b2"]["standing"], "contested")
        self.assertEqual((self.lines(self.READ), out["readings"]), ([no], 1))
        self.assertEqual(len(refusals), 1)

    def test_a_reading_on_file_dated_after_an_edit_merged_late_is_taken_out(self):
        old = [reading("b2", R1, date="2026-12-15"), reading("b2", R2, date="2026-12-13")]
        other = reading("b1", R2, date="2026-12-15")
        self.write(self.READ, old + [other])
        rows = [claim("b1", round=WRITER, standing="corroborated")]
        self.write("claims/RHEUM/RHEUM-01b.jsonl", rows + [claim("b2", standing="corroborated")])
        out, _ = self.edit_and_read(reading("b1", R3, date="2026-12-15"))
        self.assertEqual(self.claims()["b2"]["standing"], "checked")
        self.assertEqual(
            self.lines(self.READ), [old[1], other, reading("b1", R3, date="2026-12-15")]
        )
        self.assertEqual(out["written"].count(self.READ), 1)
        # a file with no reading left goes
        self.write("claims/RHEUM/RHEUM-01b.jsonl", [claim("b2", standing="corroborated")])
        self.write(self.READ, old[:1])
        out, _ = self.edit_and_read()
        self.assertFalse(os.path.exists(os.path.join(self.root, *self.READ.split("/"))))
        self.assertIn(self.READ, out["written"])

    def test_a_reading_in_one_run_with_a_comment_counts(self):
        # the claim was edited by an earlier run: this one's reading is of the new wording
        self.edit_and_read()
        note = signature(2, "b2", "comment", note="Read it.", at="2026-12-15T01:00:00Z")
        out, refusals = self.merge(
            [submission(1, R1, [], [reading("b2", R1, date="2026-12-15")])], [note]
        )
        self.assertClean(out)
        self.assertEqual((refusals, self.claims()["b2"]["standing"]), ([], "corroborated"))

    def test_an_edit_signed_at_once_stays_signed_and_keeps_no_agreement_with_the_old_words(self):
        no = reading("b2", R1, "disagree", date="2026-12-15")
        self.edit_and_read(no, reading("b2", R2, date="2026-12-15"), sign=True)
        self.assertEqual(self.claims()["b2"]["standing"], "signed")
        self.assertEqual(self.lines(self.READ), [no])

    def test_two_edits_of_one_moment_are_not_taken_for_one(self):
        first = signature(1, "b1", "edit", edit={"locator": "Table 3"})
        other = signature(2, "b1", "edit", edit={"locator": "Table 4"})
        out, refusals = self.merge(signatures=[first, other])
        self.assertClean(out)
        self.assertEqual([r["submission"] for r in refusals], ["signatures/g2"])
        self.assertIn("another edit of the same moment", refusals[0]["reason"])
        # read again after an edit that followed: still the one the claim holds
        later = signature(3, "b1", "edit", edit={"locator": "Table 5"}, at="2026-12-15T03:00:00Z")
        self.merge(signatures=[later])
        _, refusals = self.merge(signatures=[first, later])
        self.assertEqual(refusals, [])
        self.assertEqual(
            [h["at"] for h in self.claims()["b1"]["history"]], [AT, later["data"]["at"]]
        )
        # a full-text url taken away is gone from the claim, not held as null
        gone = signature(4, "b2", "edit", edit={"fulltext_url": None, "locator": "Table 6"})
        for _ in range(2):
            self.assertEqual(self.merge(signatures=[gone])[1], [])
        self.assertEqual(len(self.claims()["b2"]["history"]), 1)

    def test_an_edit_keeps_the_id_and_history_and_signs_when_asked(self):
        edit = {"statement": "Widgets are tuned twice a week.", "locator": "Table 3"}
        out, refusals = self.merge(signatures=[signature(1, "b1", "edit", edit=edit, sign=True)])
        self.assertClean(out)
        self.assertEqual(refusals, [])
        b1 = self.claims()["b1"]
        self.assertEqual(
            (b1["statement"], b1["standing"], b1["signed"]),
            (edit["statement"], "signed", "2026-12-15"),
        )
        self.assertEqual(b1["history"][0]["statement"], "Widgets are tuned once a week.")
        self.assertEqual(b1["history"][0]["at"], AT)
        bad = {"url": "https://intranet-mirror.example.com/a"}
        out, refusals = self.merge(signatures=[signature(2, "b2", "edit", edit=bad)])
        self.assertIn("private", refusals[0]["reason"])
        self.assertNotIn("history", self.claims()["b2"])
        out, refusals = self.merge(
            signatures=[signature(3, "b2", "edit", edit={"statement": "<i>x</i>"})]
        )
        self.assertIn("plain text", refusals[0]["reason"])

    def test_a_comment_signature_reaches_the_bank_and_nothing_else_of_a_signature(self):
        # A comment in `signatures` is public (the signing page keeps private ones in its
        # `private` collection, which the job never reads); no other field of a signature is read.
        secret = "PRIVATE PASSAGE copied from the guideline"
        sigs = [
            signature(1, "b1", "comment", note="Public: checked against table 2."),
            signature(3, "b2", "comment", note="  ", passage=secret),
            signature(4, "b2", "sign", note="private sign note", passage=secret, passages=[secret]),
            signature(5, "b2", "edit", edit={"locator": "Table 4", "passage": secret}, note="x"),
            signature(6, "b2", "edit", edit={"locator": "Table 4"}, note="x", comments=[secret]),
        ]
        out, refusals = self.merge(signatures=sigs)
        self.assertClean(out)
        self.assertEqual(
            [r["submission"] for r in refusals], ["signatures/g3", "signatures/g5"], refusals
        )
        claims = self.claims()
        self.assertEqual(
            claims["b1"]["comments"],
            [{"at": AT, "note": "Public: checked against table 2."}],
        )
        self.assertNotIn("comments", claims["b2"])
        self.assertEqual(claims["b2"]["locator"], "Table 4")
        for folder, _, files in os.walk(self.root):
            for name in files:
                with open(os.path.join(folder, name), encoding="utf-8") as fh:
                    text = fh.read()
                self.assertNotIn("PRIVATE", text, name)
                self.assertNotIn("private", text.lower().replace("private or", ""), name)


class DeckSignatures(Bank):
    """clinical-cme#757: what the owner signed on the back of a card in his own flashcard deck."""

    SINCE = "2026-12-01T08:00:00Z"
    RULES = [
        {"path": "signatures", "read": "owner", "write": "owner"},
        {"path": "deck/signing", "read": "owner", "write": "owner"},
    ]
    NO = {"note": "Another value."}
    WORDS = {"statement": "Widgets are tuned twice a week."}

    def on_card(self, n, cid="b1", action="sign", at="2026-12-15T09:00:00.500Z", **fields):
        b = self.claims().get(cid, {})
        seen = {k: b.get(k) for k in merge_inbox.SEEN_FIELDS}
        sig = signature(n, cid, action, at=at, **dict({"seen": seen, "fact": "w/x/y"}, **fields))
        return dict(sig, updatedAt="2026-12-15T12:00:00Z")

    def deck(self, sigs, now=(), before=(), at="2026-12-16T02:00:00Z", state=None, **deck):
        """A run whose deck holds `sigs`, with the signing page's new entries `now` and those merged
        `before`."""
        page = [*before, *now]
        doc = {"audience": "owner", "rules": self.RULES, "read": at, "page": page}
        doc.update(state=dict({"since": self.SINCE}, **(state or {})), signatures=sigs)
        dump = {"signatures": list(now), "deck": dict(doc, **deck)}
        return merge_inbox.merge(dump, root=self.root, resolver=resolver, at=at)

    def standing(self, cid="b1"):
        return self.claims()[cid]["standing"]

    def whys(self, out):
        return {k: v["why"] for k, v in out["deck_state"]["refused"].items()}

    def test_a_signature_on_a_card_reaches_the_bank_as_one_on_the_signing_page(self):
        out, refusals = self.deck([self.on_card(1)])
        self.assertClean(out)
        self.assertEqual(refusals, [])
        b1 = self.claims()["b1"]
        self.assertEqual((b1["standing"], b1["signed"]), ("signed", "2026-12-15"))
        self.assertEqual(out["signatures"], ["deck-signatures/g1"])
        self.assertEqual(out["deck_state"], {"merged": "2026-12-16T02:00:00Z", "refused": {}})

    def test_a_deck_that_others_may_open_or_write_signs_nothing(self):
        for deck in (
            {"audience": "org"},
            {"audience": None},
            {"rules": []},
            {"rules": None},
            {"rules": self.RULES[:1]},
            {"rules": [dict(self.RULES[0], write="interact"), self.RULES[1]]},
            {"rules": [{"path": "signatures", "write": "owner"}, self.RULES[1]]},
            {"rules": self.RULES + [{"path": "signatures/g1", "read": "view", "write": "admin"}]},
            {"read": None},
            {"state": {"since": None}},
            {"state": {"setting_up": True}},
            {"state": {"setting_up": True, "since": None}},
            {"state": {"merged": "soon"}},
            {"page": None},
            {"page": ["x"]},
            {"signatures": {}},
            {"signatures": [signature(1, "b1", "sign")]},  # no updatedAt
        ):
            out, refusals = self.deck([self.on_card(1, who="owner")], **deck)
            self.assertIsNone(out["deck_state"], deck)
            self.assertEqual([r["submission"] for r in refusals], ["deck-signatures"])
            self.assertEqual(self.standing(), "checked")
        out, _ = self.merge()
        self.assertNotIn("deck_state", out)
        # other rules beside them do no harm
        self.deck([self.on_card(1)], rules=[{"path": "", "read": "view"}] + self.RULES)
        self.assertEqual(self.standing(), "signed")

    def test_what_was_written_before_the_rules_were_in_force_is_refused_by_name(self):
        early = dict(self.on_card(1), updatedAt="2026-12-01T07:59:59Z")
        out, refusals = self.deck([early])
        self.assertEqual(self.standing(), "checked")
        self.assertEqual([r["submission"] for r in refusals], ["deck-signatures/g1"])
        self.assertEqual(self.whys(out), {"g1": "early"})
        self.assertIn("sign it again", out["deck_state"]["refused"]["g1"]["reason"])
        out, _ = self.deck([dict(self.on_card(2), updatedAt=self.SINCE)])  # in that very second
        self.assertEqual((self.standing(), self.whys(out)), ("signed", {}))

    def test_only_what_was_made_since_the_last_merge_and_by_the_read(self):
        state = {"read": "2026-12-15T10:00:00Z", "merged": "2026-12-15T09:00:00Z"}
        sigs = [
            self.on_card(1),  # in the second of the last merge: in the bank already
            self.on_card(2, "b2", at="2026-12-16T02:00:01.000Z"),  # the page still offers its undo
        ]
        out, refusals = self.deck(sigs, state=state)
        self.assertEqual((out["signatures"], refusals), ([], []))
        # read by a preparation meanwhile, but not merged: merged now
        out, _ = self.deck([self.on_card(3, at="2026-12-15T09:00:01.000Z")], state=state)
        self.assertEqual(out["signed"], 1)

    def test_the_decks_times_are_compared_as_moments_not_as_they_are_written(self):
        # 09:00 in UTC, written in a zone two hours ahead, and one two hours behind
        ahead, behind = "2026-12-15T11:00:00+02:00", "2026-12-15T07:00:00-02:00"
        cases = (
            # made at 09:00, merged by a run of 09:30 or of 08:30
            (dict(at=ahead), {"merged": "2026-12-15T09:30:00Z"}, {}, "checked"),
            (dict(at=behind), {"merged": "2026-12-15T08:30:00Z"}, {}, "signed"),
            # listed by a read of 09:30, or made after one of 08:30
            (dict(at=ahead), {}, {"read": "2026-12-15T09:30:00Z"}, "signed"),
            (dict(at=behind), {}, {"read": "2026-12-15T08:30:00Z"}, "checked"),
        )
        for sig, state, deck, standing in cases:
            with self.subTest(sig=sig, state=state, deck=deck):
                self.setUp()
                self.deck([self.on_card(1, **sig)], state=state, **deck)
                self.assertEqual(self.standing(), standing)
        # last written at 09:00, under rules in force since 08:30
        self.setUp()
        sig = dict(self.on_card(1), updatedAt=behind)
        out, _ = self.deck([sig], state={"since": "2026-12-15T08:30:00Z"})
        self.assertEqual((self.standing(), self.whys(out)), ("signed", {}))
        # an entry of the signing page made at 08:30 is no later one
        self.setUp()
        before = [signature(2, "b1", "sign", at="2026-12-15T10:30:00+02:00")]
        out, _ = self.deck([self.on_card(1, at=behind)], before=before)
        self.assertEqual((self.standing(), self.whys(out)), ("signed", {}))
        # the same edit, its time in the history written in another zone, is in the bank already
        for at in (ahead, behind):
            self.setUp()
            edit = self.on_card(1, action="edit", at=at, edit=self.WORDS)
            self.deck([edit])
            once = self.claims()["b1"]
            again = dict(edit, data=dict(edit["data"], at="2026-12-15T09:00:00.700Z"))
            out, refusals = self.deck([again])
            self.assertEqual((self.claims()["b1"], refusals, self.whys(out)), (once, [], {}))

    def test_a_claim_changed_since_the_card_was_written_is_not_signed(self):
        old = dict(self.on_card(1)["data"]["seen"], statement="Widgets are tuned once a month.")
        sigs = [
            self.on_card(1, seen=old),
            self.on_card(2, seen=None),
            self.on_card(3, action="edit", edit={"locator": "Table 9"}, sign=True, seen=old),
            self.on_card(4, "nope"),
            self.on_card(5, action="comment", note="Hello."),
            self.on_card(6, action="withdraw"),
        ]
        out, refusals = self.deck(sigs)
        self.assertEqual(self.standing(), "checked")
        self.assertEqual(
            self.whys(out),
            {
                "g1": "changed",
                "g2": "changed",
                "g3": "changed",
                "g4": "other",
                "g5": "other",
                "g6": "other",
            },
        )
        self.assertEqual(len(refusals), 6)
        # edited before he signed the old words: refused, not taken for a later edit
        page = [
            signature(6, "b2", "edit", at="2026-12-15T07:00:00Z", edit=self.WORDS, sign=False),
            signature(7, "nope", "sign"),
        ]
        out, _ = self.deck([self.on_card(8, "b2")], page)
        self.assertEqual(self.whys(out), {"g8": "changed"})
        self.deck([self.on_card(9, action="dispute", seen=old, **self.NO)])
        self.assertEqual(self.standing(), "contested")  # it only holds back

    def test_a_run_that_did_not_read_the_deck_does_not_turn_the_order_round(self):
        """The review's probe: signed on the card at 09:00, disputed on the signing page at 10:00."""
        for skipped in ({"audience": "org"}, None):
            self.setUp()
            sig = self.on_card(1)
            later = signature(2, "b1", "dispute", at="2026-12-15T10:00:00Z", **self.NO)
            if skipped:
                self.deck([sig], [later], **skipped)
            else:
                self.merge(signatures=[later])
            self.assertEqual(self.standing(), "contested")
            out, _ = self.deck([sig], before=[later], at="2026-12-23T02:00:00Z")
            self.assertEqual((self.standing(), self.whys(out)), ("contested", {"g1": "superseded"}))
        # nor a dispute made on the card before he signed the claim there
        self.setUp()
        wrong = self.on_card(3, action="dispute", **self.NO)
        signed = signature(4, "b1", "sign", at="2026-12-15T10:00:00Z")
        self.merge(signatures=[signed])
        out, _ = self.deck([wrong], before=[signed])
        self.assertEqual((self.standing(), self.whys(out)), ("signed", {"g3": "superseded"}))
        # one made there earlier, a comment, or one of another claim stands in no one's way
        before = [
            signature(5, "b1", "sign", at="2026-12-15T08:00:00Z"),
            signature(6, "b1", "comment", at="2026-12-15T11:00:00Z", note="Fine."),
            signature(7, "b2", "sign", at="2026-12-15T11:00:00Z"),
        ]
        self.deck([wrong], before=before)
        self.assertEqual(self.standing(), "contested")

    def test_a_signature_on_a_card_never_lifts_a_doubt(self):
        for standing in ("contested", "withdrawn", "lapsed"):
            self.write(
                "claims/RHEUM/RHEUM-01b.jsonl", [claim("b1", round=WRITER, standing=standing)]
            )
            sigs = [
                self.on_card(1),
                self.on_card(2, action="edit", edit={"locator": "Table 9"}, sign=True),
            ]
            out, _ = self.deck(sigs)
            self.assertEqual(self.standing(), standing)
            self.assertEqual(self.whys(out), {"g1": "doubt", "g2": "doubt"})
            self.assertIn("signing page", out["deck_state"]["refused"]["g1"]["reason"])
        # an open dispute of the same run, whichever page holds it
        self.setUp()
        early = signature(2, "b1", "dispute", at="2026-12-15T08:00:00Z", **self.NO)
        out, _ = self.deck([self.on_card(1)], [early])
        self.assertEqual((self.standing(), self.whys(out)), ("contested", {"g1": "doubt"}))

    def test_a_page_entry_refused_for_a_day_to_come_does_not_turn_a_card_away(self):
        far = signature(8, "b1", "sign", at="2999-01-01T00:00:00Z")
        out, _ = self.deck([self.on_card(1)], before=[far])
        self.assertEqual((self.standing(), self.whys(out)), ("signed", {}))
        # an objection is taken whatever its time, so it does
        far = signature(9, "b2", "dispute", at="2999-01-01T00:00:00Z", note="No.")
        out, _ = self.deck([self.on_card(2, "b2")], before=[far])
        self.assertEqual(self.whys(out), {"g2": "superseded"})

    def test_a_cards_edit_of_another_edits_moment_is_not_taken_for_it(self):
        at = "2026-12-15T09:00:00.500Z"
        card = self.on_card(1, action="edit", at=at, edit={"locator": "Table 4"})
        self.merge(signatures=[signature(8, "b1", "edit", at=at, edit={"locator": "Table 3"})])
        out, _ = self.deck([card])
        self.assertEqual(self.whys(out), {"g1": "superseded"})
        self.assertEqual(self.claims()["b1"]["locator"], "Table 3")

    def test_the_later_entry_of_one_run_stands_whichever_page_holds_it(self):
        early, late = "2026-12-15T09:00:00.000Z", "2026-12-15T10:00:00.000Z"
        self.deck(
            [self.on_card(3, "b2", at=early)], [signature(4, "b2", "dispute", at=late, **self.NO)]
        )
        self.assertEqual(self.standing("b2"), "contested")
        self.deck(
            [self.on_card(1, action="dispute", at=late, **self.NO)],
            [signature(2, "b1", "sign", at=early)],
        )
        self.assertEqual(self.standing(), "contested")

    def test_both_pages_entries_of_one_run_are_applied_in_the_order_of_their_times(self):
        early, late = "2026-12-15T09:00:00.000Z", "2026-12-15T10:00:00.000Z"
        edit = self.on_card(1, action="edit", at=early, edit=self.WORDS, sign=True)
        out, _ = self.deck([edit], [signature(2, "b1", "sign", at=late)])
        self.assertEqual(
            (self.whys(out), self.claims()["b1"]["statement"]), ({}, *self.WORDS.values())
        )
        page = signature(3, "b2", "edit", at=late, edit=self.WORDS, sign=True)
        out, _ = self.deck([self.on_card(4, "b2", at=early)], [page])
        self.assertEqual((self.whys(out), self.standing("b2")), ({}, "signed"))
        # the latest of those merged before counts, in whatever order the page lists them
        before = [
            signature(5, "b1", "sign", at="2026-12-16T09:00:00Z"),
            signature(6, "b1", "sign", at="2026-12-15T07:00:00Z"),
        ]
        out, _ = self.deck([self.on_card(7)], before=before)
        self.assertEqual(self.whys(out), {"g7": "superseded"})

    def test_entries_merged_twice_change_nothing(self):
        """`deck/signing` could not be written after the merge: the next run meets them again."""
        full = {"fulltext_url": "https://example.org/full"}
        for edit in (self.WORDS, full):
            self.setUp()
            sigs = [
                self.on_card(1, at="2026-12-15T08:00:00.000Z"),
                self.on_card(2, action="edit", edit=edit, sign=True),
            ]
            self.deck(sigs)
            first = self.claims()
            self.assertEqual(len(first["b1"]["history"]), 1)
            out, _ = self.deck(sigs)
            self.assertNotIn("g2", self.whys(out))
            self.assertEqual(self.claims(), first)
        self.setUp()
        sigs = [self.on_card(1)]
        self.deck(sigs)
        rows = list(self.claims().values())
        rows[0]["standing"] = "contested"  # the weekly rule demoted it since
        self.write("claims/RHEUM/RHEUM-01b.jsonl", rows)
        self.deck(sigs)
        self.assertEqual(self.standing(), "contested")

    def test_an_entry_that_a_later_edit_followed_is_said_to_be_superseded(self):
        sigs = [
            self.on_card(1, at="2026-12-15T08:00:00.000Z"),
            self.on_card(2, action="edit", edit=self.WORDS, sign=True),
        ]
        self.deck([sigs[1]])
        out, _ = self.deck(sigs)
        self.assertEqual(self.whys(out), {"g1": "superseded"})

    def test_what_was_refused_before_is_still_said(self):
        old = {"g9": {"why": "doubt", "reason": "x"}, "gone": {"why": "doubt", "reason": "x"}}
        state = {"merged": "2026-12-15T23:00:00Z", "refused": old}
        out, _ = self.deck([self.on_card(9)], state=state)
        self.assertEqual(out["deck_state"]["refused"], {"g9": old["g9"]})

    def test_the_command_writes_the_decks_next_state(self):
        out = os.path.join(self.root, "deck.json")
        dump = os.path.join(self.root, "dump.json")
        good = {"audience": "owner", "rules": self.RULES, "read": AT, "page": [], "signatures": []}
        good["state"] = {"since": self.SINCE}
        for deck, there in ((dict(good, audience="org"), False), (good, True)):
            with open(dump, "w", encoding="utf-8") as fh:
                json.dump({"deck": deck}, fh)
            with contextlib.redirect_stdout(io.StringIO()):
                merge_inbox.main(
                    [dump, "--root", self.root, "--no-resolve", "--deck-state-out", out]
                )
            self.assertEqual(os.path.exists(out), there)
        with open(out, encoding="utf-8") as fh:
            self.assertEqual(json.load(fh), {"merged": AT, "refused": {}})


class Demote(Bank):
    def test_three_later_disagreements_demote_a_signed_claim(self):
        self.write(
            "claims/RHEUM/RHEUM-01b.jsonl",
            [claim("b1", standing="signed", signed="2026-12-10"), claim("b2")],
        )
        self.write(
            "readings/RHEUM/RHEUM-01b.jsonl",
            [
                reading("b1", R1, "disagree", date="2026-12-10"),  # the signature's day: before it
                reading("b1", R2, "disagree", date="2026-12-11"),
                reading("b1", R3, "disagree", date="2026-12-12"),
            ],
        )
        out = demote.demote(root=self.root)
        self.assertEqual(out["demoted"], [])
        self.write(
            "readings/RHEUM/RHEUM-01b.jsonl",
            self.lines("readings/RHEUM/RHEUM-01b.jsonl")
            + [reading("b1", R4, "disagree", date="2026-12-13")],
        )
        out = demote.demote(root=self.root)
        self.assertEqual(out["demoted"], ["b1"])
        self.assertEqual(out["problems"], [])
        b1 = self.claims()["b1"]
        self.assertEqual((b1["standing"], b1["signed"]), ("contested", "2026-12-10"))

    def test_the_command_lines(self):
        path = os.path.join(self.root, "dump.json")
        refused = os.path.join(self.root, "refusals.json")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(
                {"submissions": [submission(1, R1, claims=[claim("n1", url="http://x.org")])]}, fh
            )
        with contextlib.redirect_stdout(io.StringIO()) as printed:
            code = merge_inbox.main(
                [path, "--refusals", refused, "--root", self.root, "--no-resolve"]
            )
        self.assertEqual(code, 0)
        self.assertEqual(
            json.loads(printed.getvalue())["submissions"], ["inbox/u_anna/submissions/s1"]
        )
        with open(refused, encoding="utf-8") as fh:
            self.assertIn("https", json.load(fh)[0]["reason"])
        # the refusals carry the run's time given by --at, not the clock's
        state_file = os.path.join(self.root, "state.json")
        next_file = os.path.join(self.root, "next.json")
        later = "2030-01-02T03:04:05Z"
        old = {"last": None, "merged_ids": ["inbox/u_bo/submissions/s9"]}
        # the first night is the seeded state; then a state of before #577 (no retry)
        seed = {"last": None, "merged_ids": []}
        for state in (seed, old, dict(old, retry={"inbox/u_bo/submissions/s8": 1})):
            with open(state_file, "w", encoding="utf-8") as fh:
                json.dump(state, fh)
            argv = [path, "--refusals", refused, "--state", state_file, "--state-out", next_file]
            with contextlib.redirect_stdout(io.StringIO()) as printed:
                code = merge_inbox.main(argv + ["--at", later, "--root", self.root, "--no-resolve"])
            self.assertEqual(code, 0)
            nxt = json.loads(printed.getvalue())["next_state"]
            with open(next_file, encoding="utf-8") as fh:
                self.assertEqual(json.load(fh), nxt)
            self.assertEqual(nxt["last"], later)
            self.assertEqual(nxt["merged_ids"][-1], "inbox/u_anna/submissions/s1")
            self.assertEqual(nxt["retry"], {})  # s8 is not on the page any longer
            unread = ["inbox/u_bo/submissions/s8"] if "retry" in state else []
            self.assertEqual(json.loads(printed.getvalue())["retry_unread"], unread)
            with open(refused, encoding="utf-8") as fh:
                self.assertEqual({r["at"] for r in json.load(fh)}, {later})
        # a state that is missing or damaged is refused (exit 2), never read as the first night
        damaged = [
            None,  # no longer the first night: only the seeded state is
            [],
            {},
            {"last": AT},
            {"merged_ids": []},
            {"exists": True, "version": 7, "updatedAt": AT},  # the database's envelope
            {"data": {"last": AT, "merged_ids": []}},  # a wrapper around the data
            {"last": AT, "merged_ids": [], "version": 7},
            "inbox/u/submissions/s1",
            dict(seed, merged_ids="inbox/u/submissions/s1"),
            dict(seed, merged_ids={"inbox/u/submissions/s1": 1}),
            dict(seed, merged_ids=[None, ["x"]]),
            dict(seed, retry=["inbox/u/submissions/s1"]),
            dict(seed, retry={"inbox/u/submissions/s1": True}),
            dict(seed, retry={"inbox/u/submissions/s1": 0}),
            dict(seed, retry={"inbox/u/submissions/s1": merge_inbox.RETRY_RUNS}),
            dict(seed, retry={"inbox/u/submissions/s1": "1"}),
            dict(seed, last=5),
        ]
        for state in [False] + damaged:  # False: no file at all
            with self.subTest(state=state):
                if os.path.exists(state_file):
                    os.remove(state_file)
                if state is not False:
                    with open(state_file, "w", encoding="utf-8") as fh:
                        json.dump(state, fh)
                argv = [path, "--state", state_file, "--root", self.root, "--no-resolve"]
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(
                    io.StringIO()
                ) as err, self.assertRaises(SystemExit) as stop:
                    merge_inbox.main(argv)
                self.assertEqual(stop.exception.code, 2)
                self.assertIn("state", err.getvalue())
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            merge_inbox.main([path, "--state-out", next_file, "--root", self.root])
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(demote.main(["--root", self.root]), 0)
            # a date is still taken, and read by nothing (clinical-cme#691)
            self.assertEqual(demote.main(["--root", self.root, "--date", "2026-12-20"]), 0)
        self.assertTrue(check.load_points())


def boom(host):
    """A resolver that fails as no check expects, for one host: the merge raises on its claim."""
    if host == "boom.example.com":
        raise RuntimeError("the resolver broke")
    return PUBLIC


class OneSubmissionCannotStopTheMerge(Bank):
    """clinical-cme#688: each of these crashed the merge or left a bank file that no longer
    parsed, and the same submission was read again at every run. Now the claim, or the
    submission, is refused and logged, the rest of the run is filed, and the bank checks clean."""

    GOOD = "inbox/u_bjorn/submissions/s9"

    def run_with(self, bad):
        good = submission(9, R4, claims=[claim("good")], who="u_bjorn")
        good["data"]["created"] = "2026-12-14T23:00:00Z"  # after the bad one
        out, refusals = self.merge([bad, good])
        self.assertClean(out)
        self.assertEqual(
            sorted(out["submissions"]), sorted([bad["path"], self.GOOD])
        )  # both handled
        self.assertIn("good", self.claims())
        path = os.path.join(self.root, "claims", "RHEUM", "RHEUM-01b.jsonl")
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        self.assertEqual(len(text.splitlines()), text.count("\n"))  # one claim a line
        return out, [r["reason"] for r in refusals if r["submission"] == bad["path"]]

    def test_a_claim_the_entry_check_once_let_through_or_raised_on_is_refused(self):
        rows = {
            "tier-list": {"tier": []},
            "tier-float": {"tier": 1.0},
            "surrogate": {"statement": "Widgets are tuned \ud800 once a week."},
            "ls-statement": {"statement": "Widgets are tuned\u2028once a week."},
            "nel-locator": {"locator": "Section 2\x85table 1"},
            "point-end": {"point": "RHEUM-01b\n"},
            "url-end": {"url": "https://example.org/x\n"},
            "date": {"checked": "2026-99-99"},
        }
        for cid, fields in rows.items():
            with self.subTest(cid):
                out, reasons = self.run_with(submission(1, R1, claims=[claim(cid, **fields)]))
                self.assertEqual(out["claims"], 1)  # the good one
                self.assertNotIn(cid, self.claims())
                self.assertEqual(len(reasons), 1)
                self.assertTrue(reasons[0].startswith("claim %s: " % cid), reasons)
                self.setUp()
        bad = claim("id-end\n", url="https://example.org/x")  # only its id is wrong
        out, reasons = self.run_with(submission(1, R1, claims=[bad]))
        self.assertEqual((out["claims"], len(reasons)), (1, 1))
        self.assertIn("id:", reasons[0])
        self.assertEqual(
            os.listdir(os.path.join(self.root, "claims", "RHEUM")), ["RHEUM-01b.jsonl"]
        )

    def test_a_reading_with_a_line_end_or_a_day_that_is_none_is_refused(self):
        for n, fields in enumerate(
            (
                {"date": "2026-99-99"},
                {"date": "2026-12-14\n"},
                {"claim": "b2\n"},
                {"point": "RHEUM-01b\n"},
            )
        ):
            with self.subTest(n):
                bad = submission(1, R1, readings=[dict(reading("b2", R1), **fields)])
                out, reasons = self.run_with(bad)
                self.assertEqual((out["readings"], len(reasons)), (0, 1))
                self.assertEqual(self.lines("readings/RHEUM/RHEUM-01b.jsonl"), [])
                self.setUp()

    def test_a_submission_whose_data_is_not_an_object_is_refused_by_its_shape(self):
        for data in ([], [{"created": AT}], "text", 5, None, True):
            with self.subTest(data=data):
                out, reasons = self.run_with(dict(submission(1, R1), data=data))
                self.assertEqual(reasons, ["refused whole: not a JSON object"])
                self.setUp()
        # a signature whose data is a list is not read either, and stops nothing
        out, refusals = self.merge(
            signatures=[{"id": "g1", "data": []}, signature(2, "b2", "sign")]
        )
        self.assertEqual(out["signed"], 1)
        self.assertEqual(self.claims()["b2"]["standing"], "signed")

    def test_a_created_or_a_database_time_on_no_day_is_not_taken(self):
        bad = submission(1, R1, claims=[claim("n1")], created="2026-99-99T20:00:00Z")
        out, reasons = self.run_with(bad)
        self.assertEqual(reasons, ["refused whole: created: an ISO time"])
        self.setUp()
        bad = submission(1, R1, claims=[claim("n1")], created="2026-12-14T20:00:00Z\n")
        self.assertEqual(self.run_with(bad)[1], ["refused whole: created: an ISO time"])
        self.setUp()
        # an `updatedAt` that is no time counts on the run's day, as one that is missing does
        subs = [
            dict(submission(1, R1, claims=[claim("g%d" % i) for i in range(200)]), updatedAt=AT),
            dict(
                submission(2, R2, claims=[claim("h%d" % i) for i in range(150)]),
                updatedAt="2026-99-99T00:00:00Z",
            ),
        ]
        out, refusals = self.merge(subs)
        self.assertEqual(out["claims"], 200)
        self.assertIn("at most 300 a day", refusals[0]["reason"])

    def test_a_submission_the_merge_raises_on_is_refused_whole_and_leaves_nothing(self):
        bad = submission(
            1,
            R1,
            claims=[claim("m%d" % i) for i in range(200)]
            + [claim("boom", url="https://boom.example.com/x")],
            readings=[reading("b2", R1, "disagree")],
        )
        bad["data"]["engine"] = "8.13.0"
        later = submission(2, R2, claims=[claim("k%d" % i) for i in range(150)])
        later["data"]["created"] = "2026-12-14T22:00:00Z"
        with self.assertRaises(RuntimeError):  # what the submission does without the guard
            B.claim_hosts_problems(bad["data"]["claims"][-1], boom, {})
        good = submission(9, R4, claims=[claim("good")], who="u_bjorn")
        good["data"]["created"] = "2026-12-14T23:00:00Z"
        dump = {"submissions": [bad, later, good]}
        out, refusals = merge_inbox.merge(dump, root=self.root, resolver=boom, at=AT)
        self.assertClean(out)
        self.assertEqual(
            [(r["submission"], r["reason"]) for r in refusals],
            [
                (
                    bad["path"],
                    "refused whole: could not be read (RuntimeError); read again next run",
                )
            ],
        )
        claims = self.claims()
        self.assertEqual(len(claims), 2 + 150 + 1)  # nothing of the bad one; all of the others
        self.assertFalse([c for c in claims if c.startswith("m") or c == "boom"])
        self.assertEqual(claims["b2"]["standing"], "checked")  # its reading is not counted
        self.assertEqual(self.lines("readings/RHEUM/RHEUM-01b.jsonl"), [])
        # its 201 claims and readings do not count towards its submitter's day: 150 more fit
        self.assertEqual((out["claims"], out["readings"], out["unchecked"]), (151, 0, 2))
        self.assertEqual(out["refused"], 1)
        # not final and not silent: read again next run, and named for the job's report
        self.assertEqual((out["retry"], out["unreadable"]), ([bad["path"]], [bad["path"]]))
        self.assertEqual(out["submissions"], [bad["path"], later["path"], good["path"]])
        state, ended, _ = merge_inbox.next_state({"last": None, "merged_ids": []}, out, AT)
        self.assertEqual(state["merged_ids"], [later["path"], good["path"]])
        self.assertEqual((state["retry"], ended), ({bad["path"]: 1}, []))

    def test_a_fault_of_the_tools_does_not_use_up_the_inbox(self):
        """The reducer itself raising (a bug of ours, not a submitter's document): no submission
        is handled, each is named, and the same documents are merged once the fault is mended."""
        subs = [submission(n, r, claims=[claim("n%d" % n)]) for n, r in ((1, R1), (2, R2))]
        paths = [sub["path"] for sub in subs]
        reduce = check.claims_reduce

        def broken(*args, **kw):
            raise KeyError("a bug in the reducer")

        check.claims_reduce = broken
        try:
            out, refusals = self.merge(subs)
        finally:
            check.claims_reduce = reduce
        self.assertClean(out)
        self.assertEqual((out["claims"], out["written"]), (0, []))
        self.assertEqual((out["retry"], out["unreadable"]), (paths, paths))
        self.assertEqual(
            [r["reason"] for r in refusals],
            ["refused whole: could not be read (KeyError); read again next run"] * 2,
        )
        state, ended, _ = merge_inbox.next_state({"last": None, "merged_ids": []}, out, AT)
        self.assertEqual((state["merged_ids"], state["retry"]), ([], dict.fromkeys(paths, 1)))
        # mended: the next run reads the same paths (they are in `retry`) and files them
        out, refusals = self.merge(subs)
        self.assertEqual(
            (out["claims"], out["retry"], out["unreadable"], refusals), (2, [], [], [])
        )
        state, ended, _ = merge_inbox.next_state(state, out, AT)
        self.assertEqual((state["merged_ids"], state["retry"]), (paths, {}))
        # never mended: bounded as a checksum refusal is, handled in its RETRY_RUNS-th run
        last = {"last": None, "merged_ids": [], "retry": {paths[0]: merge_inbox.RETRY_RUNS - 1}}
        summary = {"submissions": paths[:1], "retry": paths[:1], "unreadable": paths[:1]}
        state, ended, _ = merge_inbox.next_state(last, summary, AT)
        self.assertEqual((state["merged_ids"], state["retry"], ended), (paths[:1], {}, paths[:1]))

    def test_a_time_on_no_day_is_no_time_for_a_signature_the_state_or_the_run(self):
        none = "2026-99-99T02:00:00Z"
        out, refusals = self.merge(signatures=[signature(1, "b2", "sign", at=none)])
        self.assertEqual(out["signed"], 0)
        self.assertEqual(refusals[0]["reason"], "signature: at, an ISO time")
        self.assertEqual(self.claims()["b2"]["standing"], "checked")
        self.assertIn("last", merge_inbox.state_problem({"last": none, "merged_ids": []}))
        self.assertIsNone(merge_inbox.state_problem({"last": AT, "merged_ids": []}))
        dump = os.path.join(self.root, "dump.json")
        with open(dump, "w", encoding="utf-8") as fh:
            json.dump({"submissions": []}, fh)
        with contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(
            SystemExit
        ) as stop:
            merge_inbox.main([dump, "--at", none, "--root", self.root, "--no-resolve"])
        self.assertEqual(stop.exception.code, 2)
        self.assertIn("--at", err.getvalue())

    def test_only_the_submission_that_raised_is_put_back(self):
        first = submission(1, R1, claims=[claim("n1")], readings=[reading("b2", R1)])
        first["data"]["created"] = "2026-12-14T19:00:00Z"
        bad = submission(
            2, R2, claims=[claim("n2"), claim("boom", url="https://boom.example.com/x")]
        )
        slip = submission(3, R3, claims=[claim("n3")])
        slip["data"].update(created="2026-12-14T18:00:00Z", engine="9.0.0")  # no checksum: retried
        dump = {"submissions": [slip, first, bad]}
        out, refusals = merge_inbox.merge(dump, root=self.root, resolver=boom, at=AT)
        self.assertClean(out)
        self.assertEqual(sorted(self.claims()), ["b1", "b2", "n1"])
        self.assertEqual(self.lines("readings/RHEUM/RHEUM-01b.jsonl"), [reading("b2", R1)])
        self.assertEqual((out["claims"], out["readings"], out["unchecked"]), (1, 1, 1))
        # both are read again; only the one the merge raised on is `unreadable`
        self.assertEqual(out["retry"], [slip["path"], bad["path"]])
        self.assertEqual(out["unreadable"], [bad["path"]])
        self.assertEqual(len(refusals), 2)

    def test_a_lone_surrogate_in_a_path_or_an_id_does_not_stop_the_command_line(self):
        odd = "inbox/u_anna/submissions/s\ud800"
        bad = dict(submission(1, R1, claims=[claim("x\udfff"), claim("n1")]), path=odd)
        files = {
            n: os.path.join(self.root, n + ".json") for n in ("dump", "refused", "state", "next")
        }
        with open(files["dump"], "w", encoding="utf-8") as fh:
            json.dump({"submissions": [bad]}, fh)  # escaped, as the page's JSON gives it
        with open(files["state"], "w", encoding="utf-8") as fh:
            json.dump({"last": None, "merged_ids": []}, fh)
        argv = [files["dump"], "--refusals", files["refused"], "--state", files["state"]]
        argv += ["--state-out", files["next"], "--at", AT, "--root", self.root, "--no-resolve"]
        with contextlib.redirect_stdout(io.StringIO()) as printed:
            self.assertEqual(merge_inbox.main(argv), 0)
        printed.getvalue().encode("utf-8")  # what a pipe or a file takes
        summary = json.loads(printed.getvalue())
        self.assertEqual((summary["submissions"], summary["claims"]), ([odd], 1))
        with open(files["next"], encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["merged_ids"], [odd])  # the path as it is on the page
        with open(files["refused"], encoding="utf-8") as fh:
            refusals = json.load(fh)
        self.assertEqual(len(refusals), 1)
        self.assertTrue(refusals[0]["reason"].startswith("claim x\udfff: id:"), refusals)
        self.assertEqual(
            merge_inbox.dumps(["\u00b5g \u2265 3", "a\ud800"]),
            '[\n "\u00b5g \u2265 3",\n "a\\ud800"\n]',
        )

    def test_a_surrogate_counts_towards_the_size(self):
        big = [claim("s%d" % i, statement="\ud800" * 400) for i in range(900)]  # over 1 MB
        out, reasons = self.run_with(submission(1, R1, claims=big))
        self.assertEqual(len(reasons), 1)
        self.assertIn("1 MB", reasons[0])


class ARefusedLineIsNeverDropped(Bank):
    """clinical-cme#690: a tool that rewrites a file from the lines the check passes would lose
    the refused one, and the check after it would pass. The shared read refuses such a bank."""

    FILE = "claims/RHEUM/RHEUM-01b.jsonl"

    def setUp(self):
        super().setUp()
        self.write(
            self.FILE,
            [
                claim("b1", standing="signed", signed="2026-12-10"),
                claim("long", statement="w" * 600),
            ],
        )
        self.write(
            "readings/RHEUM/RHEUM-01b.jsonl",
            [reading("b1", r, "disagree", date="2026-12-13") for r in (R1, R2, R3)],
        )

    def snapshot(self):
        out = {}
        for folder, _, names in os.walk(self.root):
            for n in names:
                with open(os.path.join(folder, n), "rb") as fh:
                    out[os.path.relpath(os.path.join(folder, n), self.root)] = fh.read()
        return out

    def test_the_read_names_every_refused_line_and_reads_in_part_only_when_told(self):
        self.write("claims/RHEUM/RHEUM-01a.jsonl", [claim("a1", "RHEUM-01a")])
        self.write(
            "readings/RHEUM/RHEUM-01b.jsonl",
            self.lines("readings/RHEUM/RHEUM-01b.jsonl") + [reading("b1", "anna")],
        )
        with self.assertRaises(B.BankUnclean) as stop:
            B.read_bank(self.root)
        self.assertIsInstance(stop.exception, ValueError)
        found = stop.exception.problems
        self.assertEqual(len(found), 2)
        self.assertTrue(found[0].startswith("claims/RHEUM/RHEUM-01b.jsonl:2: statement is 600"))
        self.assertTrue(found[1].startswith("readings/RHEUM/RHEUM-01b.jsonl:4: round:"), found)
        bank, order, readings = B.read_bank(self.root, partial=True)
        self.assertEqual(order, {"RHEUM-01a": ["a1"], "RHEUM-01b": ["b1"]})
        self.assertEqual(len(readings["RHEUM-01b"]), 3)

    def test_an_id_in_two_files_is_refused_the_read_since_the_tools_find_by_id_alone(self):
        self.write(self.FILE, [claim("b1"), claim("b2")])
        self.write("claims/RHEUM/RHEUM-01a.jsonl", [claim("b2", "RHEUM-01a")])
        before = self.snapshot()
        with self.assertRaises(B.BankUnclean) as stop:
            self.merge([submission(1, R4, readings=[reading("b2", R4, "disagree")])])
        self.assertEqual(
            stop.exception.problems,
            [
                "claims/RHEUM/RHEUM-01b.jsonl: id b2 is also in claims/RHEUM/RHEUM-01a.jsonl: "
                "an id is one claim's in the whole bank"
            ],
        )
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(len(B.read_bank(self.root, partial=True)[0]["claims"]), 3)

    def test_a_clean_bank_is_read_as_before(self):
        self.write(self.FILE, [claim("b1"), claim("b2")])
        bank, order, _ = B.read_bank(self.root)
        self.assertEqual(order, {"RHEUM-01b": ["b1", "b2"]})

    def test_the_merge_writes_nothing_into_a_bank_with_more_refused_lines_than_it_sets_aside(self):
        # one refused line is set aside and the merge goes on (tests/test_quarantine.py); more
        # than a handful at once is not the lines' fault, and the merge stops as before
        self.write(
            self.FILE,
            [claim("b1", standing="signed", signed="2026-12-10")]
            + [claim("long%d" % n, statement="w" * 600) for n in range(6)],
        )
        before = self.snapshot()
        with self.assertRaises(B.BankUnclean):
            self.merge([submission(1, R4, claims=[claim("n1")])])
        self.assertEqual(self.snapshot(), before)
        files = {
            n: os.path.join(self.root, n + ".json") for n in ("dump", "refused", "state", "next")
        }
        with open(files["dump"], "w", encoding="utf-8") as fh:
            json.dump({"submissions": [submission(1, R4, claims=[claim("n1")])]}, fh)
        with open(files["state"], "w", encoding="utf-8") as fh:
            json.dump({"last": None, "merged_ids": []}, fh)
        before = self.snapshot()
        argv = [files["dump"], "--refusals", files["refused"], "--state", files["state"]]
        argv += ["--state-out", files["next"], "--at", AT, "--root", self.root, "--no-resolve"]
        with contextlib.redirect_stdout(io.StringIO()) as printed:
            self.assertEqual(merge_inbox.main(argv), 1)  # the job opens no pull request
        with open(files["refused"], encoding="utf-8") as fh:
            self.assertEqual(json.load(fh), [])  # the job adds its own refusal to it
        os.remove(files["refused"])
        self.assertEqual(self.snapshot(), before)  # no bank file changed, no next state
        summary = json.loads(printed.getvalue())
        self.assertEqual(sorted(summary), ["error", "problems", "written"])
        self.assertEqual(summary["written"], [])
        self.assertTrue(summary["problems"][0].startswith(self.FILE + ":2: statement is 600"))
        self.assertIn("6 lines are refused, more than 5 at once", summary["error"])

    def test_the_demote_writes_nothing_into_a_bank_with_a_refused_line(self):
        before = self.snapshot()
        with self.assertRaises(B.BankUnclean):
            demote.demote(root=self.root)
        with contextlib.redirect_stdout(io.StringIO()) as printed:
            self.assertEqual(demote.main(["--root", self.root, "--date", "2026-12-20"]), 1)
        self.assertEqual(self.snapshot(), before)
        summary = json.loads(printed.getvalue())
        self.assertEqual((summary["demoted"], summary["written"]), ([], []))
        self.assertTrue(summary["problems"][0].startswith(self.FILE + ":2: statement is 600"))
        # the same bank without the refused line: b1 is demoted, so the guard was what stopped it
        self.write(self.FILE, [claim("b1", standing="signed", signed="2026-12-10")])
        self.assertEqual(demote.demote(root=self.root)["demoted"], ["b1"])


if __name__ == "__main__":
    unittest.main()
