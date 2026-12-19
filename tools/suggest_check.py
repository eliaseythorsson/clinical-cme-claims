# SPDX-License-Identifier: MIT
"""Check one suggested edit before the owner's private comment review writes it to the signing
page (clinical-cme#436, ADR 0033's amendment; the procedure: tools/comment_review_prompt.md).

A suggestion is drafted from one of the owner's private comments: {claim, point, from, old: {the
claim's fields as they are}, new: {the fields as they would be}, why}. It is accepted on the page
with one tap, as an `edit` signature with sign: true, so it must pass at the nightly merge exactly
as drafted. This script checks it with check.py's own rules, never restated here:

- the shape: a claim id and point, `new` changes only the fields a physician may edit
  (check.CLAIM_EDITABLE), `old` names the same fields, `why` one line of plain text;
- the edit itself: applied to the bank's claim through check.claims_reduce (`edit`, signed by the
  owner), the edited claim passes the entry check (statement at most 500 characters, plain text,
  no links in text, https addresses of public hosts, the point in the blueprint);
- `old` matches the claim in the bank (otherwise a warning: the claim changed since);
- the eight-word test: the new statement keeps no eight words in a row of any text given with
  --against (the private passage, the guideline's page as read) or --comment (the owner's comment):
  a statement is in our own words, never the source's or the comment's;
- unless --offline, each new url's host resolves, and only to public addresses (tools/bank.py).
  Whether a page loads is the review's own check (the prompt), not this script's.

    python3 tools/suggest_check.py SUGGESTION.json [--against FILE ...] [--comment FILE]
        [--claim CLAIM.json] [--root DIR] [--offline]

SUGGESTION.json: the suggestion as it would be written (other fields are ignored). --claim: the
claim's line as a bank file holds it, when it is not in the bank's files under --root. Prints {"ok",
"problems", "warnings"} as JSON; exit 0 when ok, 1 with problems, 2 when a file cannot be read.
Standard library only, Python 3.8+. The texts are read as data and never leave this machine."""

import argparse
import copy
import json
import os
import re
import sys
import unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for p in (ROOT, HERE):
    if p not in sys.path:
        sys.path.insert(0, p)

import bank as B  # noqa: E402 -- tools/ is on the path above

import check  # noqa: E402 -- check.py sits at the repository's root, above tools/

RUN = 8  # words in a row that a statement may not share with a source or a comment
WHY_MAX = 200  # characters of a suggestion's reason
SIGNER = "owner"
WORD_RE = re.compile(r"[a-z0-9]+(?:[.,][0-9]+)*")


def words(text):
    """The words of `text` as the eight-word test compares them: case, accents, punctuation and
    the kind of dash or quote set aside; a number keeps its decimal point."""
    text = unicodedata.normalize("NFKD", str(text))
    text = "".join("" if unicodedata.combining(ch) else ch if ord(ch) < 128 else " " for ch in text)
    return WORD_RE.findall(text.lower())


def shared_run(statement, text, n=RUN):
    """The first run of `n` words of `statement` that `text` also has, as one string, or None."""
    mine, theirs = words(statement), words(text)
    if len(mine) < n or len(theirs) < n:
        return None
    seen = {tuple(theirs[i : i + n]) for i in range(len(theirs) - n + 1)}
    for i in range(len(mine) - n + 1):
        run = tuple(mine[i : i + n])
        if run in seen:
            return " ".join(run)
    return None


def shape_problems(s):
    """What is wrong with the suggestion's own shape."""
    if not isinstance(s, dict):
        return ["the suggestion is a JSON object"]
    out = []
    if not (isinstance(s.get("claim"), str) and check.CLAIM_ID_RE.match(s["claim"])):
        out.append("claim: the claim's id")
    if not (isinstance(s.get("point"), str) and check.CLAIM_POINT_RE.match(s["point"])):
        out.append("point: the claim's point")
    new, old = s.get("new"), s.get("old")
    if not isinstance(new, dict) or not new:
        out.append("new: the fields as they would be, at least one")
    else:
        extra = sorted(set(new) - set(check.CLAIM_EDITABLE))
        if extra:
            out.append(
                "new changes %s: an edit changes only %s"
                % (", ".join(extra), ", ".join(check.CLAIM_EDITABLE))
            )
        if not isinstance(old, dict) or set(old) != set(new):
            out.append("old: the same fields as new, as the claim has them now")
    why = s.get("why")
    if not (isinstance(why, str) and why.strip()):
        out.append("why: one line, in our own words")
    else:
        if len(why) > WHY_MAX:
            out.append("why is %d characters: one line, at most %d" % (len(why), WHY_MAX))
        out.extend(check._claim_text_problems("why", why))
    return out


def check_suggestion(s, record, texts=(), comment=None, resolver=None):
    """(problems, warnings) for suggestion `s` against the bank record `record` (None: the claim
    is not known). `texts`: [(name, text)] the statement must not copy; `comment`: the owner's
    comment's text, likewise; `resolver`: host -> addresses, or None for no host check."""
    problems = shape_problems(s)
    warnings = []
    if problems:
        return problems, warnings
    new = s["new"]
    if record is None:
        return ["claim %s is not in the bank: give it with --claim" % s["claim"]], warnings
    if check.claim_subtopic(str(record.get("point"))) != check.claim_subtopic(s["point"]):
        problems.append("point %s is not the claim's sub-topic" % s["point"])
    for k in sorted(s["old"]):
        if json.dumps(s["old"][k], sort_keys=True) != json.dumps(record.get(k), sort_keys=True):
            warnings.append("old %s does not match the claim as it is now" % k)
    unchanged = [
        k
        for k in new
        if json.dumps(new[k], sort_keys=True) == json.dumps(record.get(k), sort_keys=True)
    ]
    if unchanged and len(unchanged) == len(new):
        problems.append("new changes nothing")
    bank = check.new_bank([record])
    at = (
        s.get("at")
        if isinstance(s.get("at"), str) and check.CLAIM_AT_RE.match(s["at"])
        else "2000-01-01"
    )
    action = {"type": "edit", "who": SIGNER, "id": record["id"], "fields": copy.deepcopy(new)}
    action.update(sign=True, at=at)
    after = check.claims_reduce(bank, action, clinicians=(SIGNER,), points=check.load_points())
    if not after["changed"]:
        problems.append(after["log"][0]["text"])
    statement = new.get("statement")
    if isinstance(statement, str):
        for name, text in list(texts) + ([("the comment", comment)] if comment else []):
            run = shared_run(statement, text)
            if run:
                problems.append(
                    "statement keeps eight words in a row of %s (%s): write it in our own words"
                    % (name, run)
                )
    if resolver is not None:
        cache = {}
        for name in ("url", "fulltext_url"):
            if isinstance(new.get(name), str):
                problems.extend(B.host_problems(name, new[name], resolver, cache))
    return problems, warnings


def _read(path, as_json=False):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh) if as_json else fh.read()


def main(argv=None):
    ap = argparse.ArgumentParser(description="Check a suggested edit of a claim.")
    ap.add_argument("suggestion", help="the suggestion as JSON")
    ap.add_argument(
        "--against", action="append", default=[], help="a text the statement must not copy"
    )
    ap.add_argument("--comment", help="the owner's comment, as a text file")
    ap.add_argument(
        "--claim", help="the claim's bank line as JSON, when it is not in the bank's files"
    )
    ap.add_argument("--root", default=ROOT, help="the bank's folder (default: this clone)")
    ap.add_argument("--offline", action="store_true", help="skip the hosts' resolved addresses")
    args = ap.parse_args(argv)
    try:
        s = _read(args.suggestion, as_json=True)
        texts = [(os.path.basename(p), _read(p)) for p in args.against]
        comment = _read(args.comment) if args.comment else None
        given = _read(args.claim, as_json=True) if args.claim else None
    except (OSError, UnicodeDecodeError, ValueError) as e:
        print(json.dumps({"ok": False, "problems": ["cannot read: %s" % e], "warnings": []}))
        return 2
    record = None
    if isinstance(given, dict):
        record = check.claim_record(
            {k: v for k, v in given.items() if k in check.CLAIM_FIELDS + check.CLAIM_OPTIONAL}
        )
    elif isinstance(s, dict) and isinstance(s.get("claim"), str):
        bank = B.read_bank(args.root, partial=True)[0]  # it writes nothing to the bank
        record = B.find(
            bank, s["claim"], s.get("point") if isinstance(s.get("point"), str) else None
        )
    problems, warnings = check_suggestion(
        s, record, texts, comment, resolver=None if args.offline else B.resolve
    )
    print(json.dumps({"ok": not problems, "problems": problems, "warnings": warnings}, indent=1))
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
