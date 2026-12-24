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
  the check's own reasons, `follows` true for a line that left only with another: a reading
  of a claim set aside, or a later piece of a text that a line separator cut.

A claim's readings can follow it only when the line still says whose it is: a whole JSON line,
a text cut by a line separator (its pieces joined are the line again), or a line cut short that
still names its id. The readings of a line that names no id are counted as faults of their own.

Nothing under `quarantine/` is read by the check, the tools or a round. To put a line back,
mend it and move it into its file by a pull request (FORMAT.md, "Lines set aside"). Until then no
new claim is filed under its id (`ids_set_aside`, which the merge and the candidates ask).

It is a rescue for the odd line, not a way past the check, so it holds two limits and sets
nothing aside beyond them:

- at most `--max` lines with a fault of their own in one run (QUARANTINE_MAX; lines that
  only follow another are not counted). More than a handful at once means the check
  changed or a tool is at fault, not the lines: a person looks first;
- the bank must check clean once the lines are out. What is not a line's fault (an id held by
  two files, a file in the wrong place or of no sub-topic, a file that is not UTF-8 or starts
  with a byte order mark, a standing its readings do not show) cannot be set aside. Then every
  file is put back as it was.

The quarantine's files are written first and the bank's last, and a write that fails (a full
disk, a file where the folder goes) puts every file back as it was: a line leaves its file
only once it is kept. A bank file whose every line is set aside is removed, not left empty.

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
# why a claim or finding is refused: (which, its id, the file that holds the line set aside)
SET_ASIDE_WHY = "%s %s: its id is set aside in %s; put that line back, or use another id"
WHY_MAX = 300  # characters of one reason kept in the log
LOGGED = ("file", "line", "claim", "why", "follows")  # of a line set aside: report and log
LINE_RE = re.compile(r"line (\d+): (.*)", re.DOTALL)
ID_RE = re.compile(r'"id"\s*:\s*"([^"\\]{1,200})"')  # the id a line cut short still names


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


class ByteOrderMark(ValueError):
    """A file that starts with a byte order mark: the check reads it as a fault of the first
    line, whose claim may be sound, so it is the file's fault and not a line's (clinical-cme#700)."""


def _files(root, folder):
    """[(path relative to `root`, sub-topic, text)] of a bank folder's .jsonl files. Raises
    ByteOrderMark on a file that starts with one."""
    top = os.path.join(root, folder)
    out = []
    if os.path.isdir(top):
        for path in check.bank_files([top]):
            if path.endswith(".jsonl"):
                rel = os.path.relpath(path, root).replace(os.sep, "/")
                text = _read(path)
                if text.startswith("\ufeff"):
                    raise ByteOrderMark(rel)
                out.append((rel, os.path.basename(path)[: -len(".jsonl")], text))
    return out


def _is_json(piece):
    try:
        json.loads(piece)
    except ValueError:
        return False
    return True


def _claim_lines(pieces, refused):
    """{line number: (claim id or None, whether it only continues the line before)} of a claims
    file's refused lines. A line the check could not read still says whose it is, so that its
    readings can follow it: a text that a line separator cut in pieces is one line again when
    the pieces are joined (the first piece is the line, the others continue it and are not
    counted), and a line cut short still names its id at its start."""
    out, lines, i = {}, sorted(refused), 0
    while i < len(lines):
        n = lines[i]
        cid = _value(pieces[n - 1], "id")
        if cid is None and not _is_json(pieces[n - 1]):
            j, joined = i, pieces[n - 1]
            while j + 1 < len(lines) and lines[j + 1] == lines[j] + 1:
                j += 1
                joined += pieces[lines[j] - 1]
                try:  # not strict: a control character in a text is what cut the line
                    whole = json.loads(joined, strict=False)
                except ValueError:
                    continue
                cid = whole.get("id") if isinstance(whole, dict) else None
                cid = cid if isinstance(cid, str) else None
                break
            if cid is not None:
                for k in range(i, j + 1):
                    out[lines[k]] = (cid, k > i)
                i = j + 1
                continue
            m = ID_RE.search(pieces[n - 1])
            cid = m.group(1) if m else None
        out[n] = (cid, False)
        i += 1
    return out


def ids_set_aside(root=B.ROOT):
    """{claim id: its file under quarantine/} of the claims set aside and not put back
    (clinical-cme#700): what `quarantine/claims/` holds, not the log, which keeps its lines. A
    line that names no id gives none."""
    out = {}
    top = os.path.join(root, QUARANTINE_FOLDER, check.BANK_FOLDER)
    for folder, _, names in sorted(os.walk(top)):
        for name in sorted(names):
            path = os.path.join(folder, name)
            with open(path, encoding="utf-8", errors="replace", newline="") as fh:
                pieces = fh.read().splitlines(keepends=True)
            for cid, _ in _claim_lines(pieces, range(1, len(pieces) + 1)).values():
                if cid is not None:
                    out.setdefault(cid, os.path.relpath(path, root).replace(os.sep, "/"))
    return out


def plan(root=B.ROOT, points=None):
    """(the lines the check refuses, the files without them): ([{file, line, claim, why,
    follows, text}], {path: text}). Raises UnicodeDecodeError or OSError on a file that cannot
    be read, ByteOrderMark on one that starts with a byte order mark: not a line's fault."""
    points = check.load_points() if points is None else points
    found, after, kept, gone = [], {}, {}, {}

    def take(rel, pieces, refused, lines):
        for n in sorted(refused):
            cid, follows = lines[n]
            found.append(
                {
                    "file": rel,
                    "line": n,
                    "claim": cid,
                    "why": [w[:WHY_MAX] for w in refused[n]],
                    "follows": follows,
                    "text": pieces[n - 1],
                }
            )
        if refused:
            after[rel] = "".join(p for n, p in enumerate(pieces, 1) if n not in refused)

    for rel, sub, text in _files(root, check.BANK_FOLDER):
        claims, problems = check.read_bank_file(
            text, points=points, point=sub, subjects=check.load_subjects()
        )
        refused = _refused(problems)
        kept[sub] = {c["id"]: c for c in claims}
        pieces = text.splitlines(keepends=True)
        lines = _claim_lines(pieces, refused)
        # the ids that leave the file: a second line of an id whose first stays takes no reading
        ids = {cid for cid, _ in lines.values()}
        gone[sub] = {cid for cid in ids if cid is not None and cid not in kept[sub]}
        take(rel, pieces, refused, lines)
    for rel, sub, text in _files(root, check.BANK_READINGS_FOLDER):
        if sub not in kept:
            continue  # readings with no claims file: the file's fault, left for the check
        _, problems = check.read_readings_file(
            text, points=points, point=sub, claims=kept[sub], own=True
        )
        refused = _refused(problems)
        pieces = text.splitlines(keepends=True)
        lines = {}
        for n in refused:
            cid = _value(pieces[n - 1], "claim")
            lines[n] = (cid, cid in gone[sub])
        take(rel, pieces, refused, lines)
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
    except ByteOrderMark as e:
        out["problems"] = clean()
        out["error"] = "%s starts with a byte order mark: not a line to set aside" % e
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
    added = {}
    for f in found:
        rel = QUARANTINE_FOLDER + "/" + f["file"]
        added[rel] = added.get(rel, "") + f["text"] + ("" if _ended(f["text"]) else "\n")
    log = QUARANTINE_FOLDER + "/" + QUARANTINE_LOG
    added[log] = "".join(
        json.dumps({"at": at, **{k: f[k] for k in LOGGED}}, ensure_ascii=True) + "\n" for f in found
    )
    paths = {rel: os.path.join(root, *rel.split("/")) for rel in list(added) + list(after)}
    try:  # every file as it is, before the first write
        before = {rel: _read(p) if os.path.isfile(p) else None for rel, p in paths.items()}
    except (OSError, UnicodeDecodeError) as e:
        out["problems"] = clean()
        out["error"] = "a file under %s/ cannot be read (%s): nothing set aside" % (
            QUARANTINE_FOLDER,
            type(e).__name__,
        )
        return out
    writes = {}  # the quarantine's files first, the bank's last: a line leaves once it is kept
    for rel, text in added.items():
        held = before[rel] or ""
        writes[rel] = held + ("" if not held or _ended(held[-1]) else "\n") + text
    writes.update(after)
    out["quarantined"] = [{k: f[k] for k in LOGGED} for f in found]
    out["written"] = sorted(writes)
    if dry_run:
        out["problems"] = clean()  # nothing was written: the bank is as refused as it was
        return out
    try:
        for rel, text in writes.items():
            if not text:  # a bank file whose every line is set aside goes
                os.remove(paths[rel])
            else:
                _write(paths[rel], text)
        out["problems"] = clean()
    except OSError as e:  # a full disk, a file where the folder goes: every file as it was
        _restore(root, paths, before)
        out.update(
            quarantined=[],
            written=[],
            problems=clean(),
            error="the lines could not be written (%s): nothing set aside" % type(e).__name__,
        )
        return out
    except BaseException:
        _restore(root, paths, before)
        raise
    if out["problems"]:  # not the lines' fault alone: every file as it was
        _restore(root, paths, before)
        out.update(
            quarantined=[],
            written=[],
            error="the bank does not check clean without the refused lines (%d problems): "
            "nothing set aside" % len(out["problems"]),
        )
    return out


def _restore(root, paths, before):
    """Every file of `before` ({path relative to root: text, or None for a file that was not
    there}) as it was, and no folder this run made left empty."""
    for rel, text in before.items():
        if text is not None:
            _write(paths[rel], text)
        elif os.path.isfile(paths[rel]):
            os.remove(paths[rel])
    top = os.path.abspath(root)
    for rel in sorted(before, reverse=True):
        folder = os.path.dirname(paths[rel])
        while os.path.abspath(folder) != top and os.path.isdir(folder) and not os.listdir(folder):
            os.rmdir(folder)
            folder = os.path.dirname(folder)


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
