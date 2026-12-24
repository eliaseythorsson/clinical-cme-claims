#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""The weekly audit (eliaseythorsson/clinical-cme#457, spec #454). Standard library only, Python
3.8+. Five commands; all print ids and counts, never a claim's text.

    python3 tools/audit.py sample --n 50 --seed YYYY-MM-DD --out FILE [--exclude-weeks 8]
                                  [--date YYYY-MM-DD]
    python3 tools/audit.py file [--readings FILE] [--sample FILE] [--dry-run]
    python3 tools/audit.py pairs --out FILE [--n 5]
    python3 tools/audit.py rates
    python3 tools/audit.py lapse --date YYYY-MM-DD [--checks FILE] [--successors FILE] [--dry-run]

`sample` draws a random sample of the bank's claims for a reader to check against their source.
The sample is stratified by `kind` (each kind in proportion to its share of the pool, and at least
one of every kind present when `n` allows), and it is the same for the same bank, seed and date.
Until RATE_MIN claims of it have been read, a dose and a threshold each get at least BOOST_SHARE
of the sample instead (20 of 50; the size stays `n`), so that `rates` can say something of them
soon (clinical-cme#756); with enough read, each goes back to its share of the pool. At least
OTHER_MIN of the sample are of tier 2 or 3 (a trial, a review, a page of a society) while the pool
holds as many (clinical-cme#806): each takes the place of a tier 1 claim of its own kind, or, for
a kind that is not a dose or threshold, of another such kind, so the size and the share of doses
and thresholds stay. `by_tier` counts them. The pool leaves out claims that are `withdrawn` or
`lapsed` and claims that have a reading in `readings/` dated within the last `--exclude-weeks`
weeks before `--date` (default: today). The line printed is a JSON object: `sampled`, `by_kind`,
`by_tier`, `pool`, `excluded_recent` and `ids`. FILE is that object with one key more, `claims`: a
list, one object a claim in the order of `ids`, with these keys and no others: `id`, `point`,
`kind`, `tier`, `source` (the claim's source object), `url`, `fulltext_url` (null when it has
none), `locator`. The reader reads a claim whose document the library holds in the library's text,
and opens the page of any other.

`file` files the readings that came back, through the format's own transition (`claims_reduce`
"read"), as the nightly merge does for a submission's (clinical-cme#687). FILE holds one reading a
line (FORMAT.md, "Readings"). Each is checked as a reading of its claim in the bank and counted on
it, one sub-topic at a time: one that agrees makes a checked claim corroborated, one that
disagrees makes it contested (a signed claim stays signed, marked by its readings for the weekly
demote); the reading is appended to `readings/<DOMAIN>/<sub-topic>.jsonl` and the claims file is
written when a standing changed. A round's second reading of a claim is dropped; a reading that is
not one, of no claim in the bank, from the round that wrote the claim, of a withdrawn or lapsed
claim, or dated after today (UTC) is refused, named under `refused` by claim, point and reason,
and nothing of it is written. No session copies a reading into `readings/` by hand. Before FILE's,
the command applies the readings already in `readings/` that their claim's standing does not show
(those `check.py` names: `check.claim_standing_due`), the same way; without `--readings` it does
that alone. The report: `filed` (readings appended), `dropped`, `refused`, `applied` (claims whose
readings in `readings/` were applied), `corroborated` and `contested` (the ids whose standing
changed), `written`, `problems`. With `--sample FILE` (what `sample` wrote) the report also has
`not_read`: the sampled claims that came back with no reading, because their page could not be
opened or the place not found: `claims` (how many), `by_type` and `ids`. With `--dry-run` nothing
is written. A bank that does not check clean before the change, a standing its readings do not
show apart, is refused and nothing is written. Exit 0 when the bank checks clean after the change,
1 when it does not, 2 for a readings file that cannot be read or a bank that is not clean.

`pairs` lists claims that may state the same fact from two independent sources, for a reader to
judge (clinical-cme#796): both in use, their figures the same and their documents shown to be
independent (check.claim_no_second_source), not judged yet, and with the same `fact` label, or of one sub-topic
and kind with most of their words in common. At most `--n`, those with a tier 3 claim first, since
those gain by it. It judges nothing: a reader who agrees with `claim` against its page and finds
that `other` states the same fact says so in the reading (`same_as`). FILE holds them, each
`claim`, `point`, `other`, `other_point` and the two statements; the ids alone are printed, with
`without_authors`, how many claims in use cannot be paired because they do not say who wrote their
source.

`rates` reports how often a later reader disagreed, by kind of claim (clinical-cme#756), from
every reading in `readings/`; it writes nothing. It counts claims, not readings (two readings of
one claim are not two tests): `read` the claims with a reading, `differs` those of them with at
least one that disagrees, `agree` and `disagree` the readings themselves, `rate` and `interval`
(percent) the share that differs and its exact 95% interval (Clopper-Pearson), and `enough_read`:
false while fewer than RATE_MIN claims are read. True says only that enough were read for the
interval to be worth reading, never that the kind is safe: one wrong of 72 leaves up to 7.5%.
`withdrawn_after` and `edited_after` are the read claims a physician then withdrew or edited,
whatever the reader said: beside the rate, not in it. `origin` counts the claims read by who wrote
them: `library` (written from the library's text, which the audit's reader reads too) or `round`
(read on the web by a round); a figure from one says nothing of the other, and `bank_origin` is
how many the bank holds of each. `types` holds one entry a type of document (clinical-cme#806):
the claim's `type`, or for one that gives none its tier (`tier 3, type not given`). `kinds` holds
one entry a kind, `dose_and_threshold` the two together, `as_read` every claim read (not the
bank's own rate, since `sample` takes more doses and thresholds than their share),
`quarantined_readings` the readings set aside and so not counted, and `lines` the same as one line
each for a report. A claim that no reader could find on its page has no reading and is not
counted. A bank the check refuses is refused (exit 2): a disagreement could be on the refused
line.

`lapse` sets `standing` to `lapsed` on the claims whose guideline has a new edition. The signal is
explicit and never guessed. It has two sources, and this command reads both itself, so no session
builds a file by hand (clinical-cme#517):

- `successors.json` at the bank's root (`--successors` names another file): the newer editions the
  owner has confirmed, the one place they are recorded. A JSON list,
  `[{"tag": "<the superseded tag>", "successor": "<the tag that replaces it>", "confirmed":
  "YYYY-MM-DD"}, ...]`; `confirmed` is the day he said so and may be left out. A row is added only
  in a session with the owner, by pull request (FORMAT.md, "The weekly audit"). Tags only: never a
  guideline's wording.
- `--checks FILE`: clinical-cme's `templates/guideline_checks.json`. A tag lapses from it only when
  **every** set's edition answer for the tag says `superseded` with a `superseded_by`; a record
  superseded by a region's guideline (`why: region`), or by a set's own line that may be one
  (`why: set`), is left out of that vote, and the successor is the edition's (clinical-cme#583). A
  tag superseded in one set and not in another, or by a region only, was replaced by a guideline
  more appropriate for that region, not by a new edition: it is printed under `one_set_only` and
  nothing of it lapses unless the owner confirms it in `successors.json`; so too a tag whose
  edition answers name different successors (clinical-cme#663). Where the two sources name
  different successors for one tag, the owner's row holds.

A claim is matched by its `source.title`, which holds the guideline's tag in the bank's short
style, with the engine's rule for a title (`check._claim_title`: case, white space and
punctuation folded, as a tag is compared: `ACC/AHA ACS 2025` is `ACC AHA ACS 2025`), and by
nothing looser. Only the kinds that lapse with a new edition do: those of
`CLAIM_LAPSES` as "edition" (recommendation, threshold). A dose lapses on a changed product text,
which this command never reads; trial results, mechanisms, test accuracy and epidemiology never
lapse. A withdrawn or lapsed claim is left as it is, and so is a claim whose source already is the
successor. The change is the format's own transition, `claims_reduce` "new_edition", which
finds a claim by its id: the check refuses an id held by two files (clinical-cme#689). With
`--dry-run` the claims that would lapse are printed and nothing is written. `--date` is the day
of the run: validated and printed in the report, stored in no claim (the format has no lapse
date; a claim's `checked` stays the day it was checked, and the commit dates the lapse). A bank
with a line the check refuses, or an id in two files, is refused and nothing is written (the
shared read's guard: bank.read_bank, clinical-cme#690). The report also gives `successors` (how
many tags each source gave: `confirmed`, `checks`). Exit 0 when the bank checks clean after the
change, 1 when it does not, 2 for a successors or checks file that cannot be read or a bank the
read refuses."""

import argparse
import datetime
import json
import math
import os
import random
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import bank as B  # noqa: E402 -- tools/bank.py, beside this file
from bank import check  # noqa: E402

READING_KEYS = ("id", "point", "kind", "tier", "source", "url", "fulltext_url", "locator")
OTHER_MIN = 5  # claims of tier 2 or 3 in a sample, at least, while there are any (clinical-cme#806)
PAIR_WORDS = 0.6  # of the shorter statement's words that a pair without one label has in common


def parse_date(text):
    try:
        return datetime.datetime.strptime(str(text), "%Y-%m-%d").date()
    except ValueError:
        raise ValueError("%r is not a date YYYY-MM-DD" % (text,)) from None


# With no reading that disagrees among 72 claims, the exact 95% interval ends just under 5%, the
# share of faults at which the passage pass stops a batch; with fewer it cannot rule that out,
# however well the readings went. So below this a rate is "too few to say".
RATE_MIN = 72
BOOSTED = ("dose", "threshold")  # the kinds whose own rate the owner decides on (clinical-cme#756)
BOOST_SHARE = 0.4  # of the sample, for each boosted kind that has too few claims read


def allocate(sizes, n, boosted=()):
    """{kind: how many}: `n` shared out in proportion to `sizes` ({kind: pool size}), at least one
    of each kind when n allows, never more than a kind has, by the largest remainder (ties by
    kind name). Each kind of `boosted` gets at least BOOST_SHARE of n, as far as it has them and one
    is left for each other kind (one of each boosted kind comes first when n is smaller than the
    kinds); the others share what is left, and what they are too few for goes to the boosted."""
    least = 1 if n >= len(sizes) else 0
    raised, few = {}, sorted(set(boosted) & set(sizes))
    for k in few:
        room = max(n - (len(sizes) - len(few)), min(n, len(few))) // len(few)
        # its own share when that is larger; `room` may still cut it
        share = max(BOOST_SHARE, sizes[k] / sum(sizes.values()))
        raised[k] = min(sizes[k], max(1, int(n * share)), room)
    if raised:
        others = {k: v for k, v in sizes.items() if k not in raised}
        take = allocate(others, n - sum(raised.values())) if others else {}
        spare = n - sum(raised.values()) - sum(take.values())
        for k in sorted(raised, key=lambda k: (raised[k] - sizes[k], k)):
            more = min(spare, sizes[k] - raised[k])
            raised[k], spare = raised[k] + more, spare - more
        return {**take, **raised}
    total = sum(sizes.values())
    if n >= total:
        return dict(sizes)
    ideal = {k: n * v / total for k, v in sizes.items()}
    take = {k: min(sizes[k], max(least, int(ideal[k]))) for k in sizes}
    while sum(take.values()) > n:
        k = max((k for k in take if take[k] > least), key=lambda k: (take[k] - ideal[k], k))
        take[k] -= 1
    while sum(take.values()) < n:
        k = max((k for k in take if take[k] < sizes[k]), key=lambda k: (ideal[k] - take[k], k))
        take[k] += 1
    return take


def interval(k, n, level=0.95):
    """The exact (Clopper-Pearson) interval of a share, `k` of `n`, as (low, high) from 0 to 1."""

    def at_most(k, p):  # P(X <= k), X binomial(n, p)
        ways = math.lgamma(n + 1)  # by logarithms: a large bank's counts overflow a float
        return sum(
            math.exp(
                ways
                - math.lgamma(i + 1)
                - math.lgamma(n - i + 1)
                + i * math.log(p)
                + (n - i) * math.log(1 - p)
            )
            for i in range(k + 1)
        )

    def solve(k, tail):  # the p at which P(X <= k) is `tail`; it falls as p grows
        low, high = 0.0, 1.0
        for _ in range(60):
            mid = (low + high) / 2
            low, high = (mid, high) if at_most(k, mid) > tail else (low, mid)
        return (low + high) / 2

    tail = (1 - level) / 2
    return (
        0.0 if k == 0 else solve(k - 1, 1 - tail),
        1.0 if k == n else solve(k, tail),
    )


def read_verdicts(bank, readings):
    """{claim id: [its readings' verdicts]} for the claims of `bank` with a reading in `readings`
    ({sub-topic: [reading]})."""
    held = {(_subtopic(c), c["id"]) for c in bank["claims"]}
    out = {}
    for sub, rows in readings.items():
        for r in rows:
            if (sub, r["claim"]) in held:
                out.setdefault(r["claim"], []).append(r["verdict"])
    return out


def _first_dates(readings):
    """{(sub-topic, claim id): the date of its first reading}."""
    out = {}
    for sub, rows in readings.items():
        for r in rows:
            key = (sub, r["claim"])
            out[key] = min(out.get(key, r["date"]), r["date"])
    return out


def _rate(claims):
    """One entry of `rates`: `claims` holds (claim, its readings' verdicts, the date of its first
    reading) for each claim read."""
    every = [v for _, vs, _ in claims for v in vs]
    out = {
        "read": len(claims),
        "differs": sum("disagree" in vs for _, vs, _ in claims),
        "agree": every.count("agree"),
        "disagree": every.count("disagree"),
        "rate": None,
        "interval": None,
        "enough_read": len(claims) >= RATE_MIN,
        # what a physician did to a claim that was read: a reading of a withdrawn claim is
        # refused, so every withdrawal came after it
        "withdrawn_after": sum(c["standing"] == "withdrawn" for c, _, _ in claims),
        "edited_after": sum(
            any(str(h.get("at"))[:10] >= first for h in c.get("history") or [])
            for c, _, first in claims
        ),
        "origin": {o: sum(c["origin"] == o for c, _, _ in claims) for o in check.CLAIM_ORIGINS},
    }
    if claims:
        out["rate"] = round(100 * out["differs"] / out["read"], 1)
        low, high = interval(out["differs"], out["read"])
        out["interval"] = [round(100 * low, 1), round(100 * high, 1)]
    return out


def claim_type(claim):
    """The type of document a claim comes from as the rates name it."""
    return claim.get("type") or "tier %s, type not given" % claim.get("tier")


def _rate_line(name, r):
    if not r["read"]:
        return "%s: no claim read yet" % name
    line = "%s: %d of %d claims read differ (%s%%, 95%% interval %s to %s%%)" % (
        name,
        r["differs"],
        r["read"],
        r["rate"],
        r["interval"][0],
        r["interval"][1],
    )
    if r["enough_read"]:
        line += "; up to %s%% wrong is not ruled out" % r["interval"][1]
    else:
        line += "; too few to say (fewer than %d)" % RATE_MIN
    for key, words in (
        ("withdrawn_after", "later withdrawn by a physician"),
        ("edited_after", "later edited by a physician (not counted as an error)"),
    ):
        if r[key]:
            line += "; %d %s" % (r[key], words)
    return line


def quarantined_readings(root=B.ROOT):
    """How many readings are set aside under quarantine/ (tools/quarantine.py), counted in lines."""
    top, n = os.path.join(root, "quarantine", check.BANK_READINGS_FOLDER), 0

    def stop(e):  # a folder or file not read could hold a disagreement: no figure without it
        if not (e.filename == top and isinstance(e, FileNotFoundError)):  # no quarantine: none
            why = "cannot read %s: %s; no rate given" % (e.filename, type(e).__name__)
            raise ValueError(why) from e

    for folder, _, names in os.walk(top, onerror=stop):
        for name in names:
            try:
                with open(os.path.join(folder, name), encoding="utf-8", errors="replace") as fh:
                    n += sum(1 for line in fh if line.strip())
            except OSError as e:
                stop(e)
    return n


def rates(root=B.ROOT, points=None):
    """How often a later reader disagreed, by kind of claim (the module's text). BankUnclean when
    the check refuses a line: a disagreement in it would be missing from the figure."""
    points = check.load_points() if points is None else points
    # a standing its readings do not show hides no reading: `file` settles it
    problems, _ = check.check(_bank_folders(root), points=points, root=root, standings=False)
    if problems:
        raise ValueError(
            "the bank does not check clean (%d problems), so a disagreement may be missing: no "
            "rate given; the first: %s" % (len(problems), problems[0])
        )
    bank, _, readings = B.read_bank(root, points)
    verdicts, first = read_verdicts(bank, readings), _first_dates(readings)
    kinds = {k: [] for k in check.CLAIM_KINDS}
    types = {}
    for c in bank["claims"]:
        types.setdefault((c["tier"], claim_type(c)), [])  # one with no claim read is named too
        if c["id"] in verdicts:
            read = (c, verdicts[c["id"]], first[(_subtopic(c), c["id"])])
            kinds[c["kind"]].append(read)
            types[(c["tier"], claim_type(c))].append(read)
    out = {
        "kinds": {k: _rate(v) for k, v in kinds.items()},
        "types": {name: _rate(v) for (_, name), v in sorted(types.items())},
        "dose_and_threshold": _rate([x for k in BOOSTED for x in kinds[k]]),
        "as_read": _rate([x for v in kinds.values() for x in v]),
        "enough_at": RATE_MIN,
        "bank_origin": {
            o: sum(c["origin"] == o for c in bank["claims"]) for o in check.CLAIM_ORIGINS
        },
        "quarantined_readings": quarantined_readings(root),
    }
    pair = out["dose_and_threshold"]
    out["lines"] = [_rate_line(k, out["kinds"][k]) for k in BOOSTED]
    out["lines"].append(_rate_line("dose and threshold together", pair))
    out["lines"] += [_rate_line(k, v) for k, v in out["kinds"].items() if k not in BOOSTED]
    out["lines"] += [_rate_line("source: " + k, v) for k, v in out["types"].items()]
    out["lines"].append(
        _rate_line(
            "every claim read (not the bank's own rate: doses and thresholds are sampled above "
            "their share)",
            out["as_read"],
        )
    )
    for o in check.CLAIM_ORIGINS:
        held = out["bank_origin"][o]
        if held:
            out["lines"].append(
                "origin %s: %d of the bank's %d claims read (doses and thresholds: %d)%s"
                % (
                    o,
                    out["as_read"]["origin"][o],
                    held,
                    pair["origin"][o],
                    ""
                    if pair["origin"][o]
                    else "; the dose and threshold figures say nothing of these",
                )
            )
    if out["quarantined_readings"]:
        out["lines"].append(
            "%d readings are set aside in quarantine/ and not counted" % out["quarantined_readings"]
        )
    return out


def _with_others(chosen, pool, rng):
    """`chosen` with at least OTHER_MIN claims of tier 2 or 3, as far as `pool` has them: each in the
    place of a tier 1 claim of its kind, or of another kind that is not boosted and keeps one."""
    held = {c["id"] for c in chosen}
    others = sorted(
        (c for c in pool if c["tier"] != 1 and c["id"] not in held),
        key=lambda c: (str(c["point"]), c["id"]),
    )
    rng.shuffle(others)
    out = list(chosen)
    for new in others:
        if sum(c["tier"] != 1 for c in out) >= min(OTHER_MIN, len(out)):
            break
        kinds = [c["kind"] for c in out]
        firsts = [c for c in out if c["tier"] == 1]
        places = [c for c in firsts if c["kind"] == new["kind"]]
        if not places and new["kind"] not in BOOSTED:
            places = [c for c in firsts if c["kind"] not in BOOSTED and kinds.count(c["kind"]) > 1]
        if places:
            out[out.index(rng.choice(places))] = new
    return out


def _words(claim):
    return {w for w in re.findall(r"[a-z0-9]+", claim["statement"].lower()) if len(w) > 3}


def pairs(root=B.ROOT, n=5, points=None):
    """{"pairs": [the pairs a reader may judge], "found", "without_authors"} (the module's text)."""
    bank, _, _ = B.read_bank(root, points, partial=True)  # it writes nothing
    live = [c for c in bank["claims"] if c["standing"] in ("checked", "corroborated", "signed")]
    told = [c for c in live if c.get("authors") and "rests_on" in c]
    by_label, by_place = {}, {}
    for c in told:
        label = " ".join(str(c.get("fact") or "").casefold().split())
        if label:
            by_label.setdefault(label, []).append(c)
        by_place.setdefault((_subtopic(c), c["kind"]), []).append(c)
    found = {}

    def look(rows, alike):
        for i, a in enumerate(rows):
            for b in rows[i + 1 :]:
                if any(e["claim"] == b["id"] for e in a.get("same_fact") or []):
                    continue
                if alike(a, b) and check.claim_no_second_source(a, b) is None:
                    # the claim that gains is read: the one of the higher tier number
                    one, two = sorted((a, b), key=lambda c: (-c["tier"], str(c["point"]), c["id"]))
                    found[(one["id"], two["id"])] = (one, two)

    def share_words(a, b):
        x, y = _words(a), _words(b)
        return bool(x and y) and len(x & y) >= PAIR_WORDS * min(len(x), len(y))

    for rows in by_label.values():
        look(rows, lambda a, b: True)
    for rows in by_place.values():
        look(rows, share_words)
    order = sorted(
        found.values(), key=lambda p: (-p[0]["tier"], str(p[0]["point"]), p[0]["id"], p[1]["id"])
    )
    return {
        "pairs": [
            {
                "claim": a["id"],
                "point": a["point"],
                "other": b["id"],
                "other_point": b["point"],
                "statement": a["statement"],
                "other_statement": b["statement"],
            }
            for a, b in order[:n]
        ],
        "found": len(order),
        "without_authors": len(live) - len(told),
    }


def not_read(path, bank, new):
    """The claims of a sample's file that have none of the `new` readings, counted by type."""
    try:
        with open(path, encoding="utf-8") as fh:
            ids = json.load(fh)["ids"]
        ids = [i for i in ids if isinstance(i, str)]
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise ValueError("cannot read the sample %s: %s" % (path, type(e).__name__)) from None
    have, held = {r["claim"] for r in new}, {c["id"]: c for c in bank["claims"]}
    left = sorted(set(ids) - have)
    by_type = {}
    for cid in left:
        name = claim_type(held[cid]) if cid in held else "no longer in the bank"
        by_type[name] = by_type.get(name, 0) + 1
    return {"claims": len(left), "by_type": dict(sorted(by_type.items())), "ids": left}


def sample(root=B.ROOT, n=50, seed=None, exclude_weeks=8, date=None, points=None):
    """{"claims": [reading-list entries], "by_kind": {kind: count}, "pool": int, "excluded": int}."""
    parse_date(seed)
    today = parse_date(date) if date else datetime.date.today()
    since = (today - datetime.timedelta(weeks=exclude_weeks)).isoformat()
    bank, _, readings = B.read_bank(root, points, partial=True)  # a sample writes no bank file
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
    done = read_verdicts(bank, readings)
    count = {k: sum(c["kind"] == k and c["id"] in done for c in bank["claims"]) for k in BOOSTED}
    short = [k for k in BOOSTED if count[k] < RATE_MIN]  # too few read to say how often it is wrong
    take = allocate({k: len(v) for k, v in pool.items()}, n, short)
    chosen = []
    for kind in sorted(pool):
        rows = sorted(pool[kind], key=lambda c: (str(c["point"]), c["id"]))
        chosen.extend(rng.sample(rows, take[kind]))
    chosen = _with_others(chosen, [c for rows in pool.values() for c in rows], rng)
    chosen.sort(key=lambda c: (str(c["point"]), c["id"]))
    count = lambda key: {k: sum(c[key] == k for c in chosen) for k in {c[key] for c in chosen}}  # noqa: E731 - used twice
    by_kind = {**dict.fromkeys(take, 0), **count("kind")}
    return {
        "claims": [{k: c.get(k) for k in READING_KEYS} for c in chosen],
        "by_kind": {k: by_kind[k] for k in sorted(by_kind)},
        "by_tier": {str(k): v for k, v in sorted(count("tier").items())},
        "pool": sum(len(v) for v in pool.values()),
        "excluded": excluded,
    }


LAPSED_SHOWN = 100  # ids `lapse` prints; `lapsed_count` and `by_tag` count them all
SUCCESSORS_FILE = check.SUCCESSORS_FILE  # at the bank's root: the editions the owner confirmed


def _key(tag):
    return check._claim_title({"source": tag})


# The two readers below are a copy, word for word, of the section between the COPY lines of
# passage_editions.py in eliaseythorsson/clinical-cme, so that the passage pass follows the
# successors this lapse applies (clinical-cme#561, #569). Change them there first, then paste
# them here; tests/test_parity.py compares the two. `_key` above is this file's own.
# ==== COPY from clinical-cme passage_editions.py: begin ====
SUCCESSOR_KEYS = frozenset(("tag", "successor", "confirmed"))


def read_successors(path):
    """{tag key: (tag, successor)} of a successors file, the owner's rows. ValueError, naming
    the file, when it cannot be read or is not a list of {"tag", "successor"[, "confirmed":
    YYYY-MM-DD]} with non-empty tags, or a tag is its own successor or has two."""
    try:
        with open(path, encoding="utf-8") as fh:
            rows = json.load(fh)
    except (OSError, ValueError) as e:
        raise ValueError("cannot read %s: %s" % (path, type(e).__name__)) from e
    if not isinstance(rows, list):
        raise ValueError("%s is not a list" % path)
    found = {}
    for n, row in enumerate(rows, 1):
        if not isinstance(row, dict) or not {"tag", "successor"} <= set(row) <= SUCCESSOR_KEYS:
            raise ValueError('%s: entry %d is not {"tag", "successor"[, "confirmed"]}' % (path, n))
        tag, new = row["tag"], row["successor"]
        if not all(isinstance(x, str) and x.strip() for x in (tag, new)):
            raise ValueError("%s: entry %d: tag and successor must be non-empty text" % (path, n))
        if "confirmed" in row:
            try:
                datetime.datetime.strptime(str(row["confirmed"]), "%Y-%m-%d")
            except ValueError:
                raise ValueError(
                    "%s: entry %d: confirmed: %r is not a date YYYY-MM-DD"
                    % (path, n, row["confirmed"])
                ) from None
        key, new_key = _key(tag), _key(new)
        if key == new_key:
            raise ValueError("%s: entry %d: a tag is its own successor" % (path, n))
        if key in found and _key(found[key][1]) != new_key:
            raise ValueError("%s: entry %d: %r has two successors" % (path, n, tag))
        found[key] = (tag, new)
    return found


def read_checks(path):
    """({tag key: (tag, successor)}, [tags superseded but not taken]) of clinical-cme's
    `guideline_checks.json`. Only a record's edition answer votes: one whose `why` is "edition",
    or has none (filed before #502). A record superseded by a region's guideline (`why: region`),
    or by a set's own line that may be one (`why: set`), replaces the tag in that set alone and
    is left out of the vote (#583). A tag is taken when it has a vote and every vote says
    `superseded` and names a successor that is not blank, the same one by `_key` (#663): a new
    edition is one everywhere. The successor is the first vote's; a tag that is its own successor
    is not taken. A tag that a record says `superseded` and that is not taken is listed, for the
    owner, as is one whose votes name different successors. ValueError, naming the file, when it
    cannot be read or is not that file: an object whose `sets` is an object of sets, each with a
    list `records` of objects with a non-empty `tag`."""
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as e:
        raise ValueError("cannot read %s: %s" % (path, type(e).__name__)) from e
    sets = data.get("sets") if isinstance(data, dict) else None
    if not isinstance(sets, dict):
        raise ValueError('%s has no "sets" object' % path)
    seen = {}
    for name, group in sets.items():
        records = group.get("records") if isinstance(group, dict) else None
        if not isinstance(records, list):
            raise ValueError('%s: set %r has no "records" list' % (path, name))
        for n, r in enumerate(records, 1):
            tag = r.get("tag") if isinstance(r, dict) else None
            if not isinstance(tag, str) or not tag.strip():
                raise ValueError("%s: set %r, record %d has no tag" % (path, name, n))
            new = r.get("superseded_by")
            over = r.get("status") == "superseded" and isinstance(new, str) and bool(new.strip())
            votes = r.get("why") in (None, "edition")
            seen.setdefault(_key(tag), []).append((tag, new if over else None, votes))
    found, one_set_only = {}, []
    for key, rows in seen.items():
        votes = [new for _tag, new, vote in rows if vote]
        agreed = votes and all(votes) and len({_key(new) for new in votes}) == 1
        if agreed and _key(votes[0]) != key:
            found[key] = (rows[0][0], votes[0])
        elif any(new for _tag, new, _vote in rows) and not agreed:
            one_set_only.append(rows[0][0])
    return found, sorted(one_set_only)


# ==== COPY from clinical-cme passage_editions.py: end ====


def gather_successors(root=B.ROOT, successors=None, checks=None):
    """The two sources as one map for `lapse`, the owner's rows over the checks', and what each
    gave: ({key: (tag, successor)}, {"confirmed": n, "checks": n}, one_set_only). The bank's own
    `successors.json` may be missing (an older bank): then it gives nothing. A file named with
    `--successors` must read."""
    path = successors or os.path.join(root, SUCCESSORS_FILE)
    confirmed = read_successors(path) if successors or os.path.isfile(path) else {}
    central, one_set_only = read_checks(checks) if checks else ({}, [])
    merged = {**central, **confirmed}
    counts = {"confirmed": len(confirmed), "checks": len(set(central) - set(confirmed))}
    return merged, counts, [t for t in one_set_only if _key(t) not in confirmed]


def lapse(root=B.ROOT, successors=None, date=None, dry_run=False, points=None):
    """Lapse the claims of the superseded tags. Returns {"lapsed": [ids], "by_tag": {tag: n},
    "written": [paths], "problems": [...]}. ValueError (bank.BankUnclean), and nothing written,
    when a line of the bank is refused as it is read (a claim the check leaves out would be lost
    on rewrite): the guard is the shared read's (bank.read_bank, clinical-cme#690). A dry run
    writes nothing, so it reads what passes."""
    parse_date(date)
    points = check.load_points() if points is None else points
    folders = [os.path.join(root, f) for f in (check.BANK_FOLDER, check.BANK_READINGS_FOLDER)]
    folders = [f for f in folders if os.path.isdir(f)]
    bank, order, _ = B.read_bank(root, points, partial=dry_run)
    by_tag, hit, titled = {}, set(), {}
    for n, c in enumerate(bank["claims"]):  # each title worked out once, not once a tag
        titled.setdefault(check._claim_title(c), []).append(n)
    for _, (tag, new) in sorted(successors.items()):
        if _key(tag) == _key(new):
            continue  # a claim from the successor stays
        claims = bank["claims"]
        places = titled.get(_key(tag), ())
        # only the kinds that lapse with a new edition go to the format's own transition, which
        # finds them by id: an id is one claim's in the whole bank (check.py, clinical-cme#689)
        eligible = [
            c
            for c in (claims[n] for n in places)
            if check.CLAIM_LAPSES.get(c.get("kind")) == "edition"
            and c["standing"] not in ("withdrawn", "lapsed")
        ]
        done = check.claims_reduce(
            {**bank, "claims": eligible}, {"type": "new_edition", "source": tag}, points=points
        )
        found = {c["id"]: c for c in done["claims"] if c["id"] in done["changed"]}
        if found:
            by_tag[tag] = len(found)
            hit |= set(found)
            # the claims as the transition left them: a signed one loses its signature's date
            claims = list(claims)
            for n in places:
                claims[n] = found.get(claims[n]["id"], claims[n])
            bank = {**bank, "claims": claims}
    written = []
    problems = []
    if hit and not dry_run:
        subs = {check.claim_subtopic(str(c.get("point"))) for c in bank["claims"] if c["id"] in hit}
        written = B.write_bank(bank, order, subs, root=root)
        problems, _ = check.check(folders, points=points, root=root)
    return {
        "lapsed": sorted(hit),
        "by_tag": by_tag,
        "written": written,
        "problems": problems,
    }


def _bank_folders(root):
    folders = [os.path.join(root, f) for f in (check.BANK_FOLDER, check.BANK_READINGS_FOLDER)]
    return [f for f in folders if os.path.isdir(f)]


def _subtopic(c):
    return check.claim_subtopic(str(c.get("point")))


def _read_one(bank, cid, reading, points):
    """(`bank` after the reducer's "read" of `reading`; whether it counted; the reducer's line)."""
    done = B.reduce(bank, {"type": "read", "reading": reading}, points=points)
    counted = cid in done["changed"]
    return (done if counted else bank), counted, done["log"][0]["text"]


def file_readings(root=B.ROOT, readings=None, dry_run=False, points=None, sampled=None):
    """File an audit's readings through the reducer. `readings`: the lines of a readings file
    (text), or None to apply only what `readings/` already holds. Returns the report (the
    module's text). ValueError, and nothing written, when the bank does not check clean before
    the change but for the standings this command settles. `sampled`: the file `sample` wrote, for the
    claims of it that came back unread."""
    points = check.load_points() if points is None else points
    folders = _bank_folders(root)
    before, _ = check.check(folders, points=points, root=root, standings=False)
    if before:
        raise ValueError("the bank does not check clean (%d problems); nothing filed" % len(before))
    bank, order, held = B.read_bank(root, points)
    start = {(_subtopic(c), c["id"]): c["standing"] for c in bank["claims"]}
    touched, applied = set(), []
    held = {sub: check.readings_by_claim(rs) for sub, rs in held.items()}
    # 1. the readings in readings/ that a standing does not show: the claim as its file holds
    # it, read again through the reducer by the readings that bind it, oldest first
    for c in list(bank["claims"]):
        sub = _subtopic(c)
        claim = B.bank_claim(c)
        mine = held.get(sub, {}).get(c["id"], ())
        due = check.claim_standing_due(claim, mine) if mine else None
        if not due:
            continue
        alone = check.new_bank([check.claim_record(claim)])
        for r in check.claim_counted_readings(claim, mine):
            alone = check.claims_reduce(alone, {"type": "read", "reading": r}, points=points)
        standing = alone["claims"][0]["standing"]
        if standing != due:  # the check and the reducer must name one standing
            raise ValueError(
                "claim %s: the reducer gives %s, the check %s" % (c["id"], standing, due)
            )
        bank = {
            **bank,
            "claims": [{**x, "standing": standing} if x is c else x for x in bank["claims"]],
        }
        applied.append(c["id"])
        touched.add(sub)
    # 2. the new readings, each counted by the reducer on its claim
    new, refused, dropped = [], [], 0
    for n, line in enumerate((readings or "").splitlines(), 1):
        if not line.strip():
            continue
        try:
            reading = json.loads(line)
        except ValueError:
            refused.append({"line": n, "why": "not JSON"})
            continue
        why = check.claim_reading_problems(reading, points=points)
        record = None
        if not why:
            sub, cid = check.claim_subtopic(reading["point"]), reading["claim"]
            record = B.find(bank, cid, reading["point"])
            if record is None:
                why = ["claim %s is not in the bank file of %s" % (cid, sub)]
            else:
                why = check.claim_reading_problems(reading, claim=record)
        if not why and reading["date"] > check.utc_today().isoformat():
            # a reading of a day to come would keep its claim out of the samples until then
            why = ["date: after today (UTC); a reading holds the day it was read"]
        if why:
            where = reading if isinstance(reading, dict) else {}
            refused.append(
                {"line": n, "claim": where.get("claim"), "point": where.get("point"), "why": why}
            )
            continue
        if any(x["who"] == reading["round"] for x in record["readings"]):
            dropped += 1  # a round's second reading of a claim
            continue
        bank, counted, text = _read_one(bank, cid, reading, points)
        if not counted:
            refused.append({"line": n, "claim": cid, "point": reading["point"], "why": [text]})
            continue
        if reading.get("same_as"):  # the other claim may lie in another sub-topic's file
            bank = check.claims_judged(bank, reading)
        new.append(json.loads(check.claim_reading_line(reading)))
        now = B.find(bank, cid, reading["point"])
        if any(now.get(k) != record.get(k) for k in ("standing", "same_fact")):
            touched.add(sub)
    unread = {"not_read": not_read(sampled, bank, new)} if sampled else {}  # before any write
    changed = {"corroborated": [], "contested": []}
    for c in bank["claims"]:
        if c["standing"] != start[(_subtopic(c), c["id"])]:
            changed.setdefault(c["standing"], []).append(c["id"])
    written, problems = [], []
    if (touched or new) and not dry_run:
        written = B.write_bank(bank, order, touched, new, root)
        problems, _ = check.check(folders or _bank_folders(root), points=points, root=root)
    return {
        "filed": len(new),
        "dropped": dropped,
        "refused": refused,
        "applied": len(applied),
        **unread,
        **{k: sorted(v) for k, v in changed.items()},
        "written": written,
        "problems": problems,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="The weekly audit: sample, file, pairs, rates and lapse."
    )
    parser.add_argument("--root", default=B.ROOT, help=argparse.SUPPRESS)
    sub = parser.add_subparsers(dest="command", required=True)
    s = sub.add_parser("sample", help="a stratified random sample of claims to read again")
    s.add_argument("--n", type=int, default=50)
    s.add_argument("--seed", required=True, help="YYYY-MM-DD")
    s.add_argument("--exclude-weeks", type=int, default=8)
    s.add_argument("--date", help="the window ends on this day (default: today)")
    s.add_argument("--out", required=True)
    f = sub.add_parser("file", help="file the readings that came back, through the reducer")
    f.add_argument("--readings", help="a file of readings, one a line (default: none new)")
    f.add_argument("--sample", help="what `sample` wrote: names its claims that have no reading")
    f.add_argument("--dry-run", action="store_true")
    q = sub.add_parser("pairs", help="claims that may state one fact, for a reader to judge")
    q.add_argument("--n", type=int, default=5)
    q.add_argument("--out", required=True)
    sub.add_parser("rates", help="how often a later reader disagreed, by kind of claim")
    p = sub.add_parser("lapse", help="lapse the claims of superseded guideline editions")
    p.add_argument("--successors", help="default: successors.json at the bank's root")
    p.add_argument("--checks", help="clinical-cme's templates/guideline_checks.json")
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
                "by_tier": out["by_tier"],
                "pool": out["pool"],
                "excluded_recent": out["excluded"],
                "ids": [c["id"] for c in out["claims"]],
            }
            with open(args.out, "w", encoding="utf-8") as fh:
                json.dump({**printed, "claims": out["claims"]}, fh, ensure_ascii=False, indent=1)
                fh.write("\n")
            print(json.dumps(printed))
            return 0
        if args.command == "pairs":
            if args.n < 1:
                raise ValueError("--n must be at least 1")
            out = pairs(args.root, args.n)
            with open(args.out, "w", encoding="utf-8") as fh:
                json.dump(out, fh, ensure_ascii=False, indent=1)
                fh.write("\n")
            ids = [[p["claim"], p["other"]] for p in out["pairs"]]
            print(json.dumps({**out, "pairs": ids}))
            return 0
        if args.command == "rates":
            print(json.dumps(rates(args.root), indent=1))
            return 0
        if args.command == "file":
            text = None
            if args.readings:
                try:
                    with open(args.readings, encoding="utf-8") as fh:
                        text = fh.read()
                except (OSError, UnicodeDecodeError) as e:
                    raise ValueError(
                        "cannot read %s: %s" % (args.readings, type(e).__name__)
                    ) from None
            out = file_readings(args.root, text, args.dry_run, sampled=args.sample)
            out["dry_run"] = args.dry_run
            print(json.dumps(out, indent=1))
            return 1 if out["problems"] else 0
        found, counts, one_set_only = gather_successors(args.root, args.successors, args.checks)
        out = lapse(args.root, found, args.date, args.dry_run)
    except ValueError as e:
        print("audit: %s" % e, file=sys.stderr)
        return 2
    out["lapsed_count"] = len(out["lapsed"])  # a guideline read whole gives hundreds of claims
    out["lapsed"] = out["lapsed"][:LAPSED_SHOWN]
    out["successors"] = counts
    out["one_set_only"] = one_set_only
    out["dry_run"] = args.dry_run
    out["date"] = args.date
    print(json.dumps(out, indent=1))
    return 1 if out["problems"] else 0


if __name__ == "__main__":
    sys.exit(main())
