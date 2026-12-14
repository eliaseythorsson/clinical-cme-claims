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
fields" up to "standing" (the format, the entry check, the bank's files, readings, a submission)
of the engine module that is their source of truth:
plugins/clinical-cme/skills/clinical-cme/scripts/cme_engine/claims_format.py in
eliaseythorsson/clinical-cme. Change them there first, then paste them here;
tests/test_parity.py compares the two (the workflow checks out clinical-cme for it)."""

import argparse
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
# from signed to contested. No other field is allowed, so nothing about a learner reaches a bank
# file.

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
CLAIM_OPTIONAL = ("fact", "fulltext_url", "round", "signed")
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
