#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""The weekly demote (eliaseythorsson/clinical-cme#426, ADR 0033). Standard library only, Python
3.8+.

    python3 tools/demote.py [--date YYYY-MM-DD]

Reads every claims and readings file, counts the readings on their claims (a reading dated on or
before a claim's `signed` date counts as before the signature), and runs `claims_reduce`
`demote`: a signed claim that at least three later rounds read differently since its latest
signature, more of them than agree, becomes contested (keeping `signed`: demoted, back on the
signing page). Writes the claims files it changed, runs check.py's check over the bank and prints
a summary. Exit 0 when the bank checks clean (nothing demoted included), 1 when it does not."""

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import bank as B  # noqa: E402 -- tools/bank.py, beside this file
from bank import check  # noqa: E402


def demote(root=B.ROOT, points=None, date=None):
    points = check.load_points() if points is None else points
    bank, order, _ = B.read_bank(root, points)
    action = {"type": "demote"}
    if date:
        action["date"] = date
    bank = check.claims_reduce(bank, action, points=points)
    hit = list(bank["changed"])
    subs = {check.claim_subtopic(str(B.find(bank, cid)["point"])) for cid in hit}
    written = B.write_bank(bank, order, subs, root=root)
    folders = [os.path.join(root, f) for f in (check.BANK_FOLDER, check.BANK_READINGS_FOLDER)]
    problems, _ = check.check([f for f in folders if os.path.isdir(f)], points=points, root=root)
    return {"demoted": hit, "written": written, "problems": problems, "log": bank["log"][0]["text"]}


def main(argv=None):
    parser = argparse.ArgumentParser(description="The weekly demote of signed claims.")
    parser.add_argument("--date", help="the job's date, YYYY-MM-DD")
    parser.add_argument("--root", default=B.ROOT, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    out = demote(root=args.root, date=args.date)
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return 1 if out["problems"] else 0


if __name__ == "__main__":
    sys.exit(main())
