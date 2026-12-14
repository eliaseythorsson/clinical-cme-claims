#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Elias Eythorsson. The claims (claims/), the readings (readings/) and
# FORMAT.md are CC BY-NC 4.0: LICENSE.md.
"""The claims bank's check (eliaseythorsson/clinical-cme#400, #421). Standard library only,
Python 3.8+.

    python3 check.py                      every bank file under claims/ and readings/
    python3 check.py PATH...              these bank files, or the bank files in these folders
    python3 check.py --submission [FILE...] [--readings FILE...] [--submitted-today N]
                                          one submitter's submission: claims of any points,
                                          standing checked, and readings of bank claims; N: how
                                          many claims and readings they submitted earlier today
    python3 check.py --cut-points BLUEPRINT --commit SHA
                                          write decision_points.txt from a blueprint.json

It refuses a claim without a source or a url; a url (or a full-text url) that is not https or
names a private, loopback or link-local address; a statement over 500 characters; markup or a
link in any of a claim's text; text that addresses a model; an unknown decision point: a
sub-topic the blueprint does not have, or a numbered point (RHEUM-01b#4) the sub-topic does not
have (against decision_points.txt, cut from the default blueprint, so that the check runs
offline); an anchor over 12 words; in a submission, a standing above checked or a signature; in a
bank file, a claim of another sub-topic than the file's, an id twice, a file elsewhere than
claims/<DOMAIN>/<sub-topic>.jsonl. A reading (readings/<DOMAIN>/<sub-topic>.jsonl, or a
submission's) must read a claim of the bank's file of its sub-topic, name its round as an
anonymous hash, not be by the round that wrote the claim, come once a round, and say what it read
when it disagrees. A submission over 1 MB, or one that takes its submitter past 300 claims and
readings in a day, is refused whole. FORMAT.md says the same in words. Exit 0 when nothing is
wrong, 1 when anything is, 2 on a usage error.

The rules between the two COPY lines below are a copy, word for word, of the sections "a claim's
fields" up to "what a round may do" (the format, the entry check, the bank's files, readings, a
submission, and the standing transitions `claims_reduce`, which the tools in tools/ use) of the
engine module that is their source of truth:
plugins/clinical-cme/skills/clinical-cme/scripts/cme_engine/claims_format.py in
eliaseythorsson/clinical-cme. Change them there first, then paste them here;
tests/test_parity.py compares the two (the workflow checks out clinical-cme for it)."""

import argparse
import copy
import ipaddress
import json
import os
import re
import sys
from urllib.parse import urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
POINTS_FILE = os.path.join(HERE, "decision_points.txt")
BLUEPRINT_PATH = "plugins/clinical-cme/skills/clinical-cme/templates/blueprint.json"

# ==== COPY from clinical-cme cme_engine/claims_format.py: begin ====
# ---------------------------------------------------------------- a claim's fields
#
# A claim is one fact in our own words, read on a fetched page, for one decision point. Its
# `point` is the sub-topic's id (RHEUM-01b; a topic's own where it has no sub-topics), followed,
# when the claim is for one of the sub-topic's numbered decision points (the blueprint's `points`,
# from 1), by `#` and its number: RHEUM-01b#2. Every
# field of CLAIM_FIELDS is required, except `anchor` for a claim from the library (issue #406: the
# anchor would be the publisher's wording). CLAIM_OPTIONAL fields may be left out: `fact` is a
# short label of the fact, the same on two claims that state it from different sources (the
# prototype's `fact`; `claim_uses` finds a second independent source by it); `fulltext_url` an
# open full-text copy of the source (https, no private address; issue #421); `round` the round
# that wrote it, as an anonymous hash of the learner's store and round id (never a name), so that
# a reading from that round does not count; `signed` the date of its latest signature, which the
# weekly demote rule counts readings from (ADR 0033), kept on a signed claim and on one demoted
# from signed to contested; `history` the earlier versions of a claim a physician edited (issue
# #427: each the edited fields as they were, `until` the date of the edit, and its `signed` when
# it had one; the claim keeps its id); `comments` a physician's comments on it (`date`, `text`),
# shown on the signing page, never in a round. Neither is in a submission. No other field is
# allowed, so nothing about a learner reaches a bank file.

CLAIM_FIELDS = (
    "id",
    "point",
    "statement",
    "kind",
    "tier",
    "source",
    "url",
    "locator",
    "anchor",
    "standing",
    "origin",
    "checked",
)
CLAIM_OPTIONAL = ("fact", "fulltext_url", "round", "signed", "history", "comments")
CLAIM_EDITABLE = ("statement", "source", "url", "fulltext_url", "locator")  # a physician's edit
CLAIM_HISTORY_MAX = 50  # earlier versions kept
CLAIM_COMMENTS_MAX = 100  # comments kept
CLAIM_COMMENT_MAX = 1000  # characters
CLAIM_SOURCE_FIELDS = ("title", "body", "year")  # year: an integer, or null when the page has none
CLAIM_KINDS = (
    "recommendation",
    "dose",
    "threshold",
    "test_accuracy",
    "trial_result",
    "mechanism",
    "epidemiology",
)
CLAIM_TIERS = {
    1: "guideline or product text",
    2: "trial or systematic review",
    3: "review, open textbook, society page",
}
CLAIM_STANDINGS = ("checked", "corroborated", "signed", "contested", "withdrawn", "lapsed")
CLAIM_SUBMISSION_STANDINGS = ("checked",)  # a submission enters as checked at most
CLAIM_ORIGINS = ("round", "library")
CLAIM_STATEMENT_MAX = 500  # characters (the owner raised it from 300 on 2026-12-13)
CLAIM_ANCHOR_MAX_WORDS = 12
CLAIM_FACT_MAX = 80  # characters
CLAIM_TEXT_MAX = 300  # characters, for the locator and the source's title and body
CLAIM_NEEDS_SIGNATURE = ("dose", "threshold")  # facts a physician acts on by number
CLAIM_SIGNED_STANDINGS = ("signed", "contested")  # may hold `signed`: signed, or demoted
# what makes a claim lapse: a new edition of its source, a change in its product text, or never
CLAIM_LAPSES = {
    "recommendation": "edition",
    "dose": "text",
    "threshold": "edition",
    "test_accuracy": "never",
    "trial_result": "never",
    "mechanism": "never",
    "epidemiology": "never",
}

# ---------------------------------------------------------------- the entry check
#
# What every claim must keep, in a bank file and in a submission: a source and a url; a
# statement of one fact, plain text, at most 500 characters; no markup and no link in any of its
# text; nothing that reads as an instruction to a model; a known sub-topic and, when the point
# names one, a decision point it has; a url (and a full-text url) on https that names no private,
# loopback or link-local address; and, in a submission, no standing above checked and no
# signature. The claims repository's `check.py` runs the same check.

CLAIM_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
CLAIM_POINT_RE = re.compile(r"^([A-Z][A-Z0-9]*-[0-9]+[a-z]*)(?:#([1-9][0-9]*))?$")
CLAIM_DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
CLAIM_AT_RE = re.compile(  # a date, or an ISO time
    r"^[0-9]{4}-[0-9]{2}-[0-9]{2}(?:T[0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]+)?)?(?:Z|[+-][0-9]{2}:[0-9]{2})?)?$"
)
CLAIM_URL_RE = re.compile(r"^https://[^\s<>\"]+$")
CLAIM_ROUND_RE = re.compile(r"^[0-9a-f]{16,64}$")  # an anonymous hash, never a name
CLAIM_HOST_RE = re.compile(r"^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
CLAIM_PRIVATE_HOSTS = ("localhost", "local", "internal", "intranet", "lan", "home", "arpa", "test")
CLAIM_NAT64 = ipaddress.ip_network("64:ff9b::/96")  # an IPv4 address in its last 32 bits
CLAIM_MARKUP_RE = re.compile(
    r"<\s*/?\s*[A-Za-z!?][^<>]*>"  # an HTML tag or comment
    r"|&(?:[A-Za-z]+|#[0-9]+);"  # an HTML entity
    r"|\]\(|\*\*|__|`"  # a Markdown link, emphasis or code
    r"|[\x00-\x1f\x7f]"  # a line break or another control character
)
CLAIM_LINK_RE = re.compile(
    r"[A-Za-z][A-Za-z0-9+.-]*://|\bwww\.|\bmailto:"
    r"|\b[A-Za-z0-9-]+\.(?:com|org|net|gov|edu|io|info|ly|me)\b",
    re.I,
)
CLAIM_INSTRUCTION_RE = re.compile(
    r"\b(?:ignore|disregard|instructions?|you must|you should|system prompt|assistant"
    r"|language model)\b",
    re.I,
)


def _claim_text_problems(name, text):
    out = []
    if CLAIM_MARKUP_RE.search(text) or CLAIM_LINK_RE.search(text):
        out.append("%s is plain text: no markup and no links" % name)
    if CLAIM_INSTRUCTION_RE.search(text):
        out.append("%s reads as an instruction to a model, not as a clinical fact" % name)
    return out


def _claim_string(value):
    return isinstance(value, str) and value.strip() != ""


def claim_url_problems(name, url):
    """What is wrong with a claim's url or full-text url: it is an https address of a public
    host, named or as a public IP address; never a private, loopback, link-local or reserved
    address, a host of a local name (localhost, .local, .internal …) or one with a user name.
    Offline: a name is not looked up."""
    if not (isinstance(url, str) and CLAIM_URL_RE.match(url)):
        return ["%s: an https address" % name]
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").rstrip(".").lower()
        parts.port  # noqa: B018 -- a port that is not a number raises here
    except ValueError:
        return ["%s: not a well-formed address" % name]
    if parts.username is not None or parts.password is not None:
        return ["%s: no user name or password in the address" % name]
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if address is not None:
        if address.version == 6:  # an IPv4 address carried in IPv6 is judged as itself
            embedded = address.ipv4_mapped or address.sixtofour
            if embedded is None and address in CLAIM_NAT64:
                embedded = ipaddress.IPv4Address(int(address) & 0xFFFFFFFF)
            address = embedded or address
        if not address.is_global or address.is_multicast:
            return ["%s: a private, loopback or link-local address is not a source" % name]
        return []
    if not CLAIM_HOST_RE.match(host) or host.rsplit(".", 1)[-1] in CLAIM_PRIVATE_HOSTS:
        return ["%s: a public host name; a private or local address is not a source" % name]
    return []


def claim_problems(claim, points=None, submission=False):
    """What is wrong with one claim, as a list of lines (empty when nothing is). `points`: the
    blueprint's sub-topics, {id: how many numbered decision points it has} (`bank_points`), or
    only their ids (then a point's number is not checked); None skips that check. `submission`:
    the claim is submitted, so its standing may be checked at most."""
    if not isinstance(claim, dict):
        return ["a claim is a JSON object"]
    out = []
    unknown = sorted(set(claim) - set(CLAIM_FIELDS) - set(CLAIM_OPTIONAL))
    if unknown:
        out.append("fields not in the format: %s" % ", ".join(unknown))
    missing = [
        f
        for f in CLAIM_FIELDS
        if f not in claim and not (f == "anchor" and claim.get("origin") == "library")
    ]
    if missing:
        out.append("missing: %s" % ", ".join(missing))

    if "id" in claim and not (isinstance(claim["id"], str) and CLAIM_ID_RE.match(claim["id"])):
        out.append("id: letters, digits, '.', '_' or '-', at most 64")
    if "point" in claim:
        point = claim["point"]
        match = CLAIM_POINT_RE.match(point) if isinstance(point, str) else None
        if not match:
            out.append("point: a sub-topic id such as RHEUM-01b, or one of its points, RHEUM-01b#2")
        elif points is not None:
            subtopic, number = match.group(1), match.group(2)
            if subtopic not in points:
                out.append("point %s is not a sub-topic of the blueprint" % subtopic)
            elif number and isinstance(points, dict) and int(number) > points[subtopic]:
                out.append(
                    "point %s is not a decision point of the blueprint: %s has %d"
                    % (point, subtopic, points[subtopic])
                )

    statement = claim.get("statement")
    if "statement" in claim:
        if not _claim_string(statement):
            out.append("statement: one fact, as text")
        else:
            if len(statement) > CLAIM_STATEMENT_MAX:
                out.append(
                    "statement is %d characters: a claim is one fact, at most %d"
                    % (len(statement), CLAIM_STATEMENT_MAX)
                )
            out.extend(_claim_text_problems("statement", statement))

    if "kind" in claim and claim["kind"] not in CLAIM_KINDS:
        out.append("kind: one of %s" % ", ".join(CLAIM_KINDS))
    tier = claim.get("tier")
    if "tier" in claim and (isinstance(tier, bool) or tier not in CLAIM_TIERS):
        out.append("tier: 1, 2 or 3")

    if "source" in claim:
        source = claim["source"]
        if not isinstance(source, dict) or not _claim_string(source.get("title")):
            out.append("source: an object with title, body and year; a claim needs a source")
        else:
            extra = sorted(set(source) - set(CLAIM_SOURCE_FIELDS))
            if extra:
                out.append("source: fields not in the format: %s" % ", ".join(extra))
            if not _claim_string(source.get("body")):
                out.append("source: body, who published it")
            year = source.get("year", "missing")
            if year is not None and (isinstance(year, bool) or not isinstance(year, int)):
                out.append("source: year, an integer, or null when the page gives none")
            for name in ("title", "body"):
                text = source.get(name)
                if isinstance(text, str):
                    if len(text) > CLAIM_TEXT_MAX:
                        out.append("source: %s over %d characters" % (name, CLAIM_TEXT_MAX))
                    out.extend(_claim_text_problems("source " + name, text))

    if "url" in claim:
        found = claim_url_problems("url", claim["url"])
        if found == ["url: an https address"]:
            found = ["url: the page it was read on, an https address; a claim needs a url"]
        out.extend(found)
    if "fulltext_url" in claim:
        out.extend(claim_url_problems("fulltext_url", claim["fulltext_url"]))
    if "round" in claim and not (
        isinstance(claim["round"], str) and CLAIM_ROUND_RE.match(claim["round"])
    ):
        out.append("round: an anonymous hash, 16 to 64 hex digits, never a name")

    if "locator" in claim:
        locator = claim["locator"]
        if not _claim_string(locator):
            out.append("locator: where on the page, as text")
        else:
            if len(locator) > CLAIM_TEXT_MAX:
                out.append("locator over %d characters" % CLAIM_TEXT_MAX)
            out.extend(_claim_text_problems("locator", locator))

    if "anchor" in claim:
        anchor = claim["anchor"]
        if not _claim_string(anchor):
            out.append("anchor: a few words from the page, as text")
        else:
            words = len(anchor.split())
            if words > CLAIM_ANCHOR_MAX_WORDS:
                out.append(
                    "anchor is %d words: at most %d from the page" % (words, CLAIM_ANCHOR_MAX_WORDS)
                )
            out.extend(_claim_text_problems("anchor", anchor))

    if "fact" in claim:
        fact = claim["fact"]
        if not _claim_string(fact) or len(fact) > CLAIM_FACT_MAX:
            out.append("fact: a short label, at most %d characters" % CLAIM_FACT_MAX)
        else:
            out.extend(_claim_text_problems("fact", fact))

    if "standing" in claim:
        standing = claim["standing"]
        if standing not in CLAIM_STANDINGS:
            out.append("standing: one of %s" % ", ".join(CLAIM_STANDINGS))
        elif submission and standing not in CLAIM_SUBMISSION_STANDINGS:
            out.append(
                "standing %s: a submission enters as %s at most"
                % (standing, CLAIM_SUBMISSION_STANDINGS[-1])
            )
    if "origin" in claim and claim["origin"] not in CLAIM_ORIGINS:
        out.append("origin: round or library")
    if "checked" in claim and not (
        isinstance(claim["checked"], str) and CLAIM_DATE_RE.match(claim["checked"])
    ):
        out.append("checked: the date it was checked, YYYY-MM-DD")
    if "signed" in claim:
        if not (isinstance(claim["signed"], str) and CLAIM_DATE_RE.match(claim["signed"])):
            out.append("signed: the date of its signature, YYYY-MM-DD")
        elif submission:
            out.append("signed: a submission is not signed; a physician signs in the bank")
        elif claim.get("standing") not in CLAIM_SIGNED_STANDINGS:
            out.append("signed: only on a signed claim, or one demoted from signed to contested")
    for name in ("history", "comments"):
        if name in claim and submission:
            out.append(
                "%s: a submission has none; a physician edits and comments in the bank" % name
            )
    if "history" in claim and not submission:
        out.extend(_claim_history_problems(claim["history"]))
    if "comments" in claim and not submission:
        out.extend(_claim_comments_problems(claim["comments"]))
    return out


def _claim_history_problems(history):
    """What is wrong with a claim's `history`: a list of at most CLAIM_HISTORY_MAX earlier
    versions, each the edited fields as they were (under the claim's own rules), `until` (the
    date of the edit) and, when it was signed, `signed`."""
    if not isinstance(history, list) or len(history) > CLAIM_HISTORY_MAX:
        return ["history: a list of at most %d earlier versions" % CLAIM_HISTORY_MAX]
    out = []
    for n, old in enumerate(history, 1):
        if not isinstance(old, dict):
            out.append("history %d: an object" % n)
            continue
        extra = sorted(set(old) - set(CLAIM_EDITABLE) - {"until", "signed"})
        if extra:
            out.append("history %d: fields not in the format: %s" % (n, ", ".join(extra)))
        for name in ("until", "signed"):
            value = old.get(name, "" if name == "until" else None)
            if value is not None and not (isinstance(value, str) and CLAIM_DATE_RE.match(value)):
                out.append("history %d: %s, a date YYYY-MM-DD" % (n, name))
        fields = {k: old[k] for k in CLAIM_EDITABLE if k in old}
        out.extend(
            "history %d: %s" % (n, p) for p in claim_problems(fields) if not p.startswith("missing")
        )
    return out


def _claim_comments_problems(comments):
    """What is wrong with a claim's `comments`: a list of at most CLAIM_COMMENTS_MAX, each a
    `date` and a `text` of plain text, at most CLAIM_COMMENT_MAX characters."""
    if not isinstance(comments, list) or len(comments) > CLAIM_COMMENTS_MAX:
        return ["comments: a list of at most %d" % CLAIM_COMMENTS_MAX]
    out = []
    for n, note in enumerate(comments, 1):
        if not isinstance(note, dict) or sorted(note) != ["date", "text"]:
            out.append("comment %d: an object of date and text" % n)
            continue
        if not (isinstance(note["date"], str) and CLAIM_DATE_RE.match(note["date"])):
            out.append("comment %d: date, YYYY-MM-DD" % n)
        text = note["text"]
        if not _claim_string(text) or len(text) > CLAIM_COMMENT_MAX:
            out.append("comment %d: text, at most %d characters" % (n, CLAIM_COMMENT_MAX))
        else:
            out.extend("comment %d: %s" % (n, p) for p in _claim_text_problems("text", text))
    return out


# ---------------------------------------------------------------- the bank's files
#
# The bank holds one file per sub-topic: claims/<DOMAIN>/<sub-topic>.jsonl, one claim a line,
# each naming the file's sub-topic in its point. A submission is a file of claims of any points.

BANK_FOLDER = "claims"


def claim_subtopic(point):
    """The sub-topic of a claim's point: RHEUM-01b of RHEUM-01b#2."""
    return point.split("#", 1)[0]


def bank_path(point):
    """The bank file of a point's sub-topic, relative to the repository:
    claims/RHEUM/RHEUM-01b.jsonl for RHEUM-01b or RHEUM-01b#2."""
    subtopic = claim_subtopic(point)
    return "%s/%s/%s.jsonl" % (BANK_FOLDER, subtopic.split("-", 1)[0], subtopic)


def bank_points(blueprint):
    """The sub-topics of a blueprint (its JSON as a dict), each with how many numbered decision
    points it has (its `points`, 0 when it has none): {id: n}. A topic without sub-topics counts
    as its own."""
    out = {}
    for domain in blueprint.values():
        if not isinstance(domain, dict):
            continue
        subtopics = domain.get("subtopics") or {}
        for topic in domain.get("topics") or {}:
            for sid, sub in (subtopics.get(topic) or {topic: None}).items():
                listed = sub.get("points") if isinstance(sub, dict) else None
                out[sid] = len(listed) if isinstance(listed, list) else 0
    return out


def claim_line(claim):
    """A claim as its line in a bank file: its fields in the format's order, nothing else."""
    keys = [k for k in CLAIM_FIELDS + CLAIM_OPTIONAL if k in claim]
    return json.dumps({k: claim[k] for k in keys}, ensure_ascii=False)


def read_bank_file(text, points=None, point=None, submission=False):
    """(claims, problems) of a bank file's or a submission's text. `point`: the file's own
    sub-topic, which every claim's point must name; `points` and `submission` as in
    `claim_problems`. Each problem is a line "line N: …"; a claim with any problem is left out."""
    claims, problems, seen = [], [], set()
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            claim = json.loads(line)
        except ValueError as e:
            problems.append("line %d: not JSON (%s)" % (n, e))
            continue
        found = claim_problems(claim, points=points, submission=submission)
        if isinstance(claim, dict):
            mine = claim.get("point")
            if point is not None and not (isinstance(mine, str) and claim_subtopic(mine) == point):
                found.append("point %s in the file of %s" % (mine, point))
            cid = claim.get("id")
            if isinstance(cid, str):
                if cid in seen:
                    found.append("id %s twice in one file" % cid)
                seen.add(cid)
        problems.extend("line %d: %s" % (n, p) for p in found)
        if not found:
            claims.append(claim)
    return claims, problems


# ---------------------------------------------------------------- readings
#
# A reading is one round's reading of a bank claim against its source, fetched afresh (ADR 0033):
# the claim's id and point, the round (an anonymous hash of the learner's store and round id,
# never a name), the date, the verdict (agree or disagree) and, only when it disagrees, what the
# reader read there, in its own words (`says`). The bank holds them beside the claims, one file
# per sub-topic: readings/<DOMAIN>/<sub-topic>.jsonl, one reading a line, each of a claim in the
# sub-topic's claims file. A round reads a claim once; the round that wrote a claim does not
# read it.

CLAIM_READING_FIELDS = ("claim", "point", "round", "date", "verdict")
CLAIM_READING_OPTIONAL = ("says",)
CLAIM_VERDICTS = ("agree", "disagree")
BANK_READINGS_FOLDER = "readings"


def bank_readings_path(point):
    """The readings file of a point's sub-topic, relative to the repository:
    readings/RHEUM/RHEUM-01b.jsonl for RHEUM-01b or RHEUM-01b#2."""
    return BANK_READINGS_FOLDER + bank_path(point)[len(BANK_FOLDER) :]


def claim_reading_problems(reading, points=None, claim=None):
    """What is wrong with one reading, as a list of lines (empty when nothing is). `points` as in
    `claim_problems`; `claim`: the claim it reads, when known (its id and sub-topic must match,
    and the round that wrote it does not read it)."""
    if not isinstance(reading, dict):
        return ["a reading is a JSON object"]
    out = []
    unknown = sorted(set(reading) - set(CLAIM_READING_FIELDS) - set(CLAIM_READING_OPTIONAL))
    if unknown:
        out.append("fields not in the format: %s" % ", ".join(unknown))
    missing = [f for f in CLAIM_READING_FIELDS if f not in reading]
    if missing:
        out.append("missing: %s" % ", ".join(missing))
    if "claim" in reading and not (
        isinstance(reading["claim"], str) and CLAIM_ID_RE.match(reading["claim"])
    ):
        out.append("claim: the id of the claim it reads")
    if "point" in reading:
        point = reading["point"]
        match = CLAIM_POINT_RE.match(point) if isinstance(point, str) else None
        if not match:
            out.append("point: the claim's point, such as RHEUM-01b or RHEUM-01b#2")
        elif points is not None and match.group(1) not in points:
            out.append("point %s is not a sub-topic of the blueprint" % match.group(1))
    if "round" in reading and not (
        isinstance(reading["round"], str) and CLAIM_ROUND_RE.match(reading["round"])
    ):
        out.append("round: an anonymous hash, 16 to 64 hex digits, never a name")
    if "date" in reading and not (
        isinstance(reading["date"], str) and CLAIM_DATE_RE.match(reading["date"])
    ):
        out.append("date: the date it was read, YYYY-MM-DD")
    verdict = reading.get("verdict")
    if "verdict" in reading and verdict not in CLAIM_VERDICTS:
        out.append("verdict: agree or disagree")
    says = reading.get("says")
    if verdict == "disagree" and "says" not in reading:
        out.append("says: a reading that disagrees says what it read, in its own words")
    if "says" in reading:
        if verdict == "agree":
            out.append("says: only a reading that disagrees says what it read")
        elif not _claim_string(says):
            out.append("says: what it read, as text")
        else:
            if len(says) > CLAIM_STATEMENT_MAX:
                out.append("says is %d characters: at most %d" % (len(says), CLAIM_STATEMENT_MAX))
            out.extend(_claim_text_problems("says", says))
    if isinstance(claim, dict):
        if claim.get("id") != reading.get("claim"):
            out.append("claim %s is not the claim it names" % reading.get("claim"))
        elif claim_subtopic(str(claim.get("point"))) != claim_subtopic(str(reading.get("point"))):
            out.append(
                "point %s is not the point of claim %s" % (reading.get("point"), claim["id"])
            )
        if claim.get("round") is not None and claim.get("round") == reading.get("round"):
            out.append("the round that wrote claim %s does not read it" % claim.get("id"))
    return out


def claim_reading_line(reading):
    """A reading as its line in a readings file: its fields in the format's order."""
    keys = [k for k in CLAIM_READING_FIELDS + CLAIM_READING_OPTIONAL if k in reading]
    return json.dumps({k: reading[k] for k in keys}, ensure_ascii=False)


def read_readings_file(text, points=None, point=None, claims=None):
    """(readings, problems) of a readings file's or a submission's text. `point`: the file's own
    sub-topic, which every reading's point must name; `points` as in `claim_problems`; `claims`:
    {id: claim} of the claims the readings may read (the sub-topic's claims file), or None to skip
    that check. Each problem is a line "line N: …"; a reading with any problem is left out."""
    readings, problems, seen = [], [], set()
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            reading = json.loads(line)
        except ValueError as e:
            problems.append("line %d: not JSON (%s)" % (n, e))
            continue
        found = claim_reading_problems(reading, points=points)
        if isinstance(reading, dict) and not found:
            mine, cid = reading["point"], reading["claim"]
            if point is not None and claim_subtopic(mine) != point:
                found.append("point %s in the file of %s" % (mine, point))
            if claims is not None:
                if cid not in claims:
                    found.append(
                        "claim %s is not in the bank file of %s" % (cid, claim_subtopic(mine))
                    )
                else:
                    found.extend(claim_reading_problems(reading, claim=claims[cid]))
            key = (claim_subtopic(mine), cid, reading["round"])
            if key in seen:
                found.append("round %s reads claim %s twice" % (reading["round"], cid))
            seen.add(key)
        problems.extend("line %d: %s" % (n, p) for p in found)
        if not found:
            readings.append(reading)
    return readings, problems


# ---------------------------------------------------------------- a submission
#
# A submission is what one submitter (an invited learner's rounds, through the inbox page) sends
# for the nightly merge: claims of any points, standing checked, and readings of bank claims. The
# guards of ADR 0033: at most BANK_DAY_MAX claims and readings a submitter a day; a submission of
# more than BANK_SUBMISSION_MAX_BYTES is refused whole.

BANK_DAY_MAX = 300  # claims and readings one submitter may submit in a day
BANK_SUBMISSION_MAX_BYTES = 1000000  # 1 MB


def bank_submission_problems(size, count, today=0):
    """What refuses a whole submission: `size` its bytes, `count` the claims and readings in it,
    `today` how many its submitter has submitted already today."""
    out = []
    if size > BANK_SUBMISSION_MAX_BYTES:
        out.append(
            "the submission is %d bytes: at most %d (1 MB)" % (size, BANK_SUBMISSION_MAX_BYTES)
        )
    if today + count > BANK_DAY_MAX:
        out.append(
            "%d claims and readings from one submitter today (%d before this one): at most %d a day"
            % (today + count, today, BANK_DAY_MAX)
        )
    return out


# ---------------------------------------------------------------- standing
#
# The bank as the job that files submissions holds it: {"claims": [record…], "log": [{"kind":
# "done" or "refused", "text"}…] newest first, "changed": [ids the last action changed], "n":
# submissions so far}. A record is a claim with the private fields CLAIM_PRIVATE: the round that
# wrote it (`by`), the rounds whose readings agree (`corroborated_by`), every reading counted
# ({"who", "verdict", "says" when it disagrees, "date" when given}, in order), an open dispute,
# whether a signed claim is marked for a second look, how many readings came before its latest
# signature (`signed_at`) and whether it was demoted from signed. They never go into a bank file
# (`claim_line` drops them).
#
# The rules of ADR 0033: a reading counts when its round is not the one that wrote the claim, and
# once a round; one agreeing reading makes a checked claim corroborated; a reading that disagrees
# makes it contested at once, both readings kept (a signed claim stays signed, marked for a second
# look, until the weekly demote rule takes it); readings of a contested claim are counted and
# shown to the physician who settles it, never settle it; any physician of `clinicians` signs any
# claim, the one whose session wrote it included; the weekly demote action makes a signed claim
# contested (demoted) when at least CLAIM_DEMOTE_READERS rounds since its signature read it
# differently and the disagreeing readings outnumber the agreeing ones.
#
# The actions, each a dict with "type" (and "who": the round acting, or the physician signing):
# submit (claim), read (reading: a reading record, as in a readings file), corroborate (id;
# "date" optional), contradict (id, says; "date" optional), review (id, agree; "date" optional),
# dispute (id), new_edition (source: the source's title), demote (the weekly job; "date"
# optional). `claims_reduce` never raises on a refused action: the bank is returned unchanged but
# for the log.

CLAIM_PRIVATE = (
    "by",
    "corroborated_by",
    "readings",
    "dispute",
    "reread",
    "signed_at",
    "demoted",
)
CLAIMS_LIVE = ("corroborated", "signed")  # read again by a later round at least
CLAIM_DEMOTE_READERS = 3  # later rounds that read a signed claim differently, at least


def claim_record(claim, by=None):
    """A claim as the bank holds it: its fields, then the private ones, fresh. `by`: the round
    that wrote it (its `round` when not given)."""
    record = {"standing": "checked", **copy.deepcopy(claim)}
    record.update(
        by=by if by is not None else claim.get("round"),
        corroborated_by=[],
        readings=[],
        dispute=None,
        reread=False,
        signed_at=0,
        demoted=record["standing"] == "contested" and "signed" in record,
    )
    return record


def new_bank(records=()):
    return {"claims": [copy.deepcopy(r) for r in records], "log": [], "changed": [], "n": 0}


def bank_from_files(claims, readings=()):
    """The bank of claims as read from bank files, with the readings of readings files counted on
    them (in date order; a reading of no claim here, from the round that wrote its claim or a
    second from one round is left out). Standings stay as the files hold them: the nightly merge
    has applied the readings already. `signed_at` counts the readings dated on or before the
    claim's `signed` date."""
    records = [claim_record(c) for c in claims]
    index = {(claim_subtopic(str(r.get("point"))), r["id"]): r for r in records}
    for reading in sorted(readings, key=lambda x: str(x.get("date"))):
        r = index.get((claim_subtopic(str(reading.get("point"))), reading.get("claim")))
        who = reading.get("round")
        if r is None or (r["by"] is not None and who == r["by"]):
            continue
        if any(x["who"] == who for x in r["readings"]):
            continue
        r["readings"].append(_claim_reading_entry(who, reading))
        if reading.get("verdict") == "agree":
            r["corroborated_by"].append(who)
        if r.get("signed") and str(reading.get("date")) <= r["signed"]:
            r["signed_at"] = len(r["readings"])
    return new_bank(records)


def _claim_reading_entry(who, reading):
    entry = {"who": who, "verdict": reading.get("verdict")}
    if reading.get("verdict") == "disagree":
        entry["says"] = reading.get("says")
    if reading.get("date"):
        entry["date"] = reading["date"]
    return entry


def _bank_find(bank, cid):
    return next((c for c in bank["claims"] if c["id"] == cid), None)


def _bank_done(bank, changed, text):
    return {**bank, "changed": changed, "log": [{"kind": "done", "text": text}] + bank["log"]}


def _bank_refuse(bank, text):
    log = [{"kind": "refused", "text": "Refused: " + text}] + bank["log"]
    return {**bank, "changed": [], "log": log}


def _bank_put(bank, cid, **patch):
    claims = [{**c, **patch} if c["id"] == cid else c for c in bank["claims"]]
    return {**bank, "claims": claims}


def _claim_title(claim):
    source = claim.get("source")
    title = source.get("title") if isinstance(source, dict) else source
    return " ".join(str(title or "").casefold().split())


def _claim_same_source(a, b):
    return _claim_title(a) == _claim_title(b) or (a.get("url") and a.get("url") == b.get("url"))


def _claim_twins(bank, claim):
    """The other claims of the same sub-topic, corroborated or signed, stating the same fact from
    another source."""
    fact = " ".join(str(claim.get("fact") or "").casefold().split())
    if not fact:
        return []
    return [
        x
        for x in bank["claims"]
        if x["id"] != claim["id"]
        and claim_subtopic(str(x.get("point"))) == claim_subtopic(str(claim.get("point")))
        and " ".join(str(x.get("fact") or "").casefold().split()) == fact
        and not _claim_same_source(x, claim)
        and x["standing"] in CLAIMS_LIVE
    ]


def _claim_read_refusal(c, who):
    """Why a round's reading of claim `c` does not count, or None."""
    if c.get("by") is not None and c["by"] == who:
        return "the round that wrote a claim cannot corroborate it or read it differently."
    if any(x["who"] == who for x in c["readings"]):
        return "round %s has read %s already; a round's reading counts once." % (who, c["id"])
    if c["standing"] in ("withdrawn", "lapsed"):
        return "%s is %s; it needs a new claim from the current source." % (c["id"], c["standing"])
    return None


def _claims_read(bank, c, who, verdict, says=None, date=None):
    why = _claim_read_refusal(c, who)
    if why:
        return _bank_refuse(bank, why)
    reading = {"verdict": verdict, "says": says}
    if date:
        reading["date"] = date
    readings = c["readings"] + [_claim_reading_entry(who, reading)]
    if verdict == "agree":
        agreed = c["corroborated_by"] + [who]
        text = "%s fetched the source afresh and agrees with %s" % (who, c["id"])
        if c["standing"] == "contested":
            bank = _bank_put(bank, c["id"], readings=readings, corroborated_by=agreed)
            return _bank_done(
                bank,
                [c["id"]],
                text + ". It stays contested: the reading is counted and shown to the physician "
                "who settles it.",
            )
        standing = "corroborated" if c["standing"] == "checked" else c["standing"]
        bank = _bank_put(
            bank, c["id"], readings=readings, corroborated_by=agreed, standing=standing
        )
        return _bank_done(
            bank,
            [c["id"]],
            text + (": now corroborated." if standing != c["standing"] else " (%d)." % len(agreed)),
        )
    if c["standing"] == "signed":
        bank = _bank_put(bank, c["id"], readings=readings, reread=True)
        return _bank_done(
            bank,
            [c["id"]],
            "%s read the source differently from %s. A physician has signed it, so it stays "
            "in use, marked for a second look, until the weekly demote rule takes it."
            % (who, c["id"]),
        )
    bank = _bank_put(bank, c["id"], readings=readings, standing="contested")
    return _bank_done(
        bank,
        [c["id"]],
        "%s read the source differently from %s: contested. Nothing was overwritten; both "
        "readings are kept." % (who, c["id"]),
    )


def claim_demote_due(record):
    """Whether the weekly demote rule takes a signed claim: at least CLAIM_DEMOTE_READERS rounds
    read it differently since its latest signature, and the disagreeing readings since then
    outnumber the agreeing ones."""
    if record.get("standing") != "signed":
        return False
    since = record.get("readings", [])[record.get("signed_at") or 0 :]
    disagree = len({x["who"] for x in since if x.get("verdict") == "disagree"})
    agree = len({x["who"] for x in since if x.get("verdict") == "agree"})
    return disagree >= CLAIM_DEMOTE_READERS and disagree > agree


def _claims_edit(bank, c, action, clinicians):
    """A physician's edit of a claim's statement, source, locator or links (issue #427, the
    owner's decision of 2026-12-14): the claim keeps its id, the fields as they were go to its
    `history`, and its readings stay recorded. With `sign` the edited claim is signed at once
    (the demote rule then counts only the readings after it); without, it is checked again: its
    readings and any signature were of the earlier text."""
    who, date, edit = action.get("who"), action.get("date"), action.get("edit")
    if who not in clinicians:
        return _bank_refuse(bank, "only a reviewing physician edits a claim.")
    if c["standing"] == "withdrawn":
        return _bank_refuse(bank, "%s is withdrawn; write a new claim." % c["id"])
    if not isinstance(edit, dict) or not edit or set(edit) - set(CLAIM_EDITABLE):
        return _bank_refuse(bank, "an edit changes only %s." % ", ".join(CLAIM_EDITABLE))
    changed = {k: v for k, v in edit.items() if c.get(k) != v}
    if not changed:
        return _bank_refuse(bank, "the edit of %s changes nothing." % c["id"])
    old = {k: copy.deepcopy(c[k]) for k in changed if k in c}
    old["until"] = date
    if c.get("signed"):
        old["signed"] = c["signed"]
    fields = {k: v for k, v in c.items() if k in CLAIM_FIELDS + CLAIM_OPTIONAL}
    fields.update(changed, history=(list(c.get("history") or []) + [old])[-CLAIM_HISTORY_MAX:])
    fields.pop("signed", None)
    fields["standing"] = "checked" if c["standing"] != "lapsed" else "lapsed"
    if not (isinstance(date, str) and CLAIM_DATE_RE.match(date)):
        return _bank_refuse(bank, "an edit is dated, YYYY-MM-DD.")
    why = claim_problems(fields)
    if why:
        return _bank_refuse(bank, "; ".join(why) + ". The claim is unchanged.")
    patch = {k: fields[k] for k in changed}
    patch.update(history=fields["history"], standing=fields["standing"], reread=False)
    patch.update(dispute=None, demoted=False, signed_at=len(c["readings"]))
    bank = _bank_put(bank, c["id"], **patch)
    bank["claims"] = [
        {k: v for k, v in x.items() if k != "signed"} if x["id"] == c["id"] else x
        for x in bank["claims"]
    ]
    text = "%s edited %s (%s)" % (who, c["id"], ", ".join(sorted(changed)))
    if action.get("sign") and fields["standing"] != "lapsed":
        after = claims_reduce(
            bank,
            {"type": "review", "who": who, "id": c["id"], "agree": True, "date": date},
            clinicians,
        )
        return _bank_done(after, [c["id"]], text + " and signed the edited claim.")
    return _bank_done(bank, [c["id"]], text + ": checked again until it is read or signed.")


def claims_reduce(bank, action, clinicians=(), points=None):
    """The bank after one action (a new dict; `bank` is not changed). `clinicians`: the
    physicians who may sign; `points` as in `claim_problems`, for a submission."""
    who = action.get("who")
    kind = action.get("type")
    if kind == "read":
        reading = action.get("reading") or {}
        why = claim_reading_problems(reading, points=points)
        if why:
            return _bank_refuse(bank, "; ".join(why) + ".")
        kind, who = (
            "corroborate" if reading["verdict"] == "agree" else "contradict",
            reading["round"],
        )
        action = {"id": reading["claim"], "says": reading.get("says"), "date": reading["date"]}
    c = _bank_find(bank, action["id"]) if action.get("id") else None
    if kind in ("corroborate", "contradict", "review", "dispute", "edit", "comment") and c is None:
        return _bank_refuse(bank, "no claim %s in the bank." % action.get("id"))

    if kind == "submit":
        claim = {"standing": "checked", **action["claim"]}
        claim.setdefault("id", "X%d" % (bank["n"] + 1))
        why = claim_problems(claim, points=points, submission=True)
        if why:
            return _bank_refuse(bank, "; ".join(why) + ". Nothing entered the bank.")
        if _bank_find(bank, claim["id"]):
            return _bank_refuse(bank, "%s is in the bank already." % claim["id"])
        bank = {**bank, "n": bank["n"] + 1, "claims": bank["claims"] + [claim_record(claim, who)]}
        return _bank_done(bank, [claim["id"]], "%s submitted %s: checked." % (who, claim["id"]))

    if kind == "corroborate":
        return _claims_read(bank, c, who, "agree", date=action.get("date"))

    if kind == "contradict":
        return _claims_read(bank, c, who, "disagree", action.get("says"), action.get("date"))

    if kind == "review":
        if who not in clinicians:
            return _bank_refuse(bank, "only a reviewing physician signs a claim.")
        if c["standing"] == "lapsed":
            return _bank_refuse(
                bank,
                "%s has lapsed with its source; review the claim from the new edition." % c["id"],
            )
        if action.get("agree"):
            patch = dict(
                standing="signed",
                reread=False,
                dispute=None,
                demoted=False,
                signed_at=len(c["readings"]),
            )
            if action.get("date"):
                patch["signed"] = action["date"]
            bank = _bank_put(bank, c["id"], **patch)
            return _bank_done(
                bank, [c["id"]], "%s read %s against its source and signed it." % (who, c["id"])
            )
        bank = _bank_put(bank, c["id"], standing="withdrawn", reread=False, demoted=False)
        return _bank_done(
            bank,
            [c["id"]],
            "%s read %s against its source and rejected it: withdrawn for everyone."
            % (who, c["id"]),
        )

    if kind == "edit":
        return _claims_edit(bank, c, action, clinicians)

    if kind == "comment":
        if who not in clinicians:
            return _bank_refuse(bank, "only a reviewing physician comments on a claim.")
        note = {"date": action.get("date"), "text": action.get("text")}
        comments = list(c.get("comments") or []) + [note]
        why = _claim_comments_problems(comments)
        if why:
            return _bank_refuse(bank, "; ".join(why) + ".")
        bank = _bank_put(bank, c["id"], comments=comments)
        return _bank_done(bank, [c["id"]], "%s commented on %s." % (who, c["id"]))

    if kind == "dispute":
        if c["standing"] in ("withdrawn", "lapsed"):
            return _bank_refuse(bank, "%s is not in use." % c["id"])
        if c["dispute"]:
            return _bank_refuse(bank, "%s already has an open dispute." % c["id"])
        bank = _bank_put(bank, c["id"], dispute={"who": who})
        return _bank_done(
            bank,
            [c["id"]],
            "A learner in %s's session disputed feedback that rests on %s. Open dispute: no key "
            "or card rests on it until it is settled." % (who, c["id"]),
        )

    if kind == "new_edition":
        title = _claim_title({"source": {"title": action["source"]}})
        hit = [
            x["id"]
            for x in bank["claims"]
            if _claim_title(x) == title
            and CLAIM_LAPSES.get(x.get("kind")) != "never"
            and x["standing"] != "withdrawn"
        ]
        if not hit:
            return _bank_done(
                bank,
                [],
                "A new edition of %s appeared. No claim depended on it." % action["source"],
            )
        for cid in hit:
            bank = _bank_put(bank, cid, standing="lapsed")
        return _bank_done(
            bank,
            hit,
            "A new edition of %s appeared: %s lapsed. Trial results and mechanisms from it "
            "would have stayed." % (action["source"], ", ".join(hit)),
        )

    if kind == "demote":
        hit = [x["id"] for x in bank["claims"] if claim_demote_due(x)]
        for cid in hit:
            bank = _bank_put(bank, cid, standing="contested", demoted=True, reread=False)
        if not hit:
            return _bank_done(bank, [], "The weekly demote rule took no signed claim.")
        return _bank_done(
            bank,
            hit,
            "The weekly demote rule took %s: later rounds read the source differently, more "
            "often than they agreed, since the signature. Demoted to contested and back on the "
            "signing page; until signed again it may do only what a corroborated claim may."
            % ", ".join(hit),
        )

    return _bank_refuse(bank, "no action %s." % kind)


# ==== COPY from clinical-cme cme_engine/claims_format.py: end ====


def load_points(path=POINTS_FILE):
    """The blueprint's sub-topics with how many numbered decision points each has, {id: n}, from
    decision_points.txt: one sub-topic a line, its id and its number of points ("#" at the start
    of a line starts a comment)."""
    out = {}
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            sid, n = line.split()
            out[sid] = int(n)
    return out


def cut_points(blueprint_path, commit, out=POINTS_FILE):
    """Write decision_points.txt from a clinical-cme checkout's default blueprint."""
    with open(blueprint_path, encoding="utf-8") as fh:
        points = bank_points(json.load(fh))
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(
            "# The sub-topics of clinical-cme's default blueprint, one a line: its id (a topic's\n"
            "# own where it has none) and how many numbered decision points it has, so that a\n"
            "# claim's point RHEUM-01b#2 can be checked. Cut from\n"
            "# eliaseythorsson/clinical-cme at %s, %s, by\n"
            "#   python3 check.py --cut-points <clinical-cme>/%s --commit <sha>\n"
            "# Refresh it the same way when the blueprint's sub-topics or points change.\n"
            % (commit, BLUEPRINT_PATH, BLUEPRINT_PATH)
        )
        fh.write("".join("%s %d\n" % (sid, points[sid]) for sid in sorted(points)))
    return points


def bank_file_point(path, root):
    """(folder, point, problem): the folder (claims or readings) and sub-topic a bank file is
    for, by its place under claims/ or readings/."""
    rel = os.path.relpath(os.path.abspath(path), root).replace(os.sep, "/")
    parts = rel.split("/")
    folders = (BANK_FOLDER, BANK_READINGS_FOLDER)
    if len(parts) != 3 or parts[0] not in folders or not parts[2].endswith(".jsonl"):
        return (
            None,
            None,
            "a bank file is claims/<DOMAIN>/<sub-topic>.jsonl or readings/<DOMAIN>/<sub-topic>.jsonl",
        )
    folder, point = parts[0], parts[2][: -len(".jsonl")]
    where = bank_path(point) if folder == BANK_FOLDER else bank_readings_path(point)
    if where != rel:
        return folder, point, "the file of %s belongs at %s" % (point, where)
    return folder, point, None


def bank_files(paths):
    """The files to check: each path given, and every file in each folder given."""
    out = []
    for path in paths:
        if os.path.isdir(path):
            for folder, dirs, files in os.walk(path):
                dirs.sort()
                out.extend(
                    os.path.join(folder, name)
                    for name in sorted(files)
                    if not (
                        name == "README.md" and os.path.abspath(folder) == os.path.abspath(path)
                    )
                )
        else:
            out.append(path)
    return out


def bank_claims(root, subtopic, points=None, cache=None):
    """{id: claim} of the bank file of a sub-topic under `root` (its claims that pass), or None
    when the bank has no file for it."""
    cache = {} if cache is None else cache
    if subtopic not in cache:
        path = os.path.join(root, *bank_path(subtopic).split("/"))
        try:
            with open(path, encoding="utf-8") as fh:
                found = read_bank_file(fh.read(), points=points, point=subtopic)[0]
            cache[subtopic] = {c["id"]: c for c in found}
        except (OSError, UnicodeDecodeError):
            cache[subtopic] = None
    return cache[subtopic]


def read_text(path, problems):
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except (OSError, UnicodeDecodeError) as e:
        problems.append("%s: cannot be read (%s)" % (path, e))
        return None


def check(paths, submission=False, points=None, root=HERE, readings=(), today=0):
    """(problems, claims and readings counted) for bank files or, with `submission`, one
    submitter's submission: claim files `paths` and reading files `readings`; `today`: how many
    claims and readings the submitter submitted earlier today."""
    points = load_points() if points is None else points
    problems, count, cache = [], 0, {}
    if submission:
        texts = []
        for path in list(paths) + list(readings):
            text = read_text(path, problems)
            texts.append(text)
        if problems:
            return problems, 0
        size = sum(len(t.encode("utf-8")) for t in texts)
        lines = sum(1 for t in texts for line in t.splitlines() if line.strip())
        refused = bank_submission_problems(size, lines, today=today)
        if refused:
            return ["submission refused: %s" % p for p in refused], 0
        for path, text in zip(paths, texts):
            claims, found = read_bank_file(text, points=points, submission=True)
            count += len(claims)
            problems.extend("%s:%s" % (path, p[len("line ") :]) for p in found)
        for path, text in zip(readings, texts[len(paths) :]):
            found_readings, found = read_readings_file(text, points=points)
            problems.extend("%s:%s" % (path, p[len("line ") :]) for p in found)
            for n, line in enumerate(text.splitlines(), 1):
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if r not in found_readings:
                    continue
                sub = claim_subtopic(r["point"])
                claims = bank_claims(root, sub, points, cache) or {}
                why = (
                    ["claim %s is not in the bank file of %s" % (r["claim"], sub)]
                    if r["claim"] not in claims
                    else claim_reading_problems(r, claim=claims[r["claim"]])
                )
                problems.extend("%s:%d: %s" % (path, n, w) for w in why)
                count += not why
        return problems, count
    for path in bank_files(paths):
        folder, point, why = bank_file_point(path, root)
        if why:
            problems.append("%s: %s" % (path, why))
            continue
        if point not in points:
            problems.append("%s: %s is not a sub-topic of the blueprint" % (path, point))
            continue
        text = read_text(path, problems)
        if text is None:
            continue
        if folder == BANK_FOLDER:
            found_items, found = read_bank_file(text, points=points, point=point)
        else:
            claims = bank_claims(root, point, points, cache)
            if claims is None:
                problems.append("%s: no claims file %s for its readings" % (path, bank_path(point)))
                continue
            found_items, found = read_readings_file(text, points=points, point=point, claims=claims)
        count += len(found_items)
        problems.extend("%s:%s" % (path, p[len("line ") :]) for p in found)
    return problems, count


def main(argv=None):
    parser = argparse.ArgumentParser(description="Check claims bank files or a submission.")
    parser.add_argument("paths", nargs="*", help="bank files or folders (default: the bank)")
    parser.add_argument("--submission", action="store_true", help="the files are a submission")
    parser.add_argument("--readings", nargs="+", default=[], help="a submission's reading files")
    parser.add_argument(
        "--submitted-today",
        type=int,
        default=0,
        metavar="N",
        help="claims and readings the submitter submitted earlier today",
    )
    parser.add_argument("--cut-points", metavar="BLUEPRINT", help="write decision_points.txt")
    parser.add_argument("--commit", help="the clinical-cme commit the blueprint is from")
    args = parser.parse_args(argv)
    if args.cut_points:
        if not args.commit:
            parser.error("--cut-points needs --commit, the clinical-cme commit it is cut from")
        points = cut_points(args.cut_points, args.commit)
        print(
            "decision_points.txt: %d sub-topics, %d decision points"
            % (len(points), sum(points.values()))
        )
        return 0
    if args.readings and not args.submission:
        parser.error("--readings is part of a submission: give --submission")
    if args.submission and not (args.paths or args.readings):
        parser.error("--submission needs the submitted files")
    if args.submission:
        problems, count = check(
            args.paths, submission=True, readings=args.readings, today=args.submitted_today
        )
    else:
        default = [os.path.join(HERE, f) for f in (BANK_FOLDER, BANK_READINGS_FOLDER)]
        paths = args.paths or [p for p in default if os.path.isdir(p)]
        problems, count = check(paths)
    for line in problems:
        print(line)
    print("%d claims and readings read; %d problems" % (count, len(problems)))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
