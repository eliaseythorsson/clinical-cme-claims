#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Copy this public bank, whole, into its owner's private bank, and compare the two
(clinical-cme#836). Standard library only, Python 3.8+. Run in a clone of the public bank:

    python3 tools/copy_bank.py --to DIR [--replace PATH]...     DIR: a clone of the private bank
    python3 tools/copy_bank.py --to DIR --compare               writes nothing

Everything this repository holds goes along, line for line and with its ids: claims, readings,
quarantined lines, points left empty, candidates, confirmed editions, run records, and the tools,
tests and format. Only README.md and the workflows are the private bank's own: they come from
`private_bank/`. COPIED_FROM.json there names the commit that was copied.

It can be run again, and brings what changed here since. What the private bank changed itself stays:
files are joined entry by entry (tools/merge_lines.py), and a decision_points.txt it cut itself is
left as it is. Nothing else in the private repository is read into, changed or taken out. The tools
have one source, this repository: one changed there is a refusal.

It refuses, and writes nothing, when GitHub does not say that DIR's repository is private; when this
clone is not at the public bank's newest main, or DIR not at the private one's (a copy there that has
not landed yet is made anew, not added to); when DIR has changes that are not committed; when a file
of another kind stands in the way (--replace PATH names one that may go); when both banks
changed one entry; and when the bank that would come out does not pass check.py. It commits and
pushes nothing: look at the result, commit it, and push with DIR's own tools/bank_push.py.

--compare counts both banks and names what the private one lacks or has differently. An entry it
changed after the copy is no difference: it is counted as `changed_there`. Prints one JSON line, ids
and counts only. Exit 0 when copied, or with 0 differences; 1 when not; 2 on a usage error."""

import argparse
import collections
import io
import json
import os
import shutil
import sys
import tarfile
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import merge_lines  # noqa: E402 -- beside this file
from repo import (  # noqa: E402 -- beside this file
    COPIED,
    Stop,
    clean,
    git,
    must_be_private,
    origins,
    run,
    said,
    try_git,
)

PRIVATE = "private_bank/"
SUCCESSORS = "successors.json"
# cut from clinical-cme's blueprint in either bank (there by tools/point_proposals.py, #808), and
# held to it by bank_push's parity: what the private one cut itself stays
CUT = "decision_points.txt"
FOLDERS = ("claims/", "readings/", "empty/", "quarantine/", "candidates/")  # one entry a line
SHOWN = 50  # ids a list names at most; the counts are whole


def archive(root, commit):
    """{path: bytes} of every file of a commit."""
    done = try_git(root, "archive", "--format=tar", commit)
    if done.returncode:
        raise Stop("commit %s cannot be read here: %s" % (commit[:12], said(done)))
    out = {}
    with tarfile.open(fileobj=io.BytesIO(done.stdout)) as tar:
        for entry in tar:
            if entry.isfile():
                out[entry.name] = tar.extractfile(entry).read()
            elif not entry.isdir() and entry.name:
                raise Stop("%s is no plain file" % entry.name)
    return out


def as_private(files):
    """The public bank's files at the places they have in a private one."""
    out = {p: b for p, b in files.items() if p != "README.md" and not p.startswith(".github/")}
    for path, data in files.items():
        if path.startswith(PRIVATE + "workflows/"):
            out[".github/" + path[len(PRIVATE) :]] = data
    if PRIVATE + "README.md" in files:
        out["README.md"] = files[PRIVATE + "README.md"]
    return out


def newest_main(root, whose):
    """The commit a clone stands at; Stop when it is not the newest of its bank's main."""
    git(root, "fetch", "-q", "origin", "+refs/heads/main:refs/remotes/origin/main")
    head = git(root, "rev-parse", "HEAD")
    if head != git(root, "rev-parse", "refs/remotes/origin/main"):
        raise Stop("%s is not at the newest main of its repository: bring it there first" % whose)
    return head


def copied_before(folder, root):
    """(commit, files) of the last copy into `folder`, or (None, {}) before the first."""
    path = os.path.join(folder, COPIED)
    if not os.path.exists(path):
        return None, {}
    try:
        with open(path, encoding="utf-8") as fh:
            commit = json.load(fh)["commit"]
        if not isinstance(commit, str) or not commit.isalnum():
            raise ValueError
    except (ValueError, KeyError, TypeError):
        raise Stop("%s there cannot be read" % COPIED) from None
    return commit, as_private(archive(root, commit))


def is_lines(path):
    """A file of the bank with one entry a line; claims/README.md and its like are none."""
    return path.startswith(FOLDERS) and path.endswith(".jsonl")


def is_data(path):
    """The bank itself; every other file is a tool, a test or a text, whose source is here."""
    return is_lines(path) or path.startswith("runs/") or path == SUCCESSORS


def join(base, there, here, first, replace):
    """{path: bytes or None} of what the copy changes there; Stop with what is in its way."""
    out, way, tools, both = {}, [], [], []
    for path in sorted(set(base) | set(here)):
        was, mine, new = base.get(path), there.get(path), here.get(path)
        if mine == new or (path == CUT and not first and mine not in (None, was)):
            continue
        if first and mine is not None and path not in replace:
            way.append(path)
        elif not first and not is_data(path) and mine != was:
            tools.append(path)
        elif first or mine == was:
            out[path] = new
        elif is_lines(path):
            joined, clash = merge_lines.merge(was, mine, new, path)
            both += ["%s: %s" % (path, merge_lines.say(name)) for name in clash]
            if not clash and joined != mine:
                out[path] = joined
        elif new != was:
            both.append(path)
    for text, found in (
        ("in the way there (--replace PATH if it may go): ", way),
        ("changed there, though its source is here: ", tools),
        ("changed in both banks: ", both),
    ):
        if found:
            raise Stop(text + "; ".join(found[:SHOWN]) + "; nothing was written")
    return out


def write(root, files):
    for path, data in files.items():
        at = os.path.join(root, *path.split("/"))
        if data is None:
            if os.path.exists(at):
                os.remove(at)
            continue
        os.makedirs(os.path.dirname(at), exist_ok=True)
        with open(at, "wb") as fh:
            fh.write(data)


def passes(files):
    """Stop unless the bank `files` passes its own check.py, tried in a folder of its own."""
    tmp = tempfile.mkdtemp(prefix="copy-bank-")
    try:
        wanted = {p: b for p, b in files.items() if p.startswith("tools/") or "/" not in p}
        wanted.update((p, b) for p, b in files.items() if is_data(p))
        write(tmp, wanted)
        done = run([sys.executable, "check.py"], cwd=tmp)
        if done.returncode:
            raise Stop("the copy would not pass the check; nothing was written. " + said(done))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def items(files):
    """{(kind, path, name...): the entry's bytes} of everything a bank holds."""
    out = {}
    for path, data in files.items():
        if is_lines(path):
            for name, line in merge_lines.entries(data, path).items():
                out[(path.split("/")[0], path) + name] = line
        elif path == SUCCESSORS:
            try:
                for n, row in enumerate(json.loads(data.decode("utf-8"))):
                    line = json.dumps(row, sort_keys=True).encode()
                    out[("successors", path, str(row.get("tag")), n)] = line
            except (ValueError, AttributeError):
                out[("successors", path, "unreadable", 0)] = data
        else:
            out[("runs" if path.startswith("runs/") else "files", path, "", 0)] = data
    return out


def count(entries):
    """What a person can hold against the other bank: how many of each kind, the signatures, and
    the claims at each standing."""
    out = dict.fromkeys(["claims", "readings", "signatures", "empty", "quarantine"], 0)
    out.update(dict.fromkeys(["candidates", "successors", "runs"], 0))
    standings = collections.Counter()
    for key, line in entries.items():
        if key[0] != "files":
            out[key[0]] += 1
        if key[0] == "claims":
            try:
                claim = json.loads(line.decode("utf-8"))
                standings[str(claim.get("standing"))] += 1
                out["signatures"] += "signed" in claim
            except (ValueError, AttributeError, TypeError):
                standings["unreadable"] += 1
    return dict(out, standings=dict(sorted(standings.items())))


def cut_later(there, here):
    """Whether a decision_points.txt can be a later cut than ours: every sub-topic of ours with as
    many points or more. An emptied or shortened one is a loss, not the private bank's own."""
    try:
        mine, ours = (
            {s: int(n) for s, n in (x.split() for x in text.splitlines() if x[:1] not in ("", "#"))}
            for text in (there.decode("utf-8"), here.decode("utf-8"))
        )
    except ValueError:
        return False
    return all(mine.get(sid, -1) >= n for sid, n in ours.items())


def compare(base, there, here):
    """The two banks entry by entry, by what lies in them and not by how it was copied."""
    b, t, h = items(base), items(there), items(here)
    found = {"missing": [], "different": [], "taken_out_here": []}
    own = 0
    for key, line in h.items():
        if key not in t:
            # what waits in candidates/, or was left empty, goes when it is dealt with there
            if key[0] in ("candidates", "empty") and b.get(key) == line:
                own += 1
            else:
                found["missing"].append(key)
        elif t[key] != line:
            if key[1] == CUT and t[key] != b.get(key, t[key]) and cut_later(t[key], line):
                own += 1
            elif b.get(key) == line and key[0] != "files":
                own += 1
            else:
                found["different"].append(key)
    found["taken_out_here"] = [k for k in t if k not in h and b.get(k) == t[k]]
    # a file the copy does not know is the private repository's own, and no part of the bank
    bank = {k: v for k, v in t.items() if k[0] != "files" or k in h}
    out = {"differences": sum(map(len, found.values())), "here": count(h), "there": count(bank)}
    out["changed_there"] = own
    out["only_there"] = sum(k not in h and k[0] != "files" for k in t)
    for what, keys in found.items():
        if keys:
            out[what] = ["%s %s" % (k[1], merge_lines.say(k[2:])) for k in sorted(keys, key=str)]
            out[what] = [x.strip() for x in out[what][:SHOWN]]
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--to", required=True, metavar="DIR", help="a clone of the private bank")
    ap.add_argument("--compare", action="store_true", help="compare the two, write nothing")
    ap.add_argument("--replace", action="append", default=[], metavar="PATH")
    args = ap.parse_args(argv)
    folder = os.path.abspath(args.to)
    try:
        if git(folder, "rev-parse", "--show-prefix"):
            raise Stop("--to is a folder inside a repository, not a clone")
        if set(origins(folder)) & set(origins(ROOT)):
            raise Stop("--to is a clone of this bank itself")
        if not args.compare:
            must_be_private(folder)
        if not clean(folder):
            raise Stop(
                "there are changes there that are not committed. Commit them; or, when a copy was "
                "cut short, put them aside with `git stash -u` there, and run this again"
            )
        commit = newest_main(ROOT, "this clone")
        if not args.compare:
            newest_main(folder, "--to")
        here = as_private(archive(ROOT, commit))
        before, base = copied_before(folder, ROOT)
        there = archive(folder, "HEAD")
        if args.compare:
            out = compare(base, there, here)
            out = dict({"ok": not out["differences"], "commit": commit, "copied": before}, **out)
        else:
            changes = join(base, there, here, before is None, args.replace)
            after = {p: b for p, b in dict(there, **changes).items() if b is not None}
            passes(after)
            out = compare(here, after, here)
            if commit != before:
                record = {"repo": origins(ROOT)[0], "commit": commit}
                changes[COPIED] = (json.dumps(record, indent=1) + "\n").encode()
            write(folder, changes)
            out = dict({"ok": True, "commit": commit, "written": len(changes)}, **out)
    except (Stop, OSError) as e:
        out = {"ok": False, "error": str(e)}
    print(json.dumps(out))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
