# SPDX-License-Identifier: MIT
"""The copy of the public bank into a private one, and the comparison (clinical-cme#836):
tools/copy_bank.py run on two made-up banks with a made-up GitHub."""

import json
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from made_up_bank import (  # noqa: E402 -- beside this file
    CLAIMS,
    READINGS,
    MadeUpBank,
    claim,
    lines,
    reading,
)

SIGNED = claim("w-2", standing="signed", signed="2026-12-05")
QUARANTINED = "quarantine/" + CLAIMS
CUT = '{"id": "w-cut", "statement": "A wid\n'  # a line the check refused, kept word for word
EMPTY = "empty/RHEUM/RHEUM-01a.jsonl"
EDITION = {"tag": "Widget Society gears 2030", "successor": "Widget Society gears 2034"}
CORROBORATED = claim("w-1", standing="corroborated")


class Copy(MadeUpBank):
    def setUp(self):
        MadeUpBank.setUp(self)
        os.makedirs(self.at("public"))
        self.tools("public", "copy_bank.py", "merge_lines.py", "repo.py", "audit.py", "bank.py")
        self.put("public/README.md", "The public bank.\n")
        self.put("public/FORMAT.md", "The format.\n")
        self.put("public/.github/workflows/check.yml", "on: push\n")
        self.put("public/private_bank/README.md", "A private bank.\n")
        self.put("public/private_bank/workflows/safety.yml", "on: schedule\n")
        self.put("public/" + CLAIMS, lines([CORROBORATED, SIGNED]))
        self.put("public/claims/README.md", "What lies here.\n\nNo claim.\n")
        self.put("public/" + READINGS, lines([reading("w-1", 1)]))
        self.put("public/" + QUARANTINED, CUT)
        self.put(
            "public/" + EMPTY,
            lines(
                [{"point": "RHEUM-01a#1", "date": "2026-12-01", "tries": 1, "sources": {"W": None}}]
            ),
        )
        self.put("public/successors.json", json.dumps([dict(EDITION, confirmed="2026-12-06")]))
        self.put("public/runs/2026-12-20.json", '{"helpers": 6}\n')
        self.repository("public")
        self.on_github("widget-public", False, "public")
        self.put("private/README.md", "Made by GitHub.\n")
        self.put("private/run/notes.md", "Something of the owner's.\n")
        self.repository("private")
        self.on_github("widget-private", True, "private")

    def copy(self, *argv):
        return self.tool("public", "copy_bank.py", "--to", self.at("private"), *argv)

    def first(self):
        code, out, err = self.copy("--replace", "README.md")
        self.assertEqual((code, out["ok"]), (0, True), (out, err))
        self.commit("private", "The copy")
        self.git("private", "push", "-q", "origin", "main")
        return out

    def change(self, folder, rel, entries):
        self.put(folder + "/" + rel, lines(entries))
        commit = self.commit(folder)
        self.git(folder, "push", "-q", "origin", "main")
        return commit

    def refused(self, says, *argv):
        code, out, err = self.copy(*argv)
        self.assertEqual((code, out["ok"]), (1, False), err)
        self.assertIn(says, out["error"])
        self.assertEqual(self.git("private", "status", "--porcelain"), "")

    def test_everything_goes_along_and_the_two_compare_equal(self):
        out = self.first()
        for rel in (
            CLAIMS,
            READINGS,
            QUARANTINED,
            EMPTY,
            "successors.json",
            "FORMAT.md",
            "check.py",
        ):
            self.assertEqual(self.read("private/" + rel), self.read("public/" + rel), rel)
        self.assertEqual(self.read("private/runs/2026-12-20.json"), '{"helpers": 6}\n')
        code, seen, err = self.copy("--compare")
        self.assertEqual((code, seen["differences"]), (0, 0), (seen, err))
        want = {
            "claims": 2,
            "readings": 1,
            "signatures": 1,
            "empty": 1,
            "quarantine": 1,
            "candidates": 0,
            "successors": 1,
            "runs": 1,
            "standings": {"corroborated": 1, "signed": 1},
        }
        self.assertEqual((seen["here"], seen["there"]), (want, want))
        self.assertEqual(seen["copied"], out["commit"])

    def test_the_private_banks_own_text_and_workflow_take_the_public_ones_place(self):
        self.first()
        self.assertEqual(self.read("private/README.md"), "A private bank.\n")
        self.assertEqual(os.listdir(self.at("private/.github/workflows")), ["safety.yml"])

    def test_nothing_else_there_is_touched(self):
        self.put("private/notes.txt", "Mine.\n")
        self.git("private", "checkout", "-q", "-b", "other")
        self.commit("private")
        self.git("private", "checkout", "-q", "main")
        other = self.git("private", "rev-parse", "other")
        self.first()
        self.assertEqual(self.read("private/run/notes.md"), "Something of the owner's.\n")
        changed = self.git("private", "diff", "--name-status", "HEAD~1", "HEAD").split("\n")
        self.assertEqual([x for x in changed if x[0] != "A"], ["M\tREADME.md"])
        self.assertEqual(self.git("private", "rev-parse", "other"), other)
        self.assertEqual(
            self.git("widget-private.git", "for-each-ref", "--format=%(refname)"), "refs/heads/main"
        )  # nothing was pushed

    def test_a_file_in_the_way_is_named_and_stays(self):
        self.refused("in the way there (--replace PATH if it may go): README.md")

    def test_a_target_github_does_not_call_private_is_refused(self):
        self.put("answers/widget-private", "false\n")
        self.refused("widget-private is public", "--replace", "README.md")
        self.put("answers/widget-private", "null\n")
        self.refused("did not say", "--replace", "README.md")
        os.remove(self.at("answers/widget-private"))
        self.refused("did not say", "--replace", "README.md")
        self.git("private", "remote", "set-url", "origin", self.at("widget-private.git"))
        self.refused("no repository on GitHub", "--replace", "README.md")
        self.git("private", "remote", "remove", "origin")
        self.refused("no repository on GitHub", "--replace", "README.md")

    def test_the_second_address_a_clone_pushes_to_is_asked_about_too(self):
        address = "https://github.com/widget-owner/widget-open"
        self.git("private", "remote", "set-url", "--push", "origin", address)
        self.put("answers/widget-open", "false\n")
        self.refused("widget-open is public", "--replace", "README.md")

    def test_the_bank_is_not_copied_onto_itself(self):
        self.put("answers/widget-public", "true\n")  # as it is once it has been hidden
        address = self.git("public", "config", "remote.origin.url")
        self.git(".", "clone", "-q", address, "again")
        code, out, _ = self.tool("public", "copy_bank.py", "--to", self.at("again"))
        self.assertEqual(code, 1)
        self.assertIn("this bank itself", out["error"])

    def test_a_clone_that_is_behind_is_refused(self):
        self.change("public", CLAIMS, [CORROBORATED, SIGNED, claim("w-3")])
        self.git("public", "reset", "-q", "--hard", "HEAD~1")
        self.refused("newest main", "--replace", "README.md")

    def test_a_private_clone_on_another_branch_or_behind_is_refused(self):
        self.git("private", "checkout", "-q", "-b", "other")
        self.put("private/notes.txt", "Mine.\n")
        self.commit("private")
        self.refused("--to is not at the newest main", "--replace", "README.md")

    def test_run_again_it_brings_what_changed_and_keeps_what_was_added_there(self):
        self.first()
        mine = claim("p-1", "A widget kept to itself.")
        self.change("private", CLAIMS, [CORROBORATED, SIGNED, mine])
        self.change("private", READINGS, [reading("w-1", 1), reading("w-1", 2)])
        self.change("public", CLAIMS, [CORROBORATED, dict(SIGNED, statement="New."), claim("w-3")])
        code, seen, _ = self.copy("--compare")
        self.assertEqual((code, seen["differences"]), (1, 2))
        self.assertEqual(seen["missing"], [CLAIMS + " w-3"])
        self.assertEqual(seen["different"], [CLAIMS + " w-2"])
        code, out, err = self.copy()
        self.assertEqual((code, out["differences"]), (0, 0), (out, err))
        self.commit("private")
        got = [json.loads(x) for x in self.read("private/" + CLAIMS).splitlines()]
        self.assertEqual([c["id"] for c in got], ["w-1", "w-2", "p-1", "w-3"])
        self.assertEqual(got[1]["statement"], "New.")
        self.assertEqual(self.read("private/" + READINGS).count("\n"), 2)
        code, seen, _ = self.copy("--compare")
        self.assertEqual((code, seen["differences"], seen["only_there"]), (0, 0, 2))

    def test_run_again_with_nothing_new_it_writes_nothing(self):
        self.first()
        code, out, _ = self.copy()
        self.assertEqual((code, out["written"]), (0, 0))
        self.assertEqual(self.git("private", "status", "--porcelain"), "")

    def test_what_was_taken_out_here_goes_there_too(self):
        self.first()
        os.remove(self.at("public", QUARANTINED))
        self.commit("public")
        self.git("public", "push", "-q", "origin", "main")
        self.assertEqual(len(self.copy("--compare")[1]["taken_out_here"]), 1)
        self.assertEqual(self.copy()[0], 0)
        self.assertFalse(os.path.exists(self.at("private", QUARANTINED)))

    def test_a_claim_both_banks_changed_stops_the_copy(self):
        self.first()
        self.change("private", CLAIMS, [CORROBORATED, dict(SIGNED, statement="Theirs.")])
        self.change("public", CLAIMS, [CORROBORATED, dict(SIGNED, statement="Ours.")])
        self.refused("changed in both banks: %s: w-2" % CLAIMS)

    def test_a_claim_changed_there_alone_is_counted_and_is_no_difference(self):
        self.first()
        self.change("private", CLAIMS, [CORROBORATED, dict(SIGNED, statement="Mended.")])
        code, seen, _ = self.copy("--compare")
        self.assertEqual((code, seen["differences"], seen["changed_there"]), (0, 0, 1))
        self.assertEqual(self.copy()[0], 0)
        self.assertIn("Mended.", self.read("private/" + CLAIMS))

    def test_a_claim_lost_there_is_a_difference_even_after_a_copy(self):
        self.first()
        self.change("private", CLAIMS, [CORROBORATED])
        self.assertEqual(self.copy()[0], 0)
        code, seen, _ = self.copy("--compare")
        self.assertEqual((code, seen["missing"]), (1, [CLAIMS + " w-2"]))

    def test_a_tool_changed_there_is_a_difference_and_stops_the_copy(self):
        self.first()
        self.put("private/check.py", self.read("private/check.py") + "# mine\n")
        self.commit("private")
        self.git("private", "push", "-q", "origin", "main")
        self.assertEqual(self.copy("--compare")[1]["different"], ["check.py"])
        self.refused("its source is here: check.py")

    def test_the_list_of_points_cut_there_stays_and_is_no_difference(self):
        self.first()
        mine = self.read("private/decision_points.txt") + "# cut again\n"
        self.put("private/decision_points.txt", mine)
        self.put("private/proposals/points.jsonl", '{"id": "pp-1"}\n')
        self.commit("private")
        self.git("private", "push", "-q", "origin", "main")
        self.change("public", CLAIMS, [CORROBORATED, SIGNED, claim("w-3")])
        code, out, err = self.copy()
        self.assertEqual((code, out["differences"], out["changed_there"]), (0, 0, 1), (out, err))
        self.assertEqual(self.read("private/decision_points.txt"), mine)
        self.assertEqual(self.read("private/proposals/points.jsonl"), '{"id": "pp-1"}\n')

    def test_a_list_of_points_that_lost_some_there_is_a_difference(self):
        self.first()
        rows = self.read("private/decision_points.txt").splitlines(True)
        at = max(n for n, x in enumerate(rows) if not x.startswith("#") and int(x.split()[1]) > 1)
        lower = rows[:at] + ["%s 1\n" % rows[at].split()[0]] + rows[at + 1 :]
        for name, text in (("emptied", ""), ("cut", "".join(rows[:60])), ("one", "".join(lower))):
            self.put("private/decision_points.txt", text)
            self.commit("private", name)
            out = self.copy("--compare")[1]
            self.assertEqual((out["differences"], out["changed_there"]), (1, 0), name)
            self.assertEqual(out["different"], ["decision_points.txt"], name)

    def test_changes_that_are_not_committed_there_are_not_mixed_in(self):
        self.put("private/README.md", "Half a copy.\n")
        code, out, _ = self.copy("--replace", "README.md")
        self.assertEqual(code, 1)
        self.assertIn("git stash -u", out["error"])
        self.assertEqual(self.read("private/README.md"), "Half a copy.\n")

    def test_a_copy_that_would_not_pass_the_check_is_not_written(self):
        self.first()
        other = claim("w-3", point="RHEUM-01a#1")
        self.change("private", "claims/RHEUM/RHEUM-01a.jsonl", [other])
        self.change("public", CLAIMS, [CORROBORATED, SIGNED, claim("w-3")])
        self.refused("would not pass the check")


if __name__ == "__main__":
    unittest.main()
