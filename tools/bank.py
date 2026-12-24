# SPDX-License-Identifier: MIT
"""What the inbox merge and the weekly demote share (eliaseythorsson/clinical-cme#426): the bank
read from its files as `claims_reduce` holds it, written back to its files, and the resolved-address
check of a source's host. Standard library only, Python 3.8+. The rules are check.py's (its copy of
the engine module), never restated here. Also the bank's title for a submitted claim's document
(clinical-cme#447): `document_key` and `bank_titles`; and a submission's checksum
(clinical-cme#498): `submission_checksum` and `checksum_problem`."""

import hashlib
import ipaddress
import json
import os
import re
import socket
import sys
from urllib.parse import unquote, urlsplit

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import check  # noqa: E402 -- check.py sits at the repository's root, above tools/


class BankUnclean(ValueError):
    """The bank holds a line the check refuses. `problems`: each as "<path>:<line>: <why>".
    `note`: why the lines were not set aside either (tools/quarantine.py), when that was tried."""

    def __init__(self, problems, note=None):
        self.problems = list(problems)
        ValueError.__init__(
            self,
            "the bank does not check clean (%d problems); nothing written%s"
            % (len(self.problems), "; " + note if note else ""),
        )


def read_bank(root=ROOT, points=None, partial=False):
    """(bank, order, readings): the bank of every claims file under `root` with the readings of
    every readings file counted on it (check.bank_from_files), the sub-topics in file order with
    their claim ids ({sub-topic: [ids]}), and the readings as read ({sub-topic: [reading]}).

    A line the check refuses is not in what is read, and `write_bank` writes a file from what was
    read: the line would be gone from every file a run touches, and the check after the run would
    pass because it is gone (clinical-cme#690). So the read raises `BankUnclean` when any claims
    or readings line is refused, and no tool writes a file it read only in part. It raises too
    on an id held by two claims files: the tools find and patch a claim by its id alone
    (clinical-cme#689), so a change meant for one would reach the other. `partial`: read what
    passes and leave the rest out, only for a caller that writes nothing to the bank. The inbox
    merge answers the refusal by setting the refused lines aside, kept under `quarantine/`, and
    reading again (tools/quarantine.py); the other writers stop."""
    points = check.load_points() if points is None else points
    claims, order, readings, problems, held = [], {}, {}, [], {}
    for folder in (check.BANK_FOLDER, check.BANK_READINGS_FOLDER):
        top = os.path.join(root, folder)
        if not os.path.isdir(top):
            continue
        for path in check.bank_files([top]):
            if not path.endswith(".jsonl"):
                continue
            sub = os.path.basename(path)[: -len(".jsonl")]
            with open(path, encoding="utf-8") as fh:
                text = fh.read()
            if folder == check.BANK_FOLDER:
                found, refused = check.read_bank_file(
                    text, points=points, point=sub, subjects=check.load_subjects()
                )
                claims.extend(found)
                order[sub] = [c["id"] for c in found]
            else:
                readings[sub], refused = check.read_readings_file(
                    text, points=points, point=sub, own=True
                )
            rel = os.path.relpath(path, root).replace(os.sep, "/")
            problems.extend("%s:%s" % (rel, p[len("line ") :]) for p in refused)
            if folder == check.BANK_FOLDER:
                problems.extend(
                    "%s: id %s is also in %s: an id is one claim's in the whole bank"
                    % (rel, cid, held[cid])
                    for cid in order[sub]
                    if held.setdefault(cid, rel) != rel
                )
    if problems and not partial:
        raise BankUnclean(problems)
    every = [r for rs in readings.values() for r in rs]
    bank = check.bank_from_files(claims, every)
    bank["at"] = {c["id"]: n for n, c in enumerate(bank["claims"])}
    return bank, order, readings


def bank_claim(record):
    """A bank record as its claim in a bank file: an open dispute reads as contested (a file
    holds no dispute), without a signature, until a physician settles it."""
    claim = {k: v for k, v in record.items() if k not in check.CLAIM_PRIVATE}
    if record.get("dispute") and claim.get("standing") not in ("withdrawn", "lapsed"):
        claim["standing"] = "contested"
        claim.pop("signed", None)
    return claim


def _place(bank, cid):
    """Where claim `cid` stands in `bank["claims"]`, or None. `bank["at"]` (`read_bank`) holds the
    place of every id read or submitted since: a claim is only ever changed in its place or added
    at the end. A place that does not hold the id is one of a submission taken back."""
    if "at" not in bank:
        return next((n for n, c in enumerate(bank["claims"]) if c["id"] == cid), None)
    n = bank["at"].get(cid) if isinstance(cid, str) else None
    held = n is not None and n < len(bank["claims"]) and bank["claims"][n]["id"] == cid
    return n if held else None


def find(bank, cid, point=None):
    """The record of claim `cid` (of the sub-topic of `point`, when given), or None."""
    n = _place(bank, cid)
    c = None if n is None else bank["claims"][n]
    if c is None or point is None:
        return c
    same = check.claim_subtopic(str(c.get("point"))) == check.claim_subtopic(point)
    return c if same else None


def _pair_ids(reading, claim):
    """The other claims that an action on `claim` may change too (clinical-cme#796): the one that a
    reading judges to state the same fact, and those already so judged, which an edit takes off."""
    named = (check.claim_same_as((reading or {}).get("same_as")) or (None,))[0]
    held = [e["claim"] for e in (claim or {}).get("same_fact") or []]
    return [x for x in dict.fromkeys([named] + held) if x]


def reduce(bank, action, **rules):
    """check.claims_reduce for an action on one claim (submit, read, review, dispute, edit,
    comment), run on that claim alone and the claims paired with it (_pair_ids): the bank may hold
    150,000, and the reducer walks and copies every claim it is given. `bank` is not changed; the
    same answer as on the whole bank, since none of these actions looks at any other claim.
    (What each pair counts for is worked out over the whole bank in write_bank.)"""
    named = action.get("claim") if action["type"] == "submit" else action.get("reading")
    cid = (named or action).get("claim" if action["type"] == "read" else "id")
    n = _place(bank, cid)
    own = None if n is None else bank["claims"][n]
    reading = action.get("reading") if action["type"] == "read" else None
    places = [n] + [_place(bank, x) for x in _pair_ids(reading, own) if x != cid]
    places = [x for x in dict.fromkeys(places) if x is not None]
    alone = {**bank, "claims": [bank["claims"][x] for x in places], "log": []}
    done = check.claims_reduce(alone, action, **rules)
    claims = bank["claims"]
    if done["changed"]:
        claims = list(claims)
        for x, c in zip(places, done["claims"]):
            claims[x] = c
        for c in done["claims"][len(places) :]:
            bank.get("at", {})[c["id"]] = len(claims)
            claims.append(c)
    return {**done, "claims": claims}


def write_bank(bank, order, subtopics, new_readings=(), root=ROOT, gone=()):
    """Write the claims files of `subtopics` from `bank` (the file's claims in their order, new
    ones after them) and append `new_readings` to their readings files, each first without the
    readings of `gone`. Returns the paths written, relative to `root`. The claims that state the
    same fact are worked out again first (check.claims_same_fact, clinical-cme#796), over the whole
    bank, and the files of those that changed are written too: one of the two may lie in a file
    that the run did not touch."""
    bank, alike = check.claims_same_fact(bank)
    alike = set(alike) | set(bank.get("alike") or ())
    subtopics = set(subtopics) | {
        check.claim_subtopic(str(c.get("point"))) for c in bank["claims"] if c["id"] in alike
    }
    written = []
    by_sub = {}
    for c in bank["claims"]:
        by_sub.setdefault(check.claim_subtopic(str(c.get("point"))), []).append(c)
    for sub in sorted(subtopics):
        records = by_sub.get(sub, [])
        rank = {cid: n for n, cid in enumerate(order.get(sub, []))}
        records = sorted(records, key=lambda c: rank.get(c["id"], len(rank)))
        rel = check.bank_path(sub)
        path = os.path.join(root, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("".join(check.claim_line(bank_claim(c)) + "\n" for c in records))
        written.append(rel)
    for sub in sorted({check.claim_subtopic(r["point"]) for r in gone}):
        rel = check.bank_readings_path(sub)
        path = os.path.join(root, *rel.split("/"))
        with open(path, encoding="utf-8") as fh:
            lines = [x for x in fh.read().split("\n") if x.strip()]
        kept = [x for x in lines if json.loads(x) not in gone]
        if kept:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("".join(x + "\n" for x in kept))
        else:
            os.remove(path)
        written.append(rel)
    appended = {}
    for r in new_readings:
        appended.setdefault(check.claim_subtopic(r["point"]), []).append(r)
    for sub in sorted(appended):
        rel = check.bank_readings_path(sub)
        path = os.path.join(root, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        text = "".join(check.claim_reading_line(r) + "\n" for r in appended[sub])
        with open(path, "a+b") as fh:
            # a file whose last line has no line end would join it to the first appended (#700)
            if fh.seek(0, os.SEEK_END):
                fh.seek(-1, os.SEEK_END)
                if fh.read(1) != b"\n":
                    text = "\n" + text
            fh.write(text.encode("utf-8"))
        if rel not in written:
            written.append(rel)
    return written


NAT64 = ipaddress.ip_network("64:ff9b::/96")


def resolve(host):
    """The addresses a host name resolves to (the job's DNS; never at check time)."""
    return [info[4][0] for info in socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)]


def host_problems(name, url, resolver=resolve, cache=None):
    """The resolved-address check of a source: the url passes check.claim_url_problems, and its
    host resolves, and only to public addresses (none private, loopback, link-local, reserved
    or multicast). `resolver`: host -> addresses (tests give their own); `cache`: {host: problems}."""
    found = check.claim_url_problems(name, url)
    if found:
        return found
    host = (urlsplit(url).hostname or "").rstrip(".").lower()
    cache = {} if cache is None else cache
    if host not in cache:
        try:
            addresses = resolver(host)
        except (OSError, UnicodeError, ValueError) as e:
            cache[host] = ["%s: the host %s does not resolve (%s)" % (name, host, type(e).__name__)]
            return cache[host]
        bad = []
        for a in addresses or []:
            try:
                ip = ipaddress.ip_address(str(a).split("%", 1)[0])
            except ValueError:
                bad.append(str(a))
                continue
            if ip.version == 6 and ip in NAT64:  # 64:ff9b::/96 carries an IPv4 address
                ip = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
            elif ip.version == 6 and (ip.ipv4_mapped or ip.sixtofour):
                ip = ip.ipv4_mapped or ip.sixtofour
            elif ip.version == 6 and ip.teredo:
                ip = ip.teredo[1]
            if not ip.is_global or ip.is_multicast:
                bad.append(str(ip))
        if not addresses:
            cache[host] = ["%s: the host %s does not resolve" % (name, host)]
        elif bad:
            cache[host] = [
                "%s: the host %s resolves to a private or reserved address (%s)"
                % (name, host, ", ".join(sorted(set(bad))))
            ]
        else:
            cache[host] = []
    return cache[host]


def claim_hosts_problems(claim, resolver=resolve, cache=None):
    out = []
    for name in ("url", "fulltext_url"):
        if name in claim:
            out.extend(host_problems(name, claim[name], resolver, cache))
    return out


# ---------------------------------------------------------------- one document, one title
#
# The bank names a guideline by its tag (`ESC endocarditis 2023`); a round's author may write the
# publisher's title (`2023 ESC Guidelines for the management of endocarditis`). Under a second
# title a claim would not lapse with its guideline and the claim writers would not find it
# (clinical-cme#447). A submitted claim whose url names a document the bank already holds under
# one title takes that title. A document is its DOI wherever the url carries it (doi.org, or a
# publisher's /doi/ path; DOIs ignore case), a NICE guidance number, or else the url itself
# (host in lower case, no fragment, no trailing slash). A document under two titles in the bank
# gives none: the merge never guesses.

DOI_RE = re.compile(r"\b(10\.\d{4,9}/[^\s?#]+)")
NICE_RE = re.compile(r"/guidance/([a-z]+[0-9]+)(?:/|$)")


def document_key(url):
    """What document `url` names: "doi:<doi>", "nice:<number>" or "url:<host><path>[?query]";
    None when it is not a web address."""
    try:
        parts = urlsplit(str(url or "").strip())
    except ValueError:
        return None
    host = (parts.hostname or "").lower()
    if not host:
        return None
    path = unquote(parts.path)
    m = DOI_RE.search(path)
    if m:
        return "doi:" + m.group(1).rstrip("/").lower()
    if host in ("nice.org.uk", "www.nice.org.uk"):
        m = NICE_RE.search(path.lower())
        if m:
            return "nice:" + m.group(1)
    if host.startswith("www."):
        host = host[4:]
    return "url:" + host + (path.rstrip("/") or "") + ("?" + parts.query if parts.query else "")


def bank_titles(bank):
    """{document key: the one title the bank's claims of that document carry}; a document under
    two titles (as `check._claim_title` compares them) is left out."""
    found = {}
    for c in bank["claims"]:
        key = document_key(c.get("url"))
        title = (c.get("source") or {}).get("title")
        if key and title:
            found.setdefault(key, {}).setdefault(check._claim_title(c), title)
    return {k: next(iter(v.values())) for k, v in found.items() if len(v) == 1}


def bank_title(titles, claim):
    """The bank's title for `claim`'s document when it differs from the claim's own, else None."""
    title = titles.get(document_key(claim.get("url")))
    if title and check._claim_title({"source": {"title": title}}) != check._claim_title(claim):
        return title
    return None


# ---------------------------------------------------------------- a submission's checksum
#
# clinical-cme#498 (after #505). A submission reaches the inbox page by an assistant retyping the
# engine's file into a database call (`db_write`): the write that takes a file by its path,
# `db_write_files`, works only on a page its user owns, and the inbox is the bank owner's, so
# for every other submitter nothing carries the bytes. So the engine adds `checksum`,
# and the merge refuses whole a submission that does not match it: one changed character, a
# dropped line. It guards against a slip in transit, not against a submitter who means to
# deceive (anyone can compute it): the entry check and the guards stay what they were.
#
# The sum: `sha256:` and the SHA-256, in hex, of the JSON of the five fields below, keys sorted,
# no spaces, non-ASCII escaped; a field left out reads as null, `claims` and `readings` as empty.
# clinical-cme's cme_engine/prepared.py (`submission_checksum`) computes the same; both
# repositories' tests hold one shared vector.
#
# Engines up to CHECKSUM_LEGACY wrote none. Theirs is still taken, and counted (`unchecked` in
# the merge's summary); from a later engine, or with no engine named, a missing checksum is
# itself the slip. Remove the legacy door once no such engine submits (see FORMAT.md).
#
# The door is read from a field the submitter writes, so it is narrow. `engine` must be, whole,
# three numbers with dots: ASCII digits (`\d` and `int` also take the digits of other scripts),
# no leading zero, at most six digits each (`int` refuses a number of thousands of digits with an
# error, which would stop the merge), nothing before or after (`$` alone lets a line end
# through). And only the field's absence opens it: no engine ever wrote a null or empty
# checksum, so one that is there and is not the sum is a document changed on the way, whatever
# engine it names.

SUBMISSION_SUMMED = ("round", "created", "claims", "readings", "engine")
# a close's document (clinical-cme#713, #719) may hold these too: summed only when it holds them,
# so that every document written before them keeps its checksum
SUBMISSION_SUMMED_IF_HELD = ("findings", "disputed")
CHECKSUM_LEGACY = (8, 13, 0)  # the last engine version whose submissions carry no checksum
_NUMBER = r"(0|[1-9][0-9]{0,5})"
ENGINE_RE = re.compile(r"\.".join([_NUMBER] * 3))


def submission_checksum(data):
    """The checksum of a submission's document, as the engine computes it (the comment above)."""
    body = {k: data.get(k) for k in SUBMISSION_SUMMED}
    body["claims"], body["readings"] = body["claims"] or [], body["readings"] or []
    for k in SUBMISSION_SUMMED_IF_HELD:
        if k in data:
            body[k] = data[k]
    text = json.dumps(body, ensure_ascii=True, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(text.encode("ascii")).hexdigest()


def checksum_problem(data):
    """(why a submission is refused for its checksum, or None; whether it is taken unchecked: an
    engine that wrote none)."""
    if "checksum" not in data:
        engine = data.get("engine")
        m = ENGINE_RE.fullmatch(engine) if isinstance(engine, str) else None
        if m and tuple(int(x) for x in m.groups()) <= CHECKSUM_LEGACY:
            return None, True
        return (
            "checksum: missing (only an engine up to %s sends none)"
            % ".".join(str(x) for x in CHECKSUM_LEGACY),
            False,
        )
    if data["checksum"] != submission_checksum(data):  # also null, empty or no checksum at all
        return (
            "checksum: the document is not the one its engine wrote (it was changed on the way "
            "to the inbox); nothing of it is filed",
            False,
        )
    return None, False
