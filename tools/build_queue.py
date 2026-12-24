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

The page loads the file whole, and far more claims wait than one physician reads, so the file
holds at most `--max` of them (QUEUE_MAX); a claim signed makes room for the next. In this order:

1. contested claims, at most half of the file while others wait: a round may do nothing with one
   until a physician settles it. Of them first those named by `--keep`, then those demoted from
   signed, then the most used;
2. the claims named by `--keep FILE` (a JSON list of ids: those with a suggested edit open on the
   page, which must not leave it unanswered, and any other that must be there);
3. the claims a round wrote itself (`rnd-` ids), the newest first, at most a quarter of the file
   while others wait: a card may wait for the signature, and the round told its learner to sign
   here;
4. the most used, at most a quarter of the file while others wait: by the number of rounds that cited the
   claim, when a usage file is given (`--usage FILE`, a JSON object {claim id: rounds citing}); the
   bank itself holds no usage, so without one by the number of readings of the claim (every
   reading is a round that used it). `ranked_by` in the file says which count ranked it;
5. a fair spread of the rest: the domains take turns, in each its sub-topics, those with the
   fewest signed claims first, and in each a dose, a threshold and another claim in turn, those
   a later round has corroborated first.

Places a part leaves free go to the others, in the same order. Ties: doses before thresholds before
the rest, then by point and id. The same bank gives the same queue, so what is on the page stays
until it is signed or something more pressing comes. `count` is how many claims wait in all, `shown`
how many the file holds, `waiting` the count by reason (a claim may have two).

    python3 tools/build_queue.py [--root DIR] [--usage FILE] [--keep FILE] [--max N]
                                 [--merged-through ISO] [--out FILE]

`--merged-through`: the time of the last nightly merge (the inbox page's `state/merged.last`);
the page shows the signatures written after it as not yet merged. Standard library only."""

import argparse
import collections
import datetime
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import bank as B  # noqa: E402 -- tools/bank.py, beside this file
from bank import check  # noqa: E402

ROOT = B.ROOT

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
OWN = "rnd-"  # how the id of a claim that a round wrote starts
QUEUE_MAX = 400  # claims in the file: about 300 KB, below what the page loaded before the cap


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
    """(claims, {(sub-topic, claim id): [readings]}) of the bank under `root`, as the merge and
    the demote read it (`bank.read_bank`): the claims that pass the check, and their readings."""
    bank, _, by_sub = B.read_bank(root, partial=True)  # the queue writes no bank file
    readings = {}
    for sub, found in by_sub.items():
        for r in found:
            readings.setdefault((sub, r["claim"]), []).append(r)
    return bank["claims"], readings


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


def _turns(groups):
    """The items of several ordered lists, one of each in turn."""
    return [g[n] for n in range(max(map(len, groups), default=0)) for g in groups if n < len(g)]


def _split(entries, key, order=None):
    """`entries`, in their order, as lists by `key`, the lists by `order` of the key, or the key."""
    by = {}
    for e in entries:
        by.setdefault(key(e), []).append(e)
    return [by[k] for k in sorted(by, key=order)]


def _sub(claim):
    return check.claim_subtopic(claim["point"])


def spread(entries, signed):
    """`entries` with the domains, in each its sub-topics, and in each the kinds taking turns;
    `signed`: {sub-topic: how many of its claims are signed}."""
    order = sorted(
        entries, key=lambda e: (e["standing"] != "corroborated", -e["used"], e["point"], e["id"])
    )
    domains = []
    for domain in _split(order, lambda e: e["domain"]):
        subs = _split(domain, _sub, lambda sub: (signed.get(sub, 0), sub))
        kinds = [_turns(_split(sub, lambda e: KIND_ORDER.get(e["kind"], 2))) for sub in subs]
        domains.append(_turns(kinds))
    return _turns(domains)


def choose(entries, limit=QUEUE_MAX, keep=(), signed=None, checked=None):
    """At most `limit` of `entries`, in the queue's order (the module's text). `checked`: {id: the
    day the claim was written}."""
    half, quarter, checked = (limit + 1) // 2, limit // 4, checked or {}

    def rank(e):
        return (-e["used"], KIND_ORDER.get(e["kind"], 2), e["point"], e["id"])

    contested = sorted(
        (e for e in entries if e["standing"] == "contested"),
        key=lambda e: (e["id"] not in keep, not e["demoted"]) + rank(e),
    )
    half = max(half, sum(e["id"] in keep for e in contested))
    others = sorted((e for e in entries if e["standing"] != "contested"), key=rank)
    kept = [e for e in others if e["id"] in keep]
    rest = [e for e in others if e["id"] not in keep]
    own = [e for e in rest if e["id"].startswith(OWN)]
    own.sort(key=lambda e: checked.get(e["id"], ""), reverse=True)  # stable: of one day, by rank
    own = own[:quarter]
    taken = {e["id"] for e in own}
    used = [e for e in rest if e["used"] and e["id"] not in taken][:quarter]
    taken.update(e["id"] for e in used)
    rest = [e for e in rest if e["id"] not in taken]
    parts = (contested[:half], kept, own, used, spread(rest, signed or {}), contested[half:])
    chosen = [e for part in parts for e in part][:limit]
    return sorted(chosen, key=lambda e: e["standing"] != "contested")  # stable


def build(root=ROOT, usage=None, merged_through=None, now=None, limit=QUEUE_MAX, keep=()):
    """The queue as a dict."""
    claims, readings = read_bank(root)
    out = []
    signed = collections.Counter(_sub(c) for c in claims if c["standing"] == "signed")
    for c in claims:
        why = waiting(c)
        if not why:
            continue
        mine = readings.get((check.claim_subtopic(c["point"]), c["id"]), [])
        used = int(usage.get(c["id"], 0)) if usage is not None else len(mine)
        out.append(entry(c, why, mine, used))
    days = {c["id"]: c["checked"] for c in claims}
    shown = choose(out, limit, frozenset(keep), signed, days)
    now = now or datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "kind": "signing_queue",
        "generated": now,
        "merged_through": merged_through,
        "ranked_by": "rounds citing" if usage is not None else "readings",
        "count": len(out),
        "shown": len(shown),
        "waiting": dict(sorted(collections.Counter(w for e in out for w in e["why"]).items())),
        "claims": shown,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--root", default=ROOT, help="the bank's checkout (default: this one)")
    ap.add_argument("--usage", help="JSON object {claim id: rounds citing it}")
    ap.add_argument("--keep", help="JSON list of claim ids that stay in the queue while they wait")
    ap.add_argument("--max", type=int, default=QUEUE_MAX, help="claims in the file at most")
    ap.add_argument("--merged-through", help="ISO time of the last nightly merge")
    ap.add_argument("--out", help="where to write the queue (default: standard output)")
    args = ap.parse_args(argv)
    usage = None
    if args.usage:
        with open(args.usage, encoding="utf-8") as fh:
            usage = json.load(fh)
        if not isinstance(usage, dict):
            ap.error("--usage must hold a JSON object {claim id: count}")
    keep = []
    if args.keep:
        with open(args.keep, encoding="utf-8") as fh:
            keep = json.load(fh)
        if not (isinstance(keep, list) and all(isinstance(x, str) for x in keep)):
            ap.error("--keep must hold a JSON list of claim ids")
    if args.max < 1:
        ap.error("--max: at least 1")
    queue = build(args.root, usage, args.merged_through, limit=args.max, keep=keep)
    text = json.dumps(queue, ensure_ascii=False, indent=1) + "\n"
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text)
        print(
            "%d claims waiting, %d in the file, ranked by %s: %s"
            % (queue["count"], queue["shown"], queue["ranked_by"], args.out)
        )
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
