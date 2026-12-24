# SPDX-License-Identifier: MIT
"""A made-up claims bank of any size, to measure how the tools and the engine carry one. Kept word
for word the same in clinical-cme and clinical-cme-claims (tests/big_bank.py in each).

Shaped like the owner's bank as he expects it: sub-topics of very unequal size (the largest holds a
fortieth of all claims), one claim in three at a numbered point, some 210 characters a statement,
one in four a dose or a threshold, one in twelve read again. Every sentence is drawn from made-up
words and some fifty everyday clinical ones: nothing of a guideline, and nothing true. The same size
gives the same bank."""

import json
import os
import random

SUBJECTS = [
    "potassium",
    "sodium",
    "magnesium",
    "calcium",
    "phosphate",
    "glucose",
    "insulin",
    "warfarin",
    "apixaban",
    "heparin",
    "metformin",
    "vancomycin",
    "gentamicin",
    "amoxicillin",
    "meropenem",
    "fluconazole",
    "prednisolone",
    "methotrexate",
    "rituximab",
    "morphine",
    "digoxin",
    "amiodarone",
    "bisoprolol",
    "ramipril",
    "furosemide",
    "sepsis",
    "pneumonia",
    "stroke",
    "delirium",
    "anaemia",
    "neutropenia",
    "thrombocytopenia",
    "cirrhosis",
    "pancreatitis",
    "asthma",
    "pregnancy",
    "dialysis",
    "hypertension",
    "hypotension",
    "hyperkalaemia",
    "hypokalaemia",
    "hyponatraemia",
    "hypoglycaemia",
    "endocarditis",
    "meningitis",
    "cellulitis",
    "gout",
    "osteoporosis",
]
VERBS = [
    "replace",
    "correct",
    "stop",
    "start",
    "monitor",
    "reduce",
    "increase",
    "avoid",
    "repeat",
    "delay",
]
SYLLABLES = [
    "bra",
    "cli",
    "dor",
    "fen",
    "gri",
    "hul",
    "jom",
    "kep",
    "lun",
    "mor",
    "nib",
    "pol",
    "qua",
    "rit",
    "sov",
    "tam",
    "vex",
    "wid",
    "yol",
    "zan",
]
KINDS = (
    ("recommendation",) * 9
    + ("mechanism",) * 3
    + ("test_accuracy",) * 3
    + (
        "dose",
        "dose",
        "dose",
        "threshold",
        "threshold",
    )
)


def sizes(n, subtopics):
    """{sub-topic: how many of `n` claims it holds}, the first the largest."""
    shares = [1.0 / (12 + k) for k in range(len(subtopics))]
    whole = sum(shares)
    out = {sub: int(n * share / whole) for sub, share in zip(subtopics, shares)}
    out[subtopics[0]] += n - sum(out.values())
    return out


def made_up(n, points):
    """({sub-topic: its claims}, {sub-topic: its readings}) of a bank of `n` claims. `points`:
    {sub-topic: how many numbered decision points it has}."""
    draw = random.Random(20261224)
    words = sorted({"".join(draw.choice(SYLLABLES) for _ in range(3)) for _ in range(6000)})
    claims, readings, k = {}, {}, 0
    subtopics = sorted(points)
    draw.shuffle(subtopics)
    for sub, size in sizes(n, subtopics).items():
        rows, read = [], []
        for _ in range(size):
            k += 1
            kind = draw.choice(KINDS)
            subject = draw.choice(SUBJECTS)
            text = [draw.choice(VERBS).capitalize(), subject, "when"]
            text += [draw.choice(words) for _ in range(draw.randint(10, 24))]
            text += ["and", draw.choice(SUBJECTS)]
            if kind in ("dose", "threshold"):
                text += ["at", str(draw.randint(1, 900)), "mg" if kind == "dose" else "mmol/L"]
            source = draw.randrange(max(20, n // 60))
            number = draw.randint(1, points[sub]) if points[sub] and draw.random() < 0.33 else 0
            row = {
                "id": "lib-%07d" % k if draw.random() < 0.9 else "rnd-%07d" % k,
                "point": sub + ("#%d" % number if number else ""),
                "statement": " ".join(text) + ".",
                "kind": kind,
                "tier": 1 if draw.random() < 0.9 else 2,
                "source": {
                    "title": "%s handbook %d" % (words[source % len(words)].capitalize(), source),
                    "body": "Society %d" % (source % 90),
                    "year": 2012 + source % 14,
                },
                "url": "https://example.org/doc/%d" % source,
                "locator": "Section %d" % draw.randint(1, 60),
                "anchor": "made up",
                "standing": "checked",
                "origin": "library",
                "checked": "2026-12-%02d" % draw.randint(1, 23),
            }
            lot = draw.random()
            if lot < 0.085:
                row["standing"] = "contested" if lot < 0.01 else "corroborated"
                verdict = {"claim": row["id"], "point": row["point"], "round": "%016x" % k}
                verdict["date"] = "2026-12-23"
                verdict["verdict"] = "disagree" if lot < 0.01 else "agree"
                if lot < 0.01:
                    verdict["says"] = "The page says otherwise."
                read.append(verdict)
            elif lot < 0.09:
                row.update(standing="signed", signed="2026-12-23")
            rows.append(row)
        claims[sub], readings[sub] = rows, read
    return claims, readings


def lines(rows):
    return "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows)


def write(root, claims, readings):
    """The bank's files under `root`."""
    for folder, files in (("claims", claims), ("readings", readings)):
        for sub, rows in files.items():
            if rows:
                path = os.path.join(root, folder, sub.partition("-")[0], sub + ".jsonl")
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(lines(rows))
