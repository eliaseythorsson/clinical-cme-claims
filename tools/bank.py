# SPDX-License-Identifier: MIT
"""What the inbox merge and the weekly demote share (eliaseythorsson/clinical-cme#426): the bank
read from its files as `claims_reduce` holds it, written back to its files, and the resolved-address
check of a source's host. Standard library only, Python 3.8+. The rules are check.py's (its copy of
the engine module), never restated here. Also the bank's title for a submitted claim's document
(clinical-cme#447): `document_key` and `bank_titles`."""

import ipaddress
import os
import re
import socket
import sys
from urllib.parse import unquote, urlsplit

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import check  # noqa: E402 -- check.py sits at the repository's root, above tools/


def read_bank(root=ROOT, points=None):
    """(bank, order, readings): the bank of every claims file under `root` with the readings of
    every readings file counted on it (check.bank_from_files), the sub-topics in file order with
    their claim ids ({sub-topic: [ids]}), and the readings as read ({sub-topic: [reading]})."""
    points = check.load_points() if points is None else points
    claims, order, readings = [], {}, {}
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
                found = check.read_bank_file(text, points=points, point=sub)[0]
                claims.extend(found)
                order[sub] = [c["id"] for c in found]
            else:
                readings[sub] = check.read_readings_file(text, points=points, point=sub)[0]
    every = [r for rs in readings.values() for r in rs]
    return check.bank_from_files(claims, every), order, readings


def bank_claim(record):
    """A bank record as its claim in a bank file: an open dispute reads as contested (a file
    holds no dispute), without a signature, until a physician settles it."""
    claim = {k: v for k, v in record.items() if k not in check.CLAIM_PRIVATE}
    if record.get("dispute") and claim.get("standing") not in ("withdrawn", "lapsed"):
        claim["standing"] = "contested"
        claim.pop("signed", None)
    return claim


def find(bank, cid, point=None):
    """The record of claim `cid` (of the sub-topic of `point`, when given), or None."""
    for c in bank["claims"]:
        if c["id"] == cid and (
            point is None
            or check.claim_subtopic(str(c.get("point"))) == check.claim_subtopic(point)
        ):
            return c
    return None


def write_bank(bank, order, subtopics, new_readings=(), root=ROOT):
    """Write the claims files of `subtopics` from `bank` (the file's claims in their order, new
    ones after them) and append `new_readings` to their readings files. Returns the paths
    written, relative to `root`."""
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
    appended = {}
    for r in new_readings:
        appended.setdefault(check.claim_subtopic(r["point"]), []).append(r)
    for sub in sorted(appended):
        rel = check.bank_readings_path(sub)
        path = os.path.join(root, *rel.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "a", encoding="utf-8") as fh:
            fh.write("".join(check.claim_reading_line(r) + "\n" for r in appended[sub]))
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
