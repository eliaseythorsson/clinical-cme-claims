# SPDX-License-Identifier: MIT
"""check.py's rules are a copy of the engine module that is their source of truth,
cme_engine/claims_format.py in eliaseythorsson/clinical-cme; decision_points.txt is cut from its
default blueprint. Set CLINICAL_CME to a checkout of clinical-cme to compare them (the workflow
does); without it, or before the module is in that checkout, these tests are skipped."""

import json
import os
import subprocess
import sys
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
