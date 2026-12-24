#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""New decision points, proposed to the bank's owner, rarely (clinical-cme#808; its #793, decision
15). Standard library only, Python 3.8+. The blueprint changes only through him:

    python3 tools/point_proposals.py find --cme DIR           what could be proposed; writes nothing
    python3 tools/point_proposals.py add --cme DIR --subtopic ID --subject LABEL --text "..."
    python3 tools/point_proposals.py list [--claims]          every proposal; with the claims' text
    python3 tools/point_proposals.py approve ID [--text "..."] [--cme DIR --tag TAG]
                                                              his yes, or his own wording
    python3 tools/point_proposals.py reject ID
    python3 tools/point_proposals.py file --cme DIR           after the blueprint has the point
        [--today YYYY-MM-DD]    DIR: a checkout of clinical-cme

`find` lists, for a sub-topic of at most four points (the blueprint's rule is two to five), each
subject that at least three claims carry which stand under the sub-topic alone. The claims are in
use (checked, corroborated or signed). A subject counts as covered, and is left out, when a claim
under a numbered point carries it, or when a point, the sub-topic or its topic names it, by its
label or a synonym. It works from the claims' `subjects`: a claim without them is counted
(`without_subjects`) and never guessed at, so a bank with no labels gives no proposal.

`add` writes one that `find` lists, with a line in our own words saying what is to be decided. The
line reaches a public blueprint, so it may share no eight words in a row, and no number, with the
claims behind it (statement, fact and anchor), and may not name their sources. At most two are added
in a calendar month, whatever became of them. A subject
once proposed in a sub-topic is never proposed there again, and the claims behind a proposal never
count for another: so a rejected one does not come back under a second label either.

`tag` is what the point rests on: only guidelines the blueprint cites already, spelled as it does. A
title it does not cite may be private, so it never gets into the line: `uncited` counts the claims
that rest on one. When none of them is cited the `tag` is empty and there is no `line`, until the
owner approves with `--tag`, a tag the blueprint has (or "expert review").

An approval changes no claim. It is refused when the sub-topic would then have a sixth point. `line`
of its answer is the whole line for clinical-cme's `maintain.py add-point`. Once that is merged, `file` cuts
decision_points.txt from DIR's blueprint and moves the proposal's claims under the new number, with
those that came since on the same subject. Only a claim's `point` changes: its id, statement,
standing and signature stay. It can be run at any time; what the blueprint lacks waits.

The proposals are `proposals/points.jsonl`, one a line. Only a repository that GitHub calls private
is written: nobody but its owner sees a proposal. Nothing is committed or pushed here
(tools/bank_push.py). Prints one JSON line; exit 0, 1 when refused, 2 on a usage error."""

import argparse
import datetime
import glob
import hashlib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import bank as B  # noqa: E402 -- beside this file
from bank import check  # noqa: E402
from repo import Stop, git, must_be_private  # noqa: E402
from suggest_check import RUN, shared_run, words  # noqa: E402

ROOT = B.ROOT
PROPOSALS = "proposals/points.jsonl"
ENOUGH = 3  # claims on one subject
A_MONTH = 2
MOST_POINTS = 5  # a sub-topic's, as clinical-cme's tests/test_default_blueprint.py holds it
SHOWN = 10  # candidates `find` lists
TEXT_MAX = 160
IN_USE = ("checked", "corroborated", "signed")
TEMPLATES = "plugins/clinical-cme/skills/clinical-cme/templates"
NO_GUIDELINE = "expert review"  # as the blueprint marks a point no guideline answers
NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)*")
TAGS_RE = re.compile(r"\s*\[[^\[\]]*\]\s*$")
FIELDS = ("id", "subtopic", "subject", "text", "tag", "uncited", "claims", "proposed", "state")
STATES = ("open", "approved", "rejected", "filed")


def read_json(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError) as e:
        raise Stop("%s cannot be read (%s)" % (path, type(e).__name__)) from None


def blueprint(cme):
    """(path, {sub-topic: {"names": its and its topic's names, "points": [text]}})."""
    path = os.path.join(cme, *(TEMPLATES + "/blueprint.json").split("/"))
    out = {}
    for area in read_json(path).values():
        for topic, name in (area.get("topics") or {}).items():
            for sid, sub in ((area.get("subtopics") or {}).get(topic) or {}).items():
                names = [name, sub.get("label") or ""]
                out[sid] = {"names": names, "points": list(sub.get("points") or [])}
    return path, out


def subject_names(cme):
    """{label: [the label and its synonyms, as `spoken` gives them]}."""
    out = {}
    for path in sorted(glob.glob(os.path.join(cme, *(TEMPLATES + "/subjects*.json").split("/")))):
        for label, entry in (read_json(path).get("subjects") or {}).items():
            out[label] = [spoken(x) for x in [label] + list(entry.get("also") or [])]
    if not out:
        raise Stop("no subject list in %s" % cme)
    return out


def spoken(text):
    """A text as its words between spaces, a plural or a possessive like its singular, to look a
    name up in."""
    text = re.sub(r"['\u2019]s\b", "", text)
    return " %s " % " ".join(w[:-1] if len(w) > 3 and w.endswith("s") else w for w in words(text))


def names_it(text, names):
    text = spoken(text)
    return any(n.strip() and n in text for n in names)


def without_tag(point):
    return " ".join(TAGS_RE.sub("", point).split())


def read_proposals():
    path = os.path.join(ROOT, *PROPOSALS.split("/"))
    if not os.path.exists(path):
        return []
    out = []
    with open(path, encoding="utf-8") as fh:
        for n, line in enumerate(fh, 1):
            if not line.strip():
                continue
            try:
                p = json.loads(line)
            except ValueError:
                p = None
            # a line passed over could be a rejection forgotten: nothing goes on without it
            if (
                not isinstance(p, dict)
                or any(k not in p for k in FIELDS)
                or p["state"] not in STATES
                or not isinstance(p["claims"], list)
            ):
                raise Stop("%s, line %d, is no proposal: mend it first" % (PROPOSALS, n))
            out.append(p)
    return out


def write_proposals(proposals):
    path = os.path.join(ROOT, *PROPOSALS.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("".join(json.dumps(p, ensure_ascii=False) + "\n" for p in proposals))


def candidates(cme, proposals):
    """(what could be proposed, most claims first; counts)."""
    _, subs = blueprint(cme)
    names = subject_names(cme)
    claims = B.read_bank(ROOT)[0]["claims"]
    said = {(p["subtopic"], p["subject"]) for p in proposals}
    taken = {(p["subtopic"], cid) for p in proposals for cid in p["claims"]}
    bare, numbered = {}, {}
    counts = {"claims": 0, "without_subjects": 0, "full_subtopics": 0}
    for c in claims:
        sid, _, number = c["point"].partition("#")
        if number and c.get("standing") != "withdrawn":  # a lapsed one still shows what it covers
            numbered.setdefault(sid, set()).update(c.get("subjects") or [])
        if c.get("standing") not in IN_USE:
            continue
        counts["claims"] += 1
        counts["without_subjects"] += not c.get("subjects")
        for label in c.get("subjects") or []:
            if not number and (sid, c["id"]) not in taken:
                bare.setdefault(sid, {}).setdefault(label, []).append(c)
    out = []
    for sid in sorted(bare):
        sub = subs.get(sid)
        if sub is None:
            continue
        open_to = {}
        for label, found in bare[sid].items():
            mine = names.get(label, [spoken(label)])
            if (
                len(found) >= ENOUGH
                and (sid, label) not in said
                and label not in numbered.get(sid, ())
                and not any(names_it(t, mine) for t in sub["names"] + sub["points"])
            ):
                open_to[label] = found
        # each claim is behind one subject: the one with the most claims takes them first
        used, some = set(), False
        for label in sorted(open_to, key=lambda x: (-len(open_to[x]), x)):
            left = [c for c in open_to[label] if c["id"] not in used]
            if len(left) < ENOUGH:
                continue
            some = True
            waiting = sum(p["subtopic"] == sid and p["state"] == "approved" for p in proposals)
            if len(sub["points"]) + waiting >= MOST_POINTS:
                continue
            used.update(c["id"] for c in left)
            out.append({"subtopic": sid, "name": sub["names"], "subject": label, "claims": left})
        counts["full_subtopics"] += some and not used
    out.sort(key=lambda x: (-len(x["claims"]), x["subtopic"], x["subject"]))
    return out, counts


def this_month(proposals, today):
    return sum(str(p["proposed"])[:7] == today[:7] for p in proposals)


def text_problems(text, claims, points=()):
    """What is wrong with a point's line, which a public blueprint will hold."""
    out = []
    if not text or text != " ".join(text.split()) or len(text) > TEXT_MAX:
        return ["one line of at most %d characters" % TEXT_MAX]
    out += check._claim_text_problems("text", text)
    if re.search(r"[\[\]]", text):
        out.append("no brackets: what it rests on is added after it")
    if text.casefold() in {without_tag(p).casefold() for p in points}:
        out.append("the sub-topic has this point already")
    numbers = set(NUMBER_RE.findall(text))
    for c in claims:
        held = [str(c.get(k) or "") for k in ("statement", "fact", "anchor")]
        if any(shared_run(text, x) for x in held):
            out.append("%d words in a row of claim %s" % (RUN, c["id"]))
        if any(numbers & set(NUMBER_RE.findall(x)) for x in held):
            out.append("a number of claim %s: ask the question, do not answer it" % c["id"])
        title = spoken(c["source"]["title"])
        if names_it(text, [title, re.sub(r" (?:19|20)\d\d $", " ", title)]):  # its year or not
            out.append("it names the source of claim %s" % c["id"])
    return out


def cited_tags(subs):
    """{a guideline's title, folded as check.py compares titles: its tag in the blueprint}."""
    cited = {}
    for sub in subs.values():
        for p in sub["points"]:
            m = TAGS_RE.search(p)
            for tag in m.group(0).strip(" []").split(";") if m else []:
                cited.setdefault(check._claim_title({"source": {"title": tag}}), tag.strip())
    return cited


def rests_on(claims, subs):
    """(the guidelines the claims come from, as the blueprint cites them; how many claims come from
    one it does not cite). A title it does not cite is never given: it may be private, and the line
    is public."""
    cited, tags, uncited = cited_tags(subs), {}, 0
    for c in claims:
        if c.get("tier") == 1:
            tag = cited.get(check._claim_title(c))
            if tag:
                tags[tag] = tags.get(tag, 0) + 1
            else:
                uncited += 1
    if not tags and not uncited:
        return NO_GUIDELINE, 0
    return "; ".join(sorted(tags, key=lambda t: (-tags[t], t))[:3]), uncited


def said_of(p):
    """A proposal as it is shown, with its public line once it has a tag."""
    return dict(p, line="%s [%s]" % (p["text"], p["tag"])) if p["tag"] else dict(p)


def cmd_find(args):
    proposals = read_proposals()
    found, counts = candidates(args.cme, proposals)
    out = dict(counts, may_add=max(0, A_MONTH - this_month(proposals, args.today)))
    out["found"] = len(found)
    out["candidates"] = [
        dict(x, claims=[{k: c[k] for k in ("id", "statement", "source")} for c in x["claims"]])
        for x in found[:SHOWN]
    ]
    if counts["claims"] == counts["without_subjects"]:
        out["note"] = "no claim has a subject label yet, so nothing can be proposed"
    return out


def cmd_add(args):
    must_be_private(ROOT)
    proposals = read_proposals()
    if this_month(proposals, args.today) >= A_MONTH:
        raise Stop("%d were proposed this month already: wait for the next" % A_MONTH)
    found, _ = candidates(args.cme, proposals)
    mine = [x for x in found if (x["subtopic"], x["subject"]) == (args.subtopic, args.subject)]
    if not mine:
        raise Stop("`find` does not list %s in %s" % (args.subject, args.subtopic))
    claims, subs = mine[0]["claims"], blueprint(args.cme)[1]
    wrong = text_problems(args.text, claims, subs[args.subtopic]["points"])
    if wrong:
        raise Stop("the text: " + "; ".join(wrong))
    tag, uncited = rests_on(claims, subs)
    key = "%s %s" % (args.subtopic, args.subject)
    p = {
        "id": "pp-" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:8],
        "subtopic": args.subtopic,
        "subject": args.subject,
        "text": args.text,
        "tag": tag,
        "uncited": uncited,
        "claims": [c["id"] for c in claims],
        "proposed": args.today,
        "state": "open",
    }
    write_proposals(proposals + [p])
    return {"proposal": said_of(p)}


def cmd_list(args):
    proposals = [said_of(p) for p in read_proposals()]
    if args.claims:
        bank = B.read_bank(ROOT, partial=True)[0]
        for p in proposals:
            behind = [B.find(bank, cid, p["subtopic"]) for cid in p["claims"]]
            keep = ("id", "statement", "standing", "source", "locator")
            p["claims"] = [{k: c[k] for k in keep if k in c} for c in behind if c]
    counts = {s: sum(p["state"] == s for p in proposals) for s in STATES}
    return dict(counts, proposals=proposals)


def public_tag(args):
    """`--tag` as the blueprint in --cme spells it; Stop when it cites no such guideline."""
    if not args.cme:
        raise Stop("--tag needs --cme DIR, to see that the blueprint cites it")
    cited = dict(cited_tags(blueprint(args.cme)[1]))
    cited.setdefault(NO_GUIDELINE, NO_GUIDELINE)
    out = []
    for tag in args.tag.split(";"):
        mine = cited.get(check._claim_title({"source": {"title": tag}}))
        if not mine:
            raise Stop("the blueprint cites no such guideline: give a tag it has")
        out.append(mine)
    return "; ".join(out)


def no_sixth(p, proposals):
    """Stop when the sub-topic's points, with those approved and not filed yet, are the most."""
    sid = p["subtopic"]
    waiting = sum(
        x["subtopic"] == sid and x["state"] == "approved" and x["id"] != p["id"] for x in proposals
    )
    if check.load_points().get(sid, 0) + waiting >= MOST_POINTS:
        raise Stop(
            "%s has %d points with those approved, the most a sub-topic may have"
            % (sid, MOST_POINTS)
        )


def decide(args, state):
    must_be_private(ROOT)
    proposals = read_proposals()
    mine = [p for p in proposals if p["id"] == args.id]
    if not mine:
        raise Stop("no proposal %s" % args.id)
    p = mine[0]
    if p["state"] == "filed":
        raise Stop("%s is a point of the blueprint already" % args.id)
    if state == "approved":
        no_sixth(p, proposals)
        if args.tag is not None:
            p["tag"] = public_tag(args)
        if not p["tag"]:
            raise Stop(
                "the blueprint cites none of the guidelines behind %s: approve it with --cme DIR "
                "--tag and a tag the blueprint has" % args.id
            )
    text = getattr(args, "text", None)
    if text is not None:
        bank = B.read_bank(ROOT, partial=True)[0]
        behind = [B.find(bank, cid, p["subtopic"]) for cid in p["claims"]]
        wrong = text_problems(text, [c for c in behind if c])
        if wrong:
            raise Stop("the text: " + "; ".join(wrong))
        p["text"] = text
    p.update(state=state, decided=args.today)
    write_proposals(proposals)
    return {"proposal": said_of(p)}


def cmd_approve(args):
    return decide(args, "approved")


def cmd_reject(args):
    return decide(args, "rejected")


def cmd_file(args):
    must_be_private(ROOT)
    path, subs = blueprint(args.cme)
    counts = check.bank_points(read_json(path))
    proposals = read_proposals()
    claims = B.read_bank(ROOT)[0]["claims"]  # refuses a bank that does not check clean
    # the numbers go up only at the end of a sub-topic: one that loses a point, or a sub-topic,
    # leaves claims under a number that says something else
    shrunk = [s for s, n in check.load_points().items() if counts.get(s, -1) < n]
    if shrunk:
        raise Stop("the blueprint there has fewer points in %s" % ", ".join(sorted(shrunk)[:5]))
    move, filed, waiting = {}, {}, []
    for p in proposals:
        if p["state"] != "approved":
            continue
        points = [without_tag(x) for x in (subs.get(p["subtopic"]) or {"points": []})["points"]]
        if p["text"] not in points:
            waiting.append(p["id"])
            continue
        point = "%s#%d" % (p["subtopic"], points.index(p["text"]) + 1)
        filed[p["id"]] = {"point": point, "claims": 0}
        p.update(state="filed", point=point)
        for c in claims:
            if c["point"] == p["subtopic"] and (
                c["id"] in p["claims"]
                or (c.get("standing") in IN_USE and p["subject"] in (c.get("subjects") or []))
            ):
                key = (p["subtopic"], c["id"])
                if key not in move:
                    move[key] = point
                    filed[p["id"]]["claims"] += 1
    cut = counts != check.load_points()
    if cut:
        check.cut_points(path, git(args.cme, "rev-parse", "HEAD"))
    for sid in sorted({s for s, _ in move}):
        at = os.path.join(ROOT, *check.bank_path(sid).split("/"))
        with open(at, encoding="utf-8") as fh:
            lines = fh.read().split("\n")
        for n, line in enumerate(lines):
            claim = json.loads(line) if line.strip() else {}
            if (sid, claim.get("id")) in move:
                lines[n] = check.claim_line(dict(claim, point=move[(sid, claim["id"])]))
        with open(at, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines))
    if filed:
        write_proposals(proposals)
    return {"filed": filed, "waiting": waiting, "points_cut": cut}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd")
    sub.required = True
    for name, fn, needs_cme in (
        ("find", cmd_find, True),
        ("add", cmd_add, True),
        ("list", cmd_list, False),
        ("approve", cmd_approve, False),
        ("reject", cmd_reject, False),
        ("file", cmd_file, True),
    ):
        s = sub.add_parser(name)
        s.set_defaults(fn=fn)
        s.add_argument("--today", type=lambda x: datetime.date(*map(int, x.split("-"))).isoformat())
        if needs_cme:
            s.add_argument("--cme", required=True, metavar="DIR")
        if name in ("approve", "reject"):
            s.add_argument("id")
        if name == "add":
            s.add_argument("--subtopic", required=True)
            s.add_argument("--subject", required=True)
        if name == "approve":
            s.add_argument("--cme", metavar="DIR")
            s.add_argument("--tag")
        if name in ("add", "approve"):
            s.add_argument("--text", required=name == "add")
        if name == "list":
            s.add_argument("--claims", action="store_true")
    args = ap.parse_args(argv)
    args.today = args.today or datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    try:
        out = dict({"ok": True}, **args.fn(args))
    except (Stop, B.BankUnclean, OSError) as e:
        out = {"ok": False, "error": str(e)}
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
