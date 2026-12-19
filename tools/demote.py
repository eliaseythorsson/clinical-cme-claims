#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""The weekly demote (eliaseythorsson/clinical-cme#426, ADR 0033). Standard library only, Python
3.8+.

    python3 tools/demote.py

Reads every claims and readings file, counts the readings on their claims (a reading dated on or
before a claim's `signed` date counts as before the signature), and runs `claims_reduce`
`demote`: a signed claim that at least three later rounds read differently since its latest
signature, more of them than agree, becomes contested (keeping `signed`: demoted, back on the
signing page). Writes the claims files it changed, runs check.py's check over the bank and prints
a summary. Exit 0 when the bank checks clean (nothing demoted included), 1 when it does not: after
the change, or before it, when a line of the bank is refused as it is read (bank.read_bank,
clinical-cme#690): then nothing is demoted and nothing written, since a file rewritten from the
lines that pass would lose the refused one. The demote sets no line aside: the inbox merge does
(tools/quarantine.py), and the next demote reads the bank without it."""

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import bank as B  # noqa: E402 -- tools/bank.py, beside this file
from bank import check  # noqa: E402


def demote(root=B.ROOT, points=None):
    points = check.load_points() if points is None else points
    bank, order, _ = B.read_bank(root, points)
    bank = check.claims_reduce(bank, {"type": "demote"}, points=points)
    hit = list(bank["changed"])
    subs = {check.claim_subtopic(str(B.find(bank, cid)["point"])) for cid in hit}
    written = B.write_bank(bank, order, subs, root=root)
    folders = [os.path.join(root, f) for f in (check.BANK_FOLDER, check.BANK_READINGS_FOLDER)]
    problems, _ = check.check([f for f in folders if os.path.isdir(f)], points=points, root=root)
    return {"demoted": hit, "written": written, "problems": problems, "log": bank["log"][0]["text"]}


def main(argv=None):
    parser = argparse.ArgumentParser(description="The weekly demote of signed claims.")
    # the rule reads no date (clinical-cme#691); still taken, for a task that passes one
    parser.add_argument("--date", help=argparse.SUPPRESS)
    parser.add_argument("--root", default=B.ROOT, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        out = demote(root=args.root)
    except B.BankUnclean as e:  # nothing was written
        out = {"demoted": [], "written": [], "problems": e.problems, "log": str(e)}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 1 if out["problems"] else 0


if __name__ == "__main__":
    sys.exit(main())
