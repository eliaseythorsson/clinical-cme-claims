# SPDX-License-Identifier: MIT
"""check.py's rules are a copy of the engine module that is their source of truth,
cme_engine/claims_format.py in eliaseythorsson/clinical-cme; decision_points.txt is cut from its
default blueprint, subjects.txt from its subject list. Set CLINICAL_CME to a checkout of
clinical-cme to compare them (the workflow does); without it, or before the module is in that
checkout, these tests are skipped."""

import glob
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import check  # noqa: E402 -- check.py sits at the repository's root, above tests/

CHECKOUT = os.environ.get("CLINICAL_CME", "")
SKILL = os.path.join(CHECKOUT, "plugins", "clinical-cme", "skills", "clinical-cme")
MODULE = os.path.join(SKILL, "scripts", "cme_engine", "claims_format.py")
BEGIN = "# ==== COPY from clinical-cme cme_engine/claims_format.py: begin ====\n"
END = "# ==== COPY from clinical-cme cme_engine/claims_format.py: end ===="
FIRST = "# ---------------------------------------------------------------- a claim's fields"
AFTER = "# ---------------------------------------------------------------- what a round may do"


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


@unittest.skipUnless(CHECKOUT and os.path.exists(MODULE), "CLINICAL_CME has no claims_format.py")
class Parity(unittest.TestCase):
    def test_the_copied_rules_are_the_engine_modules_word_for_word(self):
        engine = read(MODULE)
        source = engine[engine.index(FIRST) : engine.index(AFTER)].rstrip() + "\n"
        mine = read(os.path.join(ROOT, "check.py"))
        copied = mine[mine.index(BEGIN) + len(BEGIN) : mine.index(END)].rstrip() + "\n"
        self.assertEqual(
            copied, source, "paste the engine's sections into check.py between the COPY lines"
        )

    def test_the_decision_points_are_the_default_blueprints(self):
        blueprint = json.loads(read(os.path.join(SKILL, "templates", "blueprint.json")))
        self.assertEqual(
            check.load_points(),
            check.bank_points(blueprint),
            "refresh decision_points.txt: python3 check.py --cut-points ... --commit ...",
        )


SUBJECTS = sorted(glob.glob(os.path.join(SKILL, "templates", "subjects*.json")))
BUNDLE = os.path.join(SKILL, "scripts", "cme_engine", "claims_bundle.py")


@unittest.skipUnless(CHECKOUT and SUBJECTS, "CLINICAL_CME has no subject list yet")
class SubjectsParity(unittest.TestCase):
    def test_the_labels_are_the_subject_lists(self):
        labels = {x for path in SUBJECTS for x in json.loads(read(path))["subjects"]}
        self.assertEqual(
            check.load_subjects(),
            labels,
            "refresh subjects.txt: python3 check.py --cut-subjects ... --commit ...",
        )


@unittest.skipUnless(CHECKOUT and os.path.exists(BUNDLE), "CLINICAL_CME reads no bundle yet")
class BundleParity(unittest.TestCase):
    """The bundle tools/build_bundle.py writes is the one the engine's reader takes (#801)."""

    def test_the_engine_reads_the_banks_own_bundle(self):
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        import build_bundle

        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "claims.jsonl.gz")
            data, header = build_bundle.build(commit="0" * 40, date="2026-12-23")
            with open(path, "wb") as fh:
                fh.write(data)
            code = (
                "import json, sys\n"
                "sys.path.insert(0, sys.argv[1])\n"
                "from cme_engine.claims_bundle import read_claims_bundle\n"
                "head, claims, readings = read_claims_bundle(sys.argv[2])\n"
                "print(json.dumps([head, len(claims), len(readings)]))\n"
            )
            run = subprocess.run(
                [sys.executable, "-c", code, os.path.join(SKILL, "scripts"), path],
                capture_output=True,
                text=True,
            )
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads(run.stdout), [header, header["claims"], header["readings"]])


EDITIONS = os.path.join(CHECKOUT, "passage_editions.py")
EDITIONS_BEGIN = "# ==== COPY to clinical-cme-claims tools/audit.py: begin ====\n"
EDITIONS_END = "# ==== COPY to clinical-cme-claims tools/audit.py: end ===="
AUDIT_BEGIN = "# ==== COPY from clinical-cme passage_editions.py: begin ====\n"
AUDIT_END = "# ==== COPY from clinical-cme passage_editions.py: end ===="


def _section(path, begin, end):
    text = read(path)
    return text[text.index(begin) + len(begin) : text.index(end)].rstrip() + "\n"


@unittest.skipUnless(
    CHECKOUT and os.path.exists(EDITIONS) and EDITIONS_BEGIN in read(EDITIONS),
    "CLINICAL_CME's passage_editions.py holds no readers to copy yet",
)
class SuccessorsParity(unittest.TestCase):
    """The readers of the successors on record (clinical-cme#569): `lapse` and the passage pass
    read successors.json and guideline_checks.json by one text, so the pass never follows an
    edition the lapse of the same run did not apply."""

    def test_the_lapses_readers_are_the_passage_passs_word_for_word(self):
        self.assertEqual(
            _section(os.path.join(ROOT, "tools", "audit.py"), AUDIT_BEGIN, AUDIT_END),
            _section(EDITIONS, EDITIONS_BEGIN, EDITIONS_END),
            "paste passage_editions.py's section into tools/audit.py between the COPY lines",
        )


PREPARED = os.path.join(SKILL, "scripts", "cme_engine", "prepared.py")


def _engine_sums():
    return CHECKOUT and os.path.exists(PREPARED) and "def submission_checksum(" in read(PREPARED)


@unittest.skipUnless(_engine_sums(), "CLINICAL_CME's engine writes no submission checksum yet")
class ChecksumParity(unittest.TestCase):
    """A submission's checksum (clinical-cme#498) is computed twice, by the engine that writes it
    and by tools/bank.py that verifies it: the two must give one answer for any document."""

    DOCS = [
        {"round": "ab" * 8, "created": "2026-12-16T08:00:00Z", "claims": [], "readings": []},
        {
            "round": None,
            "created": "2026-12-16T08:00:00Z",
            "engine": "9.1.0",
            "claims": [
                {"id": "rnd-1", "statement": 'Widgets: \u00b5m, \u2265 3, \U0001f527 "tuned"\n.'},
                {"tier": 2, "source": {"year": 2025, "title": "W\u00efdget"}, "z": [1, 2.5, None]},
            ],
            "readings": [{"claim": "lib-1-1", "verdict": "disagree", "says": "tab\there"}],
            "checksum": "sha256:" + "0" * 64,
        },
        {"engine": "8.14.0"},
        {  # a close's document: findings and disputed are summed when held (clinical-cme#713)
            "round": "cd" * 8,
            "created": "2026-12-21T08:40:00Z",
            "claims": [],
            "readings": [],
            "findings": [{"id": "exm-0123456789abcdef", "statement": "W\u00efdgets hum."}],
            "disputed": [{"claim": "lib-1-1", "outcome": "learner_right"}],
            "engine": "8.17.0",
        },
        {"round": None, "created": "2026-12-21T08:40:00Z", "findings": None},
    ]

    def test_the_engine_and_the_bank_compute_the_same_checksum(self):
        sys.path.insert(0, os.path.join(ROOT, "tools"))
        import bank

        code = (
            "import json, sys\n"
            "sys.path.insert(0, sys.argv[1])\n"
            "from cme_engine.prepared import submission_checksum\n"
            "print(json.dumps([submission_checksum(d) for d in json.load(sys.stdin)]))\n"
        )
        run = subprocess.run(
            [sys.executable, "-c", code, os.path.join(SKILL, "scripts")],
            input=json.dumps(self.DOCS),
            capture_output=True,
            text=True,
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(json.loads(run.stdout), [bank.submission_checksum(d) for d in self.DOCS])
