#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""The nightly merge of the claims inbox into the bank (eliaseythorsson/clinical-cme#426, ADR
0033). Standard library only, Python 3.8+.

    python3 tools/merge_inbox.py DUMP.json [--refusals OUT.json] [--state STATE.json
                                 [--state-out NEXT.json]] [--at RUN_AT] [--no-resolve]

DUMP.json is what the nightly job read from the inbox page and the signing page, as data only:

    {"submissions": [{"path": "inbox/<submitter>/submissions/<id>", "updatedAt": "<the
                      database's time>", "data": {round, created, claims, readings,
                      [findings, disputed,] engine, checksum}},
                     ...],
     "signatures":  [{"id": "<doc id>", "data": {point, claim, action, note, edit, sign, at}},
                     ...],
     "deck":        {"audience", "rules", "read", "state", "page": [{"id", "data"}, ...],
                     "signatures": [{"id", "updatedAt", "data": {..., seen}}, ...]}}

Every submission, oldest `created` first: refused whole when it is not of the format's shape,
when it does not match its checksum (clinical-cme#498: it reached the inbox retyped, so one
changed character refuses all of it; one without a checksum is taken only from an engine that
wrote none, up to 8.13.0, and counted `unchecked`: bank.checksum_problem),
over 1 MB, or past 300 claims and readings from its submitter on its day (counted over the dump,
by the database's day: below);
each claim then enters with standing checked, `round` set from the submission's (the entry check
in submission mode, after its `subjects` that are not on the subject list are taken off: an
unknown label costs the label, not the claim, and the summary's `labels_dropped` names it; and
the resolved-address check of its url and full-text url: DNS here, never
in check.py; a host that resolves to no address, or to a private, loopback, link-local or
reserved one, refuses the claim); a claim whose url names a document the bank holds under one
title takes that title (`titled`: bank.bank_title, clinical-cme#447); a claim already in the
bank is passed over, and a new one under the id of a claim set aside under `quarantine/` is
refused (clinical-cme#700); each reading of a
bank claim is counted by `claims_reduce` `read` (corroborated, contested, a signed claim marked)
and appended to its readings file, a round's second reading of a claim dropped; a close's
`findings` and `disputed` (clinical-cme#713, #719) are checked by the format's
`claim_finding_problems` and `claim_disputed_problems` (a finding's host resolved too, its round
set to the submission's, a disputed claim in the bank) and kept in `candidates/`, never among
the claims, until the weekly task reads them (tools/candidates.py). Then every
signature, oldest `at` first (the owner's physician; `who` "owner"), the times compared as the
moments they name and not as they are written, an objection last at one moment
(check.claim_signature_key): sign → `review` agreed, signed on the date of `at`; withdraw →
`review` not agreed; dispute → an open dispute, written as
contested without a signature until it is signed again; edit → `edit` (`fields`, `sign`, `at`);
comment → `comment` (`note`, `at`): the pages' contract, as the engine applies signed.json
(#427). A comment is public by being a signature (a private one is a `private` document of the
signing page, which the job never reads); the note of a sign, withdraw or dispute is not merged;
nothing else of a signature document is read. `deck` (clinical-cme#757; optional) holds the
signatures the owner made on the back of a card in his own flashcard deck. Being his is not
enough: by default every member who may open a page may write its database. So one counts only
when nobody else may open the deck now (`audience`, get_artifact's `read`, is "owner"), its
database's rules (`rules`, as db_rules_get gives them) let only the owner write `signatures` and
`deck/signing`, and it was last written, by the database's clock (`updatedAt`), after those rules
came into force (`since` in `state`, the document `deck/signing` as the job found it). `read` is
the time the job wrote there before it listed them, `state.merged` the last run that merged them:
those made after `merged` and by `read` are applied with the signing page's in the order of `at`.
`page` is every signature on the signing page, merged or not: an entry older than one of those
already in the bank for the same claim is `superseded`, so a run that could not read the deck
never turns the order round. A sign or an edit counts only while the claim still says what the
card showed (`seen`), and never lifts a doubt: a contested, disputed, withdrawn or lapsed claim is
settled on the signing page, which shows why. An edit whose own time is in the claim's history, or
a comment the claim holds already, is in the bank already and is passed over, from either page: the
job keeps what was written after the last run's start, so an entry made while that run went on is
read twice. A sign, an edit or a comment dated more than a day after the run's (a day, for the time
zones) is refused: it would keep every reading from counting (clinical-cme#700). An objection is
taken whatever its time, and a submission's date that far ahead (a claim's `checked`, the `date` of
a reading, a finding or a disputed claim) becomes the run's day. After an edit the readings of the
wording it replaced do not corroborate the claim, whatever day they are dated (`_after_edits`): one
dated after it that agrees is not filed, one that disagrees makes it contested. `--deck-state-out`
writes what the job merges back into `deck/signing`: {merged, refused: {<doc id>: {why, reason}}},
those of earlier runs with it. Then check.py's check runs over the whole bank.

A submission is a submitter's, so nothing in one may stop the run (clinical-cme#688): a document
of any JSON type is refused by its shape before anything reads into it, and a submission the
merge raises on is refused whole ("could not be read", with the error's type), leaves nothing
of itself in the bank, and the run goes on. The fault may be the tools' own and not the
document's, so such a refusal is not final and not silent: the path goes into `retry` as a
checksum refusal does (read again next run, handled with a last refusal in its RETRY_RUNS-th
run) and is named in the summary's `unreadable`, which the job reports. A lone surrogate in a
path or a refusal is written as its JSON escape, so the summary, the refusals and the state can
always be written.

The bank is read before anything else, and a bank with a line the check refuses is not merged
into as it stands (bank.read_bank, clinical-cme#690): the touched files would be rewritten from
the lines that pass. The merge first sets the refused lines aside, word for word, under
`quarantine/` (tools/quarantine.py: at most QUARANTINE_MAX lines at once, with the readings of
a claim that goes, and only when the bank then checks clean), reads again and goes on; the
summary names them under `quarantined` and their files under `written`, and the job reports
them. When they cannot be set aside (too many at once, a fault that is not a line's: an id
in two files, or a write that fails: then every file is put back) nothing is written to the
bank and nothing handled: the refusals file is an empty list, no next state is written, the
summary holds only `problems` (the refused lines), `written` (empty) and `error`, and the
exit is 1.

A submitter's day is the day the page's database last wrote the submission (its `updatedAt` in
the dump, never the submission's own `created`), else the run's day.

Writes the touched claims and readings files, and the refusals ({submission: path, reason, at},
one a refused thing) to OUT.json; prints a summary (counts, the paths of the submissions and
signatures handled, check problems, `retry`: the paths refused whole for their checksum or as
`unreadable`: the paths the merge raised on; `quarantined`: the bank's own lines set aside;
`labels_dropped`: {submission, claim, dropped, labels} for each claim filed without some of its
labels).
With `--state` (a file holding the inbox page's `state/merged` data as the job read it; the
first night is the state the owner seeds, `{"last": null, "merged_ids": []}`, never a missing
file or document, so a state the job failed to read or save cannot shrink `merged_ids` to one
run's paths) the summary also holds `next_state`, what the job writes back once the merge is in
the bank (`next_state`, below), and `--state-out` writes it alone to a file. A missing file, or
a state that is not `{last, merged_ids[, retry]}` with `merged_ids` a list of paths and `retry`
an object of paths and run counts, is refused (exit 2). Exit 0 when the bank checks clean, 1 when it does not (open
no pull request then), 2 on a usage error."""

import argparse
import datetime as dt
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import bank as B  # noqa: E402 -- tools/bank.py, beside this file
import candidates as C  # noqa: E402 -- tools/candidates.py
import quarantine as Q  # noqa: E402 -- tools/quarantine.py
from bank import check  # noqa: E402

OWNER = "owner"
SUBMISSION_FIELDS = (
    "round",
    "created",
    "claims",
    "readings",
    "findings",  # a close's live findings (clinical-cme#713): candidates, never claims
    "disputed",  # a close's disputed claims (clinical-cme#719): candidates for a reading
    "engine",
    "checksum",
)
SIGNATURE_FIELDS = ("point", "claim", "action", "note", "edit", "sign", "at")
SEEN_FIELDS = ("statement", "locator", "url")  # not the source's title: the merge may correct it
DECK_ACTIONS = ("sign", "edit", "dispute")
DECK_PATHS = ("signatures", "deck/signing")
DOUBT = ("contested", "withdrawn", "lapsed")
AGAIN = "in the bank already"
REFUSED = {  # why the bank did not take an entry of the deck, as the card tells its owner
    "changed": "the claim has changed since the card was written",
    "doubt": "the claim is in doubt: settle it on your signing page, which shows every reading",
    "superseded": "a later entry on the claim stands",
    "early": "it was written before the deck was set up for signing: sign it again",
    "other": "a card is signed, edited or disputed, nothing else",
}
COUNTS = (
    "claims",
    "readings",
    "passed_over",
    "titled",
    "dropped_readings",
    "unchecked",
    "findings",
    "disputed",
)
ACTIONS = ("sign", "withdraw", "dispute", "edit", "comment")
REASONS_MAX = 25  # refusals logged per submission; the rest counted in one line
MERGED_IDS_MAX = 2000  # the paths `state/merged` keeps as handled; the oldest go first
RETRY_RUNS = 4  # runs a path in `retry` (checksum, unreadable) is read in before it is handled


def now():
    return (
        dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    )


def _shape(data):
    """Why a submission's document is not of the inbox's shape, or None."""
    if not isinstance(data, dict):
        return "not a JSON object"
    extra = sorted(set(data) - set(SUBMISSION_FIELDS))
    if extra:
        return "fields not in the inbox's format: %s" % ", ".join(extra)
    if not all(isinstance(data.get(k, []), list) for k in ("claims", "readings")):
        return "claims and readings are lists"
    if not all(isinstance(data.get(k, []), list) for k in ("findings", "disputed")):
        return "findings and disputed are lists"
    rnd = data.get("round")
    if rnd is not None and not (isinstance(rnd, str) and check.CLAIM_ROUND_RE.match(rnd)):
        return "round: an anonymous hash, 16 to 64 hex digits, or null"
    if not check.claim_at_ok(data.get("created")):
        return "created: an ISO time"
    return None


def _second(at):
    """A time to the second as it is compared, in UTC ("" when it names none)."""
    return (check.claim_at_key(at) or "")[:19]


def _by_today(item, field, at):
    """A submission's entry with the run's day for a date more than a day after it (a clock that
    runs fast): the entry was made by the time it is read here, so no day after that is true, and
    kept it would count as made after everything to come (clinical-cme#700)."""
    if isinstance(item, dict) and check.claim_ahead(item.get(field), at):
        return dict(item, **{field: at[:10]})
    return item


# Whether a submitted claim is filed with its `subjects`. Not yet: a plugin from before
# clinical-cme#848 refuses the whole file of a sub-topic when one claim in it has the field, so the
# owner turns this on once every install that reads the bank is updated (FORMAT.md, "Where a claim lives").
LABELS_TAKEN = False


def _known_labels(claim, labels):
    """(the claim with those of its `subjects` that are among `labels`, each once and at most
    CLAIM_SUBJECTS_MAX; those taken off). `labels` None: there is no list to hold them to."""
    named = claim.get("subjects") if isinstance(claim, dict) else None
    if labels is None or not isinstance(named, list):
        return claim, []
    known = [x for x in named if isinstance(x, str) and x in labels]
    kept = list(dict.fromkeys(known))[: check.CLAIM_SUBJECTS_MAX]
    if len(kept) == len(named):
        return claim, []
    claim = {k: v for k, v in claim.items() if k != "subjects"}
    if kept:
        claim["subjects"] = kept
    off = list(named)
    for x in kept:
        off.remove(x)
    return claim, off


AHEAD_WHY = "at: more than a day after this run; sign it again with the right date"
OLD_WORDS_WHY = "reading of %s: it agrees with the wording before a physician's edit in this run"


def _field(doc, name):
    """A sort key from `name` of a dump entry's `data`, which may be of any JSON type."""
    data = doc.get("data")
    return str(data.get(name, "")) if isinstance(data, dict) else ""


def dumps(value):
    """`value` as the JSON the run writes. A lone surrogate (a submitter can put one in a path,
    an id or any text, as `"\\ud800"`) cannot be encoded: it is written as its JSON escape, so
    the text read back is the same and no output of the run fails on it."""
    text = json.dumps(value, ensure_ascii=False, indent=1)
    return text.encode("utf-8", "backslashreplace").decode("utf-8")


def _submitter(path):
    parts = str(path).split("/")
    return (
        parts[1] if len(parts) == 4 and parts[0] == "inbox" and parts[2] == "submissions" else None
    )


def rules_ok(rules):
    """Whether the deck's database lets only its owner read and write DECK_PATHS."""
    if not isinstance(rules, list) or not all(isinstance(r, dict) for r in rules):
        return False
    held = set()
    for r in rules:
        path = str(r.get("path") or "").strip("/")
        for p in DECK_PATHS:
            if path == p or path.startswith(p + "/"):
                if r.get("read") != "owner" or r.get("write") != "owner":
                    return False
                if path == p:
                    held.add(p)
    return held == set(DECK_PATHS)


def _listed(rows, *times):
    return isinstance(rows, list) and all(
        isinstance(r, dict) and all(check.claim_at_ok(r.get(k)) for k in times) for r in rows
    )


def deck_signatures(dump):
    """(the deck's signatures to merge in this run, why none is read or None) of the dump's `deck`
    (clinical-cme#757; the comment above), times compared to the second. An entry whose `at` is not
    a time is among them, and one written before `since`, to be refused by name."""
    deck = dump.get("deck")
    if deck is None:
        return [], None
    if not isinstance(deck, dict):
        return [], "deck: not an object"
    if deck.get("audience") != "owner":
        return [], "deck: open to others than its owner, so none of its signatures is read"
    if not rules_ok(deck.get("rules")):
        return (
            [],
            "deck: its database's rules do not keep its signatures to the owner: none is read",
        )
    state = deck.get("state") if isinstance(deck.get("state"), dict) else {}
    if state.get("setting_up"):
        return (
            [],
            "deck: its set-up for signing was not finished, so none of its signatures is read",
        )
    since, read, merged = state.get("since"), deck.get("read"), state.get("merged")
    if not check.claim_at_ok(since) or not check.claim_at_ok(read):
        return [], "deck: read, and its state's since, are ISO times"
    if merged is not None and not check.claim_at_ok(merged):
        return [], "deck: its state's merged, an ISO time or null"
    if not _listed(deck.get("signatures"), "updatedAt") or not _listed(deck.get("page")):
        return [], "deck: its signatures with their updatedAt, and page, the signing page's"
    out = []
    for sig in deck["signatures"]:
        at = _field(sig, "at")
        if check.claim_at_ok(at) and (
            _second(at) > _second(read) or (merged is not None and _second(at) <= _second(merged))
        ):
            continue
        out.append(sig)
    return out, None


def deck_state(dump, refused):
    """What the job merges back into `deck/signing`: `merged`, and why each entry still in the deck
    was not taken, in this run or an earlier one."""
    deck = dump["deck"]
    before = deck["state"].get("refused")
    there = {str(s.get("id")) for s in deck["signatures"]}
    kept = {k: v for k, v in before.items() if k in there} if isinstance(before, dict) else {}
    return {"merged": deck["read"], "refused": dict(kept, **refused)}


def merged_on_page(dump, run_at):
    """{claim: the time of the latest signing-page entry on it that an earlier run merged}; not one
    dated so far ahead of this run (`run_at`) that it was refused."""
    now = {str(s.get("id")) for s in dump.get("signatures") or [] if isinstance(s, dict)}
    out = {}
    for sig in dump["deck"]["page"]:
        data = sig.get("data") if isinstance(sig.get("data"), dict) else {}
        at, cid = data.get("at"), data.get("claim")
        if str(sig.get("id")) in now or data.get("action") == "comment" or not isinstance(cid, str):
            continue
        if data.get("action") not in check.CLAIM_OBJECTIONS and check.claim_ahead(at, run_at):
            continue
        if data.get("action") in ACTIONS and check.claim_at_ok(at):
            out[cid] = max(out.get(cid, ""), _second(at))
    return out


def merge(dump, root=B.ROOT, resolver=B.resolve, points=None, at=None):
    """Merge `dump` into the bank under `root`. Returns (summary, refusals)."""
    at = at or now()
    points = check.load_points() if points is None else points
    aside = {"quarantined": [], "written": []}
    try:
        bank, order, on_file = B.read_bank(root, points)
    except B.BankUnclean as e:  # set the refused lines aside and read again, or stop
        aside = Q.quarantine(root, points, at=at)
        if aside["error"] or not aside["quarantined"]:
            raise B.BankUnclean(e.problems, aside["error"]) from None
        bank, order, on_file = B.read_bank(root, points)
    set_aside = Q.ids_set_aside(root)  # this run's too: no new claim takes such an id (#700)
    titles = B.bank_titles(bank)  # as the bank was before this run's claims
    refusals, touched, new_readings, cache = [], set(), [], {}
    out = {
        "submissions": [],
        "signatures": [],
        "claims": 0,
        "readings": 0,
        "passed_over": 0,
        "titled": 0,
        "dropped_readings": 0,
        "unchecked": 0,
        "findings": 0,
        "disputed": 0,
        "signed": 0,
        "refused": 0,
        "retry": [],
        "unreadable": [],
        "quarantined": aside["quarantined"],
        "labels_dropped": [],
    }

    def refuse(where, reason):
        refusals.append({"submission": where, "reason": reason[:300], "at": at})

    held = {"findings": [], "disputed": []}  # the run's candidates, written after the bank
    subs = [s for s in dump.get("submissions") or [] if isinstance(s, dict)]
    subs.sort(key=lambda s: _field(s, "created"))
    day_counts = {}

    def one(bank, sub, path):
        """(the bank after one submission, what it adds to the run: `got`). It changes nothing
        of the run itself, so a submission it raises on leaves nothing behind."""
        got = dict.fromkeys(COUNTS, 0)
        got.update(why=[], retry=False, day=None, filed=[], touched=set(), labels=[])
        got["candidates"] = {"findings": [], "disputed": []}
        data = sub.get("data")
        who = _submitter(path)
        why = "not a submission's path" if who is None else _shape(data)
        if why:
            got["why"].append("refused whole: " + why)
            return bank, got
        why, unchecked = B.checksum_problem(data)  # as it was sent, before anything is changed
        if why:
            got["why"].append("refused whole: " + why)
            got["retry"] = True  # read again next run, not handled (clinical-cme#577)
            return bank, got
        claims, readings = data.get("claims") or [], data.get("readings") or []
        findings, disputed = data.get("findings") or [], data.get("disputed") or []
        lines = len(claims) + len(readings) + len(findings) + len(disputed)
        # a lone surrogate has no UTF-8: counted as the three bytes it would take
        size = len(json.dumps(data, ensure_ascii=False).encode("utf-8", "surrogatepass"))
        stamp = sub.get("updatedAt")  # the database's time, not the submitter's word
        stamp = stamp if check.claim_at_ok(stamp) else at
        day = (who, stamp[:10])
        refused = check.bank_submission_problems(size, lines, today=day_counts.get(day, 0))
        if refused:
            got["why"].append("refused whole: " + "; ".join(refused))
            return bank, got
        got["day"] = (day, lines)
        got["unchecked"] = 1 if unchecked else 0
        reasons, rnd = [], data.get("round")
        for claim in claims:
            if isinstance(claim, dict) and rnd:
                claim = dict(claim, round=rnd)  # the submission's round, whatever the line says
            claim = _by_today(claim, "checked", at)
            cid = claim.get("id") if isinstance(claim, dict) else None
            claim, off = _known_labels(
                claim, check.load_subjects() if LABELS_TAKEN else frozenset()
            )
            found = check.claim_problems(
                claim, points=points, submission=True, subjects=check.load_subjects()
            )
            if not found:
                found = B.claim_hosts_problems(claim, resolver, cache)
            if found:
                reasons.append("claim %s: %s" % (cid, "; ".join(found)))
                continue
            title = B.bank_title(titles, claim)
            if title:  # the bank's title for a document it holds (clinical-cme#447)
                claim = dict(claim, source=dict(claim["source"], title=title))
                got["titled"] += 1
            if B.find(bank, cid) is not None:
                got["passed_over"] += 1
                continue
            if cid in set_aside:
                reasons.append(Q.SET_ASIDE_WHY % ("claim", cid, set_aside[cid]))
                continue
            bank = check.claims_reduce(
                bank, {"type": "submit", "who": rnd, "claim": claim}, points=points
            )
            if bank["changed"]:
                got["claims"] += 1
                if off:  # only what is written as a label is: the rest is a submitter's own text
                    named = [x for x in off if check.claim_subject_ok(x)][
                        : check.CLAIM_SUBJECTS_MAX
                    ]
                    got["labels"].append(
                        {"submission": path, "claim": cid, "dropped": len(off), "labels": named}
                    )
                got["touched"].add(check.claim_subtopic(claim["point"]))
            else:
                reasons.append("claim %s: %s" % (cid, bank["log"][0]["text"]))
        for reading in readings:
            reading = _by_today(reading, "date", at)
            found = check.claim_reading_problems(reading, points=points)
            if not found and reading.get("round") != rnd:
                found = ["round: not the submission's round"]
            record = None
            if not found:
                record = B.find(bank, reading["claim"], reading["point"])
                if record is None:
                    found = [
                        "claim %s is not in the bank file of %s"
                        % (reading["claim"], check.claim_subtopic(reading["point"]))
                    ]
                else:
                    found = check.claim_reading_problems(reading, claim=record)
            cid = reading.get("claim") if isinstance(reading, dict) else None
            if found:
                reasons.append("reading of %s: %s" % (cid, "; ".join(found)))
                continue
            if any(x["who"] == reading["round"] for x in record["readings"]):
                got["dropped_readings"] += 1  # a round's second reading of a claim
                continue
            bank = check.claims_reduce(bank, {"type": "read", "reading": reading}, points=points)
            if not bank["changed"]:
                reasons.append("reading of %s: %s" % (cid, bank["log"][0]["text"]))
                continue
            got["readings"] += 1
            got["filed"].append((path, json.loads(check.claim_reading_line(reading))))
            got["touched"].add(check.claim_subtopic(reading["point"]))
        # the close's candidates (clinical-cme#713, #719): kept apart from the bank's claims
        # until the weekly task has read them (tools/candidates.py)
        for finding in findings:
            if isinstance(finding, dict) and rnd:
                finding = dict(finding, round=rnd)
            finding = _by_today(finding, "date", at)
            fid = finding.get("id") if isinstance(finding, dict) else None
            found = check.claim_finding_problems(finding, points=points)
            if not found:
                found = B.claim_hosts_problems(check.claim_from_finding(finding), resolver, cache)
            if found:
                reasons.append("finding %s: %s" % (fid, "; ".join(found)))
                continue
            if B.find(bank, fid) is not None or fid in [
                f["id"] for f in got["candidates"]["findings"]
            ]:
                got["passed_over"] += 1
                continue
            if fid in set_aside:
                reasons.append(Q.SET_ASIDE_WHY % ("finding", fid, set_aside[fid]))
                continue
            got["candidates"]["findings"].append(finding)
        for entry in disputed:
            entry = _by_today(entry, "date", at)
            cid = entry.get("claim") if isinstance(entry, dict) else None
            found = check.claim_disputed_problems(entry, points=points)
            if not found and entry.get("round") != rnd:
                found = ["round: not the submission's round"]
            if not found and B.find(bank, cid, entry["point"]) is None:
                found = [
                    "claim %s is not in the bank file of %s"
                    % (cid, check.claim_subtopic(entry["point"]))
                ]
            if found:
                reasons.append("disputed %s: %s" % (cid, "; ".join(found)))
                continue
            got["candidates"]["disputed"].append(entry)
        got["why"] = reasons[:REASONS_MAX]
        if len(reasons) > REASONS_MAX:
            got["why"].append("and %d more refused" % (len(reasons) - REASONS_MAX))
        return bank, got

    for sub in subs:
        path = str(sub.get("path"))
        out["submissions"].append(path)
        try:
            bank, got = one(bank, sub, path)
        except Exception as e:  # whatever a submitter's document raises, or a fault of ours
            refuse(
                path,
                "refused whole: could not be read (%s); read again next run" % type(e).__name__,
            )
            for name in ("retry", "unreadable"):  # not handled: never final without a report
                if path not in out[name]:
                    out[name].append(path)
            continue
        for reason in got["why"]:
            refuse(path, reason)
        if got["retry"] and path not in out["retry"]:
            out["retry"].append(path)
        if got["day"]:
            day, n = got["day"]
            day_counts[day] = day_counts.get(day, 0) + n
        for name in COUNTS:
            out[name] += got[name]
        out["labels_dropped"].extend(got["labels"])
        new_readings.extend(got["filed"])
        touched.update(got["touched"])
        for name in ("findings", "disputed"):
            held[name].extend(got["candidates"][name])

    sigs = [("signatures", s) for s in dump.get("signatures") or [] if isinstance(s, dict)]
    on_deck, why = deck_signatures(dump)
    if why:
        refuse("deck-signatures", why)
    sigs += [("deck-signatures", s) for s in on_deck]
    sigs.sort(key=lambda s: check.claim_signature_key(_field(s[1], "action"), _field(s[1], "at")))
    edited = set()
    deck_refused, page_said = {}, merged_on_page(dump, at) if on_deck else {}
    for page, sig in sigs:
        where = "%s/%s" % (page, sig.get("id"))
        out["signatures"].append(where)
        raw = sig.get("data") if isinstance(sig.get("data"), dict) else {}
        data = {k: raw[k] for k in SIGNATURE_FIELDS if k in raw}  # nothing else is read
        on_card = page == "deck-signatures"
        kind = None
        if on_card:
            early = _second(sig["updatedAt"]) < _second(dump["deck"]["state"]["since"])
            kind = "early" if early else _card_problem(bank, data, raw.get("seen"), page_said)
        if kind == AGAIN:
            continue
        if kind:
            why = "signature of %s: %s" % (data.get("claim"), REFUSED[kind])
        else:
            bank, why, sub = _signature(bank, data, points, resolver, cache, at)
        if why:
            refuse(where, why)
            if on_card:
                reason = REFUSED[kind] if kind else why[:300]
                deck_refused[str(sig.get("id"))] = {"why": kind or "other", "reason": reason}
            continue
        if sub:
            out["signed"] += 1
            touched.add(sub)
            if data["action"] == "edit":
                edited.add(data["claim"])

    bank, new_readings, gone, old = _after_edits(bank, edited, on_file, new_readings)
    out["readings"] -= len(old)
    for path, reading in old:
        refuse(path, OLD_WORDS_WHY % reading["claim"])

    # the candidates as they stood: a line out of form is a problem, not dropped unseen by `add`
    unclean = C.read(root, points)[2]
    written = B.write_bank(bank, order, touched, [r for _, r in new_readings], root, gone)
    added, rels = C.add(root, held["findings"], held["disputed"], points)
    out["findings"], out["disputed"] = added["findings"], added["disputed"]
    written += [r.replace(os.sep, "/") for r in rels]
    problems, _ = check.check(
        [
            p
            for p in (
                os.path.join(root, check.BANK_FOLDER),
                os.path.join(root, check.BANK_READINGS_FOLDER),
            )
            if os.path.isdir(p)
        ],
        points=points,
        root=root,
    )
    problems += unclean + C.read(root, points)[2]
    written = aside["written"] + [p for p in written if p not in aside["written"]]
    out.update(written=written, problems=problems, refused=len(refusals))
    if dump.get("deck") is not None:
        out["deck_state"] = None if deck_signatures(dump)[1] else deck_state(dump, deck_refused)
    return out, refusals


def _after_edits(bank, edited, on_file, new):
    """(bank, new readings to file, those on file to take out, new ones not filed) once this run
    has edited the claims `edited`. `on_file`: {sub-topic: [reading]} as read; `new`: [(submission,
    reading)].

    Every reading here was made before the edit reached the bank, whatever day it is dated, so
    it read the wording the edit replaced; the bank counts the readings dated after an edit as
    readings of the new one. One that agrees says nothing of the new wording: it is not filed, and
    one on file is taken out (git keeps it), so it never corroborates what nobody read. One that
    disagrees is counted: the edit may have left what it found (a locator corrected, say) or have
    been read by the owner's own round, and contested only holds the claim back until he has
    looked. A signed claim stays signed, as with any reading."""
    gone, old = [], []
    for cid in sorted(edited):
        record = B.find(bank, cid)
        if record is None:
            continue
        sub = check.claim_subtopic(str(record["point"]))
        claim, held = B.bank_claim(record), on_file.get(sub, [])
        late = check.claim_counted_readings(claim, held + [r for _, r in new])
        agreed = [r for r in late if r["verdict"] == "agree"]
        gone += [r for r in held if r in agreed]
        old += [(p, r) for p, r in new if r in agreed]
        new = [(p, r) for p, r in new if r not in agreed]
        due = check.claim_standing_due(claim, [r for r in late if r not in agreed])
        if due:
            bank = {
                **bank,
                "claims": [dict(c, standing=due) if c["id"] == cid else c for c in bank["claims"]],
            }
    return bank, new, gone, old


STATE_FIELDS = ("last", "merged_ids", "retry")


def state_problem(state):
    """Why `state` is not the inbox page's `state/merged` data, or None. A damaged state is
    refused, never read as empty: it would rewrite `merged_ids` with one run's paths. Every
    state ever written holds `last` and `merged_ids`, so a state without either (an empty
    object, the database's envelope, a wrapper around the data) is not one."""
    if not isinstance(state, dict):
        return "the state is state/merged's data, a JSON object"
    if "last" not in state or "merged_ids" not in state:
        return "the state's last and merged_ids are missing: not state/merged's data"
    extra = sorted(set(state) - set(STATE_FIELDS))
    if extra:
        return "the state holds fields not of state/merged: %s" % ", ".join(extra)
    last = state.get("last")
    if last is not None and not check.claim_at_ok(last):
        return "the state's last: an ISO time or null"
    ids = state["merged_ids"]
    if not (isinstance(ids, list) and all(isinstance(p, str) for p in ids)):
        return "the state's merged_ids: a list of paths"
    retry = state.get("retry", {})
    if not (
        isinstance(retry, dict)
        and all(
            type(n) is int and 1 <= n < RETRY_RUNS  # a bool is not a count
            for n in retry.values()
        )
    ):
        return "the state's retry: an object of paths and run counts, 1 to %d" % (RETRY_RUNS - 1)
    return None


def next_state(state, summary, at):
    """(the inbox page's `state/merged` after a run whose merge reached the bank, the paths
    refused for their checksum for the last time, the paths of `retry` the run did not read)
    (clinical-cme#577). `state` has passed `state_problem`.

    `last` is the run's time. A path the run refused for its checksum, or could not read
    (clinical-cme#688), is not handled: it stays
    out of `merged_ids` and goes into `retry` with the count of runs that refused it, and the
    next run reads it whatever the document's `updatedAt`. So a submitter's re-post to the same
    path is merged, and so is a document the job itself copied wrongly into the dump (the page's
    copy unchanged, so `updatedAt` alone would never bring it back). A path refused in
    RETRY_RUNS runs is handled then, with a last refusal, so a document that really does not
    match is not read and logged for ever. A `retry` path the run did not read leaves `retry`
    and is named (gone from the page, or left out of the dump by mistake: the job reports it).
    `merged_ids` keeps the old ids, then every path the run handled, each once in its last
    place, the last MERGED_IDS_MAX."""
    before = state.get("retry") or {}
    read = set(summary.get("submissions") or [])
    unread = [p for p in before if p not in read]
    retry, ended = {}, []
    for path in summary.get("retry") or []:
        runs = before.get(path, 0) + 1
        if runs >= RETRY_RUNS:
            ended.append(path)
        else:
            retry[path] = runs
    ids = list(state.get("merged_ids") or []) + list(summary.get("submissions") or [])
    seen, kept = set(retry), []
    for path in reversed(ids):  # the last copy of a path is the one kept, in its place
        if path not in seen:
            seen.add(path)
            kept.append(path)
    kept.reverse()
    return {"last": at, "merged_ids": kept[-MERGED_IDS_MAX:], "retry": retry}, ended, unread


def _says(record, seen):
    """Whether the bank's claim still says what the card showed (`seen`)."""

    def flat(v):
        return " ".join(str(v or "").split())

    return isinstance(seen, dict) and all(
        flat(record.get(k)) == flat(seen.get(k)) for k in SEEN_FIELDS
    )


def _card_problem(bank, data, seen, page_said):
    """Why an entry made on a card of the owner's deck does not count, one of REFUSED, or AGAIN; None
    when it does, or when _signature refuses it by name."""
    action, cid, point, at = (data.get(k) for k in ("action", "claim", "point", "at"))
    record = B.find(bank, cid, point) if isinstance(cid, str) and isinstance(point, str) else None
    if action not in DECK_ACTIONS:
        return "other"
    if not check.claim_at_ok(at) or record is None:
        return None
    if page_said.get(cid, "") > _second(at):
        return "superseded"
    if action == "dispute":
        return None  # it only holds back
    then = [h for h in record.get("history") or [] if _second(h.get("at")) >= _second(at)]
    if action == "edit" and _edit_held(record, data.get("edit"), at, _second):
        return AGAIN
    if record.get("standing") in DOUBT or record.get("dispute"):
        return "doubt"
    if _says(record, seen):
        return None
    return "superseded" if then and _says(dict(record, **then[0]), seen) else "changed"


def _edit_held(record, fields, at, moment=check.claim_at_key):
    """Whether the claim's history holds this very edit: one of its time (as `moment` compares
    times) that left the claim with these values. None when an edit of that time left others."""
    history = record.get("history") or []
    states = history[1:] + [record]  # what each edit in the history made of the claim
    same = [s for h, s in zip(history, states) if moment(h.get("at")) == moment(at)]
    if not same:
        return False
    fields = fields if isinstance(fields, dict) else {}
    return any(all(s.get(k) == v for k, v in fields.items()) for s in same) or None


def _signature(bank, data, points, resolver, cache, run_at):
    """(bank, why refused or None, sub-topic or None when the bank holds it already) after one
    signature; `run_at`: the run's time."""
    action, cid, point, at = (
        data.get("action"),
        data.get("claim"),
        data.get("point"),
        data.get("at"),
    )
    if action not in ACTIONS:
        return bank, "signature: action one of %s" % ", ".join(ACTIONS), None
    if not check.claim_at_ok(at):
        return bank, "signature: at, an ISO time", None
    if not (isinstance(point, str) and check.CLAIM_POINT_RE.match(point)):
        return bank, "signature: point, the claim's point", None
    record = B.find(bank, cid, point)
    if record is None:
        return bank, "signature: no claim %s in the bank file of %s" % (cid, point), None
    sub = check.claim_subtopic(point)
    note = data.get("note")
    if action in ("dispute", "comment") and not (isinstance(note, str) and note.strip()):
        return bank, "signature: a %s needs its note" % action, None
    if action not in check.CLAIM_OBJECTIONS and check.claim_ahead(at, run_at):
        return bank, "signature of %s: %s" % (cid, AHEAD_WHY), None
    if action == "comment" and {"at": at, "note": note.strip()} in (record.get("comments") or []):
        return bank, None, None
    if action == "edit":
        held = _edit_held(record, data.get("edit"), at)
        if held:
            return bank, None, None
        if held is None:
            return bank, "edit of %s: another edit of the same moment stands" % cid, None
    steps = []
    if action == "sign":
        steps.append({"type": "review", "agree": True, "date": at[:10]})
    elif action == "withdraw":
        steps.append({"type": "review", "agree": False, "date": at[:10]})
    elif action == "dispute":
        if not record.get("dispute"):
            steps.append({"type": "dispute"})
    elif action == "edit":
        fields = data.get("edit") if isinstance(data.get("edit"), dict) else {}
        if not fields or set(fields) - set(check.CLAIM_EDITABLE):
            return (
                bank,
                "signature: an edit changes only %s" % ", ".join(check.CLAIM_EDITABLE),
                None,
            )
        for name in ("url", "fulltext_url"):
            if fields.get(name) is not None:
                found = B.host_problems(name, fields[name], resolver, cache)
                if found:
                    return bank, "edit of %s: %s" % (cid, "; ".join(found)), None
        steps.append({"type": "edit", "fields": fields, "sign": data.get("sign") is True})
    elif action == "comment":
        steps.append({"type": "comment", "note": note.strip()})
    for step in steps:
        step.setdefault("at", at)
        step.update(who=OWNER, id=record["id"])
        before = bank
        bank = check.claims_reduce(bank, step, clinicians=(OWNER,), points=points)
        if not bank["changed"]:
            return before, "signature of %s: %s" % (cid, bank["log"][0]["text"]), None
    return bank, None, sub


def main(argv=None):
    parser = argparse.ArgumentParser(description="Merge the claims inbox into the bank.")
    parser.add_argument("dump", help="the inbox's new submissions and signatures, as JSON")
    parser.add_argument("--refusals", help="write the refusals here, as a JSON list")
    parser.add_argument(
        "--state",
        help="a file holding state/merged's data as read; adds next_state",
    )
    parser.add_argument("--state-out", help="with --state: write next_state alone here")
    parser.add_argument(
        "--deck-state-out", help="write the deck's next deck/signing here, when the dump has a deck"
    )
    parser.add_argument("--at", help="the run's time (RUN_AT), ISO; default now")
    parser.add_argument("--root", default=B.ROOT, help=argparse.SUPPRESS)
    parser.add_argument(
        "--no-resolve", action="store_true", help="skip the DNS check (tests only, never the job)"
    )
    args = parser.parse_args(argv)
    try:
        with open(args.dump, encoding="utf-8") as fh:
            dump = json.load(fh)
    except (OSError, ValueError) as e:
        parser.error("cannot read %s: %s" % (args.dump, e))
    if not isinstance(dump, dict):
        parser.error("the dump is a JSON object with submissions and signatures")
    if args.at is not None and not check.claim_at_ok(args.at):
        parser.error("--at: an ISO time, as RUN_AT")
    if args.state_out and not args.state:
        parser.error("--state-out needs --state")
    state = None
    if args.state:  # a missing file is an error, never the first night
        try:
            with open(args.state, encoding="utf-8") as fh:
                state = json.load(fh)
        except (OSError, ValueError) as e:
            parser.error("cannot read the state %s: %s" % (args.state, e))
        why = state_problem(state)
        if why:
            parser.error(why)
    resolver = (lambda host: ["93.184.216.34"]) if args.no_resolve else B.resolve
    at = args.at or now()
    try:
        out, refusals = merge(dump, root=args.root, resolver=resolver, at=at)
    except B.BankUnclean as e:  # nothing was written, nothing handled: no next state
        if args.refusals:  # the job adds its own refusal to this file (nightly_prompt.md)
            with open(args.refusals, "w", encoding="utf-8") as fh:
                fh.write(dumps([]))
        print(dumps({"problems": e.problems, "written": [], "error": str(e)}))
        return 1
    if args.state:
        out["next_state"], ended, out["retry_unread"] = next_state(state, out, at)
        for path in ended:
            refusals.append(
                {
                    "submission": path,
                    "reason": "refused for its checksum, or not read, in %d runs: handled, "
                    "not read again" % RETRY_RUNS,
                    "at": at,
                }
            )
        out["retry_ended"], out["refused"] = ended, len(refusals)
        if args.state_out:
            with open(args.state_out, "w", encoding="utf-8") as fh:
                fh.write(dumps(out["next_state"]))
    if args.deck_state_out and out.get("deck_state"):
        with open(args.deck_state_out, "w", encoding="utf-8") as fh:
            fh.write(dumps(out["deck_state"]))
    if args.refusals:
        with open(args.refusals, "w", encoding="utf-8") as fh:
            fh.write(dumps(refusals))
    print(dumps(out))
    return 1 if out["problems"] else 0


if __name__ == "__main__":
    sys.exit(main())
