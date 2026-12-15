# SPDX-License-Identifier: MIT
"""The signing page's queue (clinical-cme#427, ADR 0033): the claims waiting for a physician,
written as one JSON file for the owner's signing page (`data/queue.json` there).

Waiting for a physician: a dose or threshold not signed, or a figure under another kind
(`claim_needs_signature`, clinical-cme#513); a tier 3 claim not signed; a contested
claim, demoted from signed or not. Withdrawn and lapsed claims never wait. Each entry carries the
claim's own fields (statement, kind, tier, source, url, fulltext_url, locator, anchor, fact,
standing, signed, and a physician's history of edits and public comments) and every reading of it
(verdict, date, and what a reader that disagreed read there), without the readers' round hashes:
nothing about a learner reaches the page.

Most used first: by the number of rounds that cited the claim, when a usage file is given
(`--usage FILE`, a JSON object {claim id: rounds citing}); the bank itself holds no usage, so
without one by the number of readings of the claim (every reading is a round that used it). Ties:
contested before the rest, then doses before thresholds before the rest, then by point and id.
`ranked_by` in the file says which count ranked it.

    python3 tools/build_queue.py [--root DIR] [--usage FILE] [--merged-through ISO] [--out FILE]

`--merged-through`: the time of the last nightly merge (the inbox page's `state/merged.last`);
the page shows the signatures written after it as not yet merged. Standard library only."""

import argparse
import datetime
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, ROOT)

import check  # noqa: E402 -- check.py sits at the repository's root, above tools/

QUEUE_FIELDS = (
    "id",
    "point",
    "statement",
    "kind",
    "tier",
    "source",
    "url",
    "fulltext_url",
    "locator",
    "anchor",
    "fact",
    "standing",
    "signed",
    "history",
    "comments",
)
KIND_ORDER = {"dose": 0, "threshold": 1}


def waiting(claim):
    """Why a claim waits for a physician ([] when it does not)."""
    standing = claim.get("standing")
    if standing in ("withdrawn", "lapsed"):
        return []
    if standing == "contested":
        return ["demoted from signed" if claim.get("signed") else "contested"]
    if standing == "signed":
        return []
    why = []
    if claim.get("kind") in check.CLAIM_NEEDS_SIGNATURE:
        why.append("unsigned " + claim["kind"])
    elif check.claim_needs_signature(claim):  # a figure under another kind (clinical-cme#513)
        why.append("unsigned figure in a " + claim["kind"])
    if claim.get("tier") == 3:
        why.append("tier 3")
    return why


def read_bank(root):
    """(claims, {(sub-topic, claim id): [readings]}) of the bank under `root`: the claims that
    pass the check, and their readings."""
    claims, readings = [], {}
    for folder, by in ((check.BANK_FOLDER, "claims"), (check.BANK_READINGS_FOLDER, "readings")):
        base = os.path.join(root, folder)
        if not os.path.isdir(base):
            continue
        for domain in sorted(os.listdir(base)):
            sub = os.path.join(base, domain)
            if not os.path.isdir(sub):
                continue
            for name in sorted(os.listdir(sub)):
                if not name.endswith(".jsonl"):
                    continue
                point = name[: -len(".jsonl")]
                with open(os.path.join(sub, name), encoding="utf-8") as fh:
                    text = fh.read()
                if by == "claims":
                    claims.extend(check.read_bank_file(text, point=point)[0])
                else:
                    for r in check.read_readings_file(text, point=point)[0]:
                        key = (check.claim_subtopic(r["point"]), r["claim"])
                        readings.setdefault(key, []).append(r)
    return claims, readings


def entry(claim, why, readings, used):
    out = {k: claim[k] for k in QUEUE_FIELDS if k in claim}
    out["domain"] = claim["point"].split("-", 1)[0]
    out["why"] = why
    out["demoted"] = claim.get("standing") == "contested" and bool(claim.get("signed"))
    out["used"] = used
    out["readings"] = []
    for r in sorted(readings, key=lambda x: x["date"]):
        reading = {"verdict": r["verdict"], "date": r["date"]}
        if r["verdict"] == "disagree":
            reading["says"] = r.get("says")
        out["readings"].append(reading)
    return out


def build(root=ROOT, usage=None, merged_through=None, now=None):
    """The queue as a dict."""
    claims, readings = read_bank(root)
    out = []
    for c in claims:
        why = waiting(c)
        if not why:
            continue
        mine = readings.get((check.claim_subtopic(c["point"]), c["id"]), [])
        used = int(usage.get(c["id"], 0)) if usage is not None else len(mine)
        out.append(entry(c, why, mine, used))
    out.sort(
        key=lambda e: (
            -e["used"],
            e["standing"] != "contested",
            KIND_ORDER.get(e["kind"], 2),
            e["point"],
            e["id"],
        )
    )
    now = now or datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "kind": "signing_queue",
        "generated": now,
        "merged_through": merged_through,
        "ranked_by": "rounds citing" if usage is not None else "readings",
        "count": len(out),
        "claims": out,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--root", default=ROOT, help="the bank's checkout (default: this one)")
    ap.add_argument("--usage", help="JSON object {claim id: rounds citing it}")
    ap.add_argument("--merged-through", help="ISO time of the last nightly merge")
    ap.add_argument("--out", help="where to write the queue (default: standard output)")
    args = ap.parse_args(argv)
    usage = None
    if args.usage:
        with open(args.usage, encoding="utf-8") as fh:
            usage = json.load(fh)
        if not isinstance(usage, dict):
            ap.error("--usage must hold a JSON object {claim id: count}")
    queue = build(args.root, usage, args.merged_through)
    text = json.dumps(queue, ensure_ascii=False, indent=1) + "\n"
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text)
        print(
            "%d claims waiting, ranked by %s: %s" % (queue["count"], queue["ranked_by"], args.out)
        )
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
