#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""The weekly audit (eliaseythorsson/clinical-cme#457, spec #454). Standard library only, Python
3.8+. Two commands; both print ids and counts, never a claim's text.

    python3 tools/audit.py sample --n 50 --seed YYYY-MM-DD --out FILE [--exclude-weeks 8]
                                  [--date YYYY-MM-DD]
    python3 tools/audit.py lapse --successors FILE --date YYYY-MM-DD [--dry-run]

`sample` draws a random sample of the bank's claims for a reader to check against their source.
The sample is stratified by `kind` (each kind in proportion to its share of the pool, and at least
one of every kind present when `n` allows), and it is the same for the same bank, seed and date.
The pool leaves out claims that are `withdrawn` or `lapsed` and claims that have a reading in
`readings/` dated within the last `--exclude-weeks` weeks before `--date` (default: today). The
line printed is a JSON object: `sampled`, `by_kind`, `pool`, `excluded_recent` and `ids`. FILE is
that object with one key more, `claims`: a list, one object a claim in the order of `ids`, with
these keys and no others: `id`, `point`, `kind`, `source` (the claim's source object), `url`,
`locator`.

`lapse` sets `standing` to `lapsed` on the claims whose guideline has a new edition. The signal is
explicit and never guessed: FILE is a JSON list the session writes from
clinical-cme's `templates/guideline_checks.json` (a record with status `superseded`: its `tag` and
its `superseded_by`, the successor tag) and from newer editions the owner confirms:

    [{"tag": "<the superseded tag>", "successor": "<the tag that replaces it>"}, ...]

A claim is matched by its `source.title`, which holds the guideline's tag in the bank's short
style, with the engine's rule for a title (`check._claim_title`: case, white space and
punctuation folded, as a tag is compared: `ACC/AHA ACS 2025` is `ACC AHA ACS 2025`), and by
nothing looser. Only the kinds that lapse with a new edition do: those of
`CLAIM_LAPSES` as "edition" (recommendation, threshold). A dose lapses on a changed product text,
which this command never reads; trial results, mechanisms, test accuracy and epidemiology never
lapse. A withdrawn or lapsed claim is left as it is, and so is a claim whose source already is the
successor. The change is the format's own transition, `claims_reduce` "new_edition", run one
sub-topic at a time (an id is unique in its file only). The successors file holds two kinds of
entry and nothing else: the `superseded_by` records of the central guideline checks, and a newer
edition of the same tag family in the library summary that the owner has confirmed in the session.
This command reads neither source itself; it reads only the file. With `--dry-run` the claims that
would lapse are printed and nothing is written. `--date` is the day of the run: validated and
printed in the report, stored in no claim (the format has no lapse date; a claim's `checked` stays
the day it was checked, and the commit dates the lapse). A bank that does not check clean before
the change is refused and nothing is written. Exit 0 when the bank checks clean after the change,
1 when it does not, 2 for a successors file that cannot be read or a bank that is not clean."""

import argparse
import datetime
import json
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import bank as B  # noqa: E402 -- tools/bank.py, beside this file
from bank import check  # noqa: E402

READING_KEYS = ("id", "point", "kind", "source", "url", "locator")


def parse_date(text):
    try:
        return datetime.datetime.strptime(str(text), "%Y-%m-%d").date()
    except ValueError:
        raise ValueError("%r is not a date YYYY-MM-DD" % (text,)) from None


def allocate(sizes, n):
    """{kind: how many}: `n` shared out in proportion to `sizes` ({kind: pool size}), at least one
    of each kind when n allows, never more than a kind has, by the largest remainder (ties by
    kind name)."""
    total = sum(sizes.values())
    if n >= total:
        return dict(sizes)
    least = 1 if n >= len(sizes) else 0
    ideal = {k: n * v / total for k, v in sizes.items()}
    take = {k: min(sizes[k], max(least, int(ideal[k]))) for k in sizes}
    while sum(take.values()) > n:
        k = max((k for k in take if take[k] > least), key=lambda k: (take[k] - ideal[k], k))
        take[k] -= 1
    while sum(take.values()) < n:
        k = max((k for k in take if take[k] < sizes[k]), key=lambda k: (ideal[k] - take[k], k))
        take[k] += 1
    return take


def sample(root=B.ROOT, n=50, seed=None, exclude_weeks=8, date=None, points=None):
    """{"claims": [reading-list entries], "by_kind": {kind: count}, "pool": int, "excluded": int}."""
    parse_date(seed)
    today = parse_date(date) if date else datetime.date.today()
    since = (today - datetime.timedelta(weeks=exclude_weeks)).isoformat()
    bank, _, readings = B.read_bank(root, points)
    recent = {
        (check.claim_subtopic(str(r.get("point"))), r.get("claim"))
        for rs in readings.values()
        for r in rs
        if str(r.get("date")) >= since
    }
    pool, excluded = {}, 0
    for c in bank["claims"]:
        if c["standing"] in ("withdrawn", "lapsed"):
            continue
        if (check.claim_subtopic(str(c.get("point"))), c["id"]) in recent:
            excluded += 1
            continue
        pool.setdefault(c["kind"], []).append(c)
    rng = random.Random("clinical-cme-claims audit " + str(seed))
    take = allocate({k: len(v) for k, v in pool.items()}, n)
    chosen = []
    for kind in sorted(pool):
        rows = sorted(pool[kind], key=lambda c: (str(c["point"]), c["id"]))
        chosen.extend(rng.sample(rows, take[kind]))
    chosen.sort(key=lambda c: (str(c["point"]), c["id"]))
    return {
        "claims": [{k: c.get(k) for k in READING_KEYS} for c in chosen],
        "by_kind": {k: take[k] for k in sorted(take)},
        "pool": sum(len(v) for v in pool.values()),
        "excluded": excluded,
    }


def read_successors(path):
    """{normalised old tag: (old tag, successor)} from the successors file; ValueError when the
    file is not a list of {"tag", "successor"} with plain, different tags, or a tag has two
    successors."""
    try:
        with open(path, encoding="utf-8") as fh:
            rows = json.load(fh)
    except (OSError, ValueError) as e:
        raise ValueError("cannot read %s: %s" % (path, type(e).__name__)) from e
    if not isinstance(rows, list):
        raise ValueError("%s is not a list" % path)
    found = {}
    for n, row in enumerate(rows, 1):
        if not isinstance(row, dict) or set(row) != {"tag", "successor"}:
            raise ValueError('entry %d is not {"tag", "successor"}' % n)
        tag, new = row["tag"], row["successor"]
        if not all(isinstance(x, str) and x.strip() for x in (tag, new)):
            raise ValueError("entry %d: tag and successor must be non-empty text" % n)
        key, new_key = (check._claim_title({"source": x}) for x in (tag, new))
        if key == new_key:
            raise ValueError("entry %d: a tag is its own successor" % n)
        if key in found and check._claim_title({"source": found[key][1]}) != new_key:
            raise ValueError("entry %d: %r has two successors" % (n, tag))
        found[key] = (tag, new)
    return found


def lapse(root=B.ROOT, successors=None, date=None, dry_run=False, points=None):
    """Lapse the claims of the superseded tags. Returns {"lapsed": [ids], "by_tag": {tag: n},
    "written": [paths], "problems": [...]}. ValueError, and nothing written, when the bank does
    not check clean before the change (a claim the check leaves out would be lost on rewrite)."""
    parse_date(date)
    points = check.load_points() if points is None else points
    folders = [os.path.join(root, f) for f in (check.BANK_FOLDER, check.BANK_READINGS_FOLDER)]
    folders = [f for f in folders if os.path.isdir(f)]
    if not dry_run:
        before, _ = check.check(folders, points=points, root=root)
        if before:
            raise ValueError(
                "the bank does not check clean (%d problems); nothing lapsed" % len(before)
            )
    bank, order, _ = B.read_bank(root, points)
    subtopic = lambda c: check.claim_subtopic(str(c.get("point")))  # noqa: E731 -- one-line key
    by_tag, hit = {}, set()
    for _key, (tag, new) in sorted(successors.items()):
        # only the kinds that lapse with a new edition go to the format's own transition, one
        # sub-topic at a time: an id is unique in its file only, and the transition finds by id
        eligible = {}
        for c in bank["claims"]:
            if (
                check.CLAIM_LAPSES.get(c.get("kind")) == "edition"
                and c["standing"] not in ("withdrawn", "lapsed")
                and check._claim_title(c) != check._claim_title({"source": new})
            ):
                eligible.setdefault(subtopic(c), []).append(c)
        found = set()
        for sub, claims in sorted(eligible.items()):
            done = check.claims_reduce(
                {**bank, "claims": claims}, {"type": "new_edition", "source": tag}, points=points
            )
            found.update((sub, cid) for cid in done["changed"])
        if found:
            by_tag[tag] = len(found)
            hit |= found
            bank = {
                **bank,
                "claims": [
                    {**c, "standing": "lapsed"} if (subtopic(c), c["id"]) in found else c
                    for c in bank["claims"]
                ],
            }
    written = []
    problems = []
    if hit and not dry_run:
        written = B.write_bank(bank, order, {sub for sub, _ in hit}, root=root)
        problems, _ = check.check(folders, points=points, root=root)
    return {
        "lapsed": sorted(cid for _, cid in hit),
        "by_tag": by_tag,
        "written": written,
        "problems": problems,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="The weekly audit: sample and lapse.")
    parser.add_argument("--root", default=B.ROOT, help=argparse.SUPPRESS)
    sub = parser.add_subparsers(dest="command", required=True)
    s = sub.add_parser("sample", help="a stratified random sample of claims to read again")
    s.add_argument("--n", type=int, default=50)
    s.add_argument("--seed", required=True, help="YYYY-MM-DD")
    s.add_argument("--exclude-weeks", type=int, default=8)
    s.add_argument("--date", help="the window ends on this day (default: today)")
    s.add_argument("--out", required=True)
    p = sub.add_parser("lapse", help="lapse the claims of superseded guideline editions")
    p.add_argument("--successors", required=True)
    p.add_argument("--date", required=True, help="YYYY-MM-DD")
    p.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.command == "sample":
            if args.n < 1 or args.exclude_weeks < 0:
                raise ValueError("--n must be at least 1 and --exclude-weeks not negative")
            out = sample(args.root, args.n, args.seed, args.exclude_weeks, args.date)
            # the file holds every key the line printed, then the claims (clinical-cme#518): a
            # brief written from the printed line names keys the file has
            printed = {
                "sampled": len(out["claims"]),
                "by_kind": out["by_kind"],
                "pool": out["pool"],
                "excluded_recent": out["excluded"],
                "ids": [c["id"] for c in out["claims"]],
            }
            with open(args.out, "w", encoding="utf-8") as fh:
                json.dump({**printed, "claims": out["claims"]}, fh, ensure_ascii=False, indent=1)
                fh.write("\n")
            print(json.dumps(printed))
            return 0
        found = read_successors(args.successors)
        out = lapse(args.root, found, args.date, args.dry_run)
    except ValueError as e:
        print("audit: %s" % e, file=sys.stderr)
        return 2
    out["dry_run"] = args.dry_run
    out["date"] = args.date
    print(json.dumps(out, indent=1))
    return 1 if out["problems"] else 0


if __name__ == "__main__":
    sys.exit(main())
