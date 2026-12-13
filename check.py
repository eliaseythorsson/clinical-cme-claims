#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Elias Eythorsson. The claims (claims/) and FORMAT.md are CC BY-NC 4.0:
# LICENSE.md.
"""The claims bank's check (eliaseythorsson/clinical-cme#400). Standard library only, Python 3.8+.

    python3 check.py                      every bank file under claims/
    python3 check.py PATH...              these bank files, or the bank files in these folders
    python3 check.py --submission FILE... a submission: claims of any points, standing checked
    python3 check.py --cut-points BLUEPRINT --commit SHA
                                          write decision_points.txt from a blueprint.json

It refuses a claim without a source or a url; a statement over 500 characters; markup or a link
in any of a claim's text; text that addresses a model; an unknown decision point: a sub-topic
the blueprint does not have, or a numbered point (RHEUM-01b#4) the sub-topic does not have
(against decision_points.txt, cut from the default blueprint, so that the check runs offline); an
anchor over 12 words; in a submission, a standing above checked; in a bank file, a claim of
another sub-topic than the file's, an id twice, a file elsewhere than
claims/<DOMAIN>/<sub-topic>.jsonl. FORMAT.md says the
same in words. Exit 0 when nothing is wrong, 1 when anything is, 2 on a usage error.

The rules between the two COPY lines below are a copy, word for word, of the sections "a claim's
fields", "the entry check" and "the bank's files" of the engine module that is their source of
truth: plugins/clinical-cme/skills/clinical-cme/scripts/cme_engine/claims_format.py in
eliaseythorsson/clinical-cme. Change them there first, then paste them here;
tests/test_parity.py compares the two (the workflow checks out clinical-cme for it)."""

import argparse
import json
import os
import re
import sys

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
# prototype's `fact`; `claim_uses` finds a second independent source by it). No other field is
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
CLAIM_OPTIONAL = ("fact",)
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
# names one, a decision point it has; and, in a
# submission, no standing above checked. The claims repository's `check.py` runs the same check.

CLAIM_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
CLAIM_POINT_RE = re.compile(r"^([A-Z][A-Z0-9]*-[0-9]+[a-z]*)(?:#([1-9][0-9]*))?$")
CLAIM_DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
CLAIM_URL_RE = re.compile(r"^https?://[^\s<>\"]+$")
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

    if "url" in claim and not (isinstance(claim["url"], str) and CLAIM_URL_RE.match(claim["url"])):
        out.append("url: the page it was read on, http or https; a claim needs a url")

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
    """(point, problem): the sub-topic a bank file is for, by its place under claims/."""
    rel = os.path.relpath(os.path.abspath(path), root).replace(os.sep, "/")
    parts = rel.split("/")
    if len(parts) != 3 or parts[0] != BANK_FOLDER or not parts[2].endswith(".jsonl"):
        return None, "a bank file is claims/<DOMAIN>/<sub-topic>.jsonl"
    point = parts[2][: -len(".jsonl")]
    if bank_path(point) != rel:
        return point, "the file of %s belongs at %s" % (point, bank_path(point))
    return point, None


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


def check(paths, submission=False, points=None, root=HERE):
    """(problems, claims counted) for bank files or, with `submission`, submitted files."""
    points = load_points() if points is None else points
    problems, count = [], 0
    for path in paths if submission else bank_files(paths):
        point = None
        if not submission:
            point, why = bank_file_point(path, root)
            if why:
                problems.append("%s: %s" % (path, why))
                continue
            if point not in points:
                problems.append("%s: %s is not a sub-topic of the blueprint" % (path, point))
                continue
        try:
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
        except (OSError, UnicodeDecodeError) as e:
            problems.append("%s: cannot be read (%s)" % (path, e))
            continue
        claims, found = read_bank_file(text, points=points, point=point, submission=submission)
        count += len(claims)
        problems.extend("%s:%s" % (path, p[len("line ") :]) for p in found)
    return problems, count


def main(argv=None):
    parser = argparse.ArgumentParser(description="Check claims bank files or a submission.")
    parser.add_argument("paths", nargs="*", help="bank files or folders (default: claims/)")
    parser.add_argument("--submission", action="store_true", help="the files are a submission")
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
    if args.submission and not args.paths:
        parser.error("--submission needs the submitted files")
    paths = args.paths or [os.path.join(HERE, BANK_FOLDER)]
    problems, count = check(paths, submission=args.submission)
    for line in problems:
        print(line)
    print("%d claims read; %d problems" % (count, len(problems)))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
