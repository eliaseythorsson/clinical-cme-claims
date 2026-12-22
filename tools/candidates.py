#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""The candidates: what a round's close sends that waits for the weekly task to read it before
it counts (eliaseythorsson/clinical-cme#713, #719). Standard library only, Python 3.8+. It prints
ids and counts, never a statement.

    python3 tools/candidates.py list --out FILE
    python3 tools/candidates.py file --verdicts FILE --date YYYY-MM-DD [--dry-run]

Two files, written by the nightly merge (`merge_inbox.py`) and read by nothing a round reads:

- `candidates/findings.jsonl`: the examiner's live findings (#713), one a line, each a fact the
  examiner read on a page while grading, in its own words, in the format's `claim_finding`
  shape (FORMAT.md, "Candidates"): a claim's fields with the date it was read, an `exm-` id and
  the round that sent it, no standing. None is keyed, taught or carded while it waits.
- `candidates/disputed.jsonl`: the bank claims a learner's dispute put in doubt (#719): a dispute
  settled learner_right or both_defensible on the point the claim carries; the claim's id and
  point, the round, the date and the outcome, never a word of the debate.

`list` writes FILE for the weekly reader, the disputed claims first, as contested ones are read
first (`{"disputed": [{id, point, kind, source, url, locator, outcome}], "findings": [{id,
point, statement, kind, tier, source, url, locator}]}`) and prints the counts and the
ids. A disputed claim is read like any audit claim: its reading goes into the audit's readings
file and `audit.py file` counts it.

`file --verdicts FILE` files the reader's verdicts on the findings, one a line, `{"id":
"exm-…", "verdict": "pass" | "fail", "anchor": …}`: a finding that passes becomes a bank claim,
standing checked on `--date` (the format's `submit`, as a submission's claim: the reader is the
checker the examiner's finding never had), its round kept so that round never reads it; one that
fails is dropped. A finding carries no anchor (words of a page reach the bank only once read
here): a pass gives either `anchor`, a few words of the page the reader read (filed origin
round), or `"library": true`, a library document whose wording stays private (filed origin
library, no anchor); a pass with neither or both is refused and the finding stays. Either
way it leaves the file; a finding without a verdict stays. It also takes out of
`candidates/disputed.jsonl` each claim no longer in the bank, and each claim read again on or
after the entry's own date: by this audit (`--audit-round R`, the round of the audit's
readings), by a reading of any other round that disagrees, or by a signature. An ordinary round's
agreeing reading does not take it out: the weekly re-read is what the entry waits for.
It prints `filed`, `failed`, `no_point` (filed with a sub-topic and no decision point: the
owner's list, a blueprint gap), `refused` (id and why: not a finding of the file, a claim
already in the bank, out of the format), `disputed_read`, `written`, `problems` (the check after
the change). Exit 0 when the bank checks clean, 1 when it does not, 2 for a file that cannot be
read or a bank that is not clean."""

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import bank as B  # noqa: E402 -- tools/bank.py, beside this file
import quarantine as Q  # noqa: E402 -- tools/quarantine.py
from bank import check  # noqa: E402

FOLDER = "candidates"
FINDINGS = os.path.join(FOLDER, "findings.jsonl")
DISPUTED = os.path.join(FOLDER, "disputed.jsonl")
VERDICTS = ("pass", "fail")


def _lines(path):
    """[(line number, what the line holds, or None when it is not JSON)] of a file."""
    out = []
    if os.path.isfile(path):
        with open(path, encoding="utf-8", errors="replace") as fh:
            for n, line in enumerate(fh, 1):
                if line.strip():
                    try:
                        out.append((n, json.loads(line)))
                    except ValueError:
                        out.append((n, None))
    return out


def read(root=B.ROOT, points=None):
    """(findings, disputed, problems) of the two files; a line out of the format is a problem."""
    findings, disputed, problems = [], [], []
    for rel, of, test, key in (
        (FINDINGS, findings, check.claim_finding_problems, lambda x: x.get("id")),
        (DISPUTED, disputed, check.claim_disputed_problems, lambda x: (x["claim"], x["round"])),
    ):
        seen = set()
        for n, line in _lines(os.path.join(root, rel)):
            found = ["not JSON"] if line is None else test(line, points=points)
            if not found and key(line) in seen:
                found = ["held twice"]
            if found:
                problems.append("%s line %d: %s" % (rel, n, "; ".join(found)))
                continue
            seen.add(key(line))
            of.append(line)
    return findings, disputed, problems


def write(root, findings, disputed):
    """Write both files (a file with nothing left is removed). Returns the paths written."""
    written = []
    for rel, lines in ((FINDINGS, findings), (DISPUTED, disputed)):
        path = os.path.join(root, rel)
        if not lines:
            if os.path.isfile(path):
                os.remove(path)
                written.append(rel)
            continue
        os.makedirs(os.path.dirname(path), exist_ok=True)
        text = "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in lines)
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
        written.append(rel)
    return written


def add(root, findings=(), disputed=(), points=None):
    """The nightly merge's: append new findings (by id) and disputed entries (by claim and round)
    to what the files hold, each once: a close sent twice, or a claim disputed twice in a round,
    comes as two in one run, and a line held twice is a fault that would stop every merge after.
    Returns (the counts added, the paths written)."""
    held_f, held_d, _ = read(root, points)
    ids = {f["id"] for f in held_f}
    keys = {(d["claim"], d["round"]) for d in held_d}
    new_f, new_d = [], []
    for f in findings:
        if f["id"] not in ids:
            ids.add(f["id"])
            new_f.append(f)
    for d in disputed:
        if (d["claim"], d["round"]) not in keys:
            keys.add((d["claim"], d["round"]))
            new_d.append(d)
    if not (new_f or new_d):
        return {"findings": 0, "disputed": 0}, []
    return (
        {"findings": len(new_f), "disputed": len(new_d)},
        write(root, held_f + new_f, held_d + new_d),
    )


def listing(root=B.ROOT, points=None):
    """What `list` writes: the disputed claims (as the bank holds them) first, then the findings."""
    findings, disputed, problems = read(root, points)
    bank, _, _ = B.read_bank(root, points, partial=True)
    out = {"disputed": [], "findings": []}
    for d in disputed:
        record = B.find(bank, d["claim"], d["point"])
        if record is None:
            continue
        c = B.bank_claim(record)
        entry = {k: c.get(k) for k in ("id", "point", "kind", "source", "url", "locator")}
        if entry["id"] not in [x["id"] for x in out["disputed"]]:
            out["disputed"].append(dict(entry, outcome=d["outcome"]))
    keys = ("id", "point", "statement", "kind", "tier", "source", "url", "locator", "anchor")
    out["findings"] = [{k: f.get(k) for k in keys} for f in findings]
    return out, problems


def file_verdicts(
    root=B.ROOT, verdicts="", date=None, dry_run=False, points=None, audit_round=None
):
    """File the verdicts (the lines of FILE, as text). Returns the report (the module's text).
    ValueError, and nothing written, when the bank or the candidates do not read clean."""
    points = check.load_points() if points is None else points
    if not check.claim_date_ok(date):
        raise ValueError("--date: the day of the check, YYYY-MM-DD")
    findings, disputed, problems = read(root, points)
    if problems:
        raise ValueError("the candidates do not read clean: %s" % problems[0])
    bank, order, held = B.read_bank(root, points)
    set_aside = Q.ids_set_aside(root)
    by_id = {f["id"]: f for f in findings}
    out = {"filed": [], "failed": [], "no_point": [], "refused": [], "disputed_read": []}
    done, touched = set(), set()
    for n, line in enumerate((verdicts or "").splitlines(), 1):
        if not line.strip():
            continue
        try:
            v = json.loads(line)
        except ValueError:
            out["refused"].append({"line": n, "why": "not JSON"})
            continue
        fid = v.get("id") if isinstance(v, dict) else None
        if fid not in by_id or v.get("verdict") not in VERDICTS:
            out["refused"].append(
                {"line": n, "id": fid, "why": "not a finding of the file, or no pass or fail"}
            )
            continue
        anchor, library = v.get("anchor"), v.get("library", False)
        why = None
        if anchor is not None and not (isinstance(anchor, str) and anchor.strip()):
            why = "anchor: a few words, as text"
        elif library not in (True, False):
            why = "library: true or left out"
        elif v["verdict"] == "pass" and (anchor is None) == (library is False):
            why = "a pass gives an anchor from the page, or library true (no anchor), never both"
        if why:
            out["refused"].append({"line": n, "id": fid, "why": why})
            continue
        if fid in done:
            continue
        done.add(fid)
        if v["verdict"] == "fail":
            out["failed"].append(fid)
            continue
        claim = check.claim_from_finding(by_id[fid], checked=date, anchor=anchor, library=library)
        if B.find(bank, fid) is not None:
            out["refused"].append({"line": n, "id": fid, "why": "already a claim of the bank"})
            continue
        if fid in set_aside:  # clinical-cme#700: it stays, for the owner
            why = Q.SET_ASIDE_WHY % ("finding", fid, set_aside[fid])
            out["refused"].append({"line": n, "id": fid, "why": why})
            done.discard(fid)
            continue
        before = bank
        bank = check.claims_reduce(
            bank, {"type": "submit", "who": claim.get("round"), "claim": claim}, points=points
        )
        if not bank["changed"]:
            out["refused"].append({"line": n, "id": fid, "why": bank["log"][0]["text"]})
            bank = before
            done.discard(fid)  # it stays: the refusal is reported for the owner
            continue
        out["filed"].append(fid)
        touched.add(check.claim_subtopic(claim["point"]))
        if "#" not in claim["point"]:
            out["no_point"].append(fid)
    kept_d = []
    for d in disputed:
        record = B.find(bank, d["claim"], d["point"])
        if record is None:
            out["disputed_read"].append(d["claim"])  # gone from the bank: nothing to read
            continue
        sub = check.claim_subtopic(d["point"])
        again = [
            r
            for r in held.get(sub, ())
            if r.get("claim") == d["claim"]
            and r.get("round") != d["round"]
            and str(r.get("date")) >= d["date"]
            and (r.get("verdict") == "disagree" or (audit_round and r.get("round") == audit_round))
        ]
        signed = str(record.get("signed") or "") >= d["date"]
        if again or signed:
            out["disputed_read"].append(d["claim"])
        else:
            kept_d.append(d)
    kept_f = [f for f in findings if f["id"] not in done]
    written = []
    if not dry_run:
        written += B.write_bank(bank, order, touched, (), root)
        if kept_f != findings or kept_d != disputed:
            written += write(root, kept_f, kept_d)
    folders = [
        p
        for p in (
            os.path.join(root, check.BANK_FOLDER),
            os.path.join(root, check.BANK_READINGS_FOLDER),
        )
        if os.path.isdir(p)
    ]
    found, _ = check.check(folders, points=points, root=root)
    out.update(written=written, problems=found)
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description="The candidates of the weekly task.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    lst = sub.add_parser("list", help="write the reader's list, the disputed claims first")
    lst.add_argument("--out", required=True)
    fil = sub.add_parser("file", help="file the reader's verdicts on the findings")
    fil.add_argument("--verdicts", required=True)
    fil.add_argument("--date", required=True)
    fil.add_argument("--audit-round", help="the round of this audit's readings")
    fil.add_argument("--dry-run", action="store_true")
    parser.add_argument("--root", default=B.ROOT, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.cmd == "list":
        out, problems = listing(args.root)
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(out, fh, ensure_ascii=False, indent=1)
        print(
            json.dumps(
                {
                    "disputed": [x["id"] for x in out["disputed"]],
                    "findings": [x["id"] for x in out["findings"]],
                    "problems": problems,
                }
            )
        )
        return 0
    try:
        with open(args.verdicts, encoding="utf-8") as fh:
            text = fh.read()
        out = file_verdicts(args.root, text, args.date, args.dry_run, audit_round=args.audit_round)
    except (OSError, ValueError, B.BankUnclean) as e:
        print(json.dumps({"error": str(e)}))
        return 2
    print(json.dumps(out))
    return 1 if out["problems"] else 0


if __name__ == "__main__":
    sys.exit(main())
