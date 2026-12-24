# SPDX-License-Identifier: MIT
"""tools/audit.py (eliaseythorsson/clinical-cme#457): the weekly sample and the lapse by edition,
on a generated bank in a temporary folder (widgets only). Run: python3 -m unittest discover -s tests"""

import contextlib
import datetime
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import audit  # noqa: E402 -- tools/ is on the path above

import check  # noqa: E402

KINDS = ("recommendation", "threshold", "dose", "trial_result", "mechanism", "test_accuracy")
ROUND = "a" * 16
OLD, NEW = "Widget guideline 2020", "Widget guideline 2025"


def claim(cid, kind="recommendation", title=OLD, standing="checked", point="RHEUM-01b"):
    return {
        "id": cid,
        "point": point,
        "statement": "Widgets are tuned once a week.",
        "kind": kind,
        "tier": 1,
        "source": {"title": title, "body": "A widget society", "year": 2020},
        "url": "https://example.org/" + cid,
        "locator": "Section 2",
        "anchor": "widgets are tuned weekly",
        "standing": standing,
        "origin": "round",
        "checked": "2026-12-13",
    }


class Base(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)

    def write(self, rel, rows):
        path = os.path.join(self.root, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("".join(json.dumps(r) + "\n" for r in rows))

    def standings(self):
        path = os.path.join(self.root, "claims", "RHEUM", "RHEUM-01b.jsonl")
        with open(path, encoding="utf-8") as fh:
            return {c["id"]: c["standing"] for c in map(json.loads, fh)}

    def snapshot(self):
        out = {}
        for folder, _, names in os.walk(self.root):
            if os.path.basename(folder) == os.path.basename(self.root):
                continue  # the successors file and the like beside the bank are not the bank
            for n in names:
                with open(os.path.join(folder, n), "rb") as fh:
                    out[os.path.join(folder, n)] = fh.read()
        return out

    def run_main(self, *argv):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
            code = audit.main(["--root", self.root] + list(argv))
        return code, buf.getvalue()


class Rates(Base):
    """clinical-cme#756: agree and disagree by kind of claim, with n and an interval."""

    def fill(self, *rows):
        self.write(
            "claims/RHEUM/RHEUM-01b.jsonl",
            [claim("%s-%d" % (k, i), k) for k, n, _ in rows for i in range(n)],
        )
        base = {"point": "RHEUM-01b", "date": "2026-12-14", "round": "b" * 16}
        self.write(
            "readings/RHEUM/RHEUM-01b.jsonl",
            [
                {**base, "claim": "%s-%d" % (k, i), "verdict": "agree"}
                if i >= wrong
                else {
                    **base,
                    "claim": "%s-%d" % (k, i),
                    "verdict": "disagree",
                    "says": "Widgets are tuned daily.",
                }
                for k, n, wrong in rows
                for i in range(n)
            ],
        )

    def test_each_kind_is_counted_apart(self):
        self.fill(("dose", 10, 1), ("threshold", audit.RATE_MIN, 2), ("recommendation", 4, 0))
        before = self.snapshot()
        code, text = self.run_main("rates")
        out = json.loads(text)
        self.assertEqual((code, self.snapshot()), (0, before))  # it writes nothing
        dose, cut = out["kinds"]["dose"], out["kinds"]["threshold"]
        self.assertEqual((dose["read"], dose["differs"], dose["rate"]), (10, 1, 10.0))
        self.assertEqual((dose["agree"], dose["disagree"], dose["enough_read"]), (9, 1, False))
        self.assertEqual(dose["interval"], [0.3, 44.5])  # the exact interval of 1 in 10
        self.assertEqual((cut["read"], cut["differs"], cut["enough_read"]), (72, 2, True))
        self.assertEqual(out["dose_and_threshold"]["read"], 82)
        self.assertEqual((out["as_read"]["read"], out["as_read"]["differs"]), (86, 3))
        self.assertEqual(out["kinds"]["mechanism"]["interval"], None)
        self.assertIn("too few to say", out["lines"][0])
        self.assertNotIn("too few", out["lines"][1])
        self.assertIn("mechanism: no claim read yet", out["lines"])
        self.assertNotIn("Widgets", text)  # counts only

    def test_two_readings_of_one_claim_are_one_claim_read(self):
        self.fill(("dose", 2, 1))
        path = os.path.join(self.root, "readings", "RHEUM", "RHEUM-01b.jsonl")
        with open(path, "a", encoding="utf-8") as fh:
            for cid in ("dose-0", "dose-1"):
                row = {"claim": cid, "point": "RHEUM-01b", "round": "c" * 16}
                fh.write(json.dumps({**row, "date": "2026-12-15", "verdict": "agree"}) + "\n")
        got = audit.rates(self.root)["kinds"]["dose"]
        self.assertEqual((got["read"], got["differs"]), (2, 1))
        self.assertEqual((got["agree"], got["disagree"]), (3, 1))

    def add(self, rel, *rows):
        path = os.path.join(self.root, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write("".join(json.dumps(r) + "\n" for r in rows))

    def test_a_disagreement_never_goes_missing_unsaid(self):
        # a line the check refuses, or a reading of no claim: no figure at all, and why
        row = {"point": "RHEUM-01b", "round": "c" * 16, "date": "2026-12-15"}
        row.update(verdict="disagree", says="Widgets are tuned daily.")
        for bad in ({**row, "claim": "dose-0", "says": "w" * 600}, {**row, "claim": "gone"}):
            self.fill(("dose", 1, 0))
            self.assertEqual(self.run_main("rates")[0], 0)
            self.add("readings/RHEUM/RHEUM-01b.jsonl", bad)
            with self.assertRaisesRegex(ValueError, "a disagreement may be missing"):
                audit.rates(self.root)
            self.assertEqual(self.run_main("rates"), (2, ""))
        # set aside: counted and said
        self.fill(("dose", 1, 0))
        self.assertNotIn("quarantine", " ".join(audit.rates(self.root)["lines"]))
        self.add("quarantine/readings/RHEUM/RHEUM-01b.jsonl", {**row, "claim": "dose-0"})
        out = audit.rates(self.root)
        self.assertEqual(out["quarantined_readings"], 1)
        self.assertIn("1 readings are set aside in quarantine/", out["lines"][-1])

    def test_a_physicians_withdrawal_or_edit_after_the_reading_is_shown_beside_the_rate(self):
        self.fill(("dose", 4, 0))
        path = "claims/RHEUM/RHEUM-01b.jsonl"
        rows = [claim("dose-%d" % i, "dose", standing="corroborated") for i in range(4)]
        rows[0]["standing"] = "withdrawn"
        old = {"statement": "Widgets are tuned twice a week."}
        rows[1].update(standing="checked", history=[{"at": "2026-12-15T09:00:00Z", **old}])
        rows[2]["history"] = [{"at": "2026-12-13", **old}]  # before it was read
        self.write(path, rows)
        out = audit.rates(self.root)
        got = out["kinds"]["dose"]
        self.assertEqual((got["withdrawn_after"], got["edited_after"]), (1, 1))
        self.assertEqual((got["read"], got["differs"], got["agree"]), (4, 0, 4))
        self.assertIn("1 later withdrawn by a physician", out["lines"][0])
        self.assertIn("1 later edited by a physician (not counted as an error)", out["lines"][0])
        self.assertNotIn("later", out["lines"][3])
        self.assertNotIn("later", out["lines"][1] + self.clean_line())

    def test_an_edit_on_the_day_of_the_reading_counts_as_after_it(self):
        old = {"statement": "Widgets are tuned twice a week."}
        for at, n in (("2026-12-14T08:00:00Z", 1), ("2026-12-13T23:59:00Z", 0)):
            self.fill(("dose", 1, 0))  # read on 2026-12-14
            row = {**claim("dose-0", "dose"), "history": [{"at": at, **old}]}
            self.write("claims/RHEUM/RHEUM-01b.jsonl", [row])
            self.assertEqual(audit.rates(self.root)["kinds"]["dose"]["edited_after"], n)

    def test_a_quarantine_that_cannot_be_read_gives_no_figure_and_no_traceback(self):
        self.fill(("dose", 1, 0))
        self.add("quarantine/readings/RHEUM/RHEUM-01b.jsonl", {"claim": "dose-0"})
        real = open

        def refuse(path, *a, **k):
            if "quarantine" in str(path):
                raise PermissionError(13, "denied", str(path))
            return real(path, *a, **k)

        with mock.patch("builtins.open", refuse):
            self.assertEqual(self.run_main("rates"), (2, ""))

        def walk(top, onerror=None):
            onerror(PermissionError(13, "denied", str(top)))
            return iter(())

        with mock.patch.object(audit.os, "walk", walk), self.assertRaisesRegex(
            ValueError, "no rate given"
        ):
            audit.quarantined_readings(self.root)

    def clean_line(self):
        self.fill(("dose", 1, 0))
        return audit.rates(self.root)["lines"][0]

    def test_an_edit_between_two_readings_is_an_edit_after_the_first(self):
        self.fill(("dose", 1, 0))
        row = {"claim": "dose-0", "point": "RHEUM-01b", "verdict": "agree"}
        self.add("readings/RHEUM/RHEUM-01b.jsonl", {**row, "round": "c" * 16, "date": "2026-12-20"})
        edit = {"at": "2026-12-16", "statement": "Widgets are tuned twice a week."}
        self.write("claims/RHEUM/RHEUM-01b.jsonl", [{**claim("dose-0", "dose"), "history": [edit]}])
        self.assertEqual(audit.rates(self.root)["kinds"]["dose"]["edited_after"], 1)

    def test_the_figure_says_whose_claims_were_read(self):
        self.fill(("dose", 2, 0), ("mechanism", 1, 0))
        rows = [claim("dose-0", "dose"), claim("dose-1", "dose"), claim("mechanism-0", "mechanism")]
        rows = [{**r, "standing": "corroborated"} for r in rows]
        for r in rows[:2]:
            r["origin"] = "library"
        self.write("claims/RHEUM/RHEUM-01b.jsonl", rows + [claim("dose-9", "dose")])
        out = audit.rates(self.root)
        self.assertEqual(out["kinds"]["dose"]["origin"], {"round": 0, "library": 2})
        self.assertEqual(out["bank_origin"], {"round": 2, "library": 2})
        by = {x.split(":")[0]: x for x in out["lines"] if x.startswith("origin ")}
        self.assertIn("1 of the bank's 2 claims read (doses and thresholds: 0)", by["origin round"])
        self.assertIn("say nothing of these", by["origin round"])
        self.assertNotIn("say nothing", by["origin library"])

    def test_enough_read_is_never_worded_as_safe_and_the_total_is_not_the_banks_rate(self):
        self.fill(("dose", audit.RATE_MIN, 1))
        out = audit.rates(self.root)
        self.assertTrue(out["kinds"]["dose"]["enough_read"])
        self.assertEqual(out["kinds"]["dose"]["interval"][1], 7.5)
        self.assertIn("up to 7.5% wrong is not ruled out", out["lines"][0])
        self.assertTrue(any("not the bank's own rate" in x for x in out["lines"]))

    def test_the_interval_is_exact_and_72_clean_claims_rule_out_five_percent(self):
        self.assertLess(audit.interval(0, audit.RATE_MIN)[1], 0.05)
        self.assertGreater(audit.interval(0, audit.RATE_MIN - 1)[1], 0.05)
        self.assertEqual((audit.interval(0, 9)[0], audit.interval(3, 3)[1]), (0.0, 1.0))
        low, high = audit.interval(5, 50)
        self.assertEqual((round(low, 3), round(high, 3)), (0.033, 0.218))
        low, high = audit.interval(2500, 5000)  # large counts: no overflow
        self.assertTrue(0.48 < low < 0.5 < high < 0.52)


class Sample(Base):
    def setUp(self):
        super().setUp()
        rows = []
        for kind, n in (("recommendation", 40), ("threshold", 20), ("dose", 8), ("mechanism", 2)):
            rows += [claim("%s-%d" % (kind, i), kind) for i in range(n)]
        self.write("claims/RHEUM/RHEUM-01b.jsonl", rows)

    def draw(self, n=20, seed="2026-12-14", **kw):
        return audit.sample(self.root, n, seed, date="2026-12-14", **kw)

    def test_stratified_in_proportion_with_one_of_each_kind(self):
        with mock.patch.object(audit, "RATE_MIN", 0):  # enough doses and thresholds read
            self.in_proportion()

    def in_proportion(self):
        out = self.draw(20)
        self.assertEqual(len(out["claims"]), 20)
        self.assertEqual(
            out["by_kind"], {"dose": 2, "mechanism": 1, "recommendation": 11, "threshold": 6}
        )
        self.assertEqual(self.draw(4)["by_kind"], {k: 1 for k in out["by_kind"]})
        self.assertEqual(sum(self.draw(3)["by_kind"].values()), 3)
        self.assertEqual(len(self.draw(500)["claims"]), 70)

    def test_a_dose_and_a_threshold_get_more_of_the_sample_until_enough_are_read(self):
        # clinical-cme#756: the size stays, and one of every kind still comes first
        self.assertEqual(
            self.draw(20)["by_kind"],
            {"dose": 8, "mechanism": 1, "recommendation": 3, "threshold": 8},
        )
        self.assertEqual(
            self.draw(6)["by_kind"],
            {"dose": 2, "mechanism": 1, "recommendation": 1, "threshold": 2},
        )
        self.assertEqual(self.draw(4)["by_kind"], dict.fromkeys(self.draw(20)["by_kind"], 1))
        self.assertEqual(len(self.draw(500)["claims"]), 70)
        # four doses read, long ago: with four enough, the doses go back to their share
        base = {"point": "RHEUM-01b", "verdict": "agree", "date": "2026-01-01"}
        self.write(
            "readings/RHEUM/RHEUM-01b.jsonl",
            [{**base, "claim": "dose-%d" % i, "round": "a" * 16} for i in range(4)],
        )
        with mock.patch.object(audit, "RATE_MIN", 5):
            self.assertEqual(self.draw(20)["by_kind"]["dose"], 8)
        with mock.patch.object(audit, "RATE_MIN", 4):
            got = self.draw(20)["by_kind"]
        self.assertEqual((got["dose"], got["threshold"], sum(got.values())), (2, 8, 20))

    def test_a_kind_with_more_than_its_boost_in_proportion_is_not_cut(self):
        sizes = {"threshold": 90, "recommendation": 10}
        self.assertEqual(
            audit.allocate(sizes, 20, ("dose", "threshold")), audit.allocate(sizes, 20)
        )
        sizes = {"threshold": 100, "recommendation": 50}
        self.assertEqual(audit.allocate(sizes, 20, ("threshold",))["threshold"], 13)

    def test_a_small_sample_shares_its_room_between_the_two(self):
        sizes = {"dose": 300, "threshold": 1000, "recommendation": 1900}
        sizes.update(trial_result=380, epidemiology=280, mechanism=110, test_accuracy=90)
        got = audit.allocate(sizes, 10, ("dose", "threshold"))
        self.assertEqual((got["dose"], got["threshold"], sum(got.values())), (2, 2, 10))
        got = audit.allocate(sizes, 50, ("dose", "threshold"))
        self.assertEqual((got["dose"], got["threshold"], sum(got.values())), (20, 20, 50))
        self.assertGreaterEqual(min(got.values()), 1)

    def test_a_kind_short_of_claims_gives_the_rest_to_the_others(self):
        sizes = {"threshold": 100, "recommendation": 100, "dose": 3}
        got = audit.allocate(sizes, 50, ("dose", "threshold"))
        self.assertEqual((got["dose"], sum(got.values())), (3, 50))
        self.assertEqual(
            audit.allocate({"dose": 9, "threshold": 9}, 10, ("dose", "threshold")),
            {"dose": 5, "threshold": 5},
        )
        self.assertEqual(
            sum(audit.allocate({"dose": 100, "threshold": 100}, 20, ("dose",)).values()), 20
        )

    def test_the_sample_keeps_its_size_when_the_other_kinds_are_few(self):
        sizes = {"dose": 100, "threshold": 100, "recommendation": 1}
        self.assertEqual(sum(audit.allocate(sizes, 20, ("dose", "threshold")).values()), 20)
        sizes = {"dose": 30, "threshold": 300, "recommendation": 1}  # the dose keeps its boost
        got = audit.allocate(sizes, 50, ("dose", "threshold"))
        self.assertEqual((got["dose"], got["recommendation"], sum(got.values())), (20, 1, 50))
        self.assertEqual(audit.allocate(sizes, 999, ("dose", "threshold")), sizes)

    def test_a_sample_smaller_than_the_kinds_takes_a_boosted_kind_first(self):
        sizes = {"dose": 8, "mechanism": 2, "recommendation": 40, "threshold": 20}
        for n in (1, 2, 3):
            got = audit.allocate(sizes, n, ("dose", "threshold"))
            self.assertEqual(sum(got.values()), n)
            if n > 1:
                self.assertEqual((got["dose"], got["threshold"]), (1, 1))

    def test_the_same_seed_gives_the_same_sample_and_another_seed_another(self):
        ids = lambda o: [c["id"] for c in o["claims"]]  # noqa: E731 -- a one-line test helper
        self.assertEqual(ids(self.draw()), ids(self.draw()))
        self.assertNotEqual(ids(self.draw()), ids(self.draw(seed="2026-12-21")))

    def test_a_reading_in_the_window_excludes_a_claim_and_an_old_one_does_not(self):
        everything = {c["id"] for c in self.draw(500)["claims"]}
        recent = {"claim": "dose-0", "point": "RHEUM-01b", "round": ROUND, "verdict": "agree"}
        old = {**recent, "claim": "dose-1", "round": "b" * 16}
        self.write(
            "readings/RHEUM/RHEUM-01b.jsonl",
            [{**recent, "date": "2026-11-02"}, {**old, "date": "2026-10-01"}],
        )
        got = {c["id"] for c in self.draw(500)["claims"]}
        self.assertEqual(everything - got, {"dose-0"})
        self.assertEqual(self.draw(500)["excluded"], 1)
        wider = {c["id"] for c in self.draw(500, exclude_weeks=12)["claims"]}
        self.assertEqual(everything - wider, {"dose-0", "dose-1"})

    def test_the_window_ends_eight_weeks_back_to_the_day(self):
        # 2026-12-14 less 8 weeks is 2026-10-19: a reading that day is in the window, one the day
        # before is not
        base = {"point": "RHEUM-01b", "verdict": "agree"}
        self.write(
            "readings/RHEUM/RHEUM-01b.jsonl",
            [
                {**base, "claim": "dose-0", "round": "a" * 16, "date": "2026-10-19"},
                {**base, "claim": "dose-1", "round": "b" * 16, "date": "2026-10-18"},
                {**base, "claim": "dose-2", "round": "c" * 16, "date": "2026-12-14"},
            ],
        )
        got = {c["id"] for c in self.draw(500)["claims"]}
        self.assertNotIn("dose-0", got)
        self.assertIn("dose-1", got)
        self.assertNotIn("dose-2", got)
        self.assertEqual(self.draw(500)["excluded"], 2)

    def test_a_sample_writes_nothing_so_it_draws_from_a_bank_with_a_refused_line(self):
        path = os.path.join(self.root, "claims", "RHEUM", "RHEUM-01b.jsonl")
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({**claim("broken"), "kind": "rumour"}) + "\n")
        with self.assertRaises(audit.B.BankUnclean):  # a tool that writes is refused the read
            audit.B.read_bank(self.root)
        out = self.draw(500)
        self.assertEqual((out["pool"], len(out["claims"])), (70, 70))  # all but the refused one

    def test_a_reading_of_another_subtopic_does_not_exclude_a_claim_of_the_same_id(self):
        self.write(
            "readings/RHEUM/RHEUM-01a.jsonl",
            [
                {
                    "claim": "dose-0",
                    "point": "RHEUM-01a",
                    "round": ROUND,
                    "date": "2026-12-01",
                    "verdict": "agree",
                }
            ],
        )
        self.assertIn("dose-0", {c["id"] for c in self.draw(500)["claims"]})

    def test_withdrawn_and_lapsed_claims_are_not_drawn(self):
        self.write(
            "claims/RHEUM/RHEUM-01b.jsonl",
            [claim("a"), claim("b", standing="withdrawn"), claim("c", standing="lapsed")],
        )
        self.assertEqual([c["id"] for c in self.draw(10)["claims"]], ["a"])

    def test_the_reading_list_holds_these_keys_and_nothing_else(self):
        out = os.path.join(self.root, "list.json")
        code, text = self.run_main(
            "sample", "--n", "5", "--seed", "2026-12-14", "--date", "2026-12-14", "--out", out
        )
        self.assertEqual(code, 0)
        with open(out, encoding="utf-8") as fh:
            written = json.load(fh)
        rows = written["claims"]
        self.assertEqual(len(rows), 5)
        for r in rows:
            self.assertEqual(sorted(r), sorted(audit.READING_KEYS))
        printed = json.loads(text)
        self.assertEqual(printed["ids"], [r["id"] for r in rows])
        self.assertNotIn("Widgets are tuned", text)

    def test_the_file_holds_every_key_printed_and_the_claims(self):
        # clinical-cme#518: a brief written from the printed line named an `ids` key the file,
        # then a bare list, did not have
        out = os.path.join(self.root, "list.json")
        code, text = self.run_main(
            "sample", "--n", "5", "--seed", "2026-12-14", "--date", "2026-12-14", "--out", out
        )
        self.assertEqual(code, 0)
        with open(out, encoding="utf-8") as fh:
            written = json.load(fh)
        printed = json.loads(text)
        self.assertEqual(sorted(written), sorted(list(printed) + ["claims"]))
        self.assertEqual({k: written[k] for k in printed}, printed)
        self.assertNotIn("claims", printed)


class OtherSources(Base):
    """clinical-cme#806: claims from articles and from the web are read and counted too."""

    def fill(self, others=9, seen=()):
        rows = [claim("g-%s-%d" % (k, i), k) for k in KINDS for i in range(20)]
        kinds = ("mechanism", "trial_result", "dose")
        for i in range(others):
            c = claim("o-%d" % i, kinds[i % len(kinds)])
            rows.append(dict(c, tier=3 - i % 2, **({"type": "review"} if i % 2 == 0 else {})))
        self.write("claims/RHEUM/RHEUM-01b.jsonl", rows)
        base = {"point": "RHEUM-01b", "date": "2026-12-14", "round": "b" * 16}
        self.write(
            "readings/RHEUM/RHEUM-01b.jsonl",
            [{**base, "claim": c, "verdict": "agree"} for c in seen],
        )

    def draw(self, n=30, seed="2026-12-14"):
        return audit.sample(self.root, n, seed, date="2026-12-14")

    def others(self, out):
        return sum(c["tier"] != 1 for c in out["claims"])

    def test_the_sample_holds_five_of_them_and_keeps_its_size_and_its_figures(self):
        self.fill(others=0)
        before = self.draw()["by_kind"]
        self.fill()
        for seed in ("2026-12-14", "2026-12-21", "2026-12-28", "2027-01-04"):
            out = self.draw(seed=seed)
            self.assertGreaterEqual(self.others(out), 5)
            self.assertEqual((len(out["claims"]), sum(out["by_kind"].values())), (30, 30))
            self.assertEqual(len({c["id"] for c in out["claims"]}), 30)
            for kind in ("dose", "threshold"):
                self.assertEqual(out["by_kind"][kind], before[kind])
            self.assertTrue(all(out["by_kind"][k] for k in KINDS))  # each kind is still there
            self.assertEqual(out, self.draw(seed=seed))
        self.assertEqual(sum(out["by_tier"].values()), 30)

    def test_with_fewer_than_five_all_of_them_are_taken(self):
        self.fill(others=2)
        self.assertEqual(self.others(self.draw()), 2)
        self.fill(others=0)
        self.assertEqual(self.draw()["by_tier"], {"1": 30})

    def test_one_read_lately_is_not_drawn_again_for_the_five(self):
        self.fill(others=6, seen=("o-0", "o-1", "o-2"))
        got = [c["id"] for c in self.draw()["claims"] if c["tier"] != 1]
        self.assertEqual(sorted(got), ["o-3", "o-4", "o-5"])

    def test_the_rate_is_given_by_type_of_source(self):
        self.fill(others=4, seen=("o-0", "o-1", "g-dose-0", "g-dose-1"))
        path = os.path.join(self.root, "readings/RHEUM/RHEUM-01b.jsonl")
        with open(path, encoding="utf-8") as fh:
            rows = [json.loads(x) for x in fh]
        rows[0].update(verdict="disagree", says="Widgets are tuned daily.")
        self.write("readings/RHEUM/RHEUM-01b.jsonl", rows)
        code, text = self.run_main("rates")
        out = json.loads(text)
        self.assertEqual(code, 0)
        got = {k: (v["read"], v["differs"], v["enough_read"]) for k, v in out["types"].items()}
        self.assertEqual(
            got,
            {
                "tier 1, type not given": (2, 0, False),
                "tier 2, type not given": (1, 0, False),
                "review": (1, 1, False),
            },
        )
        (line,) = [x for x in out["lines"] if x.startswith("source: review")]
        self.assertIn("1 of 1 claims read differ", line)
        self.assertIn("95% interval", line)
        self.assertIn("too few to say", line)

    def test_a_page_that_could_not_be_opened_gives_no_reading_and_is_counted(self):
        self.fill()
        listed, back = os.path.join(self.root, "s.json"), os.path.join(self.root, "r.jsonl")
        when = ("--seed", "2026-12-14", "--date", "2026-12-14")
        self.assertEqual(self.run_main("sample", "--n", "30", *when, "--out", listed)[0], 0)
        with open(listed, encoding="utf-8") as fh:
            rows = json.load(fh)["claims"]
        shut = [c for c in rows if c["tier"] != 1][:2]
        base = {"point": "RHEUM-01b", "date": "2026-12-14", "round": "c" * 16, "verdict": "agree"}
        with open(back, "w", encoding="utf-8") as fh:
            fh.writelines(
                json.dumps({**base, "claim": c["id"]}) + "\n" for c in rows if c not in shut
            )
        code, text = self.run_main("file", "--readings", back, "--sample", listed)
        out = json.loads(text)
        self.assertEqual((code, out["filed"], out["not_read"]["claims"]), (0, 28, 2))
        self.assertEqual(out["not_read"]["ids"], sorted(c["id"] for c in shut))
        self.assertEqual(sum(out["not_read"]["by_type"].values()), 2)
        before = self.snapshot()
        self.assertEqual(self.run_main("file", "--readings", back, "--sample", back)[0], 2)
        self.assertEqual(self.snapshot(), before)  # a sample that is none: nothing is written


class Pairs(Base):
    """clinical-cme#796: what a reader is asked to judge."""

    def paper(self, cid, author, point="RHEUM-01b", **fields):
        c = claim(cid, "mechanism", title="Widgets, by " + author, point=point)
        c.update(tier=3, type="review", authors=[author], ids=["doi:10.1000/" + cid], rests_on=[])
        return {k: v for k, v in dict(c, **fields).items() if v is not None}

    def pairs(self, *claims):
        by_sub = {}
        for c in claims:
            by_sub.setdefault(c["point"], []).append(c)
        for point, rows in by_sub.items():
            self.write(check.bank_path(point), rows)
        out = os.path.join(self.root, "pairs.json")
        code, text = self.run_main("pairs", "--out", out)
        self.assertEqual(code, 0)
        self.assertNotIn("Widgets are", text)  # ids and counts only
        return json.loads(text)

    def test_one_label_across_sub_topics_or_like_words_within_one(self):
        a, b = self.paper("a", "Berg A"), self.paper("b", "Dahl C")
        self.assertEqual(self.pairs(a, b)["pairs"], [["a", "b"]])
        far = dict(b, point="RENAL-02c")
        self.assertEqual(self.pairs(a, far)["pairs"], [])
        label = {"fact": "how widgets are tuned"}
        both = self.pairs({**a, **label}, {**far, **label})["pairs"]
        self.assertEqual([sorted(p) for p in both], [["a", "b"]])

    def test_what_a_reader_could_not_make_count_is_not_asked(self):
        a = self.paper("a", "Berg A")
        for other in (
            self.paper("b", "Berg A"),  # one author
            self.paper("b", "Dahl C", ids=None),  # not shown to be another document
            self.paper("b", "Dahl C", statement=a["statement"][:-1] + " 5 times."),  # a figure
            self.paper("b", "Dahl C", standing="contested"),
            self.paper("b", "Dahl C", statement="Sprockets need oil before winter comes."),
        ):
            self.assertEqual(self.pairs(a, other)["pairs"], [])
        out = self.pairs(a, self.paper("b", "Dahl C", authors=None))
        self.assertEqual((out["pairs"], out["without_authors"]), ([], 1))
        entry = {"point": "RHEUM-01b", "round": ROUND, "date": "2026-12-14", "counts": False}
        judged = dict(a, same_fact=[{"claim": "b", **entry}])
        self.assertEqual(self.pairs(judged, self.paper("b", "Dahl C"))["pairs"], [])


class Lapse(Base):
    def setUp(self):
        super().setUp()
        rows = [claim("c-%s" % k, k) for k in KINDS]
        rows += [
            dict(claim("signed-rec", standing="signed"), signed="2026-12-10"),
            claim("withdrawn-rec", standing="withdrawn"),
            claim("other-rec", title="Another widget guideline 2021"),
            claim("new-rec", title=NEW),
            claim("spaced-rec", title="  widget GUIDELINE   2020 "),
        ]
        self.write("claims/RHEUM/RHEUM-01b.jsonl", rows)
        self.file = os.path.join(self.root, "successors.json")
        self.successors({OLD: NEW})

    def successors(self, mapping):
        with open(self.file, "w", encoding="utf-8") as fh:
            json.dump([{"tag": k, "successor": v} for k, v in mapping.items()], fh)

    def lapse(self, *extra):
        return self.run_main("lapse", "--successors", self.file, "--date", "2026-12-14", *extra)

    def test_only_the_kinds_that_lapse_with_an_edition_lapse(self):
        code, text = self.lapse()
        self.assertEqual(code, 0, text)
        st = self.standings()
        lapsed = sorted(k for k, v in st.items() if v == "lapsed")
        self.assertEqual(lapsed, ["c-recommendation", "c-threshold", "signed-rec", "spaced-rec"])
        for cid in ("c-dose", "c-trial_result", "c-mechanism", "c-test_accuracy"):
            self.assertEqual(st[cid], "checked")
        self.assertEqual(st["withdrawn-rec"], "withdrawn")
        self.assertEqual(st["other-rec"], "checked")
        self.assertEqual(st["new-rec"], "checked")

    def test_tags_that_share_a_prefix_or_a_year_do_not_match(self):
        near = (
            "Widget guideline 2020 update",
            "Widget guideline 202",
            "Widget guideline 20201",
            "Widget guideline",
            "Widget guidelines 2020",
            "Widget guideline 2020 (focused)",
            "Big widget guideline 2020",
            "Gadget guideline 2020",
        )
        rows = [claim("near-%d" % i, title=t) for i, t in enumerate(near)]
        self.write("claims/RHEUM/RHEUM-01b.jsonl", rows + [claim("exact", title=OLD)])
        self.assertEqual(self.lapse()[0], 0)
        st = self.standings()
        self.assertEqual(st.pop("exact"), "lapsed")
        self.assertEqual(set(st.values()), {"checked"})
        # and the other way round: a successors file naming a near tag leaves OLD alone
        self.write("claims/RHEUM/RHEUM-01b.jsonl", rows + [claim("exact", title=OLD)])
        for t in near:
            self.successors({t: NEW})
            out = json.loads(self.lapse()[1])
            self.assertEqual(out["lapsed"], ["near-%d" % near.index(t)], t)
        self.assertEqual(self.standings()["exact"], "checked")

    def test_a_tag_differing_only_in_punctuation_is_the_same_tag(self):
        """The bank holds the library's tag (`ACC AHA ACS 2025`: a file name has no slash); the
        guideline checks name it `ACC/AHA ACS 2025` (clinical-cme#447)."""
        same = ("Widget-guideline 2020", "Widget/guideline, 2020", "WIDGET guideline (2020)")
        rows = [claim("same-%d" % i, title=t) for i, t in enumerate(same)]
        self.write("claims/RHEUM/RHEUM-01b.jsonl", rows)
        self.assertEqual(self.lapse()[0], 0)
        self.assertEqual(set(self.standings().values()), {"lapsed"})
        self.write("claims/RHEUM/RHEUM-01b.jsonl", [claim("exact", title=OLD)])
        self.successors({"widget/GUIDELINE-2020": NEW})
        self.assertEqual(json.loads(self.lapse()[1])["lapsed"], ["exact"])

    def test_another_subtopics_claims_of_another_kind_or_guideline_are_not_lapsed_with_it(self):
        # ids of their own: an id is one claim's in the whole bank (clinical-cme#689)
        self.write(
            "claims/RHEUM/RHEUM-01a.jsonl",
            [
                claim("a-trial", "trial_result", point="RHEUM-01a"),
                claim("a-other", title="Another widget guideline 2021", point="RHEUM-01a"),
            ],
        )
        self.assertEqual(self.lapse()[0], 0)
        path = os.path.join(self.root, "claims", "RHEUM", "RHEUM-01a.jsonl")
        with open(path, encoding="utf-8") as fh:
            self.assertEqual({json.loads(x)["standing"] for x in fh}, {"checked"})
        self.assertEqual(self.standings()["c-recommendation"], "lapsed")

    def test_a_bank_that_does_not_check_clean_is_refused_and_changes_nothing(self):
        path = os.path.join(self.root, "claims", "RHEUM", "RHEUM-01b.jsonl")
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({**claim("broken"), "kind": "rumour"}) + "\n")
        before = self.snapshot()
        self.assertEqual(self.lapse()[0], 2)
        self.assertEqual(self.snapshot(), before)
        # a dry run writes nothing, so it reads what passes and reports (as before #690)
        code, out = self.lapse("--dry-run")
        self.assertEqual((code, len(json.loads(out)["lapsed"])), (0, 4))
        self.assertEqual(self.snapshot(), before)

    def test_a_guideline_with_hundreds_of_claims_lapses_whole_and_prints_the_first_ids(self):
        rows = [claim("many-%03d" % n, "recommendation") for n in range(250)]
        self.write("claims/RHEUM/RHEUM-01b.jsonl", rows)
        code, text = self.lapse()
        out = json.loads(text)
        self.assertEqual((code, out["lapsed_count"], sum(out["by_tag"].values())), (0, 250, 250))
        self.assertEqual(out["lapsed"], ["many-%03d" % n for n in range(audit.LAPSED_SHOWN)])
        self.assertEqual(set(self.standings().values()), {"lapsed"})

    def test_a_claim_from_the_successor_stays_when_both_tags_read_the_same(self):
        before = self.snapshot()
        out = audit.lapse(self.root, {"x": (OLD, OLD.upper())}, date="2026-12-14")
        self.assertEqual((out["lapsed"], out["by_tag"]), ([], {}))
        self.assertEqual(self.snapshot(), before)

    def test_no_successor_no_lapse(self):
        self.successors({"Some other tag 1999": NEW})
        before = self.snapshot()
        code, out = self.lapse()
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["lapsed"], [])
        self.assertEqual(self.snapshot(), before)

    def test_a_malformed_successors_file_is_refused_and_changes_nothing(self):
        before = self.snapshot()
        for bad in (
            {"tag": OLD, "successor": NEW},
            [{"tag": OLD}],
            [{"tag": OLD, "successor": ""}],
            [{"tag": OLD, "successor": OLD.upper()}],
            [{"tag": OLD, "successor": NEW}, {"tag": OLD, "successor": "Third 2030"}],
        ):
            with open(self.file, "w", encoding="utf-8") as fh:
                json.dump(bad, fh)
            self.assertEqual(self.lapse()[0], 2)
        self.assertEqual(self.snapshot(), before)

    def checks(self, **sets):
        """A guideline_checks.json with one record of OLD a set: its successor, or None."""
        path = os.path.join(self.root, "guideline_checks.json")
        record = lambda new: {  # noqa: E731 -- one-line record
            "tag": "Widget-Guideline 2020",
            "status": "superseded" if new else "current",
            "superseded_by": new,
        }
        other = {"tag": "Another widget guideline 2021", "status": "current", "superseded_by": None}
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"sets": {k: {"records": [record(v), other]} for k, v in sets.items()}}, fh)
        return path

    def test_the_banks_own_file_is_read_without_a_flag(self):
        # clinical-cme#517: the owner's confirmed editions live in successors.json at the root
        with open(self.file, "w", encoding="utf-8") as fh:
            json.dump([{"tag": OLD, "successor": NEW, "confirmed": "2026-12-15"}], fh)
        code, out = self.run_main("lapse", "--date", "2026-12-20")
        data = json.loads(out)
        self.assertEqual((code, len(data["lapsed"])), (0, 4))
        self.assertEqual(data["successors"], {"confirmed": 1, "checks": 0})

    def test_no_file_and_no_checks_lapses_nothing(self):
        os.remove(self.file)
        code, out = self.run_main("lapse", "--date", "2026-12-20")
        self.assertEqual((code, json.loads(out)["lapsed"]), (0, []))

    def test_a_confirmed_day_must_be_a_date(self):
        before = self.snapshot()
        with open(self.file, "w", encoding="utf-8") as fh:
            json.dump([{"tag": OLD, "successor": NEW, "confirmed": "last week"}], fh)
        self.assertEqual(self.lapse()[0], 2)
        self.assertEqual(self.snapshot(), before)

    def test_a_tag_superseded_in_every_set_lapses_from_the_checks(self):
        self.successors({})
        path = self.checks(International=NEW, Europe=NEW)
        code, out = self.lapse("--checks", path)
        data = json.loads(out)
        self.assertEqual((code, len(data["lapsed"])), (0, 4))
        self.assertEqual(data["successors"], {"confirmed": 0, "checks": 1})
        self.assertEqual(data["one_set_only"], [])

    def test_a_tag_superseded_in_one_set_only_does_not_lapse(self):
        # a guideline more appropriate for one region is not a new edition
        self.successors({})
        path = self.checks(International=None, Europe="European widget guideline 2024")
        code, out = self.lapse("--checks", path)
        data = json.loads(out)
        self.assertEqual((code, data["lapsed"]), (0, []))
        self.assertEqual(data["one_set_only"], ["Widget-Guideline 2020"])
        # until the owner confirms it
        self.successors({OLD: "European widget guideline 2024"})
        data = json.loads(self.lapse("--checks", path)[1])
        self.assertEqual(len(data["lapsed"]), 4)
        self.assertEqual(data["one_set_only"], [])

    def test_a_regions_supersession_is_left_out_of_the_every_set_vote(self):
        # clinical-cme#583: Europe's region replaced the tag first, then a new edition was found
        self.successors({})
        path = self.checks(International=NEW, Europe="European widget guideline 2024")
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        data["sets"]["Europe"]["records"][0]["why"] = "region"
        data["sets"]["International"]["records"][0]["why"] = "edition"
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        code, out = self.lapse("--checks", path)
        got = json.loads(out)
        self.assertEqual((code, len(got["lapsed"])), (0, 4))
        self.assertEqual(got["one_set_only"], [])
        # the edition's successor, never the region's
        self.assertEqual(
            list(audit.read_checks(path)[0].values()), [("Widget-Guideline 2020", NEW)]
        )
        # a region's answer alone, in every set holding the tag, lapses nothing
        data["sets"]["International"]["records"][0].update(why="region")
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        got = json.loads(self.lapse("--checks", path)[1])
        self.assertEqual((got["lapsed"], got["one_set_only"]), ([], ["Widget-Guideline 2020"]))
        # a set's own line (both questions on one line) may be a region's: left out the same way,
        # its successor never taken even from the first set
        path = self.checks(Europe="European widget guideline 2024", International=NEW)
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        data["sets"]["Europe"]["records"][0]["why"] = "set"
        data["sets"]["International"]["records"][0]["why"] = "edition"
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        self.assertEqual(
            audit.read_checks(path), ({audit._key(OLD): ("Widget-Guideline 2020", NEW)}, [])
        )
        self.assertEqual(json.loads(self.lapse("--checks", path)[1])["one_set_only"], [])

    def test_a_tag_whose_sets_name_different_successors_waits_for_the_owner(self):
        # clinical-cme#663: every set says superseded, but by two successors: neither is taken
        self.successors({})
        path = self.checks(International=NEW, Europe="Widget-Guideline 2026")
        self.assertEqual(audit.read_checks(path), ({}, ["Widget-Guideline 2020"]))
        got = json.loads(self.lapse("--checks", path)[1])
        self.assertEqual((got["lapsed"], got["one_set_only"]), ([], ["Widget-Guideline 2020"]))
        # successors that differ only by the fold agree: the first set's spelling is taken
        path = self.checks(International=NEW, Europe=NEW.upper())
        self.assertEqual(
            audit.read_checks(path), ({audit._key(OLD): ("Widget-Guideline 2020", NEW)}, [])
        )

    def test_a_tag_that_is_its_own_successor_is_neither_lapsed_nor_listed(self):
        # every vote says superseded, by the tag itself once folded: nothing to lapse, nor to list
        self.successors({})
        path = self.checks(International="widget guideline 2020", Europe="Widget/Guideline 2020")
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        for name in ("International", "Europe"):
            data["sets"][name]["records"][0]["why"] = "edition"
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        self.assertEqual(audit.read_checks(path), ({}, []))
        got = json.loads(self.lapse("--checks", path)[1])
        self.assertEqual((got["lapsed"], got["one_set_only"]), ([], []))

    def test_the_owners_row_holds_over_the_checks(self):
        # the checks name NEW, the owner another: a claim from the owner's successor stays
        self.successors({OLD: "Another widget guideline 2021"})
        path = self.checks(International=NEW, Europe=NEW)
        data = json.loads(self.lapse("--checks", path)[1])
        self.assertEqual(data["successors"], {"confirmed": 1, "checks": 0})
        self.assertEqual(self.standings()["new-rec"], "checked")
        self.assertEqual(self.standings()["c-recommendation"], "lapsed")

    def test_a_checks_file_that_is_not_one_is_refused(self):
        before = self.snapshot()
        path = os.path.join(self.root, "guideline_checks.json")
        for bad in (
            "{",
            "[]",
            '{"sets": []}',  # clinical-cme#569: read as no sets before
            '{"sets": {"International": {"records": [{"status": "current"}]}}}',
            '{"sets": {"International": {"records": [{"tag": " "}]}}}',
        ):
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(bad)
            self.assertEqual(self.lapse("--checks", path)[0], 2, bad)
        self.assertEqual(self.lapse("--checks", path + ".missing")[0], 2)
        self.assertEqual(self.snapshot(), before)

    def test_the_file_this_bank_ships_reads(self):
        found = audit.read_successors(os.path.join(ROOT, audit.SUCCESSORS_FILE))
        titles = set()
        for path in check.bank_files([os.path.join(ROOT, check.BANK_FOLDER)]):
            with open(path, encoding="utf-8") as fh:
                titles |= {check._claim_title(json.loads(line)) for line in fh if line.strip()}
        # a confirmed row names a source the bank holds or held: a typo would lapse nothing
        self.assertEqual([t for k, (t, _) in found.items() if k not in titles], [])

    def test_check_passes_after_lapse(self):
        self.assertEqual(self.lapse()[0], 0)
        problems, _ = check.check(
            [os.path.join(self.root, "claims")], points=check.load_points(), root=self.root
        )
        self.assertEqual(problems, [])

    def test_every_file_that_holds_the_tag_lapses_in_one_pass(self):
        # clinical-cme#689: the transition runs once over the bank, not one sub-topic at a time
        self.write("claims/RENAL/RENAL-02c.jsonl", [claim("renal-rec", point="RENAL-02c")])
        code, text = self.lapse()
        self.assertEqual(code, 0, text)
        data = json.loads(text)
        self.assertIn("renal-rec", data["lapsed"])
        self.assertEqual(len(data["lapsed"]), 5)
        self.assertEqual(
            data["written"], ["claims/RENAL/RENAL-02c.jsonl", "claims/RHEUM/RHEUM-01b.jsonl"]
        )
        with open(os.path.join(self.root, "claims", "RENAL", "RENAL-02c.jsonl")) as fh:
            self.assertEqual(json.loads(fh.read())["standing"], "lapsed")

    def test_an_id_held_by_two_files_is_refused_and_nothing_lapses(self):
        self.write("claims/RENAL/RENAL-02c.jsonl", [claim("other-rec", point="RENAL-02c")])
        before = self.snapshot()
        self.assertEqual(self.lapse()[0], 2)
        self.assertEqual(self.snapshot(), before)

    def test_dry_run_writes_nothing(self):
        before = self.snapshot()
        code, out = self.lapse("--dry-run")
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(len(data["lapsed"]), 4)
        self.assertEqual(data["written"], [])
        self.assertEqual(self.snapshot(), before)

    def test_a_second_run_lapses_nothing_more(self):
        self.lapse()
        self.assertEqual(json.loads(self.lapse()[1])["lapsed"], [])


R1, R2, WRITER = "1" * 16, "2" * 16, "f" * 16


def reading(cid, rnd=R1, verdict="agree", point="RHEUM-01b", date="2026-12-15"):
    out = {"claim": cid, "point": point, "round": rnd, "date": date, "verdict": verdict}
    if verdict == "disagree":
        out["says"] = "The page tunes widgets twice a week."
    return out


class File(Base):
    """`file`: an audit's readings go through the reducer (clinical-cme#687)."""

    def setUp(self):
        super().setUp()
        rows = [claim("c%d" % n) for n in range(1, 5)]
        rows += [
            claim("cor", standing="corroborated"),
            claim("signed", standing="signed"),
            claim("gone", standing="withdrawn"),
            dict(claim("own"), round=WRITER),
        ]
        rows[5]["signed"] = "2026-12-14"
        self.write("claims/RHEUM/RHEUM-01b.jsonl", rows)
        self.write("claims/RENAL/RENAL-02c.jsonl", [claim("r1", point="RENAL-02c")])
        self.incoming = os.path.join(self.root, "audit_readings.jsonl")

    def file(self, rows=None, *extra):
        argv = ["file"]
        if rows is not None:
            with open(self.incoming, "w", encoding="utf-8") as fh:
                fh.write("".join(r if isinstance(r, str) else json.dumps(r) + "\n" for r in rows))
            argv += ["--readings", self.incoming]
        code, text = self.run_main(*argv, *extra)
        return code, (json.loads(text) if text else None)

    def filed(self, sub="RHEUM/RHEUM-01b"):
        path = os.path.join(self.root, "readings", *sub.split("/")) + ".jsonl"
        if not os.path.exists(path):
            return []
        with open(path, encoding="utf-8") as fh:
            return [json.loads(line) for line in fh]

    def clean(self):
        folders = [os.path.join(self.root, f) for f in ("claims", "readings")]
        return check.check(folders, points=check.load_points(), root=self.root)[0]

    def test_readings_raise_and_contest_standings_and_are_appended(self):
        rows = [
            reading("c1"),
            reading("c2", verdict="disagree"),
            reading("cor"),
            reading("cor", R2, "disagree"),
            reading("signed", verdict="disagree"),
        ]
        code, out = self.file(rows)
        self.assertEqual(code, 0, out)
        self.assertEqual((out["filed"], out["dropped"], out["refused"]), (5, 0, []))
        self.assertEqual(out["corroborated"], ["c1"])
        self.assertEqual(out["contested"], ["c2", "cor"])
        got = self.standings()
        want = {"c1": "corroborated", "c2": "contested", "cor": "contested", "signed": "signed"}
        self.assertEqual({k: got[k] for k in want}, want)
        self.assertEqual((got["c3"], got["c4"]), ("checked", "checked"))
        self.assertEqual(self.filed(), rows)
        self.assertEqual(self.clean(), [])
        self.assertEqual(
            sorted(out["written"]),
            ["claims/RHEUM/RHEUM-01b.jsonl", "readings/RHEUM/RHEUM-01b.jsonl"],
        )

    def test_a_reading_that_changes_no_standing_writes_no_claims_file(self):
        code, out = self.file([reading("signed", verdict="disagree"), reading("cor")])
        self.assertEqual((code, out["filed"]), (0, 2))
        self.assertEqual(out["written"], ["readings/RHEUM/RHEUM-01b.jsonl"])
        self.assertEqual(out["corroborated"] + out["contested"], [])

    def test_a_reading_goes_to_its_own_subtopics_files(self):
        code, out = self.file([reading("r1", point="RENAL-02c"), reading("c1", point="RENAL-02c")])
        self.assertEqual((code, out["filed"]), (0, 1))
        self.assertEqual([r["claim"] for r in out["refused"]], ["c1"])  # c1 is RHEUM-01b's
        self.assertEqual(self.standings()["c1"], "checked")
        self.assertEqual(len(self.filed("RENAL/RENAL-02c")), 1)
        self.assertEqual(self.filed(), [])
        self.assertEqual(out["written"][0], "claims/RENAL/RENAL-02c.jsonl")
        self.assertEqual(self.clean(), [])

    def test_a_rounds_second_reading_is_dropped(self):
        self.file([reading("c1")])
        before = self.snapshot()
        code, out = self.file([reading("c1", verdict="disagree"), reading("c2"), reading("c2")])
        self.assertEqual((code, out["filed"], out["dropped"]), (0, 1, 2))
        self.assertEqual(self.standings()["c1"], "corroborated")
        self.assertEqual(len(self.filed()), 2)
        self.assertNotEqual(self.snapshot(), before)

    def test_what_is_not_a_countable_reading_is_refused_and_not_written(self):
        rows = [
            "not json\n",
            dict(reading("c1"), round="anna"),
            reading("c9"),
            reading("own", WRITER),
            reading("gone"),
            reading("c3"),
        ]
        code, out = self.file(rows)
        self.assertEqual((code, out["filed"]), (0, 1))
        self.assertEqual([r["line"] for r in out["refused"]], [1, 2, 3, 4, 5])
        why = [
            " ".join(r["why"]) if isinstance(r["why"], list) else r["why"] for r in out["refused"]
        ]
        self.assertEqual(why[0], "not JSON")
        self.assertIn("anonymous hash", why[1])
        self.assertIn("c9 is not in the bank file of RHEUM-01b", why[2])
        self.assertIn("the round that wrote claim own", why[3])
        self.assertIn("gone is withdrawn", why[4])
        self.assertEqual([r["claim"] for r in self.filed()], ["c3"])
        got = self.standings()
        self.assertEqual(
            (got["own"], got["gone"], got["c3"]), ("checked", "withdrawn", "corroborated")
        )
        self.assertEqual(self.clean(), [])

    def test_a_reading_dated_after_today_is_refused(self):
        # a future date would keep its claim out of the samples until then (#700)
        tomorrow = (check.utc_today() + datetime.timedelta(days=1)).isoformat()
        code, out = self.file([reading("c1", date=tomorrow), reading("c2")])
        self.assertEqual((code, out["filed"]), (0, 1))
        self.assertEqual([(r["line"], r["claim"]) for r in out["refused"]], [(1, "c1")])
        self.assertIn("after today", " ".join(out["refused"][0]["why"]))
        self.assertEqual([r["claim"] for r in self.filed()], ["c2"])
        self.assertEqual(self.standings()["c1"], "checked")
        code, out = self.file([reading("c3", date=check.utc_today().isoformat())])
        self.assertEqual((code, out["filed"], out["refused"]), (0, 1, []))

    def test_the_report_holds_no_text_of_a_reading(self):
        _, text = self.run_main(
            "file", "--readings", self._incoming([reading("c1", verdict="disagree")])
        )
        self.assertNotIn("twice a week", text)

    def _incoming(self, rows):
        with open(self.incoming, "w", encoding="utf-8") as fh:
            fh.write("".join(json.dumps(r) + "\n" for r in rows))
        return self.incoming

    def test_readings_already_in_the_bank_are_applied(self):
        held = [reading("c1"), reading("c2", verdict="disagree"), reading("cor", R2, "disagree")]
        held += [
            reading("signed", verdict="disagree"),
            reading("c3"),
            reading("c3", R2, "disagree"),
        ]
        self.write("readings/RHEUM/RHEUM-01b.jsonl", held)
        self.assertEqual(len(self.clean()), 4)
        code, out = self.file()
        self.assertEqual(code, 0, out)
        self.assertEqual((out["filed"], out["applied"]), (0, 4))
        self.assertEqual(out["corroborated"], ["c1"])
        self.assertEqual(out["contested"], ["c2", "c3", "cor"])
        self.assertEqual(out["written"], ["claims/RHEUM/RHEUM-01b.jsonl"])
        self.assertEqual(self.filed(), held)  # the readings file is as it was
        self.assertEqual(self.standings()["signed"], "signed")
        self.assertEqual(self.clean(), [])
        before = self.snapshot()
        code, out = self.file()  # a second run finds nothing
        self.assertEqual((code, out["applied"], out["written"]), (0, 0, []))
        self.assertEqual(self.snapshot(), before)

    def test_all_the_held_readings_of_a_claim_are_applied_not_the_last_alone(self):
        held = [reading("c1", verdict="disagree"), reading("c1", R2), reading("c2", R2)]
        self.write("readings/RHEUM/RHEUM-01b.jsonl", held)
        code, out = self.file()
        self.assertEqual((code, out["applied"]), (0, 2))
        self.assertEqual((out["contested"], out["corroborated"]), (["c1"], ["c2"]))
        self.assertEqual(self.standings()["c3"], "checked")  # none of its own: as it was

    def test_held_readings_are_applied_before_the_new_ones(self):
        self.write("readings/RHEUM/RHEUM-01b.jsonl", [reading("c1")])
        code, out = self.file([reading("c1", R2, "disagree"), reading("c2", R2)])
        self.assertEqual((code, out["filed"], out["applied"]), (0, 2, 1))
        self.assertEqual(out["contested"], ["c1"])
        self.assertEqual(out["corroborated"], ["c2"])
        self.assertEqual(len(self.filed()), 3)
        self.assertEqual(self.clean(), [])

    def test_dry_run_writes_nothing(self):
        self.write("readings/RHEUM/RHEUM-01b.jsonl", [reading("c1")])
        before = self.snapshot()
        code, out = self.file([reading("c2")], "--dry-run")
        self.assertEqual((code, out["filed"], out["applied"], out["written"]), (0, 1, 1, []))
        self.assertEqual(out["corroborated"], ["c1", "c2"])
        self.assertTrue(out["dry_run"])
        self.assertEqual(self.snapshot(), before)

    def test_a_bank_that_does_not_check_clean_is_refused_and_changes_nothing(self):
        self.write("readings/RHEUM/RHEUM-01b.jsonl", [reading("c9")])
        before = self.snapshot()
        code, out = self.file([reading("c1")])
        self.assertEqual((code, out), (2, None))
        self.assertEqual(self.snapshot(), before)

    def test_a_readings_file_that_cannot_be_read_is_refused(self):
        code, _ = self.run_main("file", "--readings", os.path.join(self.root, "none.jsonl"))
        self.assertEqual(code, 2)

    def test_exit_1_when_the_bank_does_not_check_clean_after(self):
        real = check.check
        calls = []

        def stub(*a, **kw):
            calls.append(kw.get("standings", True))
            return real(*a, **kw) if len(calls) == 1 else (["a problem"], 0)

        check.check = stub
        try:
            code, out = self.file([reading("c1")])
        finally:
            check.check = real
        self.assertEqual((code, out["problems"]), (1, ["a problem"]))
        self.assertEqual(calls, [False, True])  # clean but for the standings, then clean

    def test_the_check_and_the_reducer_must_name_one_standing(self):
        self.write("readings/RHEUM/RHEUM-01b.jsonl", [reading("c1")])
        real = check.claim_standing_due
        check.claim_standing_due = lambda c, rs: "contested" if rs and c["id"] == "c1" else None
        before = self.snapshot()
        try:
            with self.assertRaises(ValueError):
                audit.file_readings(self.root)
        finally:
            check.claim_standing_due = real
        self.assertEqual(self.snapshot(), before)

    def test_the_bank_as_committed_needs_nothing_applied(self):
        out = audit.file_readings(ROOT, dry_run=True)
        self.assertEqual((out["applied"], out["corroborated"], out["contested"]), (0, [], []))


if __name__ == "__main__":
    unittest.main()
