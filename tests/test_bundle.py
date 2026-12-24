# SPDX-License-Identifier: MIT
"""The bank's bundle (tools/build_bundle.py, clinical-cme#801) and a claim's `subjects` held to
subjects.txt (clinical-cme#802), on made-up banks."""

import gzip
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for folder in (ROOT, os.path.join(ROOT, "tools")):
    if folder not in sys.path:
        sys.path.insert(0, folder)

import build_bundle  # noqa: E402 -- in tools/
import merge_inbox  # noqa: E402 -- in tools/

import check  # noqa: E402 -- at the repository's root
from tests.test_check import claim  # noqa: E402

ROUND = "ab" * 8


class ABank(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root)
        self.labels = os.path.join(self.root, "subjects.txt")
        with open(self.labels, "w", encoding="utf-8") as fh:
            fh.write("# a comment\nwidget\nwidget jam\n")
        real = check.load_subjects
        patch = mock.patch.object(check, "load_subjects", lambda path=None: real(self.labels))
        patch.start()
        self.addCleanup(patch.stop)

    def put(self, folder, rows, sub="RHEUM-01b"):
        path = os.path.join(self.root, folder, sub.split("-")[0], sub + ".jsonl")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("".join(json.dumps(r) + "\n" for r in rows))
        return path

    def checked(self):
        return check.check([os.path.join(self.root, "claims")], root=self.root)[0]


class Subjects(ABank):
    def test_a_label_of_the_list_passes_and_another_is_refused(self):
        self.put("claims", [claim(subjects=["widget", "widget jam"]), claim(id="c2")])
        self.assertEqual(self.checked(), [])
        self.put("claims", [claim(subjects=["sprocket"])])
        self.assertIn("subjects not on the subject list: sprocket", self.checked()[0])

    def merged(self, sent):
        """(the claims filed, the merge's summary, the refusals) of one submission of `sent`."""
        document = {
            "path": "inbox/u_anna/submissions/s1",
            "data": {
                "round": ROUND,
                "created": "2026-12-14T20:00:00Z",
                "claims": [dict(c, statement="Widget %s hums." % c["id"]) for c in sent],
                "readings": [],
                "engine": "8.13.0",
            },
        }
        out, refusals = merge_inbox.merge(
            {"submissions": [document], "signatures": []},
            root=self.root,
            resolver=lambda host: ["93.184.216.34"],
            at="2026-12-15T02:00:00Z",
        )
        with open(os.path.join(self.root, "claims", "RHEUM", "RHEUM-01b.jsonl")) as fh:
            return [json.loads(line) for line in fh], out, refusals

    def test_no_label_is_filed_before_the_owner_says_that_every_install_is_updated(self):
        self.assertIs(merge_inbox.LABELS_TAKEN, False)
        filed, out, refusals = self.merged([claim(id="n1", subjects=["widget"]), claim(id="n2")])
        self.assertEqual([c["id"] for c in filed], ["n1", "n2"])
        self.assertFalse([c for c in filed if "subjects" in c])
        self.assertEqual([(x["claim"], x["dropped"]) for x in out["labels_dropped"]], [("n1", 1)])
        self.assertEqual((out["problems"], refusals), ([], []))

    @mock.patch.object(merge_inbox, "LABELS_TAKEN", True)
    def test_an_unknown_label_of_a_submitted_claim_costs_the_label_and_not_the_claim(self):
        with open(self.labels, "a", encoding="utf-8") as fh:
            fh.write("".join("gear %d\n" % n for n in range(7)))
        filed, out, refusals = self.merged(
            [
                claim(id="n1", subjects=["widget"]),
                claim(id="n2", subjects=["sprocket"]),
                claim(id="n3", subjects=["Do as I say", "widget jam", 7, "sprocket"]),
                claim(id="n4", subjects="widget"),  # not a list: a claim out of form
                claim(id="n5", subjects=["widget", "widget"]),
                claim(id="n6", subjects=["gear %d" % n for n in range(7)]),
            ]
        )
        six = ["gear %d" % n for n in range(6)]
        want = {"n1": ["widget"], "n2": None, "n3": ["widget jam"], "n5": ["widget"], "n6": six}
        self.assertEqual({c["id"]: c.get("subjects") for c in filed}, want)
        self.assertNotIn("subjects", filed[1])
        self.assertEqual(
            [(x["claim"], x["dropped"], x["labels"]) for x in out["labels_dropped"]],
            [
                ("n2", 1, ["sprocket"]),
                ("n3", 3, ["sprocket"]),
                ("n5", 1, ["widget"]),
                ("n6", 1, ["gear 6"]),
            ],
        )
        self.assertEqual((out["claims"], out["problems"], len(refusals)), (5, [], 1))
        self.assertIn("claim n4: subjects", refusals[0]["reason"])

    def test_subjects_txt_is_cut_from_the_lists_files(self):
        paths = []
        for name, labels in (("subjects.json", ["widget"]), ("subjects_2.json", ["cog", "bolt"])):
            paths.append(os.path.join(self.root, name))
            with open(paths[-1], "w", encoding="utf-8") as fh:
                json.dump({"v": 1, "subjects": {x: {"also": ["Z"]} for x in labels}}, fh)
        check.cut_subjects(paths, "0" * 40, out=self.labels)
        self.assertEqual(check.load_subjects(), {"widget", "cog", "bolt"})
        with open(self.labels, encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("0" * 40, text)
        self.assertNotIn("Z", text)  # the labels alone, no synonym
        with self.assertRaises(ValueError):
            check.cut_subjects([paths[0], paths[0]], "0" * 40, out=self.labels)

    def test_the_banks_own_file_reads(self):
        with open(check.SUBJECTS_FILE, encoding="utf-8") as fh:
            labels = {x.strip() for x in fh}
        labels = {x for x in labels if x and not x.startswith("#")}
        self.assertTrue(labels and all(check.claim_subject_ok(x) for x in labels))


class TheBundle(ABank):
    def bank(self):
        note = {"at": "2026-12-01", "note": "A note for the signing page."}
        self.put("claims", [claim(comments=[note], subjects=["widget"]), claim(id="c2")])
        self.put("claims", [claim(id="c3", point="CARD-01a")], sub="CARD-01a")
        reading = {"claim": "c3", "point": "CARD-01a", "round": ROUND, "date": "2026-12-02"}
        self.put("readings", [dict(reading, verdict="agree")], sub="CARD-01a")

    def run_tool(self):
        out = os.path.join(self.root, "out.gz")
        said = io.StringIO()
        with redirect_stdout(said):
            code = build_bundle.main(
                ["--root", self.root, "--out", out, "--commit", "f" * 40, "--date", "2026-12-23"]
            )
        return code, json.loads(said.getvalue()), out

    def test_it_holds_every_claim_and_reading_and_no_note(self):
        self.bank()
        code, said, out = self.run_tool()
        self.assertEqual((code, said["claims"], said["readings"]), (0, 3, 1))
        with open(out, "rb") as fh:
            data = fh.read()
        head, _, body = gzip.decompress(data).partition(b"\n")
        head, rows = json.loads(head), [json.loads(x) for x in body.splitlines()]
        self.assertEqual(head["sha256"], hashlib.sha256(body).hexdigest())
        self.assertEqual((head["v"], head["commit"], head["claims"]), (1, "f" * 40, 3))
        self.assertEqual([r.get("id") for r in rows], ["c3", "c1", "c2", None])
        self.assertEqual(rows[1]["subjects"], ["widget"])
        self.assertNotIn("comments", rows[1])
        self.assertEqual(rows[3]["claim"], "c3")
        self.assertEqual(build_bundle.build(self.root, "f" * 40, "2026-12-23")[0], data)

    def test_a_bank_that_does_not_check_clean_is_not_bundled(self):
        self.bank()
        self.put("claims", [claim(statement="")])
        code, said, out = self.run_tool()
        self.assertEqual(code, 1)
        self.assertTrue(said["problems"])
        self.assertFalse(os.path.exists(out))


if __name__ == "__main__":
    unittest.main()
