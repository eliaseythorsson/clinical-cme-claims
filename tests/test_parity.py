# SPDX-License-Identifier: MIT
"""check.py's rules are a copy of the engine module that is their source of truth,
cme_engine/claims_format.py in eliaseythorsson/clinical-cme; decision_points.txt is cut from its
default blueprint. Set CLINICAL_CME to a checkout of clinical-cme to compare them (the workflow
does); without it, or before the module is in that checkout, these tests are skipped."""

import json
import os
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
