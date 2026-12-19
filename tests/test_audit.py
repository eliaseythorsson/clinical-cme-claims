# SPDX-License-Identifier: MIT
"""tools/audit.py (eliaseythorsson/clinical-cme#457): the weekly sample and the lapse by edition,
on a generated bank in a temporary folder (widgets only). Run: python3 -m unittest discover -s tests"""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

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
        out = self.draw(20)
        self.assertEqual(len(out["claims"]), 20)
        self.assertEqual(
            out["by_kind"], {"dose": 2, "mechanism": 1, "recommendation": 11, "threshold": 6}
        )
        self.assertEqual(self.draw(4)["by_kind"], {k: 1 for k in out["by_kind"]})
        self.assertEqual(sum(self.draw(3)["by_kind"].values()), 3)
        self.assertEqual(len(self.draw(500)["claims"]), 70)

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


class Lapse(Base):
    def setUp(self):
        super().setUp()
        rows = [claim("c-%s" % k, k) for k in KINDS]
        rows += [
            claim("signed-rec", standing="signed"),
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
        titles = {check._claim_title(c) for c in audit.B.read_bank(ROOT)[0]["claims"]}
        # a confirmed row names a source the bank holds or held: a typo would lapse nothing
        self.assertEqual([t for k, (t, _) in found.items() if k not in titles], [])

    def test_check_passes_after_lapse(self):
        self.assertEqual(self.lapse()[0], 0)
        problems, _ = check.check(
            [os.path.join(self.root, "claims")], points=check.load_points(), root=self.root
        )
        self.assertEqual(problems, [])
        script = os.path.join(ROOT, "check.py")
        self.assertEqual(subprocess.run([sys.executable, script], cwd=ROOT).returncode, 0)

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


if __name__ == "__main__":
    unittest.main()
