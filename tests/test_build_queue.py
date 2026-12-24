# SPDX-License-Identifier: MIT
"""tools/build_queue.py (clinical-cme#427): the claims waiting for a physician, contested first, with
every reading and nothing about a learner. Run: python3 -m unittest discover -s tests"""

import contextlib
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import build_queue as signing_queue  # noqa: E402 -- tools/ is on the path above


class NoStdlibShadow(unittest.TestCase):
    """No module in tools/ takes a standard library module's name: with tools/ on the path it
    would shadow it (tools/queue.py did, the standard library's queue)."""

    @unittest.skipUnless(hasattr(sys, "stdlib_module_names"), "Python 3.10+ lists them")
    def test_no_tool_named_like_a_standard_module(self):
        names = {f[:-3] for f in os.listdir(os.path.join(ROOT, "tools")) if f.endswith(".py")}
        self.assertEqual(sorted(names & set(sys.stdlib_module_names)), [])


ROUND_A = "a" * 16
ROUND_B = "b" * 16


def source(year):
    return {"title": "A made-up text", "body": "A made-up society", "year": year}


def claim(cid, **fields):
    out = {
        "id": cid,
        "point": "RHEUM-01b",
        "statement": "Colchicine is cleared in part by CYP3A4.",
        "kind": "mechanism",
        "tier": 1,
        "source": {"title": "A product text", "body": "A regulator", "year": 2025},
        "url": "https://example.org/label",
        "locator": "Section 4.5",
        "anchor": "metabolised by CYP3A4",
        "standing": "checked",
        "origin": "round",
        "checked": "2026-12-13",
    }
    out.update(fields)
    return out


def reading(cid, rnd, verdict, says=None, date="2026-12-14"):
    out = {"claim": cid, "point": "RHEUM-01b", "round": rnd, "date": date, "verdict": verdict}
    if says:
        out["says"] = says
    return out


class Queue(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)

    def bank(self, claims, readings=()):
        for folder, rows in (("claims", claims), ("readings", readings)):
            if not rows:
                continue
            os.makedirs(os.path.join(self.root, folder, "RHEUM"))
            with open(os.path.join(self.root, folder, "RHEUM", "RHEUM-01b.jsonl"), "w") as fh:
                fh.write("".join(json.dumps(r) + "\n" for r in rows))

    def test_what_waits_and_what_does_not(self):
        self.bank(
            [
                claim("dose", kind="dose", statement="Colchicine 0.5 mg twice daily."),
                claim("thr", kind="threshold"),
                claim("t3", tier=3),
                claim("plain"),
                claim("signed", kind="dose", standing="signed", signed="2026-12-10"),
                claim("gone", kind="dose", standing="withdrawn"),
                claim("old", kind="threshold", standing="lapsed"),
                claim("cont", standing="contested"),
                claim("dem", standing="contested", signed="2026-12-01"),
                # clinical-cme#513: a cut-off filed as a recommendation waits as a threshold does
                claim(
                    "fig",
                    kind="recommendation",
                    statement="Colchicine is avoided when creatinine clearance is below 30 mL/min.",
                ),
                claim(
                    "rec",
                    kind="recommendation",
                    statement="Colchicine is avoided with ciclosporin.",
                ),
            ]
        )
        q = signing_queue.build(self.root, now="2026-12-14T00:00:00Z")
        why = {e["id"]: e["why"] for e in q["claims"]}
        self.assertEqual(
            why,
            {
                "dose": ["unsigned dose"],
                "thr": ["unsigned threshold"],
                "t3": ["tier 3"],
                "cont": ["contested"],
                "dem": ["demoted from signed"],
                "fig": ["unsigned figure in a recommendation"],
            },
        )
        self.assertEqual(q["count"], 6)
        self.assertEqual(q["ranked_by"], "readings")
        dem = next(e for e in q["claims"] if e["id"] == "dem")
        self.assertTrue(dem["demoted"])
        # clinical-cme#691: demoted is contested and once signed, nothing else
        self.assertEqual([e["id"] for e in q["claims"] if e["demoted"]], ["dem"])
        self.assertEqual(dem["domain"], "RHEUM")

    def test_a_dose_from_1900_to_2099_waits_and_an_editions_year_does_not(self):
        """clinical-cme#557: such a number was read as a year wherever it stood, so a dose or a
        cut-off filed as a recommendation did not wait; `units` and some number words too."""
        waits = [
            "Offer sprocket factor D 2000 units daily to adults lacking widgets.",
            "Use a dose of 2000.",
            "The widget count should be kept above 2000 per microlitre.",
            "Give 10units of sprocket therapy.",
            "Reassess the flange within fifteen minutes.",
            "Reassess the flange within sixty minutes.",
            "Reassess the flange within ninety minutes.",
            # a unit by its form or in other letters, after a name; no name after `the 2000`
            "Refit when the reading reaches WCK 2000 pg/mL in adults.",
            "Offer adults Sprocketol 2000 MG at night.",
            "Aim for the 2000 target in widget carriers.",
            "Give adults Sprocketol 2000 IU guideline doses.",
            "Give 12 WS 2023 adults a refit.",
        ]
        passes = [  # each with the year of its source (clinical-cme#565)
            ("WS 2023 recommends sprocket therapy for a first widget failure.", 2023),
            ("The 2021 WS guideline recommends a refit for a cracked flange.", 2021),
            ("The Widget Society 2023 consensus strongly recommends a refit.", 2023),
            ("The 2021 MS guideline recommends a refit for a cracked flange.", 2021),
        ]
        self.bank(
            [claim("w%d" % i, kind="recommendation", statement=st) for i, st in enumerate(waits)]
            + [
                claim("p%d" % i, kind="recommendation", statement=st, source=source(year))
                for i, (st, year) in enumerate(passes)
            ]
        )
        q = signing_queue.build(self.root, now="2026-12-16T00:00:00Z")
        self.assertEqual(
            {e["id"]: e["why"] for e in q["claims"]},
            {"w%d" % i: ["unsigned figure in a recommendation"] for i in range(len(waits))},
        )

    def test_a_number_beside_a_name_waits_unless_it_is_the_sources_year(self):
        """clinical-cme#565: a dose after a drug's name or a cut-off after an acronym reads as
        an edition's year by its form, so the claim's own source decides; and the spelled-out
        and label forms that held no figure."""
        waits = [
            "In adults give Sprocketol 2000 once before the refit.",
            "Stop the sprocket when the AST 2000 threshold is crossed.",
            "Keep Platelets 2000.",
            "WS 2025 carries over from its 2014 guideline the advice to refit.",
            "Reassess the flange within thirty seconds.",
            "Refit the gizmo after one hundred days.",
            "Refit the gizmo within an hour.",
            "Offer adults two thousand units of sprocket therapy.",
            "Refit when the widget level 30 is reached.",
            "Keep the sprocket factor 5 or lower.",
            "Keep the widget level 5.5 mmol/L through the refit.",
        ]
        passes = [
            "WS 2025 recommends sprocket therapy for a first widget failure.",
            "Refit the flange in grade 3 wear of type 2 (evidence level 3, Step 2).",
            "For a second or later crack, offer a refit.",
        ]
        no_year = "WS 2023 recommends sprocket therapy for a first widget failure."
        self.bank(
            [claim("w%d" % i, kind="recommendation", statement=st) for i, st in enumerate(waits)]
            + [claim("p%d" % i, kind="recommendation", statement=st) for i, st in enumerate(passes)]
            + [claim("n0", kind="recommendation", statement=no_year, source=source(None))]
        )
        q = signing_queue.build(self.root, now="2026-12-16T00:00:00Z")
        self.assertEqual(
            sorted(e["id"] for e in q["claims"]),
            sorted(["w%d" % i for i in range(len(waits))] + ["n0"]),
        )

    def test_the_figure_forms_of_issue_650_wait(self):
        """clinical-cme#650: glued plurals and dose forms, an ordinal or a time of day as the
        interval, a ratio by a verb or with a word between, a number word before a unit symbol,
        a label's number with a short time word; names and plain words stay as they were."""
        waits = [
            "Give 500mgs.",
            "Refit after 3mths.",
            "Refit after 2Hr.",
            "Give Sprocketol 6hourly.",
            "Give 2puffs.",
            "Refit every 2nd day.",
            "Refit every fourth day.",
            "Give Sprocketol every night.",
            "Give Sprocketol at night.",
            "Give Sprocketol nocte.",
            "Refit widgets that hum at night.",
            "The dose should be halved.",
            "Give a quadruple dose.",
            "Halve the dose.",
            "Give half the usual dose.",
            "Give a double-dose.",
            "Give five mg.",
            "Repeat at phase 3 mo.",
        ]
        passes = [
            "Offer the 2HRZE/4HR course and a 3rd-generation sprocket.",
            "Offer quadruple sprocket therapy.",
        ]
        self.bank(
            [claim("w%d" % i, kind="recommendation", statement=st) for i, st in enumerate(waits)]
            + [claim("p%d" % i, kind="recommendation", statement=st) for i, st in enumerate(passes)]
        )
        q = signing_queue.build(self.root, now="2026-12-17T00:00:00Z")
        self.assertEqual(
            sorted(e["id"] for e in q["claims"]), sorted("w%d" % i for i in range(len(waits)))
        )

    def test_the_figure_forms_of_issue_642_wait(self):
        """clinical-cme#642: a unit against its number, a vulgar fraction, an interval or an
        amount with no number word; names a digit opens stay names."""
        waits = [
            "Refit when the interval is above 450ms.",
            "Deliver a shock of 150J to the widget.",
            "Refit when the widget is above 5mU/L.",
            "Give Sprocketol 2kU.",
            "Give 2M units of the sprocket.",
            "Refit after toxin 6mo.",
            "Give \u00bd tablet.",
            "Refit every hour.",
            "Give Sprocketol q8h.",
            "Give a single dose.",
            "Double the sprocket dose.",
            "Give two-thirds of the dose.",
        ]
        passes = [
            "Read the 19S-IgM trace and the 2D grade.",
            "Offer the 2HRZE/4HR course to a third of the committee.",
            "Check the flange in daily life.",
        ]
        self.bank(
            [claim("w%d" % i, kind="recommendation", statement=st) for i, st in enumerate(waits)]
            + [claim("p%d" % i, kind="recommendation", statement=st) for i, st in enumerate(passes)]
        )
        q = signing_queue.build(self.root, now="2026-12-17T00:00:00Z")
        self.assertEqual(
            sorted(e["id"] for e in q["claims"]), sorted("w%d" % i for i in range(len(waits)))
        )

    def test_the_figure_forms_of_issue_627_wait(self):
        """clinical-cme#627: the source's year after a second name, a value too large for its
        label word or straight after level or factor, a digit with k or x, spelled amounts."""
        waits = [
            ("WS 2023 recommends Sprocketol 2023 once.", 2023),
            ("Refit when the widget level 9 is reached.", 2025),
            ("Keep the sprocket factor 5.", 2025),
            ("Hold the widget level 4-6.", 2025),
            ("Offer adults 2k units of sprocketol.", 2025),
            ("Refit when the widget level 3x is reached.", 2025),
            ("Refit in toxin 500 wear.", 2025),
            ("Refit in CKD 30 wear.", 2025),
            ("Give sprocket toxin 2,500 once.", 2025),
            ("Keep the class 1/2000 ratio.", 2025),
            ("Follow statement 2000 of the widget text.", 2025),
            ("Offer adults five millimoles of sprocketol.", 2025),
            ("Offer adults three doses of sprocketol.", 2025),
            ("Offer adults half a tablet of sprocketol.", 2025),
            ("Refit the gizmo after a thousand turns.", 2025),
            ("Reassess the flange an hour later.", 2025),
        ]
        passes = [
            ("WS 2023 prefers a refit; WS 2023 also prefers a recount.", 2023),
            ("Refit in grade 3 wear of type 16 (evidence level 3), as Table 14 sets out.", 2025),
            ("Refit in factor 5 Leiden wear at Step 2 of the widget ladder.", 2025),
            ("Give the 4AT to adults a second time.", 2025),
        ]
        self.bank(
            [
                claim("w%d" % i, kind="recommendation", statement=st, source=source(year))
                for i, (st, year) in enumerate(waits)
            ]
            + [
                claim("p%d" % i, kind="recommendation", statement=st, source=source(year))
                for i, (st, year) in enumerate(passes)
            ]
        )
        q = signing_queue.build(self.root, now="2026-12-16T00:00:00Z")
        self.assertEqual(
            sorted(e["id"] for e in q["claims"]), sorted("w%d" % i for i in range(len(waits)))
        )

    def test_contested_then_most_read_and_every_reading_without_its_round(self):
        self.bank(
            [claim("a", kind="dose"), claim("b", kind="dose"), claim("c", standing="contested")],
            [
                reading("b", ROUND_A, "agree", date="2026-12-12"),
                reading("b", ROUND_B, "disagree", "The label says 1 mg.", date="2026-12-13"),
                reading("c", ROUND_A, "disagree", "Another reading."),
            ],
        )
        q = signing_queue.build(self.root)
        self.assertEqual([e["id"] for e in q["claims"]], ["c", "b", "a"])
        b = q["claims"][1]
        self.assertEqual(b["used"], 2)
        self.assertEqual(
            b["readings"],
            [
                {"verdict": "agree", "date": "2026-12-12"},
                {"verdict": "disagree", "date": "2026-12-13", "says": "The label says 1 mg."},
            ],
        )
        self.assertNotIn(ROUND_A, json.dumps(q))
        self.assertNotIn("comments", b)
        self.assertNotIn("round", json.dumps(q["claims"]))

    def test_on_a_tie_contested_comes_before_the_rest(self):
        # clinical-cme#691: before a dose, which comes before a threshold, then by point and id
        self.bank(
            [
                claim("t", kind="threshold"),
                claim("d", kind="dose"),
                claim("z", standing="contested"),
                claim("y", standing="contested", signed="2026-12-01"),
                claim("r", tier=3),
            ]
        )
        q = signing_queue.build(self.root)
        self.assertEqual([e["id"] for e in q["claims"]], ["y", "z", "d", "t", "r"])

    def big(self):
        """Made-up claims over two domains, more than a queue of 40 holds: contested (30), read
        by two rounds (30), and doses and thresholds nobody has read (240), most of them of one
        sub-topic; CARD-01b has a signed claim."""
        rows, readings = {}, []
        for n in range(300):
            sub = ("RHEUM-01b", "CARD-01a", "CARD-01b")[0 if n % 10 else 1 + n // 10 % 2]
            kind = "dose" if n % 3 else "threshold"
            c = claim("c%03d" % n, point=sub, kind=kind)
            if n < 60:
                c["standing"] = "contested" if n % 2 else "corroborated"
                for rnd in (ROUND_A, ROUND_B):
                    says = "Another sprocket." if n % 2 else None
                    verdict = "disagree" if n % 2 else "agree"
                    readings.append(dict(reading(c["id"], rnd, verdict, says), point=sub))
            rows.setdefault(sub, []).append(c)
        rows["CARD-01b"].append(
            claim("s", point="CARD-01b", standing="signed", signed="2026-12-01")
        )
        by = {}
        for r in readings:
            by.setdefault(r["point"], []).append(r)
        for folder, files in (("claims", rows), ("readings", by)):
            for sub, lines in files.items():
                path = os.path.join(self.root, folder, sub.split("-")[0], sub + ".jsonl")
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w") as fh:
                    fh.write("".join(json.dumps(x) + "\n" for x in lines))

    def test_a_long_queue_is_cut_and_says_how_many_wait(self):
        self.big()
        q = signing_queue.build(self.root, limit=40)
        self.assertEqual((q["count"], q["shown"], len(q["claims"])), (300, 40, 40))
        self.assertEqual(q["waiting"]["contested"], 30)
        self.assertEqual(sum(q["waiting"].values()), 300)
        # half contested, a quarter the most used, the rest from every domain and kind in turn
        got = q["claims"]
        self.assertEqual({e["standing"] for e in got[:20]}, {"contested"})
        self.assertEqual({e["used"] for e in got[20:30]}, {2})
        rest = got[30:]
        self.assertEqual({e["standing"] for e in got[20:]}, {"corroborated", "checked"})
        domains = [e["domain"] for e in rest]
        self.assertEqual((domains.count("CARD"), domains.count("RHEUM")), (5, 5))
        self.assertEqual({e["kind"] for e in rest}, {"dose", "threshold"})
        # of two sub-topics the one with nothing signed goes first
        self.assertEqual(next(e for e in rest if e["domain"] == "CARD")["point"], "CARD-01a")
        again = signing_queue.build(self.root, limit=40, now=q["generated"])
        self.assertEqual(again, q)

    def test_places_no_part_fills_go_to_the_others(self):
        self.bank([claim("k%d" % n, standing="contested") for n in range(9)] + [claim("a", tier=3)])
        q = signing_queue.build(self.root, limit=8)
        self.assertEqual([e["id"] for e in q["claims"]], ["k%d" % n for n in range(7)] + ["a"])
        self.assertEqual(signing_queue.build(self.root, limit=10)["shown"], 10)

    def test_a_claim_with_a_suggestion_open_stays_in_the_queue(self):
        self.big()
        last = {e["id"] for e in signing_queue.build(self.root, limit=300)["claims"]}
        out = {e["id"] for e in signing_queue.build(self.root, limit=40)["claims"]}
        kept = sorted(last - out)[-1]
        got = signing_queue.build(self.root, limit=40, keep=[kept, "gone"])["claims"]
        self.assertEqual((len(got), got[20]["id"]), (40, kept))

    def test_a_contested_claim_named_or_demoted_keeps_its_place_at_the_top(self):
        rows = [claim("c%02d" % n, standing="contested") for n in range(60)]
        rows[50].update(signed="2026-12-01")  # demoted from signed
        rows[55].update(signed="2026-12-02")
        rows += [claim("d%02d" % n, kind="dose") for n in range(60)]
        # those a reader read are the most used, and would come before all of them
        self.bank(rows, [reading("c%02d" % n, ROUND_A, "disagree", "Not so.") for n in range(40)])
        got = signing_queue.build(self.root, limit=20, keep=["c58", "c59", "d59"])["claims"]
        ids = [e["id"] for e in got]
        self.assertEqual(ids[:5], ["c58", "c59", "c50", "c55", "c00"])
        self.assertEqual([e["standing"] for e in got].count("contested"), 10)
        self.assertEqual(ids[10], "d59")
        # more of them named than the half: none of them leaves the page unanswered
        named = ["c%02d" % n for n in range(40, 55)]
        got = signing_queue.build(self.root, limit=20, keep=named)["claims"]
        self.assertLessEqual(set(named), {e["id"] for e in got})

    def test_the_claims_a_round_wrote_itself_are_there_to_sign_the_newest_first(self):
        """A card of a round waits for the signature of its claim, and the round sends its learner
        to this page for it. No reading counts such a claim: it was never read again."""
        rows = [claim("lib-%03d" % n, kind="dose") for n in range(200)]
        for n in range(30):
            day = "2026-12-%02d" % (n + 1)
            rows.append(claim("rnd-%016d" % (29 - n), kind="dose", checked=day))
        self.bank(rows, [reading("lib-%03d" % n, ROUND_A, "agree") for n in range(100)])
        ids = [e["id"] for e in signing_queue.build(self.root, limit=40)["claims"]]
        self.assertEqual(ids[:10], ["rnd-%016d" % n for n in range(10)])
        self.assertTrue(all(i.startswith("lib-0") for i in ids[10:20]))
        self.assertEqual(len(set(ids)), 40)

    def test_of_the_rest_those_a_later_round_corroborated_come_first(self):
        rows = [claim("d%02d" % n, kind="dose") for n in range(40)]
        rows[30]["standing"] = rows[35]["standing"] = "corroborated"
        self.bank(rows)
        got = signing_queue.build(self.root, usage={}, limit=8)["claims"]
        self.assertEqual([e["id"] for e in got][:3], ["d30", "d35", "d00"])

    def test_the_file_stays_small_however_long_its_claims(self):
        long = dict(statement="Sprockets " * 49, kind="dose")
        self.bank([claim("c%04d" % n, **long) for n in range(1200)])
        out = os.path.join(self.root, "queue.json")
        with open(os.devnull, "w") as null, contextlib.redirect_stdout(null):
            self.assertEqual(signing_queue.main(["--root", self.root, "--out", out]), 0)
        self.assertLess(os.path.getsize(out), 1000 * signing_queue.QUEUE_MAX * 1.5)
        self.assertEqual(signing_queue.QUEUE_MAX, 400)

    def test_the_bank_is_read_as_the_merge_reads_it(self):
        # clinical-cme#691: one reader (tools/bank.py), with the blueprint's points
        self.bank([claim("a", kind="dose"), claim("b", kind="dose", point="RHEUM-01b#99")])
        q = signing_queue.build(self.root)
        self.assertEqual([e["id"] for e in q["claims"]], ["a"])

    def test_a_usage_file_ranks_by_rounds_citing(self):
        self.bank(
            [claim("a", kind="dose"), claim("b", kind="dose")], [reading("a", ROUND_A, "agree")]
        )
        q = signing_queue.build(self.root, usage={"b": 5}, merged_through="2026-12-14T02:00:00Z")
        self.assertEqual(q["ranked_by"], "rounds citing")
        self.assertEqual([e["id"] for e in q["claims"]], ["b", "a"])
        self.assertEqual(q["merged_through"], "2026-12-14T02:00:00Z")

    def test_main_writes_the_file(self):
        self.bank([claim("a", kind="dose")])
        out = os.path.join(self.root, "queue.json")
        with open(os.devnull, "w") as null:
            stdout, sys.stdout = sys.stdout, null
            try:
                self.assertEqual(signing_queue.main(["--root", self.root, "--out", out]), 0)
            finally:
                sys.stdout = stdout
        with open(out, encoding="utf-8") as fh:
            self.assertEqual(json.load(fh)["claims"][0]["id"], "a")

    def test_history_and_public_comments_come_with_the_claim(self):
        hist = [{"at": "2026-12-14T09:00:00Z", "url": "https://example.org/old"}]
        notes = [{"at": "2026-12-14T09:05:00Z", "note": "Table 4 of the full text."}]
        self.bank([claim("a", kind="dose", history=hist, comments=notes)])
        e = signing_queue.build(self.root)["claims"][0]
        self.assertEqual((e["history"], e["comments"]), (hist, notes))


if __name__ == "__main__":
    unittest.main()
