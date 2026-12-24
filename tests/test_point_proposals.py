# SPDX-License-Identifier: MIT
"""New decision points proposed to the bank's owner (clinical-cme#808): tools/point_proposals.py run
as a session runs it, on a made-up bank, blueprint and subject list, with a made-up GitHub."""

import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from made_up_bank import CLAIMS, READINGS, MadeUpBank, claim, lines, reading  # noqa: E402

SUB = "RHEUM-01b"
TEMPLATES = "cme/plugins/clinical-cme/skills/clinical-cme/templates/"
LIST = "proposals/points.jsonl"
TEXT = "How often a widget's spring is oiled"
POINTS = [
    "Which gear a worn widget needs [Widget Society gears 2030]",
    "When to call the smith [X 1]",
]


def about(cid, *subjects, **fields):
    fields.setdefault("point", SUB)
    return claim(
        cid, "The widget %s hums in the 7th hour." % cid, subjects=list(subjects), **fields
    )


def springs(*more):
    return [about("s-%d" % n, "spring") for n in (1, 2, 3)] + list(more)


class Points(MadeUpBank):
    def setUp(self):
        MadeUpBank.setUp(self)
        os.makedirs(self.at("bank"))
        names = ("point_proposals.py", "bank.py", "repo.py", "suggest_check.py")
        self.tools("bank", *names)
        labels = ("spring", "gear", "wheel", "axle", "coil", "widget wear")
        self.put("bank/subjects.txt", "".join(x + "\n" for x in labels))
        subjects = {x: {} for x in labels}
        subjects["wheel"] = {"also": ["smith"]}
        self.put(TEMPLATES + "subjects.json", json.dumps({"v": 1, "subjects": subjects}))
        self.blueprint(POINTS)
        self.bank(springs())
        self.repository("bank")
        self.on_github("widget-bank", True, "bank")

    def blueprint(self, points):
        sub = {"label": "Widget wear", "points": points, "aspects": {"management": 1.0}}
        area = {"name": "Widgets", "weight": 0.5, "topics": {"RHEUM-01": "Machines"}}
        area["subtopics"] = {"RHEUM-01": {SUB: sub}}
        self.put(TEMPLATES + "blueprint.json", json.dumps({"RHEUM": area}))
        self.put("bank/decision_points.txt", "%s 2\n" % SUB)
        self.commit("cme")

    def bank(self, claims):
        self.put("bank/" + CLAIMS, lines(claims))

    def run_it(self, *argv, **env):
        argv = list(argv)
        if argv[0] in ("find", "add", "file") or "--tag" in argv:
            argv += ["--cme", self.at("cme")]
        if "--today" not in argv:
            argv += ["--today", "2026-12-24"]
        code, out, err = self.tool("bank", "point_proposals.py", *argv, **env)
        self.assertEqual(code, 0 if out["ok"] else 1, err)
        return out

    def found(self):
        return [(x["subject"], len(x["claims"])) for x in self.run_it("find")["candidates"]]

    def add(self, subject="spring", text=TEXT, today="2026-12-24"):
        argv = ("--subtopic", SUB, "--subject", subject, "--text", text, "--today", today)
        return self.run_it("add", *argv)

    def test_three_claims_on_a_subject_no_point_covers_are_found(self):
        self.assertEqual(self.found(), [("spring", 3)])
        self.bank(springs()[:2])
        self.assertEqual(self.found(), [])

    def test_only_claims_in_use_under_the_subtopic_alone_count(self):
        for change in (
            {"standing": "withdrawn"},
            {"standing": "lapsed"},
            {"standing": "contested"},
        ):
            self.bank(springs()[:2] + [about("s-3", "spring", **change)])
            self.assertEqual(self.found(), [], change)

    def test_a_subject_a_point_covers_is_not_found(self):
        # by a claim of a numbered point; by a point's words; by a synonym; by the sub-topic's name
        self.bank(springs(about("n-1", "spring", point=SUB + "#1")))
        self.assertEqual(self.found(), [])
        for label in ("gear", "wheel", "widget wear"):
            self.bank([about("s-%d" % n, label) for n in (1, 2, 3)])
            self.assertEqual(self.found(), [], label)

    def test_a_withdrawn_claim_of_a_point_covers_nothing_and_a_lapsed_one_does(self):
        for standing, found in (("withdrawn", [("spring", 3)]), ("lapsed", [])):
            self.bank(springs(about("n-1", "spring", point=SUB + "#1", standing=standing)))
            self.assertEqual(self.found(), found, standing)

    def test_a_claim_stands_behind_one_subject_only(self):
        both = [about("b-%d" % n, "axle", "spring") for n in (1, 2, 3)]
        self.bank(both + [about("b-4", "spring")])
        self.assertEqual(self.found(), [("spring", 4)])

    def test_a_bank_without_labels_gives_nothing_and_says_so(self):
        self.bank([claim("u-%d" % n, point=SUB) for n in (1, 2, 3)])
        out = self.run_it("find")
        self.assertEqual((out["found"], out["claims"], out["without_subjects"]), (0, 3, 3))
        self.assertIn("no claim has a subject label yet", out["note"])

    def test_a_subtopic_with_five_points_gets_no_sixth(self):
        self.blueprint(POINTS + ["Point %s [X 1]" % x for x in "abc"])
        out = self.run_it("find")
        self.assertEqual((out["found"], out["full_subtopics"]), (0, 1))

    def test_a_proposal_is_one_line_with_its_claims(self):
        out = self.add()["proposal"]
        self.assertEqual(out["line"], TEXT + " [Widget Society gears 2030]")
        self.assertEqual((out["claims"], out["state"]), (["s-1", "s-2", "s-3"], "open"))
        seen = self.run_it("list", "--claims")
        self.assertEqual(seen["open"], 1)
        self.assertIn("The widget s-1 hums", seen["proposals"][0]["claims"][0]["statement"])

    def test_a_source_the_blueprint_does_not_cite_never_gets_into_the_public_line(self):
        title = "Widget Hospital internal protocol 2031"
        inside = {"source": {"title": title, "body": "Widget Hospital", "year": 2031}}
        self.bank([about("s-%d" % n, "spring", **inside) for n in (1, 2, 3)])
        for text in ("What the %s asks" % title, "What Widget Hospital's internal protocol asks"):
            self.assertIn("names the source of claim s-1", self.add(text=text)["error"])
        out = self.add()["proposal"]
        self.assertEqual((out["tag"], out["uncited"], "line" in out), ("", 3, False))
        self.assertNotIn("Hospital", self.read("bank/" + LIST))
        pid = out["id"]
        self.assertIn("cites none of the guidelines", self.run_it("approve", pid)["error"])
        for tag in (title, "Widget Society gears 2030; " + title):
            said = self.run_it("approve", pid, "--tag", tag)["error"]
            self.assertIn("cites no such guideline", said)
            self.assertNotIn("Hospital", said)
        self.assertEqual(self.run_it("list")["open"], 1)
        said = self.run_it("approve", pid, "--tag", "widget society Gears 2030")["proposal"]
        self.assertEqual(said["line"], TEXT + " [Widget Society gears 2030]")

    def test_of_several_sources_the_line_names_those_the_blueprint_cites(self):
        inside = {"source": {"title": "Widget Hospital protocol", "body": "W", "year": 2031}}
        self.bank(springs(*[about("h-%d" % n, "spring", **inside) for n in range(4)]))
        out = self.add()["proposal"]
        self.assertEqual(out["line"], TEXT + " [Widget Society gears 2030]")
        self.assertEqual(out["uncited"], 4)

    def test_claims_of_no_guideline_make_a_point_of_expert_review(self):
        self.bank([about("s-%d" % n, "spring", tier=3) for n in (1, 2, 3)])
        self.assertEqual(self.add()["proposal"]["tag"], "expert review")

    def test_the_public_line_gives_nothing_of_a_claim_away(self):
        for text, says in (
            ("Whether the widget s-1 hums in the seventh or the 7th hour", "a number of claim"),
            ("Two\nlines", "one line"),
            ("Oiling [Widget 1]", "no brackets"),
            ("Which gear a worn widget needs", "has this point already"),
        ):
            out = self.add(text=text)
            self.assertFalse(out["ok"])
            self.assertIn(says, out["error"])
        long = "A widget that hums needs oil on its spring every day"
        self.bank([dict(c, statement=long + ".") for c in springs()])
        self.assertIn("8 words in a row", self.add(text="Whether " + long)["error"])
        for field in ("fact", "anchor"):
            self.bank([dict(c, **{field: long}) for c in springs()])
            self.assertIn("8 words in a row", self.add(text="Whether " + long)["error"], field)
            self.bank([dict(c, **{field: "oil it 44 times"}) for c in springs()])
            self.assertIn("a number of claim", self.add(text="Whether 44 is it")["error"], field)
        self.assertFalse(os.path.exists(self.at("bank", LIST)))

    def test_at_most_two_a_month_whatever_became_of_them(self):
        self.bank(
            [about("%s-%d" % (x, n), x) for x in ("axle", "coil", "spring") for n in (1, 2, 3)]
        )
        first = self.add("axle", "How an axle is chosen")["proposal"]["id"]
        self.run_it("reject", first)
        self.assertTrue(self.add("coil", "How a coil is chosen")["ok"])
        self.assertEqual(self.run_it("find")["may_add"], 0)
        self.assertIn("this month already", self.add()["error"])
        self.assertTrue(self.add(today="2027-01-03")["ok"])

    def test_a_rejected_one_does_not_come_back_nor_under_another_label(self):
        self.bank([about("s-%d" % n, "spring", "coil") for n in (1, 2, 3)])
        self.assertEqual(self.found(), [("coil", 3)])
        self.run_it("reject", self.add("coil")["proposal"]["id"])
        self.assertEqual(self.found(), [])
        more = [about("m-%d" % n, "coil") for n in (1, 2, 3, 4)]
        self.bank([about("s-%d" % n, "spring", "coil") for n in (1, 2, 3)] + more)
        self.assertEqual(self.found(), [])

    def test_a_list_that_cannot_be_read_stops_everything(self):
        self.put("bank/" + LIST, "{half a line\n")
        self.assertIn("line 1, is no proposal", self.run_it("find")["error"])
        self.assertIn("line 1, is no proposal", self.add()["error"])

    def test_only_a_private_repository_is_written(self):
        self.put("answers/widget-bank", "false\n")
        self.assertIn("is public", self.add()["error"])
        self.assertFalse(os.path.exists(self.at("bank", LIST)))
        self.put("answers/widget-bank", "true\n")
        said = self.add()["proposal"]
        self.put("answers/widget-bank", "false\n")
        before = self.read("bank/" + LIST)
        for what in ("approve", "reject"):
            self.assertIn("is public", self.run_it(what, said["id"])["error"], what)
        self.assertEqual(self.read("bank/" + LIST), before)
        self.put("answers/widget-bank", "true\n")
        self.run_it("approve", said["id"])
        self.blueprint(POINTS + [said["line"]])
        self.put("answers/widget-bank", "false\n")
        before = [self.read("bank/" + x) for x in (LIST, CLAIMS, "decision_points.txt")]
        self.assertIn("is public", self.run_it("file")["error"])
        self.assertEqual(
            [self.read("bank/" + x) for x in (LIST, CLAIMS, "decision_points.txt")], before
        )

    def test_a_second_approval_that_would_make_a_sixth_point_is_refused(self):
        self.blueprint(POINTS + ["Point %s [X 1]" % x for x in "ab"])
        self.put("bank/decision_points.txt", "%s 4\n" % SUB)
        self.bank([about("%s-%d" % (x, n), x) for x in ("axle", "coil") for n in (1, 2, 3)])
        one = self.add("axle", "How an axle is chosen")["proposal"]["id"]
        two = self.add("coil", "How a coil is chosen")["proposal"]["id"]
        self.assertTrue(self.run_it("approve", one)["ok"])
        self.assertIn("the most a sub-topic may have", self.run_it("approve", two)["error"])
        # his own wording for the first is no second point
        self.assertTrue(self.run_it("approve", one, "--text", "Which axle to choose")["ok"])
        self.run_it("reject", one)
        self.assertTrue(self.run_it("approve", two)["ok"])

    def test_filing_moves_only_claims_in_use_beside_those_proposed(self):
        said = self.add()["proposal"]
        self.run_it("approve", said["id"])
        gone = [
            about("g-1", "spring", standing="withdrawn"),
            about("g-2", "spring", standing="lapsed"),
        ]
        self.bank(springs(*gone))
        self.blueprint(POINTS + [said["line"]])
        self.assertEqual(self.run_it("file")["filed"][said["id"]]["claims"], 3)
        after = {
            c["id"]: c["point"] for c in map(json.loads, self.read("bank/" + CLAIMS).splitlines())
        }
        self.assertEqual((after["g-1"], after["g-2"], after["s-1"]), (SUB, SUB, SUB + "#3"))

    def test_an_approved_point_is_filed_once_the_blueprint_has_it(self):
        signed = about("s-3", "spring", standing="signed", signed="2026-12-02")
        other = about("o-1", "axle")
        self.bank(springs()[:2] + [signed, other])
        self.put("bank/" + READINGS, lines([reading("s-1", 1, point=SUB)]))
        before = self.read("bank/" + CLAIMS).split("\n")
        pid = self.add()["proposal"]["id"]
        out = self.run_it("file")
        self.assertEqual((out["filed"], out["waiting"], out["points_cut"]), ({}, [], False))
        text = "How often to oil a widget's spring"
        said = self.run_it("approve", pid, "--text", text)["proposal"]
        self.assertEqual(said["line"], text + " [Widget Society gears 2030]")
        self.assertEqual(self.run_it("file")["waiting"], [pid])
        self.assertEqual(self.read("bank/" + CLAIMS).split("\n"), before)
        # a claim that came since goes with them
        self.put("bank/" + CLAIMS, "\n".join(before) + lines([about("s-9", "spring")]))
        self.blueprint(POINTS + [said["line"]])
        out = self.run_it("file")
        self.assertEqual(out["filed"], {pid: {"point": SUB + "#3", "claims": 4}})
        self.assertTrue(out["points_cut"])
        self.assertIn("\n%s 3\n" % SUB, self.read("bank/decision_points.txt"))
        after = [json.loads(x) for x in self.read("bank/" + CLAIMS).splitlines()]
        self.assertEqual({c["id"]: c["point"] for c in after}["o-1"], SUB)
        self.assertEqual(self.read("bank/" + CLAIMS).split("\n")[3], before[3])
        self.assertEqual(after[2], dict(signed, point=SUB + "#3"))
        self.assertEqual(self.run_it("list")["filed"], 1)
        self.assertEqual(self.run_it("file")["filed"], {})
        self.assertIn("already", self.run_it("reject", pid)["error"])

    def test_a_blueprint_that_lost_a_point_files_nothing(self):
        self.put("bank/decision_points.txt", "%s 4\n" % SUB)
        self.assertIn("fewer points in " + SUB, self.run_it("file")["error"])


if __name__ == "__main__":
    unittest.main()
