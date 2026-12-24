# SPDX-License-Identifier: MIT
"""The checks a session runs before it pushes (clinical-cme#835): tools/bank_push.py and
tools/merge_lines.py on a made-up bank with a made-up GitHub, and the private bank's workflow."""

import json
import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from made_up_bank import (  # noqa: E402 -- beside this file
    CLAIMS,
    READINGS,
    ROOT,
    MadeUpBank,
    claim,
    lines,
    reading,
)

PASSES = "import unittest\n\n\nclass T(unittest.TestCase):\n    def test_a(self):\n        pass\n"


class Push(MadeUpBank):
    def setUp(self):
        MadeUpBank.setUp(self)
        self.tools_of("one")
        self.put("one/" + CLAIMS, lines([claim("w-1"), claim("w-2")]))
        self.put("one/" + READINGS, "")
        self.repository("one")
        self.on_github("widget-bank", True, "one")
        self.git(".", "clone", "-q", self.git("one", "remote", "get-url", "origin"), "two")
        self.git("one", "checkout", "-q", "-b", "work-one")
        self.git("two", "checkout", "-q", "-b", "work-two")

    def tools_of(self, folder):
        os.makedirs(self.at(folder))
        self.tools(folder, "bank_push.py", "merge_lines.py", "repo.py")
        self.put(folder + "/tests/__init__.py", "")
        self.put(folder + "/tests/test_widgets.py", PASSES)
        self.put(folder + "/tests/test_parity.py", PASSES)

    def push(self, folder, *argv, **env):
        return self.tool(folder, "bank_push.py", "--cme", self.at("cme"), *argv, **env)

    def there(self, ref="main"):
        return self.git("widget-bank.git", "rev-parse", ref)

    def claims_there(self, rel=CLAIMS):
        text = self.git("widget-bank.git", "show", "main:" + rel)
        return [json.loads(x) for x in text.split("\n") if x]

    def add(self, folder, *more, **kw):
        rel = kw.get("rel", CLAIMS)
        self.put(folder + "/" + rel, self.read(folder + "/" + rel) + lines(more))
        return self.commit(folder)

    def test_a_change_is_checked_recorded_and_made_main(self):
        mine = self.add("one", claim("w-3"))
        code, out, err = self.push("one", "--main")
        self.assertEqual((code, out["ok"], out["pushed"]), (0, True, "main"), err)
        self.assertEqual(self.there(), out["record"])
        said = self.git("widget-bank.git", "log", "-1", "--format=%B", "main")
        record = json.loads(re.search(r"^Bank-checked: (.*)$", said, re.M).group(1))
        self.assertEqual(record["commit"], mine)
        self.assertEqual(record["ran"], ["check", "lint", "parity", "tests"])
        self.assertEqual(record["clinical_cme"], self.git("cme", "rev-parse", "HEAD"))
        # what lies on main is what was checked: the record sits on that commit and changes no file
        self.assertEqual(self.git("widget-bank.git", "rev-parse", "main^"), mine)
        self.assertEqual(self.there("main^{tree}"), record["tree"])
        self.assertEqual(self.git("one", "rev-parse", "HEAD"), out["record"])

    def test_without_main_only_the_branch_is_pushed(self):
        before = self.there()
        self.add("one", claim("w-3"))
        code, out, err = self.push("one")
        self.assertEqual((code, out["pushed"]), (0, "work-one"), err)
        self.assertEqual((self.there(), self.there("work-one")), (before, out["record"]))

    def test_nothing_is_pushed_when_a_check_fails(self):
        before = self.there()
        self.add("one", claim("w-3"))
        for name, env in (
            ("lint", {"RUFF_EXIT": "1"}),
            ("parity", {"PYTEST_SAYS": "3 passed, 1 skipped"}),
        ):
            code, out, err = self.push("one", "--main", **env)
            self.assertEqual((code, out["pushed"]), (1, None))
            self.assertIn("failed: %s;" % name, out["error"])
            self.assertIn(name + " failed", err)
        self.put("one/tests/test_widgets.py", PASSES.replace("pass\n", "self.fail()\n"))
        self.commit("one")
        self.assertIn("failed: tests;", self.push("one", "--main")[1]["error"])
        self.put("one/tests/test_widgets.py", PASSES)
        self.add("one", claim("w-1", "The same id again."))
        self.assertIn("failed: check;", self.push("one", "--main")[1]["error"])
        self.assertEqual(self.there(), before)

    def test_a_parity_test_that_was_skipped_is_no_parity(self):
        self.add("one", claim("w-3"))
        skipped = PASSES.replace("    def", "    @unittest.skip('no engine')\n    def")
        self.put("one/tests/test_parity.py", skipped)
        self.commit("one")
        self.assertIn("failed: parity;", self.push("one", "--main")[1]["error"])

    def test_what_is_not_committed_is_not_pushed(self):
        self.put("one/" + CLAIMS, lines([claim("w-9")]))
        code, out, _ = self.push("one", "--main")
        self.assertEqual(code, 1)
        self.assertIn("not committed", out["error"])

    def test_on_main_the_word_main_is_needed(self):
        self.git("one", "checkout", "-q", "main")
        code, out, _ = self.push("one")
        self.assertEqual(code, 1)
        self.assertIn("name --main", out["error"])

    def test_check_pushes_nothing_and_needs_no_branch(self):
        self.git("one", "checkout", "-q", "main")
        self.add("one", claim("w-3"))
        before = self.there()
        code, out, err = self.push("one", "--check")
        self.assertEqual((code, out["pushed"], self.there()), (0, None, before), err)

    def test_two_sessions_that_write_one_file_at_once_both_keep_their_work(self):
        self.add("one", claim("w-3"))
        self.add("one", reading("w-1", 1, "disagree", says="Four."), rel=READINGS)
        self.put(
            "one/" + CLAIMS,
            lines([claim("w-1", standing="contested"), claim("w-2"), claim("w-3")]),
        )
        self.commit("one")
        self.add("two", claim("w-4"))
        self.assertEqual(self.push("one", "--main")[0], 0)
        code, out, err = self.push("two", "--main")
        self.assertEqual(code, 0, (out, err))
        self.assertEqual(
            [(c["id"], c["standing"]) for c in self.claims_there()],
            [("w-1", "contested"), ("w-2", "checked"), ("w-4", "checked"), ("w-3", "checked")],
        )
        self.assertEqual([r["claim"] for r in self.claims_there(READINGS)], ["w-1"])

    def test_somebody_who_pushes_during_the_checks_is_not_overwritten(self):
        # the other session's push lands while this one's own checks run: here, from its tests
        self.add("two", claim("w-4"))
        late = "import os, subprocess\n" + PASSES.replace(
            "        pass\n",
            "        if not os.path.exists(%r):\n"
            "            open(%r, 'w').close()\n"
            "            subprocess.run(['git', '-C', %r, 'push', '-q', 'origin', 'work-two:main'],"
            " check=True)\n" % (self.at("done"), self.at("done"), self.at("two")),
        )
        self.put("one/tests/test_late.py", late)
        self.add("one", claim("w-3"))
        code, out, err = self.push("one", "--main")
        self.assertEqual((code, out.get("tries")), (0, 2), (out, err))
        self.assertEqual({c["id"] for c in self.claims_there()}, {"w-1", "w-2", "w-3", "w-4"})

    def test_a_claim_both_changed_stops_the_second_and_loses_neither(self):
        for who, text in (("one", "A widget has 4 teeth."), ("two", "A widget has 5 teeth.")):
            self.put(who + "/" + CLAIMS, lines([claim("w-1", text), claim("w-2")]))
            self.commit(who)
        self.assertEqual(self.push("one", "--main")[0], 0)
        first, mine = self.there(), self.git("two", "rev-parse", "HEAD")
        code, out, _ = self.push("two", "--main")
        self.assertEqual((code, out["pushed"]), (1, None))
        self.assertIn("changed on both sides: w-1", out["error"])
        self.assertEqual((self.there(), self.git("two", "rev-parse", "HEAD")), (first, mine))
        self.assertEqual(self.git("two", "status", "--porcelain"), "")

    def test_a_pushed_branch_that_meets_a_conflict_goes_on_from_what_was_pushed(self):
        # as the weekly task does it (tools/signatures_prompt.md's task, clinical-cme#843): a first
        # step was pushed; the second meets a claim that a round changed on main meanwhile
        self.add("one", claim("w-3"))
        self.assertEqual(self.push("one")[0], 0)
        last = self.git("one", "rev-parse", "HEAD")
        third = claim("w-3")
        self.put("one/" + CLAIMS, lines([claim("w-1", "Mine."), claim("w-2"), third]))
        self.commit("one")
        self.put("two/" + CLAIMS, lines([claim("w-1", "A round's."), claim("w-2")]))
        self.commit("two")
        self.assertEqual(self.push("two", "--main")[0], 0)
        self.assertIn("both sides: w-1", self.push("one")[1]["error"])
        self.git("one", "reset", "-q", "--hard", last)
        self.assertEqual(self.push("one")[0], 0)  # main comes in
        self.put("one/" + CLAIMS, lines([claim("w-1", "Mine, again."), claim("w-2"), third]))
        self.commit("one")
        code, out, err = self.push("one", "--main")
        self.assertEqual(code, 0, (out, err))
        got = {c["id"]: c["statement"] for c in self.claims_there()}
        self.assertEqual((got["w-1"], len(got)), ("Mine, again.", 3))

    def test_two_changes_that_each_pass_but_not_together_are_not_pushed(self):
        # one id, filed by each session in another file: no line conflicts, the whole bank does
        self.add("one", claim("w-3"))
        self.put("two/claims/RHEUM/RHEUM-01a.jsonl", lines([claim("w-3", point="RHEUM-01a#1")]))
        self.commit("two")
        self.assertEqual(self.push("one", "--main")[0], 0)
        first = self.there()
        code, out, _ = self.push("two", "--main")
        self.assertEqual(code, 1)
        self.assertIn("failed: check;", out["error"])
        self.assertEqual(self.there(), first)

    def test_a_branch_that_holds_somebody_elses_commits_is_left_alone(self):
        self.add("two", claim("w-4"))
        self.git("two", "push", "-q", "origin", "work-two:work-one")
        theirs = self.there("work-one")
        self.add("one", claim("w-3"))
        code, out, _ = self.push("one")
        self.assertEqual(code, 1)
        self.assertIn("not here", out["error"])
        self.assertEqual(self.there("work-one"), theirs)

    def test_a_copied_bank_is_pushed_only_where_github_says_it_is_private(self):
        self.put("one/COPIED_FROM.json", "{}\n")
        self.commit("one")
        before = self.there()
        self.put("answers/widget-bank", "false\n")
        code, out, _ = self.push("one", "--main")
        self.assertEqual(code, 1)
        self.assertIn("is public", out["error"])
        os.remove(self.at("answers/widget-bank"))  # gh fails: no answer
        self.assertIn("did not say", self.push("one", "--main")[1]["error"])
        self.git("one", "remote", "set-url", "--push", "origin", self.at("widget-bank.git"))
        self.put("answers/widget-bank", "true\n")
        self.assertIn("no repository on GitHub", self.push("one", "--main")[1]["error"])
        self.assertEqual(self.there(), before)
        self.git("one", "config", "--unset", "remote.origin.pushurl")
        self.assertEqual(self.push("one", "--main")[0], 0)

    def test_an_address_git_turns_into_another_is_the_one_asked_about(self):
        self.put("one/COPIED_FROM.json", "{}\n")
        self.commit("one")
        with open(self.at("gitconfig"), "a", encoding="utf-8") as fh:
            fh.write('[url "git@github.com:widget-owner/widget-open"]\n')
            fh.write("pushInsteadOf = git@github.com:widget-owner/widget-bank\n")
        self.put("answers/widget-open", "false\n")
        code, out, _ = self.push("one", "--main")
        self.assertEqual(code, 1)
        self.assertIn("widget-open is public", out["error"])

    def test_a_push_that_landed_though_the_connection_broke_counts_as_pushed(self):
        self.add("one", claim("w-3"))
        code, out, err = self.push("one", "--main", SSH_LOST="took")
        self.assertEqual((code, out.get("record")), (0, self.there()), (out, err))

    def test_when_github_is_gone_after_the_push_the_next_run_goes_on(self):
        self.add("one", claim("w-3"))
        code, out, _ = self.push("one", SSH_LOST="all")
        self.assertEqual(code, 1)
        self.assertIn("run this again", out["error"])
        self.assertEqual(self.there("work-one"), self.git("one", "rev-parse", "HEAD"))
        os.remove(self.at("lost"))
        self.assertEqual(self.push("one")[0], 0)

    def test_files_that_change_during_the_checks_are_not_pushed(self):
        before = self.there()
        writes = PASSES.replace("pass\n", "open(%r, 'w').close()\n" % self.at("one/new.txt"))
        self.put("one/tests/test_writes.py", writes)
        self.commit("one")
        code, out, _ = self.push("one", "--main")
        self.assertEqual(code, 1)
        self.assertIn("changed while they were checked", out["error"])
        self.assertEqual(self.there(), before)


class Merge(unittest.TestCase):
    def merge(self, base, ours, theirs, path=CLAIMS):
        import merge_lines

        got, clash = merge_lines.merge(
            *[lines(x).encode() if x is not None else None for x in (base, ours, theirs)], path
        )
        return ([json.loads(x) for x in got.split(b"\n") if x] if got else got), clash

    def setUp(self):
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        self.addCleanup(sys.path.remove, os.path.join(ROOT, "tools"))

    def test_each_sides_own_changes_are_taken(self):
        a, b, c = claim("a"), claim("b"), claim("c")
        a2, d, e = claim("a", "A widget turns."), claim("d"), claim("e")
        self.assertEqual(self.merge([a, b, c], [a2, b, c, d], [a, c, e]), ([a2, c, d, e], []))

    def test_the_same_change_on_both_sides_is_one(self):
        a, b = claim("a"), claim("b")
        self.assertEqual(self.merge([a], [a, b], [a, b, claim("c")])[0], [a, b, claim("c")])

    def test_taken_out_by_one_and_changed_by_the_other_is_a_conflict(self):
        got, clash = self.merge(
            [claim("a"), claim("b")], [claim("b")], [claim("a", "New."), claim("b")]
        )
        self.assertEqual((got, clash), (None, [("a", 1)]))

    def test_readings_are_known_by_claim_and_round(self):
        one, two, three = reading("a", 1), reading("a", 2), reading("b", 1)
        self.assertEqual(
            self.merge([one], [one, two], [one, three], READINGS)[0], [one, two, three]
        )

    def test_lines_that_are_alike_or_no_json_are_all_kept(self):
        import merge_lines

        base = b'{"broken\n{"broken\n'
        path = "quarantine/" + CLAIMS
        got, clash = merge_lines.merge(base, base + b"mine\n", base + b"yours\n", path)
        self.assertEqual((got, clash), (base + b"mine\nyours\n", []))
        got, clash = merge_lines.merge(base, base + b"mine\n", base + b"yours\n", CLAIMS)
        self.assertEqual((got, clash), (base + b"mine\nyours\n", []))


class Workflow(unittest.TestCase):
    def test_no_workflow_of_the_private_bank_starts_on_a_change(self):
        folder = os.path.join(ROOT, "private_bank", "workflows")
        self.assertEqual(os.listdir(folder), ["safety.yml"])
        with open(os.path.join(folder, "safety.yml"), encoding="utf-8") as fh:
            text = re.sub(r"(?m)^\s*#.*\n", "", fh.read())
        starts = re.search(r"(?ms)^on:\n(.*?)^\S", text).group(1)
        self.assertEqual(re.findall(r"(?m)^  (\w+):", starts), ["schedule"])
        self.assertEqual(len(re.findall(r"cron:", starts)), 1)
        self.assertEqual(len(re.findall(r"(?m)^  \w+:\n    runs-on", text)), 1)  # one job
        self.assertIn("timeout-minutes: 5\n", text)


if __name__ == "__main__":
    unittest.main()
