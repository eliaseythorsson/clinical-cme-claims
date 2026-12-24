#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Two versions of one bank file brought together, entry by entry (clinical-cme#835). Standard
library only, Python 3.8+.

    python3 tools/merge_lines.py BASE OURS THEIRS PATH      git's merge driver: writes OURS

git merges text by neighbouring lines: two sessions that each add a claim at the end of one file
conflict, though nothing is in doubt. Here an entry is known by what names it: a claim by its id, a
reading by its claim and round, a point left empty by its point, a proposed point by its id, any
other line by its own text. An entry only one side added, changed or took out is taken from that
side. An entry both sides changed, and not to the same line, is a conflict: it is named, and nothing
is written. Every line is kept as it stands, byte for byte.

Exit 0 when merged, 1 on a conflict (git then keeps the file as conflicted), 2 on a usage error."""

import json
import sys

NAMED = {  # folder: the fields that name an entry
    "claims": ("id",),
    "readings": ("claim", "round"),
    "empty": ("point",),
    "proposals": ("id",),
}


def _name(line, fields):
    try:
        entry = json.loads(line.decode("utf-8"))
        return tuple(str(entry[f]) for f in fields)
    except (ValueError, KeyError, TypeError):
        return None


def entries(data, path):
    """{name: line} of a file's bytes, in its order. A name that comes twice gets its number, so
    that no line hides another. `path`: from the bank's root, with `/`."""
    fields = NAMED.get(path.split("/")[0])
    out, seen = {}, {}
    for line in (data or b"").split(b"\n"):
        if not line.strip():
            continue
        name = (fields and _name(line, fields)) or (line.decode("utf-8", "replace"),)
        seen[name] = seen.get(name, 0) + 1
        out[name + (seen[name],)] = line
    return out


def merge(base, ours, theirs, path):
    """(bytes, []) or (None, [names both sides changed]) of three versions of one file (bytes, or
    None where the side has no file)."""
    if ours == theirs or theirs == base:
        return ours, []
    if ours == base:
        return theirs, []
    b, o, t = (entries(x, path) for x in (base, ours, theirs))
    out, clash = [], []
    for name in list(o) + [n for n in t if n not in o]:
        was, mine, yours = b.get(name), o.get(name), t.get(name)
        if mine == yours or yours == was:
            keep = mine
        elif mine == was:
            keep = yours
        else:
            clash.append(name)
            continue
        if keep is not None:
            out.append(keep)
    if clash:
        return None, clash
    return (b"\n".join(out) + b"\n" if out else b""), []


def say(name):
    return " ".join(x[:80] for x in name[:-1])


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 4:
        print(__doc__.split("\n\n")[1].strip(), file=sys.stderr)
        return 2
    held = []
    for path in argv[:3]:
        with open(path, "rb") as fh:
            held.append(fh.read())
    merged, clash = merge(held[0], held[1], held[2], argv[3])
    if clash:
        print("%s: changed on both sides: %s" % (argv[3], "; ".join(map(say, clash))))
        return 1
    with open(argv[1], "wb") as fh:
        fh.write(merged)
    return 0


if __name__ == "__main__":
    sys.exit(main())
