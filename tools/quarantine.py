#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Set aside the lines of the bank that the check refuses, so that the rest can be merged into
(the owner's decision of 2026-12-19 on eliaseythorsson/clinical-cme#688 and #690). Standard
library only, Python 3.8+.

    python3 tools/quarantine.py [--max 5] [--dry-run] [--at RUN_AT]

A tool that writes the bank reads it whole first and stops on a line the check refuses
(bank.read_bank, clinical-cme#690), so one such line stopped every merge until someone mended
it. This command takes the line out instead, word for word, and keeps it:

- a refused line of `claims/<DOMAIN>/<sub-topic>.jsonl` or `readings/<DOMAIN>/<sub-topic>.jsonl`
  moves to the end of `quarantine/<the same path>`, as it stood (a text that a line separator
  cut in two moves as its two pieces, one after the other, so the line is whole again there);
- the readings of a claim that is set aside go with it (a reading of no claim is refused too);
- `quarantine/log.jsonl` gets one line for each: `{at, file, line, claim, why, follows}`, `why`
  the check's own reasons, `follows` true for a reading that left only because its claim did.

Nothing under `quarantine/` is read by the check, the tools or a round. To put a line back,
mend it and move it into its file by a pull request (FORMAT.md, "Lines set aside").

It is a rescue for the odd line, not a way past the check, so it holds two limits and sets
nothing aside beyond them:

- at most `--max` lines with a fault of their own in one run (QUARANTINE_MAX; readings that
  only follow their claim are not counted). More than a handful at once means the check
  changed or a tool is at fault, not the lines: a person looks first;
- the bank must check clean once the lines are out. What is not a line's fault (an id held by
  two files, a file in the wrong place or of no sub-topic, a file that is not UTF-8, a standing
  its readings do not show) cannot be set aside. Then every file is put back as it was.

The report: `quarantined` (one object a line: `file`, `line`, `claim`, `why`, `follows`),
`written` (the paths changed), `problems` (what is still refused; empty when clean) and `error`
(why nothing was set aside, else null). With `--dry-run` nothing is written and `written` names
what would be. Exit 0 when the bank checks clean (nothing to set aside included), 1 when it
does not (a dry run of a bank with a refused line: 1, since the line is still there).
`tools/merge_inbox.py` runs this itself when its read refuses the bank; the weekly demote and
the audit still stop, until a merge has set the line aside."""

import argparse
import datetime as dt
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import bank as B  # noqa: E402 -- tools/bank.py, beside this file
from bank import check  # noqa: E402

QUARANTINE_FOLDER = "quarantine"
QUARANTINE_LOG = "log.jsonl"
QUARANTINE_MAX = 5  # lines with a fault of their own set aside in one run
WHY_MAX = 300  # characters of one reason kept in the log
LOGGED = ("file", "line", "claim", "why", "follows")  # of a line set aside: report and log
LINE_RE = re.compile(r"line (\d+): (.*)", re.DOTALL)


def now():
    return (
        dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    )


def _read(path):
    """A file's text with its line ends as they are (the check counts lines with
    `str.splitlines`, which gives the same lines whether or not `\\r\\n` was read as `\\n`)."""
    with open(path, encoding="utf-8", newline="") as fh:
        return fh.read()


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)


def _refused(problems):
    """{line number: [why]} of a file reader's problems ("line N: why")."""
    out = {}
    for p in problems:
        m = LINE_RE.match(p)
        if m:
            out.setdefault(int(m.group(1)), []).append(m.group(2))
    return out


def _value(piece, name):
    """Field `name` of a line that is a JSON object, when it is a string; else None."""
    try:
        value = json.loads(piece)
    except ValueError:
        return None
    value = value.get(name) if isinstance(value, dict) else None
    return value if isinstance(value, str) else None


def _files(root, folder):
    """[(path relative to `root`, sub-topic, text)] of a bank folder's .jsonl files."""
    top = os.path.join(root, folder)
    out = []
    if os.path.isdir(top):
        for path in check.bank_files([top]):
            if path.endswith(".jsonl"):
                rel = os.path.relpath(path, root).replace(os.sep, "/")
                out.append((rel, os.path.basename(path)[: -len(".jsonl")], _read(path)))
    return out


def plan(root=B.ROOT, points=None):
    """(the lines the check refuses, the files without them): ([{file, line, claim, why,
    follows, text}], {path: text}). Raises UnicodeDecodeError or OSError on a file that cannot
    be read: not a line's fault."""
    points = check.load_points() if points is None else points
    found, after, kept, gone = [], {}, {}, {}

    def take(rel, text, refused, claim_of, follows=lambda cid: False):
        pieces = text.splitlines(keepends=True)
        for n in sorted(refused):
            cid = claim_of(pieces[n - 1])
            found.append(
                {
                    "file": rel,
                    "line": n,
                    "claim": cid,
                    "why": [w[:WHY_MAX] for w in refused[n]],
                    "follows": follows(cid),
                    "text": pieces[n - 1],
                }
            )
        if refused:
            after[rel] = "".join(p for n, p in enumerate(pieces, 1) if n not in refused)

    for rel, sub, text in _files(root, check.BANK_FOLDER):
        claims, problems = check.read_bank_file(text, points=points, point=sub)
        refused = _refused(problems)
        kept[sub] = {c["id"]: c for c in claims}
        pieces = text.splitlines(keepends=True)
        # the ids that leave the file: a second line of an id whose first stays takes no reading
        ids = {_value(pieces[n - 1], "id") for n in refused}
        gone[sub] = {cid for cid in ids if cid is not None and cid not in kept[sub]}
        take(rel, text, refused, lambda piece: _value(piece, "id"))
    for rel, sub, text in _files(root, check.BANK_READINGS_FOLDER):
        if sub not in kept:
            continue  # readings with no claims file: the file's fault, left for the check
        _, problems = check.read_readings_file(text, points=points, point=sub, claims=kept[sub])
        take(
            rel,
            text,
            _refused(problems),
            lambda piece: _value(piece, "claim"),
            lambda cid, sub=sub: cid in gone[sub],
        )
    return found, after


def _ended(piece):
    """Whether a line as cut by `str.splitlines` carries its line end."""
    return piece.splitlines()[0] != piece if piece else False


def quarantine(root=B.ROOT, points=None, limit=QUARANTINE_MAX, at=None, dry_run=False):
    """Set the refused lines aside (the module's text). Returns the report; `error` says why
    nothing was set aside, and then no file is changed."""
    points = check.load_points() if points is None else points
    at = at or now()
    out = {"quarantined": [], "written": [], "problems": [], "error": None}
    folders = [os.path.join(root, f) for f in (check.BANK_FOLDER, check.BANK_READINGS_FOLDER)]
    folders = [f for f in folders if os.path.isdir(f)]

    def clean():
        return check.check(folders, points=points, root=root)[0]

    try:
        found, after = plan(root, points)
    except (OSError, UnicodeDecodeError) as e:
        out["problems"] = clean()
        out["error"] = "a file cannot be read (%s): not a line to set aside" % type(e).__name__
        return out
    own = [f for f in found if not f["follows"]]
    if not found:
        out["problems"] = clean()
        if out["problems"]:
            out["error"] = "no line is refused: what the check names is not a line to set aside"
        return out
    if len(own) > limit:
        out["problems"] = clean()
        out["error"] = (
            "%d lines are refused, more than %d at once: the check or a tool is at fault, "
            "not the lines; nothing set aside" % (len(own), limit)
        )
        return out
    writes = dict(after)
    added = {}
    for f in found:
        rel = QUARANTINE_FOLDER + "/" + f["file"]
        added[rel] = added.get(rel, "") + f["text"] + ("" if _ended(f["text"]) else "\n")
    log = QUARANTINE_FOLDER + "/" + QUARANTINE_LOG
    added[log] = "".join(
        json.dumps(
            {"at": at, **{k: f[k] for k in LOGGED}},
            ensure_ascii=True,
        )
        + "\n"
        for f in found
    )
    before = {}
    for rel, text in added.items():
        path = os.path.join(root, *rel.split("/"))
        before[rel] = _read(path) if os.path.isfile(path) else None
        held = before[rel] or ""
        writes[rel] = held + ("" if not held or _ended(held[-1]) else "\n") + text
    out["quarantined"] = [{k: f[k] for k in LOGGED} for f in found]
    out["written"] = sorted(writes)
    if dry_run:
        out["problems"] = clean()  # nothing was written: the bank is as refused as it was
        return out
    for rel in after:
        before[rel] = _read(os.path.join(root, *rel.split("/")))
    for rel, text in writes.items():
        _write(os.path.join(root, *rel.split("/")), text)
    out["problems"] = clean()
    if out["problems"]:  # not the lines' fault alone: every file as it was
        for rel, text in before.items():
            path = os.path.join(root, *rel.split("/"))
            if text is None:
                os.remove(path)
            else:
                _write(path, text)
        for rel in sorted(before, reverse=True):  # a folder this run made, now empty
            folder = os.path.dirname(os.path.join(root, *rel.split("/")))
            top = os.path.abspath(root)
            while (
                os.path.abspath(folder) != top and os.path.isdir(folder) and not os.listdir(folder)
            ):
                os.rmdir(folder)
                folder = os.path.dirname(folder)
        out.update(
            quarantined=[],
            written=[],
            error="the bank does not check clean without the refused lines (%d problems): "
            "nothing set aside" % len(out["problems"]),
        )
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description="Set aside the lines the check refuses.")
    parser.add_argument("--max", type=int, default=QUARANTINE_MAX, help="lines at once")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--at", help="the run's time (RUN_AT), ISO; default now")
    parser.add_argument("--root", default=B.ROOT, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.max < 1:
        parser.error("--max: at least 1")
    if args.at is not None and not check.claim_at_ok(args.at):
        parser.error("--at: an ISO time, as RUN_AT")
    out = quarantine(args.root, limit=args.max, at=args.at, dry_run=args.dry_run)
    out["dry_run"] = args.dry_run
    print(json.dumps(out, ensure_ascii=True, indent=1))
    return 1 if out["problems"] else 0  # an `error` always comes with its problems


if __name__ == "__main__":
    sys.exit(main())
