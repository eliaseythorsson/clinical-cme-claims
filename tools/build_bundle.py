# SPDX-License-Identifier: MIT
"""The bank in one file, for a search over all of it (eliaseythorsson/clinical-cme#801, ADR 0045
there). Standard library only, Python 3.8+.

    python3 tools/build_bundle.py --out claims.jsonl.gz [--commit SHA] [--date YYYY-MM-DD]

Gzip, one JSON object a line: the header, `{"kind": "claims_bundle", "v": 1, "commit", "date",
"claims": n, "readings": m, "sha256": of every byte after the header's line}`; the n claims, in the
order of their files, as the bank holds them but for `history` and `comments`; then the m
readings. clinical-cme's `cme_engine/claims_bundle.py` reads it. The same bank gives the same
bytes. A bank with a line the check refuses is not bundled (exit 1, the lines printed): the copy
published before stays. The workflow `bundle` publishes it to the branch `bundle` each time
`main` changes. Prints one JSON line: `claims`, `readings`, `bytes`, `sha256`."""

import argparse
import gzip
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import bank as B  # noqa: E402 -- beside this file

import check  # noqa: E402 -- bank.py put the repository's root on the path

VERSION = 1
LEFT_OUT = ("history", "comments")  # the bank's own: never in a round


def build(root=B.ROOT, commit=None, date=None, points=None):
    """(the bundle's bytes, its header) of the bank under `root`. BankUnclean when the bank does
    not check clean."""
    bank, _, readings = B.read_bank(root, points)
    claims = [
        {k: v for k, v in B.bank_claim(c).items() if k not in LEFT_OUT} for c in bank["claims"]
    ]
    # an edited claim's marks end with its edit; the bundle leaves its history out, so they go too
    edited = {c["id"] for c in bank["claims"] if c.get("history")}
    read = [
        {k: v for k, v in r.items() if k != check.CLAIM_READING_MARK or r["claim"] not in edited}
        for sub in sorted(readings)
        for r in readings[sub]
    ]
    lines = [check.claim_line(c) for c in claims] + [check.claim_reading_line(r) for r in read]
    body = "".join(line + "\n" for line in lines).encode("utf-8")
    header = {
        "kind": "claims_bundle",
        "v": VERSION,
        "commit": commit,
        "date": date,
        "claims": len(claims),
        "readings": len(read),
        "sha256": hashlib.sha256(body).hexdigest(),
    }
    head = json.dumps(header).encode("utf-8") + b"\n"
    return gzip.compress(head + body, 9, mtime=0), header


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--root", default=B.ROOT, help="the bank's checkout (default: this one)")
    ap.add_argument("--out", required=True, help="where to write the bundle")
    ap.add_argument("--commit", help="the bank's commit it is built from")
    ap.add_argument("--date", help="that commit's date, YYYY-MM-DD")
    args = ap.parse_args(argv)
    try:
        data, header = build(args.root, args.commit, args.date)
    except B.BankUnclean as e:
        print(json.dumps({"ok": False, "error": str(e), "problems": e.problems}))
        return 1
    with open(args.out, "wb") as fh:
        fh.write(data)
    out = {k: header[k] for k in ("claims", "readings", "sha256")}
    print(json.dumps(dict(out, ok=True, bytes=len(data))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
