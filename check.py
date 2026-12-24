#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Elias Eythorsson. The claims (claims/), the readings (readings/) and
# FORMAT.md are CC BY-NC 4.0: LICENSE.md.
"""The claims bank's check (eliaseythorsson/clinical-cme#400, #421). Standard library only,
Python 3.8+.

    python3 check.py                      every bank file under claims/, readings/ and empty/
    python3 check.py PATH...              these bank files, or the bank files in these folders
    python3 check.py --submission [FILE...] [--readings FILE...] [--submitted-today N]
                                          one submitter's submission: claims of any points,
                                          standing checked, and readings of bank claims; N: how
                                          many claims and readings they submitted earlier today
    python3 check.py --cut-points BLUEPRINT --commit SHA
                                          write decision_points.txt from a blueprint.json
    python3 check.py --cut-subjects SUBJECTS... --commit SHA
                                          write subjects.txt from clinical-cme's subject list

It refuses a claim without a source or a url; a url (or a full-text url) that is not https or
names a private, loopback or link-local address; a statement over 500 characters; markup or a link
in any of a claim's text; text that addresses a model; an unknown decision point: a sub-topic the
blueprint does not have, or a numbered point (RHEUM-01b#4) the sub-topic does not have (against
decision_points.txt, cut from the default blueprint, so that the check runs offline); a subject
that is not on the subject list (against subjects.txt, cut from clinical-cme's list;
clinical-cme#802); an anchor over 12 words; a type and a tier that do not fit; in a submission, a
standing above checked, a signature or an endorsement; in a bank file, a claim of another
sub-topic than the file's, an id twice (in one file, or in two of the files checked: the tools
find a claim by its id alone, clinical-cme#689), a file elsewhere than claims/<DOMAIN>/<sub-topic>.jsonl. A reading
(readings/<DOMAIN>/<sub-topic>.jsonl, or a submission's) must read a claim of the bank's file of
its sub-topic, name its round as an anonymous hash, not be by the round that wrote the claim, come
once a round, and say what it read when it disagrees; only one in the bank's own file, that agrees
with a claim from the library, may hold the whole-library run's mark (`exact`). A submission over
1 MB, or one that takes its submitter past 300 claims and readings in a day, is refused whole. An entry of the record of
points a passage pass left empty (empty/<DOMAIN>/<sub-topic>.jsonl, clinical-cme#549) must have
exactly its four fields, a numbered decision point of the file's sub-topic once, a date not after
today (UTC), tries 1 or more, and sources: each tag as plain text with its file's hash (16 hex) or
null. The whole bank's check (no PATH) also reads successors.json as `tools/audit.py lapse` does.
FORMAT.md says the same in words. Exit 0 when nothing is wrong, 1 when anything is, 2 on a usage
error.

The rules between the two COPY lines below are a copy, word for word, of the sections "a claim's
fields" up to "what a round may do" (the format, the entry check, the bank's files, readings, a
submission, and the standing transitions `claims_reduce`, which the tools in tools/ use) of the
engine module that is their source of truth:
plugins/clinical-cme/skills/clinical-cme/scripts/cme_engine/claims_format.py in
eliaseythorsson/clinical-cme. Change them there first, then paste them here;
tests/test_parity.py compares the two (the workflow checks out clinical-cme for it)."""

import argparse
import copy
import datetime
import ipaddress
import json
import os
import re
import sys
import unicodedata
from urllib.parse import unquote, urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
POINTS_FILE = os.path.join(HERE, "decision_points.txt")
BLUEPRINT_PATH = "plugins/clinical-cme/skills/clinical-cme/templates/blueprint.json"
SUBJECTS_FILE = os.path.join(HERE, "subjects.txt")
SUBJECTS_PATH = "plugins/clinical-cme/skills/clinical-cme/templates/subjects*.json"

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
# prototype's `fact`; `claim_uses` finds a second independent source by it); `fulltext_url` an
# open full-text copy of the source (https, no private address; issue #421); `round` the round
# that wrote it, as an anonymous hash of the learner's store and round id (never a name), so that
# a reading from that round does not count; `signed` the date of its latest signature, which the
# weekly demote rule counts readings from (ADR 0033), kept on a signed claim and on one demoted
# from signed to contested; `history` the claim's earlier versions, each a physician's edit on the
# signing page replaced ({at: when it was replaced, and the fields of CLAIM_EDITABLE it had}, oldest
# first; issue #426, owner's decision of 2026-12-14: an edit keeps the claim's id); `comments` the
# physicians' notes on it ({at, note}, oldest first), shown on the signing page and never in a
# round. History and comments are the bank's: never in a submission. Three fields say what the
# claim comes from (#794): `type`, the kind of document (CLAIM_TYPES), which must fit the tier;
# `rests_on`, the studies or guidelines the statement itself cites, each as `doi:10...`,
# `pmid:<number>` or, with neither, a guideline's tag (which cannot be compared, so the claim then
# corroborates no other), an empty list when the source cites none (left out: not known);
# `endorsed`, true when a physician chose the document for the library: the bank's own, as
# `signed` is, never in a submission. Two more name the document, so that two claims can be told to
# come from independent ones (#796): `authors`, each as `Surname AB` (a body only when no person is
# named), and `ids`, its own `doi:` and `pmid:`. `same_fact`, the bank's own, names the claims that a
# reader judged to state the same fact, and whether each corroborates this one now ("standing",
# below). A claim without them reads as before: it never counts as endorsed, nor as independent of
# another. `subjects`: what the claim is about, one to CLAIM_SUBJECTS_MAX labels of the subject list
# (templates/subjects.json, which the bank holds as subjects.txt; issue #802), none twice, by which a
# search over the whole bank finds it; a claim without it reads as before. No other field is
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
CLAIM_OPTIONAL = (
    "fact",
    "fulltext_url",
    "round",
    "type",
    "rests_on",
    "endorsed",
    "authors",
    "ids",
    "same_fact",
    "signed",
    "history",
    "comments",
    "subjects",
)
CLAIM_EDITABLE = ("statement", "source", "locator", "url", "fulltext_url")  # a physician may edit
CLAIM_COMMENT_FIELDS = ("at", "note")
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
CLAIM_TYPES = {  # the kind of document a claim comes from, and the one tier it may have
    "guideline": 1,
    "product text": 1,
    "trial": 2,
    "systematic review": 2,
    "review": 3,
    "teaching": 3,
}
CLAIM_EXPERT_TIER = 3  # what rests on it is shown as expert opinion, signed or not
CLAIM_AUTHORS_MAX = 200
CLAIM_SAME_FACT_FIELDS = ("claim", "point", "round", "date", "counts")
CLAIM_RESTS_ON_MAX = 30  # studies and guidelines one statement cites
CLAIM_STANDINGS = ("checked", "corroborated", "signed", "contested", "withdrawn", "lapsed")
CLAIM_SUBMISSION_STANDINGS = ("checked",)  # a submission enters as checked at most
CLAIM_ORIGINS = ("round", "library")
CLAIM_STATEMENT_MAX = 500  # characters (the owner raised it from 300 on 2026-12-13)
CLAIM_ANCHOR_MAX_WORDS = 12
CLAIM_FACT_MAX = 80  # characters
CLAIM_SUBJECTS_MAX = 6  # labels a claim
CLAIM_SUBJECT_MAX = 80  # characters a label
CLAIM_TEXT_MAX = 300  # characters, for the locator and the source's title and body
CLAIM_NEEDS_SIGNATURE = ("dose", "threshold")  # facts a physician acts on by number
CLAIM_SIGNED_STANDINGS = ("signed", "contested")  # may hold `signed`: signed, or demoted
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
# A dose or a cut-off filed under a kind that signing does not gate (#513): a figure in a
# recommendation or mechanism, a compared figure that is not a share, age or count in
# epidemiology. Such a claim needs a signature as a dose or threshold does, whatever its label,
# so a mislabel by any writer (the passage pass, a round's author) cannot key a figure unsigned.
# A figure is a number that is not part of a name (P2Y12, NG12, PCV20), an edition's year, a
# section, a label, a share of a population or a count, or a spelled-out duration, interval or
# amount.
# A number from 1900 to 2099 is an edition's year only beside a name (#557): after one (`WS 2023`,
# `the Widget Society 2023`, `in March 2019`, `guideline 2024`) or, after `the`, `a`, `an`, `its`,
# `their`, `own` or a bracket, before one (`the 2021 WS guideline`, `a 2025 systematic review`);
# and not when what follows it reads as a quantity (CLAIM_QUANTITY_NEXT: `2000 units`, `2000 MG`,
# `2000 pg/mL`, `2000 per microlitre`, `2000 seconds`, `2000 IV`). Any other such number is a
# figure: `a dose of 2000`, `above 2000`. A name is a word with a capital letter after its first
# letter, a capitalised word inside a sentence, or a word that names a document
# (CLAIM_YEAR_WORD_BEFORE before the year, CLAIM_YEAR_WORD after it); a capital that only opens a
# sentence, or one letter alone (vitamin D), is not one.
# A claim's own source narrows the year further (#565): by form alone `Sprocketol 2000 once` and
# `the AST 2000 threshold` cannot be told from `WS 2023 recommends`, so claim_figure_flag takes a
# number out as a year only when it is the year of the claim's source, and takes none out when
# the source has no year. An earlier edition named beside it (`its 2014 guideline`) is then a
# figure: the safe side. The source's year is taken out after one name only (#627): after a
# second, other name it is a figure (`WS 2023 recommends Sprocketol 2023 once`). Not covered: a
# dose or cut-off that equals its own source's year and is the only such number after a name,
# with nothing after it that reads as a quantity (`Give Sprocketol 2000 once`, a source of 2000).
# A number after a label word is a label, not a figure, unless what follows it reads as a
# quantity (`grade 3 units`, `type 2 mg`), and only up to the size its word allows (#627): up to
# 13 after a word of CLAIM_LABEL_WORD (`grade 3`, `class 1`, `CKD 4`; `toxin 500`, `phase 30`
# and `CKD 30` are figures), two digits after one of CLAIM_LABEL_WORD_TENS (`type 16`,
# `trisomy 21`), three after one of CLAIM_LABEL_WORD_DOC (`Table 14`, `recommendation 112`;
# `statement 2000` is a figure unless 2000 is the source's year). `step` and `part` take a
# whole number up to 13 (`Step 2`).
# `level` and `factor` stand before a value as often as before a label (#565, #627): `level 3`
# is a label only beside a word of CLAIM_LEVEL_WORD or straight after a bracket (`evidence level
# 3`, `(level 1-2)`, `level 3 evidence`), `factor 5` only after a word of CLAIM_FACTOR_BEFORE or
# before one of CLAIM_FACTOR_AFTER (`clotting factor 8`, `factor 5 deficiency`); `level 9 is
# reached`, `factor 5.` and `lead 2` are figures. A part of a label's number has one or two
# digits (`statement 3.2.1`, `Table 4.12`, `NYHA 3-4`): `toxin 2,500`, `tier 1,000` and `class
# 1/2000` are figures. Not covered: a value up to 13 straight after `step` or `part` (`step 9 of
# the count` is a label by its form); a value after `level` in a bracket or beside a word of
# the level or factor lists (`(level 5)`, `quality level 9`, `factor 10 loss`); a value within
# its label word's size, also with a decimal (`CKD 4`, `toxin 2.5`, `CKD 12.5`).
# A digit with `k` or `x` is a number, not a name or a label (#627): `2k units`, `level 3x`,
# `phase 2k`. So is a digit with a unit against it (#642, CLAIM_GLUED_UNIT: `450ms`, `150J`,
# `5mU/L`, `2M units`, also after a label word: `toxin 6mo`), and a vulgar fraction (`½`). An
# interval or an amount with no number word is a figure too: `every hour`, `each year`, `every
# second day`, `hourly`, `nightly`, `q8h`, `a fortnight`, `a single dose`, `double the dose`,
# `thrice the limit`, `a dozen`, `a couple of`, `a tenth of the dose`, `two-thirds of the dose`.
# So are (#650) a glued plural, variant or dose form (`500mgs`, `3mths`, `2Hr`, `6hourly`,
# `2puffs`, `q8hrly`), an ordinal in digits or past `third` after `every` (`every 2nd day`,
# `every fourth day`), a time of day as the interval (`every night`, `each morning`, `nocte`,
# `mane`, `at bedtime`, `at night`), a ratio by a verb or with a word between (`halve the dose`,
# `the dose is halved`, `quadruple the`, `half the usual dose`, `a double-dose`, `a quadruple
# dose`), a number word before a unit symbol (`five mg`), and a short time word after
# a label's number or a year (`phase 3 mo`, `WS 2023 wks`).
# Not covered: a bare number word (`give ten`), `daily` or `weekly` alone (`daily life`), `bid`
# and the like, a single letter against a number other than the units above (`5S`, `3s`), `HR`.
# On the bank at 6edb434 (2026-12-17, 3,394 claims) it finds a figure in 96% of dose and of
# threshold claims and flags 57 claims of the other kinds; trial_result and test_accuracy are
# never flagged.
CLAIM_FIGURE_UNIT = r"(?:mg|mcg|µg|μg|g|kg|ng|mL|ml|L|l|h|hr|hrs|min|d|mmol|mEq|IU|U|(?i:units?)|mmHg|bpm|cm|mm|m)\b"
# What reads as a quantity after a number from 1900 to 2099, whatever stands before it: a unit of
# the list above as written; a slash, a per cent or a times sign; a word with a slash in it that
# has a small letter or ends in one letter (pg/mL, CFU/L; WS/GS is a name); and, in any case of
# letters, a unit by its form (CLAIM_UNIT_SYMBOL) or a word of CLAIM_QUANTITY_WORD.
CLAIM_UNIT_SYMBOL = (
    r"(?:(?:[pnuµμmk]|mc)?g|[pnuµμmdcf]?l|[pnuµμmkf]?mol|[mµμu]?eq|[mkµμu]?i?u|m?osm|k?cal"
    r"|[km]?j|[kmh]?pa|[mc]?gy|[kmg]?bq|[mµμu]?sv|[km]?hz|k?da|[nuµμmkc]?m|m?s|cc|ppm|cfu|mmhg"
    r"|bpm)"
)
CLAIM_QUANTITY_WORD = (
    r"(?:per|x|daily|nightly|weekly|hourly|orally|intravenously|subcutaneously|po|iv|im|sc|bd"
    r"|tds|qds|at\s+night|-?fold|(?:[\w-]+\s+)?units?|micro\w+|milli\w+|nano\w+|pico\w+"
    r"|kilo\w+|grams?|litres?|liters?|metres?|meters?|joules?|calories?|seconds?|secs?|minutes?"
    r"|mins?|hours?|hrs?|days?|wks?|weeks?|mos?|mths?|mnths?|months?|yrs?|cells?|copies|doses?"
    r"|tablets?|capsules?|puffs?|vials?|ampoules?|sachets?|pills?|platelets|neutrophils"
    r"|or\s+(?:more|less|fewer|above|below|higher|lower|greater))"
)
CLAIM_YEAR_WORD_BEFORE = r"(?:guidelines?|consensus|update|standards)\b"
CLAIM_YEAR_WORD = (
    r"(?:guidelines?|consensus|statement|update|standards|position|global|international"
    r"|systematic)\b"
)
# In the any-case part only, an acronym spelled as a unit is a name when it names a document
# (`the 2021 MS guideline`); a unit as written (`2000 IU guideline doses`) stays a unit.
CLAIM_QUANTITY_NEXT = (
    r"(?:" + CLAIM_FIGURE_UNIT + r"|[/%×]|(?=\S*/)(?=\S*[a-zµμ])|\S+/[A-Za-z]\b"
    r"|(?![A-Z][A-Z/-]+\s+" + CLAIM_YEAR_WORD + r")"
    r"(?i:" + CLAIM_UNIT_SYMBOL + r"|" + CLAIM_QUANTITY_WORD + r")\b)"
)
CLAIM_YEAR = r"(?P<year>(?:19|20)\d\d)\b(?!\s*" + CLAIM_QUANTITY_NEXT + r")"
# `statement` before a year (#627): a name as the words above are, but what follows the year is
# read in any case of letters, as it is after a label word (`statement 2000 WS/GS` is a figure).
CLAIM_YEAR_STATEMENT = r"statement\b(?=\s+(?:19|20)\d\d\b(?!\s*(?i:" + CLAIM_QUANTITY_NEXT + r")))"
CLAIM_FIGURE_NUM = r"\d+(?:[.,]\d+)?"
CLAIM_FIGURE_FRACTION = r"[\u00bc-\u00be\u2150-\u215e]"  # ½, ¾, ⅓, ⅛: no digit to `\d`
# A unit written against its number (#642): `J` and `M` as written (150J, 2M units), and in any
# case of letters a unit by its form of two letters or more, `cmH2O` (`cmH` once the first name
# pattern has taken `2O`) or a time word (450ms, 5mU/L, 30sec, 6wk). Any other single letter
# opens a name (5S, 19S, 1D, 1970s), and so does `HR` (2HRZE/4HR). A unit by its form may take
# an `s` (500mgs, 5mls), and a dose form or `hourly` counts too (2puffs, 1amp, 6hourly); `Hr`,
# `Hrs` and `HRS` are units as written (#650).
CLAIM_GLUED_UNIT = (
    r"(?:[JM]|[Hh]rs?|HRS|(?i:(?=[a-zµμ]{2})(?:(?:" + CLAIM_UNIT_SYMBOL + r"|cmh(?:2o)?)s?"
    r"|secs?|mins?|hours?|hourly|hrly|days?|wks?|weeks?|mos?|mths?|mnths?|months?|yrs?|years?"
    r"|puffs?|tabs?|tablets?|caps?|capsules?|amps?|ampoules?|vials?|drops?|doses?|sprays?"
    r"|sachets?|pills?)))\b"
)
CLAIM_FIGURE_SHARE = (
    r"(?:patients|people|persons|cases|those|adults|children|women|men|tests|episodes|procedures"
    r"|participants|screened)"
)
# What claim_figures takes out, in this order (then CLAIM_WINDOW). The first two are parts of a name and leave a
# space, so that a unit still follows its number; from the third on a break is left instead, so
# that what stood on either side of what was taken out stays apart (`12 WS 2023 adults` is no
# count of adults, `step WS 2023 30` no step 30).
CLAIM_NAME_PATTERNS = 2
CLAIM_YEAR_PATTERNS = (2, 3)  # the two that take out an edition's year (group `year`)
CLAIM_LABEL_WORD = r"(?:grades?|stages?|class(?:es)?|LoE|phase|tier|NYHA|CKD|toxin)"
CLAIM_LABEL_WORD_TENS = r"(?:type|serogroups?|genotypes?|trisomy|chromosome)"
CLAIM_LABEL_WORD_DOC = r"(?:tables?|fig\.?|figure|statement|section|recommendation|chapter)"
CLAIM_VALUE_WORD = r"(?:step|part)"
CLAIM_LEVEL_WORD = r"(?:evidence|recommendation|certainty|quality|strength)"
CLAIM_FACTOR_BEFORE = r"(?:clotting|coagulation)"
CLAIM_FACTOR_AFTER = (
    r"(?:Leiden|deficiency|inhibitors?|concentrates?|activity|loss|levels?|assays?|replacement"
    r"|antibod(?:y|ies)|mutation)"
)
CLAIM_LABEL_SMALL = r"(?:1[0-3]|[1-9])"
CLAIM_LABEL_PARTS = r"(?:[.,/-]\d{1,2})*"  # 3.2.1, 1-2; not 2,500 or 1/2000
CLAIM_LABEL_RANGE = r"(?:[/-]" + CLAIM_LABEL_SMALL + r")?"
# A number that only names the window of a collection or a recording (#740), in a closed list
# of test names (CLAIM_WINDOW_NAME): `24-hour urine [collection]`, `24 h urinary calcium`,
# `24-hour ambulatory blood pressure monitoring`, `48-hour Holter`, `24-hour ABPM`, `24-hour
# ECG`, `24-hour pH(-impedance) monitoring`, `3-day food diary`, `24-hour dietary recall`. The
# window is part of the test's name, so it is no figure; a number beside it is (`24-hour urine
# protein under 300`, `a 24-hour urine 2 weeks after`). It is a gate, so it errs toward a
# figure: only hours and days; only straight before the name, with no word between; never
# after a word of CLAIM_WINDOW_BEFORE (`for 3-day urinary`, `within 24 h urine`, `after 2 h pH
# monitoring`, `at 6 h ECG`); `urinary` only before excretion, volume, collection or an
# analyte of CLAIM_WINDOW_ANALYTE (`7 d urinary tract infection`, `24 h urinary alkalinisation`
# are figures), `urine` only at a phrase's end or before a sample word or an analyte (`48 h urine
# culture` is a figure), `ambulatory` and `pH` only as part of a test's name (`within 48 h
# ambulatory`, `2 d ambulatory care` are figures), and `collection` only after `urine`. Each run
# of white space counts as one space. A treatment's length (`a 7-day course`, `for 7 days`), a deadline (`within 24
# hours`, `the 72-hour window`), an interval (`at 24-hour intervals`), a time of watching
# (`monitor for 24-hour`) and an outcome's horizon (`30-day mortality`, `10-year risk`) stay
# figures. A target stated only against the normal or reference range holds no number and
# needs no signature unless its kind gates it (owner, #740).
CLAIM_WINDOW_UNIT = r"(?:hours?|hrs?|h|days?|d)"
CLAIM_WINDOW_BEFORE = (
    "for",
    "within",
    "after",
    "over",
    "beyond",
    "by",
    "in",
    "every",
    "each",
    "per",
    "than",
    "up to",
    "at least",
    "past",
    "under",
    "at",
    "until",
    "of",
    "first",
)
CLAIM_WINDOW_ANALYTE = (
    r"(?:calcium|sodium|potassium|protein|albumin|oxalate|citrate|urate|uric\s+acid|creatinine"
    r"|cortisol|metanephrines?|catecholamines?|magnesium|phosphate|chloride|glucose)"
)
CLAIM_WINDOW_RECORDING = r"(?:monitoring|recordings?|stud(?:y|ies)|testing)"
CLAIM_WINDOW_NAME = (
    r"(?:urine(?=\s*(?:[.,;:)]|\Z)|\s+(?:collections?|samples?|specimens?|volume|"
    + CLAIM_WINDOW_ANALYTE
    + r")\b)"
    r"|urinary\s+(?:excretion|volume|collections?|" + CLAIM_WINDOW_ANALYTE + r")"
    r"|ambulatory\s+(?:blood\s+pressure|BP|ECGs?|EKGs?|pH|impedance|monitoring|recordings?)"
    r"|Holter|ABPM|ECGs?|EKGs?"
    r"|pH(?:[\s-]+impedance)?\s+"
    + CLAIM_WINDOW_RECORDING
    + r"|impedance\s+"
    + CLAIM_WINDOW_RECORDING
    + r"|(?:food|symptom|bladder)\s+diar(?:y|ies)|(?:dietary|food)\s+recalls?)"
)
CLAIM_NOT_FIGURE = [
    re.compile(r"(?<=[A-Za-zα-ωΑ-Ω])-?\d+(?:[.,/]\d+)*[A-Za-z]*"),  # P2Y12, IL-17A, NG12, PCV20
    re.compile(  # 4AT, 1D, 18F; not 2k, 10K, 3x, nor a unit against its number: 450ms, 2M
        r"\b\d+(?!\s*" + CLAIM_FIGURE_UNIT + r")(?![kKxX]\b)(?!" + CLAIM_GLUED_UNIT + r")"
        r"[A-Za-z]+\w*"
    ),
    re.compile(  # an edition's year after a name: WS 2023, Widget Society 2023, guideline 2024
        r"(?:\b[A-Za-z]\w*[A-Z]\w*|(?<=[a-z,]\s)[A-Z][a-z]+|\b"
        + CLAIM_YEAR_WORD_BEFORE
        + r"|\b"
        + CLAIM_YEAR_STATEMENT
        + r")\s+"
        + CLAIM_YEAR
    ),
    re.compile(  # an edition's year before a name: the 2021 WS guideline, (2020 European ...
        r"(?:\b(?:[Tt]he|[Aa]n?|[Ii]ts|[Tt]heir|own)\s+|\(\s*)"
        + CLAIM_YEAR
        + r"(?=\s+(?:[A-Z]\w|"
        + CLAIM_YEAR_WORD
        + r"))"
    ),
    re.compile(r"\b\d+(?:\.\d+){2,}\b"),  # a section, 1.7.4
    re.compile(r"\(\s*\d\s*,\s*[A-D]\s*\)|\(\s*[IVX]+\s*,\s*\d\s*\)"),  # a grade, (1, C), (III, 1)
    re.compile(  # a label: type 2, grade 3, Table 4, evidence level 3 (not level 9, toxin 500)
        r"(?:\b"
        + (CLAIM_LABEL_WORD + r"\s+" + CLAIM_LABEL_SMALL + CLAIM_LABEL_PARTS)
        + (r"|\b" + CLAIM_LABEL_WORD_TENS + r"\s+\d{1,2}" + CLAIM_LABEL_PARTS)
        + (r"|\b" + CLAIM_LABEL_WORD_DOC + r"\s+\d{1,3}" + CLAIM_LABEL_PARTS)
        + (r"|\b" + CLAIM_VALUE_WORD + r"\s+" + CLAIM_LABEL_SMALL + CLAIM_LABEL_RANGE)
        + (r"|(?:\(\s*|\b" + CLAIM_LEVEL_WORD + r"\s+)level\s+")
        + (CLAIM_LABEL_SMALL + CLAIM_LABEL_RANGE)
        + (r"|\blevel\s+" + CLAIM_LABEL_SMALL + CLAIM_LABEL_RANGE)
        + (r"(?=\s+" + CLAIM_LEVEL_WORD + r"\b)")
        + (r"|\b" + CLAIM_FACTOR_BEFORE + r"\s+factor\s+" + CLAIM_LABEL_SMALL)
        + (r"|\bfactor\s+" + CLAIM_LABEL_SMALL + r"(?=\s+" + CLAIM_FACTOR_AFTER + r"\b)")
        + r")(?![.,/-]?\d)(?![kKxX]\b)(?!"
        + CLAIM_GLUED_UNIT
        + r")(?!\s*"
        + CLAIM_QUANTITY_NEXT
        + r")",
        re.I,
    ),
    re.compile(  # a share of a population, '20% of patients'
        r"\b%s\s*%%(?:\s*(?:-|–|to)\s*%s\s*%%)?\s+of\s+(?:all\s+|the\s+)?%s\b"
        % (CLAIM_FIGURE_NUM, CLAIM_FIGURE_NUM, CLAIM_FIGURE_SHARE),
        re.I,
    ),
    re.compile(  # a count, '7 patients'
        r"\b%s\s+(?:%s|studies|trials|reports|series)\b" % (CLAIM_FIGURE_NUM, CLAIM_FIGURE_SHARE),
        re.I,
    ),
]
# a collection's or a recording's window, '24-hour urine', '48-hour Holter' (#740): taken out
# after CLAIM_NOT_FIGURE, from the statement with each run of white space made one space
CLAIM_WINDOW = re.compile(
    "".join(r"(?<!\b%s\s)" % w.replace(" ", r"\s") for w in CLAIM_WINDOW_BEFORE)
    + r"\b\d+\s?-?\s?"
    + CLAIM_WINDOW_UNIT
    + r"\b(?:\s*-\s*|\s+)"
    + CLAIM_WINDOW_NAME
    + r"\b",
    re.I,
)
CLAIM_WORD_NUM = (
    r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen"
    r"|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty"
    r"|ninety|hundred|thousand|forty-eight|seventy-two|a few|several)"
)
# A spelled amount (#627): a number word, at most one word between, and a unit of time or of
# amount; `half a tablet`, `half the dose`; `an hour later`; and `hundred`, `thousand` or
# `million` wherever it stands. Not `a second` (an ordinal), `per hour` or `a day` alone.
CLAIM_SPELLED_UNIT = (
    r"(?:seconds?|minutes?|hours?|days?|weeks?|months?|years?|units?"
    r"|(?:milli|micro|nano|pico)?(?:grams?|moles?|lit(?:re|er)s?)|milliequivalents?|tablets?"
    r"|capsules?|puffs?|drops?|doses?|sprays?|ampoules?|vials?|sachets?|pills?|injections?"
    r"|inhalations?|suppositor(?:y|ies)|patch(?:es)?|bolus(?:es)?|times)"
)
CLAIM_SPELLED_TIME = r"(?:minute|hour|day|week|month|year)"
CLAIM_SPELLED_ORDINAL = (
    r"(?:other|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|twelfth"
    r"|\d{1,2}(?:st|nd|rd|th))"
)
CLAIM_TIME_OF_DAY = r"(?:night|morning|evening|afternoon|bedtime)"
CLAIM_SPELLED_FIGURE = re.compile(
    r"\b%s(?:\s+(?:to|or)\s+%s)?\s+(?:[\w-]+\s+)?%s\b"
    % (CLAIM_WORD_NUM, CLAIM_WORD_NUM, CLAIM_SPELLED_UNIT)
    + r"|\b%s\s+(?:(?-i:%s)|(?=[a-zµμ]{2})%s\b)"
    % (CLAIM_WORD_NUM, CLAIM_FIGURE_UNIT, CLAIM_UNIT_SYMBOL)
    + r"|\b(?:half|quarter)\s+(?:(?:of\s+)?(?:an?|the)\s+)?(?:[\w-]+\s+)?%s\b" % CLAIM_SPELLED_UNIT
    + r"|\b(?:hundred|thousand|million)\b"
    + r"|\b(?:within|after|every|for|over|under|in|at)\s+(?:half\s+)?an?\s+%s\b"
    % CLAIM_SPELLED_TIME
    + r"|\ban?\s+%s\s+(?:later|earlier|apart|before|after|prior)\b" % CLAIM_SPELLED_TIME
    + r"|\b(?:every|each)\s+(?:%s\s+)?(?:%s|%s)\b"
    % (CLAIM_SPELLED_ORDINAL, CLAIM_SPELLED_TIME, CLAIM_TIME_OF_DAY)
    + r"|\b(?:nocte|mane)\b|\bat\s+(?:bedtime|night)\b"
    + r"|\b(?:single|double|triple|quadruple)[\s-]+(?:[\w-]+\s+)?(?:doses?|bolus(?:es)?)\b"
    + r"|\b(?:twice|thrice|double|triple|quadruple)\s+the\b|\ba\s+(?:dozen|couple\s+of)\b"
    + r"|\b(?:halve|halving|doubling|tripling|quadrupling)\s+(?:the|an?|its|their|each|every)\b"
    + r"|\b(?:halved|doubled|tripled|quadrupled)\b"
    + r"|\b(?:halves|thirds?|quarters|fifths?|tenths?)\s+of\s+(?:an?\s+|the\s+)?(?:[\w-]+\s+)?%s\b"
    % CLAIM_SPELLED_UNIT
    + r"|\bq\s?\d+(?:\s?-\s?\d+)?\s?h(?:rs?|ours?|r?ly|ourly)?\b|\bfortnights?\b"
    + r"|\b(?:once|twice|thrice|three times|four times)(?:\s+(?:a|per|each))?"
    r"\s+(?:day|daily|week|weekly|month)\b"
    r"|\b(?:once|twice|thrice)-?\s*(?:daily|weekly)"
    r"|\b(?:yearly|annually|monthly|fortnightly|hourly|nightly|alternate-day)\b"
    r"|\bday[- ]\d+\b",
    re.I,
)
CLAIM_COMPARED = re.compile(
    r"(?:[≥≤<>]|>=|<=)\s*" + CLAIM_FIGURE_NUM + r"|\b(?:at least|more than|less than|fewer than"
    r"|greater than|above|below|over|under|exceed(?:s|ing)?|no more than|at most|lower than"
    r"|higher than|or more|or less|or above|or below|or higher|or lower)\s+" + CLAIM_FIGURE_NUM,
    re.I,
)
# after a compared figure, what makes it a rate, an age band or a count rather than a cut-off
CLAIM_NOT_CUT = re.compile(
    r"\s*(?:%|years?\b|patients\b|people\b|cases\b|reported\b|studies\b|in\b|of\b|per\b)"
)


def claim_figures(statement, year=None):
    """How many figures a statement holds (see CLAIM_NOT_FIGURE): a count, never the words.
    `year` is the year of the claim's source: with it, a number is an edition's year only when
    it is that year (0: no number is one), and after a name only after one name: the same
    year after another name is a figure. Without it the form alone decides. A number that the
    form reads as a year and the source does not is counted and taken out as the year would be,
    so that what the later patterns see is the same with a source as without one."""
    other, names = [], set()

    def a_year(m, after_a_name):
        if year is not None:
            name = m.group(0)[: m.start("year") - m.start()].strip().lower()
            if m.group("year") != str(year) or (after_a_name and names - {name}):
                other.append(m.group("year"))
            elif after_a_name:
                names.add(name)
        return " ; "

    s = statement or ""
    for i, rx in enumerate(CLAIM_NOT_FIGURE):
        left = " " if i < CLAIM_NAME_PATTERNS else " ; "
        if i in CLAIM_YEAR_PATTERNS:
            s = rx.sub(lambda m, first=i == CLAIM_YEAR_PATTERNS[0]: a_year(m, first), s)
        else:
            s = rx.sub(left, s)
    s = CLAIM_WINDOW.sub(" ; ", re.sub(r"\s+", " ", s))
    spelled = CLAIM_SPELLED_FIGURE.findall(statement or "")
    fractions = re.findall(CLAIM_FIGURE_FRACTION, s)
    return len(re.findall(CLAIM_FIGURE_NUM, s)) + len(fractions) + len(spelled) + len(other)


def claim_figure_flag(claim):
    """True when a claim of a kind signing does not gate holds what may be a dose or a cut-off."""
    kind, st = claim.get("kind"), claim.get("statement") or ""
    if kind in ("recommendation", "mechanism"):
        source = claim.get("source")
        year = source.get("year") if isinstance(source, dict) else None
        known = isinstance(year, int) and not isinstance(year, bool)
        return claim_figures(st, year if known else 0) > 0
    if kind == "epidemiology":
        return any(not CLAIM_NOT_CUT.match(st, m.end()) for m in CLAIM_COMPARED.finditer(st))
    return False


def claim_needs_signature(claim):
    """True when a claim carries a key or a card only once signed: a dose or threshold, or a
    figure under another kind (claim_figure_flag)."""
    return claim.get("kind") in CLAIM_NEEDS_SIGNATURE or claim_figure_flag(claim)


# The figures of two statements that a reader judged to state the same fact (#796) are compared
# here, whatever the reader said: figures that differ are never one fact. Each statement is cut to
# its run, in the order written: every number, every sign, the word after a number (its unit),
# and every word of comparison, negation, amount, time and frequency (CLAIM_RUN_WORD). The two runs
# are the same or they are not. Before that only what the small tables below hold is written alike;
# another way of saying the same (`twice daily` and `bid`, `5 to 10` and `5-10`) counts as different,
# the safe side. What is no figure stays the reader's to judge: the drug, the route, whether a dose
# is raised or lowered by it.

CLAIM_NUMBER_WORDS = {
    w: str(n)
    for n, w in enumerate(
        re.findall(
            r"\w+",
            "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
            "fifteen sixteen seventeen eighteen nineteen twenty",
        )
    )
}
CLAIM_AMOUNT_WORDS = (
    r"hal(?:f|ves?|ved|ving)|thirds?|quarters?|fifths?|tenths?|once|twice|thrice|singl\w+|doubl\w+"
    r"|tripl\w+|quadrupl\w+|dozen|couple|few|several|twent\w+|thirt\w+|fort(?:y|ies)|fift(?:y|ies)"
    r"|sixt(?:y|ies)|sevent(?:y|ies)|eight(?:y|ies)|ninet(?:y|ies)|hundreds?|thousands?|millions?"
    r"|billions?|\w*(?:hour|dai|night|week|month|quarter|year|annual)ly|fortnight|annual|alternate"
    r"|nocte|mane|bedtime|mornings?|evenings?|nights?|noon|od|om|bd|bid|tid|tds|qid|qds|qd|qod"
    r"|q[ah]?[ap]m|qhs|stat"
)
CLAIM_AMOUNT_WORD = re.compile(r"(?:%s)\Z" % CLAIM_AMOUNT_WORDS)
CLAIM_RUN_WORD = re.compile(
    r"(?:%s"
    % CLAIM_AMOUNT_WORDS
    # comparison and negation
    + r"|not?|nor|never|cannot|without|except|unless|only|greater|greatest|larger|largest|bigger"
    r"|smaller|smallest|longer|longest|shorter|shortest|heavier|lighter|more|most|less|lesser|least"
    r"|fewer|fewest|high|higher|highest|low|lower|lowest|old|older|young|younger|early|earlier|late"
    r"|later|above|below|beneath|over|under|beyond|past|exceed\w*|surpass\w*|minim\w+|maxim\w+|min"
    r"|max|equal\w*|same|up|down|until|till|within|after|before|between|outside|inside|since|during"
    r"|about|around|approx\w*|roughly|nearly|almost|or|either|plus|minus|negative|positive|upper"
    r"|limit\w*"
    # time and frequency
    r"|every|each|per|other|first|second|fourth|sixth|seventh|eighth|ninth|last|next|consecutive"
    r"|\w*(?:day|week|month|year|hour|minute|night)(?:s|time)?|seconds|hrs?|mins?|wks?|yrs?|q|am|pm"
    r"|ac|pc|hs|prn|times"
    # amounts, wherever they stand
    r"|mg|mcg|ug|kg|ng|ml|mmol|meq|iu|mmhg|bpm|units?|(?:milli|micro|nano|pico|kilo)?grams?"
    r"|(?:milli)?lit(?:re|er)s?|tablets?|capsules?|puffs?|drops?|sprays?|ampoules?|vials?|sachets?"
    r"|pills?|suppositor(?:y|ies)|patch(?:es)?)\Z",
    re.I,
)
CLAIM_AFTER_NUMBER = frozenset(  # words that may follow a number and are no unit
    re.findall(r"\w+", "a an and as at for if in is it of on the to when with was are be by from")
)
CLAIM_UNIT_NAMES = {
    name: unit
    for unit, names in (
        ("mg", "milligram milligrams"),
        ("ug", "mcg \u03bcg microgram micrograms"),
        ("g", "gram grams"),
        ("kg", "kilogram kilograms"),
        ("ml", "mL millilitre millilitres milliliter milliliters"),
        ("l", "L litre litres liter liters"),
        ("minute", "min mins minutes"),
        ("hour", "h hr hrs hours"),
        ("day", "d days"),
        ("week", "wk wks weeks"),
        ("month", "months"),
        ("year", "yr yrs years"),
    )
    for name in names.split()
}
CLAIM_EACH = {"day": "daily", "week": "weekly", "month": "monthly", "year": "yearly"}
CLAIM_HOW_OFTEN = re.compile(
    r"\b(?:(once|twice|thrice)(?:\s+(?:an?|per|each|every)\s+|[\s-]+)|(?:every|each)\s+)"
    r"(day|week|month|year|daily|weekly|monthly|yearly)\b",
    re.I,
)
CLAIM_RUN_TOKEN = re.compile(
    r"(?P<num>\d+(?:[.,]\d+)*)|(?P<word>[^\W\d_]+(?:-[^\W\d_]+)*)|(?P<minus>-)(?=\s?\d)|(?P<sign>[^\w\s])"
)
CLAIM_RUN_LEAD = re.compile(  # small words that count only before a number, or before `a day`
    r"\b(and|by|for|from|in|to|x)(?=\s+(?:[^\w\s]*\s?\d|an?\s+(?:minute|hour|day|week|month|year)\b))",
    re.I,
)


def _claim_how_often(m):
    """`once a day`, `once daily` and `every day` as one word, `daily`; `twice a week` as `twice
    weekly`."""
    times, each = (m.group(1) or "once").casefold(), m.group(2).casefold()
    each = CLAIM_EACH.get(each, each)
    return each if times == "once" else times + " " + each


def _claim_unit(text):
    """A unit as two are compared. Case is kept in a symbol: mU is not MU."""
    text = text if len(text) <= 3 else text.casefold()
    return CLAIM_UNIT_NAMES.get(text, text)


def _claim_number(text):
    """A number as two are compared: 1,500 is 1500; 0,5 is 0.5; 5.0 is 5."""
    if re.match(r"^[1-9]\d{0,2}(?:,\d{3})+(?:\.\d+)?\Z", text):
        text = text.replace(",", "")
    elif text.count(",") == 1 and "." not in text:
        text = text.replace(",", ".")
    if re.match(r"^\d+(?:\.\d+)?\Z", text):
        whole, _, part = text.partition(".")
        part = part.rstrip("0")
        text = (whole.lstrip("0") or "0") + ("." + part if part else "")
    return text


def _claim_run_text(statement):
    """A statement with what the tables hold written one way."""
    s = re.sub(
        "[\u2070\u00b9\u00b2\u00b3\u2074-\u2079\u207a\u207b]+",
        lambda m: "^" + unicodedata.normalize("NFKC", m.group(0)),
        statement or "",
    )
    s = re.sub("([\u00bc-\u00be\u2150-\u215e])", r" \1 ", s)
    s = re.sub("[\u2010-\u2015\u2212]", "-", unicodedata.normalize("NFKC", s))
    s = re.sub("[\u00b7\u2022\u2219\u22c5\u066b](?=\\d)", ".", s.replace("\u2044", "/"))
    s = re.sub(r"(?<!\d)[.,](?=\d)", " 0.", s)  # .5 is 0.5, never 5
    # b.i.d. is bid, a.m. is am
    s = re.sub(r"\b(?:[^\W\d_]\.\s?){2,}", lambda m: re.sub(r"[.\s]", "", m.group(0)) + " ", s)
    s = re.sub(r"n['\u2019]t\b", " not", " ".join(s.split()), flags=re.I)
    s = re.sub(r"\bper\s?cent\b", "%", s, flags=re.I)
    s = CLAIM_HOW_OFTEN.sub(_claim_how_often, s)
    s = re.sub(
        r"\b(?:%s)\b" % "|".join(CLAIM_NUMBER_WORDS),
        lambda m: CLAIM_NUMBER_WORDS[m.group(0).casefold()],
        s,
        flags=re.I,
    )
    s = re.sub(r"\bper\b|\ban?(?=\s+(?:minute|hour|day|week|month|year)\b)", "/", s, flags=re.I)
    s = re.sub("\u2265|\u2267|\u2a7e|>\\s?=|\\bat least\\b", " \u2265 ", s, flags=re.I)
    return re.sub("\u2264|\u2266|\u2a7d|<\\s?=|\\bat most\\b", " \u2264 ", s, flags=re.I)


def claim_figures_said(statement):
    """The run of a statement's figures, in the order written (see above); empty when it holds no
    figure: no number and no word of amount or frequency."""
    s = _claim_run_text(statement)
    lead = {m.start(1) for m in CLAIM_RUN_LEAD.finditer(s)}
    out, figure, unit_next = [], False, False
    for m in CLAIM_RUN_TOKEN.finditer(s):
        kind, text = m.lastgroup, m.group(0)
        if kind == "num":
            out.append(_claim_number(text))
            figure, unit_next = True, True
        elif kind == "minus":
            # a range has its dash between two figures; anywhere else it is a sign of the number
            out.append("-" if m.start() and s[m.start() - 1].isalnum() else "minus")
        elif kind == "sign":
            # a full stop, a comma or a bracket says nothing of a figure; any other sign does
            if text in "%\u2030\u00b0/^" or unicodedata.category(text) == "Sm":
                out.append(text)
                unit_next = text in "/\u00b0"
            elif text != "-":
                unit_next = False
        else:
            after, unit_next = unit_next, False
            folded = text.casefold()
            if folded in CLAIM_AFTER_NUMBER and m.start() not in lead:
                continue
            # `bi-weekly` and `low-dose` count whole when a part of them does
            said = any(CLAIM_RUN_WORD.match(part) for part in folded.split("-"))
            if m.start() in lead or after or said:
                out.append(_claim_unit(text if after else folded))
            figure = figure or any(CLAIM_AMOUNT_WORD.match(part) for part in folded.split("-"))
    return out if figure or CLAIM_SPELLED_FIGURE.search(statement or "") else []


def claim_figures_agree(a, b):
    """Whether two claims give the same figures. A dose or threshold in which none is found cannot
    be compared, so it agrees with nothing."""
    one, two = claim_figures_said(a.get("statement")), claim_figures_said(b.get("statement"))
    return one == two and bool(one or not (claim_needs_signature(a) or claim_needs_signature(b)))


# ---------------------------------------------------------------- the entry check
#
# What every claim must keep, in a bank file and in a submission: a source and a url; a
# statement of one fact, plain text, at most 500 characters; no markup and no link in any of its
# text; nothing that reads as an instruction to a model; a known sub-topic and, when the point
# names one, a decision point it has; a url (and a full-text url) on https that names no private,
# loopback or link-local address; and, in a submission, no standing above checked and no
# signature. The claims repository's `check.py` runs the same check.
#
# A claim comes from a submitter, so every pattern below ends in `\Z` (#688): `$` also matches
# before a final line end, and an id, point, date or url that ends in one would pass. No text
# holds a character a line ends on (`str.splitlines` breaks on more than `\n`: U+000B, U+000C,
# U+001C to U+001E, U+0085, U+2028, U+2029), since a bank file is one claim a line, nor a lone
# surrogate, which no file can be written with. A date is a day of the calendar, a tier the
# integer 1, 2 or 3.

CLAIM_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
CLAIM_POINT_RE = re.compile(r"^([A-Z][A-Z0-9]*-[0-9]+[a-z]*)(?:#([1-9][0-9]*))?\Z")
CLAIM_DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}\Z")  # the shape; claim_date_ok the day
CLAIM_AT_RE = re.compile(  # a date, or an ISO time (the shape; claim_at_key checks day and hour)
    r"^([0-9]{4}-[0-9]{2}-[0-9]{2})(?:T([0-9]{2}):([0-9]{2})(?::([0-9]{2})(?:\.([0-9]+))?)?"
    r"(?:Z|([+-])([0-9]{2}):([0-9]{2}))?)?\Z"
)
# a subject's label as the list writes it: lower case, words one space apart (claim_subject_ok)
CLAIM_SUBJECT_RE = re.compile(r"^[^\W_](?:[ ]?[^\W_]|[ ]?[-'\u2019+/.,()&%])*\Z")
# what no text holds: a line end, another control character, a lone surrogate
CLAIM_UNWRITABLE = r"\x00-\x1f\x7f-\x9f\u2028\u2029\ud800-\udfff"
CLAIM_URL_RE = re.compile(r"^https://[^\s<>\"" + CLAIM_UNWRITABLE + r"]+\Z")
CLAIM_CITED_RE = re.compile(  # an entry of `rests_on` that is no tag
    r"^(?:doi:10\.[0-9]{4,9}/[^\s<>\"" + CLAIM_UNWRITABLE + r"]+|pmid:[1-9][0-9]{0,8})\Z"
)
CLAIM_UNMARKED_RE = re.compile(  # a DOI, a PubMed id or an address not written in that form
    r"^\s*(?:doi\b|pmid\b|pmc|10\.[0-9]{4}|[0-9]+\s*\Z)|://", re.I
)
CLAIM_ROUND_RE = re.compile(r"^[0-9a-f]{16,64}\Z")  # an anonymous hash, never a name
CLAIM_HOST_RE = re.compile(r"^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}\Z")
CLAIM_PRIVATE_HOSTS = ("localhost", "local", "internal", "intranet", "lan", "home", "arpa", "test")
CLAIM_NAT64 = ipaddress.ip_network("64:ff9b::/96")  # an IPv4 address in its last 32 bits
CLAIM_MARKUP_RE = re.compile(
    r"<\s*/?\s*[A-Za-z!?][^<>]*>"  # an HTML tag or comment
    r"|&(?:[A-Za-z]+|#[0-9]+);"  # an HTML entity
    r"|\]\(|\*\*|__|`"  # a Markdown link, emphasis or code
    r"|[" + CLAIM_UNWRITABLE + r"]"  # a line end, another control character, a lone surrogate
)
# a scheme, or a name before a common top-level domain; each is tried only where a run of the
# characters it is made of starts, so that a long text with no space reads in linear time (it was
# quadratic: 200 kB of letters took minutes, #700), and refuses what the plainer pattern refused:
# a letter, then scheme characters, then ://; a word boundary in a run of letters, digits and
# hyphens just before a dot and a domain
CLAIM_LINK_RE = re.compile(
    r"(?<![A-Za-z0-9+.-])[0-9+.-]*[A-Za-z][A-Za-z0-9+.-]*://|\bwww\.|\bmailto:"
    r"|(?<![A-Za-z0-9-])(?:\b[A-Za-z0-9-]|[A-Za-z0-9]+-|-+[A-Za-z0-9])[A-Za-z0-9-]*"
    r"\.(?:com|org|net|gov|edu|io|info|ly|me)\b",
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


def claims_signed_on(claims):
    """The day a physician had signed what a card on the bank's `claims` states, or None: every
    claim that needs a signature or states a figure is signed or, when none does, every claim. The
    latest of their days."""

    def figure(c):
        src = c.get("source") if isinstance(c.get("source"), dict) else {}
        return claim_figures(c.get("statement"), src.get("year"))

    need = [c for c in claims if claim_needs_signature(c) or figure(c)] or list(claims)
    if not need or any(
        c.get("standing") != "signed" or c.get("dispute") or not claim_date_ok(c.get("signed"))
        for c in need
    ):
        return None
    return max(c["signed"] for c in need)


def claim_date_ok(value):
    """True for a day of the calendar written YYYY-MM-DD: 2026-99-99 has the shape and is none."""
    if not (isinstance(value, str) and CLAIM_DATE_RE.match(value)):
        return False
    try:
        datetime.date(int(value[:4]), int(value[5:7]), int(value[8:10]))
    except ValueError:
        return False
    return True


def claim_at_ok(value):
    """True for a date or an ISO time (CLAIM_AT_RE) that names a moment: a day of the calendar and,
    when it gives one, an hour of it."""
    return claim_at_key(value) is not None


def claim_at_key(value):
    """A date or an ISO time as text that sorts by the moment it names: in UTC, to the microsecond
    (`2026-12-13T09:00:00.500000`; a time without a zone is UTC, a date alone its first moment);
    None when it names none. Two times are compared by this, never as they are written:
    `10:00:00.5Z` is written before `10:00:00Z` and comes after it, and a zone moves the hour."""
    match = CLAIM_AT_RE.match(value) if isinstance(value, str) else None
    if not match or not claim_date_ok(match.group(1)):
        return None
    day, hour, minute, second, part, sign, zone_hour, zone_minute = match.groups()
    zone = int(zone_hour or 0), int(zone_minute or 0)
    if zone[0] > 23 or zone[1] > 59:
        return None
    try:
        at = datetime.datetime(
            int(day[:4]),
            int(day[5:7]),
            int(day[8:10]),
            int(hour or 0),
            int(minute or 0),
            int(second or 0),
            int(((part or "") + "000000")[:6]),
        )
        shift = datetime.timedelta(hours=zone[0], minutes=zone[1])
        at = at + shift if sign == "-" else at - shift
    except (ValueError, OverflowError):
        return None
    return at.isoformat(timespec="microseconds")


def claim_ahead(value, now):
    """Whether a date or a time is more than a day after `now` (a day: a time zone's date may be
    tomorrow's). A signature of a day to come would keep every reading from counting, and stand
    over an objection made before that day: the bank and a round's own reading refuse it alike."""
    at, now = claim_at_key(value), claim_at_key(now)
    if at is None or now is None:
        return False
    day = datetime.date(int(now[:4]), int(now[5:7]), int(now[8:10])) + datetime.timedelta(days=1)
    return at[:10] > day.isoformat()


CLAIM_OBJECTIONS = ("withdraw", "dispute")  # a physician's entries that hold a claim back


def claim_signature_key(action, at):
    """The order a physician's entries (`sign`, `edit`, `withdraw`, `dispute`, `comment`) are
    applied in: by their times (claim_at_key; one that names none first), and at one moment an
    objection last, so that no signature stands over it. An objection with a date alone counts
    from the end of its day, any other entry from its start."""
    objects = action in CLAIM_OBJECTIONS
    key = claim_at_key(at) or ""
    if objects and key and "T" not in at:
        key = at + "T23:59:59.999999"
    return key, objects


CLAIM_URL_SHELL = re.compile(r"['`]|\$\(")


def claim_url_shell_problems(claim):
    """The addresses of a claim that enters the bank which hold what a shell reads as a command: a
    submitter wrote them, and the weekly audit hands them to a reader in the shell. Only at entry:
    a claim the bank holds already stays readable."""
    return [
        "%s: no quote, backtick or $( in an address (write it percent-encoded, %%27 for ')" % name
        for name in ("url", "fulltext_url")
        if isinstance(claim.get(name), str) and CLAIM_URL_SHELL.search(claim[name])
    ]


def claim_url_problems(name, url):
    """What is wrong with a claim's url or full-text url: it is an https address of a public
    host, named or as a public IP address; never a private, loopback, link-local or reserved
    address, a host of a local name (localhost, .local, .internal …) or one with a user name.
    Offline: a name is not looked up."""
    if not (isinstance(url, str) and CLAIM_URL_RE.match(url)):
        return ["%s: an https address" % name]
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").rstrip(".").lower()
        parts.port  # noqa: B018 -- a port that is not a number raises here
    except ValueError:
        return ["%s: not a well-formed address" % name]
    if parts.username is not None or parts.password is not None:
        return ["%s: no user name or password in the address" % name]
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if address is not None:
        if address.version == 6:  # an IPv4 address carried in IPv6 is judged as itself
            embedded = address.ipv4_mapped or address.sixtofour
            if embedded is None and address in CLAIM_NAT64:
                embedded = ipaddress.IPv4Address(int(address) & 0xFFFFFFFF)
            address = embedded or address
        if not address.is_global or address.is_multicast:
            return ["%s: a private, loopback or link-local address is not a source" % name]
        return []
    if not CLAIM_HOST_RE.match(host) or host.rsplit(".", 1)[-1] in CLAIM_PRIVATE_HOSTS:
        return ["%s: a public host name; a private or local address is not a source" % name]
    return []


def claim_subject_ok(label):
    """Whether `label` is written as a label of the subject list is: text of at most
    CLAIM_SUBJECT_MAX characters, lower case, letters, digits and a few marks, one space apart."""
    return (
        isinstance(label, str)
        and len(label) <= CLAIM_SUBJECT_MAX
        and label == label.lower()
        and bool(CLAIM_SUBJECT_RE.match(label))
    )


def _claim_subjects_problems(labels, subjects):
    """What is wrong with a claim's `subjects`; `subjects` as in `claim_problems`."""
    if not isinstance(labels, list) or not 1 <= len(labels) <= CLAIM_SUBJECTS_MAX:
        return ["subjects: a list of one to %d labels of the subject list" % CLAIM_SUBJECTS_MAX]
    if not all(claim_subject_ok(x) for x in labels):
        return ["subjects: each a label of the subject list, in lower case"]
    out = []
    if len(set(labels)) != len(labels):
        out.append("subjects: a label twice")
    unknown = [x for x in labels if subjects is not None and x not in subjects]
    if unknown:
        out.append("subjects not on the subject list: %s" % ", ".join(unknown))
    return out


def claim_problems(claim, points=None, submission=False, subjects=None):
    """What is wrong with one claim, as a list of lines (empty when nothing is). `points`: the
    blueprint's sub-topics, {id: how many numbered decision points it has} (`bank_points`), or
    only their ids (then a point's number is not checked); None skips that check. `submission`:
    the claim is submitted, so its standing may be checked at most. `subjects`: the subject
    list's labels, which the claim's own must be among; None (no list at hand) skips that."""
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
    if "tier" in claim and not (type(tier) is int and tier in CLAIM_TIERS):  # not 1.0, True, []
        out.append("tier: 1, 2 or 3")
    if "type" in claim:
        named = claim["type"]
        if not isinstance(named, str) or named not in CLAIM_TYPES:
            out.append("type: one of %s" % ", ".join(CLAIM_TYPES))
        elif type(tier) is int and tier in CLAIM_TIERS and tier != CLAIM_TYPES[named]:
            out.append(
                "type %s is tier %d, not tier %d: a claim has the tier of its document"
                % (named, CLAIM_TYPES[named], tier)
            )
    if "rests_on" in claim:
        out.extend(_claim_rests_on_problems(claim["rests_on"]))
    if "authors" in claim:
        named = claim["authors"]
        if not isinstance(named, list) or not 1 <= len(named) <= CLAIM_AUTHORS_MAX:
            out.append("authors: a list of one to %d names" % CLAIM_AUTHORS_MAX)
        elif not all(_claim_string(x) and len(x) <= CLAIM_FACT_MAX for x in named):
            out.append("authors: each a name, at most %d characters" % CLAIM_FACT_MAX)
        elif any(re.search(r"\bet\s+al\b|\bothers\b", x, re.I) for x in named):
            out.append("authors: every one, never `et al.`; left out when the page does not say")
        else:
            for x in named:
                out.extend(_claim_text_problems("authors", x))
    if "ids" in claim:
        named = claim["ids"]
        if (
            not isinstance(named, list)
            or not 1 <= len(named) <= 2
            or not all(isinstance(x, str) and CLAIM_CITED_RE.match(x) for x in named)
            or len({x.split(":")[0] for x in named}) < len(named)
        ):
            out.append("ids: the document's own doi:10... and pmid:<number>, one of each at most")
    if "same_fact" in claim:
        out.extend(_claim_same_fact_problems(claim, submission))
    if "endorsed" in claim:
        if submission:
            out.append("endorsed: the bank's own; never in a submission")
        elif claim["endorsed"] is not True:
            out.append("endorsed: true, or left out")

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

    if "url" in claim:
        found = claim_url_problems("url", claim["url"])
        if found == ["url: an https address"]:
            found = ["url: the page it was read on, an https address; a claim needs a url"]
        out.extend(found)
    if "fulltext_url" in claim:
        out.extend(claim_url_problems("fulltext_url", claim["fulltext_url"]))
    if submission:
        out.extend(claim_url_shell_problems(claim))
    if "round" in claim and not (
        isinstance(claim["round"], str) and CLAIM_ROUND_RE.match(claim["round"])
    ):
        out.append("round: an anonymous hash, 16 to 64 hex digits, never a name")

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
    if "subjects" in claim:
        out.extend(_claim_subjects_problems(claim["subjects"], subjects))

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
    if "checked" in claim and not claim_date_ok(claim["checked"]):
        out.append("checked: the date it was checked, YYYY-MM-DD")
    if "signed" in claim:
        if not claim_date_ok(claim["signed"]):
            out.append("signed: the date of its signature, YYYY-MM-DD")
        elif submission:
            out.append("signed: a submission is not signed; a physician signs in the bank")
        elif claim.get("standing") not in CLAIM_SIGNED_STANDINGS:
            out.append("signed: only on a signed claim, or one demoted from signed to contested")
    out.extend(_claim_history_problems(claim, submission))
    return out


def _claim_rests_on_problems(cited):
    """What is wrong with a claim's `rests_on`."""
    if not isinstance(cited, list) or len(cited) > CLAIM_RESTS_ON_MAX:
        return ["rests_on: a list of at most %d, empty when none" % CLAIM_RESTS_ON_MAX]
    out = []
    for entry in cited:
        if isinstance(entry, str) and CLAIM_CITED_RE.match(entry):
            continue
        if (
            not _claim_string(entry)
            or len(entry) > CLAIM_FACT_MAX
            or CLAIM_UNMARKED_RE.search(entry)
        ):
            out.append("rests_on: each as doi:10..., pmid:<number> or a guideline's tag")
        else:
            out.extend(_claim_text_problems("rests_on", entry))
    if not out and len({x.casefold() for x in cited}) < len(cited):
        out.append("rests_on: the same one twice")
    return out


def _claim_same_fact_problems(claim, submission):
    """What is wrong with a claim's `same_fact` (the bank's own field)."""
    if submission:
        return ["same_fact: the bank's own; never in a submission"]
    entries = claim["same_fact"]
    if not isinstance(entries, list) or not entries:
        return ["same_fact: a list of the claims that state the same fact, or left out"]
    out, seen = [], {claim.get("id")}
    for n, e in enumerate(entries, 1):
        ok = (
            isinstance(e, dict)
            and set(e) == set(CLAIM_SAME_FACT_FIELDS)
            and isinstance(e["claim"], str)
            and CLAIM_ID_RE.match(e["claim"])
            and isinstance(e["point"], str)
            and CLAIM_POINT_RE.match(e["point"])
            and isinstance(e["round"], str)
            and CLAIM_ROUND_RE.match(e["round"])
            and claim_date_ok(e["date"])
            and isinstance(e["counts"], bool)
        )
        if not ok:
            out.append("same_fact %d: claim, point, round, date and counts" % n)
        elif e["claim"] in seen:
            out.append("same_fact %d: another claim, once" % n)
        else:
            seen.add(e["claim"])
    return out


CLAIM_ABOUT_SOURCE = ("type", "rests_on", "authors", "ids")  # an author may write them


def claim_sound_source(claim):
    """A claim that a round's author wrote, without `endorsed` and `same_fact` (never an author's to
    say) and without a field about its document that is out of form: the claim is then one whose
    source is not known that well, which only ever counts for less."""
    out = {k: v for k, v in claim.items() if k not in ("endorsed", "same_fact")}
    for k in CLAIM_ABOUT_SOURCE:
        alone = {f: out[f] for f in (k, "tier") if f in out}
        if k in out and any(p.startswith(k) for p in claim_problems(alone)):
            del out[k]
    return out


def claim_expert(claim):
    """Whether what rests on `claim` is shown as expert opinion: a review, a teaching article or
    another tier 3 source, whatever its standing (a signature does not change what it rests on)."""
    return isinstance(claim, dict) and claim.get("tier") == CLAIM_EXPERT_TIER


def _claim_history_problems(claim, submission):
    """What is wrong with a claim's `history` and `comments` (the bank's own fields)."""
    out = []
    for name, allowed in (
        ("history", ("at",) + CLAIM_EDITABLE),
        ("comments", CLAIM_COMMENT_FIELDS),
    ):
        if name not in claim:
            continue
        entries = claim[name]
        if submission:
            out.append("%s: the bank's own; never in a submission" % name)
            continue
        if not isinstance(entries, list):
            out.append("%s: a list" % name)
            continue
        for n, entry in enumerate(entries, 1):
            where = "%s %d" % (name, n)
            if not isinstance(entry, dict):
                out.append("%s: an object" % where)
                continue
            extra = sorted(set(entry) - set(allowed))
            if extra:
                out.append("%s: fields not in the format: %s" % (where, ", ".join(extra)))
            if not claim_at_ok(entry.get("at")):
                out.append("%s: at, the date or ISO time" % where)
            if name == "comments":
                note = entry.get("note")
                if not _claim_string(note):
                    out.append("%s: note, as text" % where)
                else:
                    if len(note) > CLAIM_STATEMENT_MAX:
                        out.append("%s: note over %d characters" % (where, CLAIM_STATEMENT_MAX))
                    out.extend(_claim_text_problems(where + " note", note))
                continue
            fields = {k: entry[k] for k in CLAIM_EDITABLE if k in entry}
            out.extend(
                "%s: %s" % (where, p)
                for p in claim_problems(fields)
                if not p.startswith("missing: ")
            )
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


def read_bank_file(text, points=None, point=None, submission=False, subjects=None):
    """(claims, problems) of a bank file's or a submission's text. `point`: the file's own
    sub-topic, which every claim's point must name; `points`, `submission` and `subjects` as in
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
        found = claim_problems(claim, points=points, submission=submission, subjects=subjects)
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


# ---------------------------------------------------------------- readings
#
# A reading is one round's reading of a bank claim against its source, fetched afresh (ADR 0033):
# the claim's id and point, the round (an anonymous hash of the learner's store and round id,
# never a name), the date, the verdict (agree or disagree) and, only when it disagrees, what the
# reader read there, in its own words (`says`). One that agrees may name another claim of the bank,
# from another document, that the reader judged to state the same fact: `same_as`, as `<id>@<point>`
# (#796). The bank holds them beside the claims, one file
# per sub-topic: readings/<DOMAIN>/<sub-topic>.jsonl, one reading a line, each of a claim in the
# sub-topic's claims file. A round reads a claim once; the round that wrote a claim does not
# read it.
#
# CLAIM_READING_MARK (#840) says that the reader was one of the two reviewers of the whole-library
# run who, blind to each other, called exactly this wording right on its page. It holds a digest of
# what the claim then said (claim_exact, below), so it is worth nothing for any other wording. The
# bank's own: only the run's filing (whole_pass/filing.py) writes it, and claim_reading_problems
# refuses it unless its caller reads the bank's own files (`own`). A submission, an audit's readings
# and `claims_reduce` are therefore refused one, without having to ask.

CLAIM_READING_FIELDS = ("claim", "point", "round", "date", "verdict")
CLAIM_READING_OPTIONAL = ("says", "same_as")
CLAIM_READING_MARK = "exact"
CLAIM_MARK_RE = re.compile(r"^[0-9a-f]{32}\Z")
CLAIM_VERDICTS = ("agree", "disagree")
BANK_READINGS_FOLDER = "readings"


def bank_readings_path(point):
    """The readings file of a point's sub-topic, relative to the repository:
    readings/RHEUM/RHEUM-01b.jsonl for RHEUM-01b or RHEUM-01b#2."""
    return BANK_READINGS_FOLDER + bank_path(point)[len(BANK_FOLDER) :]


def claim_reading_problems(reading, points=None, claim=None, own=False):
    """What is wrong with one reading, as a list of lines (empty when nothing is). `points` as in
    `claim_problems`; `claim`: the claim it reads, when known (its id and sub-topic must match,
    and the round that wrote it does not read it). `own`: it stands in the bank's own file, the
    one place where it may hold CLAIM_READING_MARK."""
    if not isinstance(reading, dict):
        return ["a reading is a JSON object"]
    out = []
    known = CLAIM_READING_FIELDS + CLAIM_READING_OPTIONAL + (CLAIM_READING_MARK,)
    unknown = sorted(set(reading) - set(known))
    if unknown:
        out.append("fields not in the format: %s" % ", ".join(unknown))
    if CLAIM_READING_MARK in reading:
        mark = reading[CLAIM_READING_MARK]
        if not own:
            out.append(
                "%s: the bank's own, written by the whole-library run's filing alone"
                % CLAIM_READING_MARK
            )
        elif not (isinstance(mark, str) and CLAIM_MARK_RE.match(mark)):
            out.append("%s: 32 hex digits" % CLAIM_READING_MARK)
        elif reading.get("verdict") != "agree":
            out.append("%s: only on a reading that agrees" % CLAIM_READING_MARK)
        elif isinstance(claim, dict) and claim.get("origin") != "library":
            out.append("%s: only on a claim from the library" % CLAIM_READING_MARK)
    missing = [f for f in CLAIM_READING_FIELDS if f not in reading]
    if missing:
        out.append("missing: %s" % ", ".join(missing))
    if "claim" in reading and not (
        isinstance(reading["claim"], str) and CLAIM_ID_RE.match(reading["claim"])
    ):
        out.append("claim: the id of the claim it reads")
    if "point" in reading:
        point = reading["point"]
        match = CLAIM_POINT_RE.match(point) if isinstance(point, str) else None
        if not match:
            out.append("point: the claim's point, such as RHEUM-01b or RHEUM-01b#2")
        elif points is not None and match.group(1) not in points:
            out.append("point %s is not a sub-topic of the blueprint" % match.group(1))
    if "round" in reading and not (
        isinstance(reading["round"], str) and CLAIM_ROUND_RE.match(reading["round"])
    ):
        out.append("round: an anonymous hash, 16 to 64 hex digits, never a name")
    if "date" in reading and not claim_date_ok(reading["date"]):
        out.append("date: the date it was read, YYYY-MM-DD")
    verdict = reading.get("verdict")
    if "verdict" in reading and verdict not in CLAIM_VERDICTS:
        out.append("verdict: agree or disagree")
    says = reading.get("says")
    if verdict == "disagree" and "says" not in reading:
        out.append("says: a reading that disagrees says what it read, in its own words")
    if "says" in reading:
        if verdict == "agree":
            out.append("says: only a reading that disagrees says what it read")
        elif not _claim_string(says):
            out.append("says: what it read, as text")
        else:
            if len(says) > CLAIM_STATEMENT_MAX:
                out.append("says is %d characters: at most %d" % (len(says), CLAIM_STATEMENT_MAX))
            out.extend(_claim_text_problems("says", says))
    if "same_as" in reading:
        other = claim_same_as(reading["same_as"])
        if verdict != "agree":
            out.append("same_as: only on a reading that agrees")
        elif other is None or other[0] == reading.get("claim"):
            out.append("same_as: another claim of the bank, as <id>@<point>")
    if isinstance(claim, dict):
        if claim.get("id") != reading.get("claim"):
            out.append("claim %s is not the claim it names" % reading.get("claim"))
        elif claim_subtopic(str(claim.get("point"))) != claim_subtopic(str(reading.get("point"))):
            out.append(
                "point %s is not the point of claim %s" % (reading.get("point"), claim["id"])
            )
        if claim.get("round") is not None and claim.get("round") == reading.get("round"):
            out.append("the round that wrote claim %s does not read it" % claim.get("id"))
    return out


def claim_same_as(text):
    """(id, point) of a reading's `same_as`, or None."""
    cid, _, point = text.partition("@") if isinstance(text, str) else ("", "", "")
    return (cid, point) if CLAIM_ID_RE.match(cid) and CLAIM_POINT_RE.match(point) else None


def claim_reading_line(reading):
    """A reading as its line in a readings file: its fields in the format's order."""
    fields = CLAIM_READING_FIELDS + CLAIM_READING_OPTIONAL + (CLAIM_READING_MARK,)
    keys = [k for k in fields if k in reading]
    return json.dumps({k: reading[k] for k in keys}, ensure_ascii=False)


def read_readings_file(text, points=None, point=None, claims=None, own=False):
    """(readings, problems) of a readings file's or a submission's text. `point`: the file's own
    sub-topic, which every reading's point must name; `points` as in `claim_problems`; `claims`:
    {id: claim} of the claims the readings may read (the sub-topic's claims file), or None to skip
    that check; `own`: the bank's own file, as in `claim_reading_problems`. Each problem is a line
    "line N: …"; a reading with any problem is left out."""
    readings, problems, seen = [], [], set()
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            reading = json.loads(line)
        except ValueError as e:
            problems.append("line %d: not JSON (%s)" % (n, e))
            continue
        found = claim_reading_problems(reading, points=points, own=own)
        if isinstance(reading, dict) and not found:
            mine, cid = reading["point"], reading["claim"]
            if point is not None and claim_subtopic(mine) != point:
                found.append("point %s in the file of %s" % (mine, point))
            if claims is not None:
                if cid not in claims:
                    found.append(
                        "claim %s is not in the bank file of %s" % (cid, claim_subtopic(mine))
                    )
                else:
                    found.extend(claim_reading_problems(reading, claim=claims[cid], own=own))
            key = (claim_subtopic(mine), cid, reading["round"])
            if key in seen:
                found.append("round %s reads claim %s twice" % (reading["round"], cid))
            seen.add(key)
        problems.extend("line %d: %s" % (n, p) for p in found)
        if not found:
            readings.append(reading)
    return readings, problems


# ---------------------------------------------------------------- a submission
#
# A submission is what one submitter (an invited learner's rounds, through the inbox page) sends
# for the nightly merge: claims of any points, standing checked, and readings of bank claims. The
# guards of ADR 0033: at most BANK_DAY_MAX claims and readings a submitter a day; a submission of
# more than BANK_SUBMISSION_MAX_BYTES is refused whole.

BANK_DAY_MAX = 300  # claims and readings one submitter may submit in a day
BANK_SUBMISSION_MAX_BYTES = 1000000  # 1 MB


def bank_submission_problems(size, count, today=0):
    """What refuses a whole submission: `size` its bytes, `count` the claims and readings in it,
    `today` how many its submitter has submitted already today."""
    out = []
    if size > BANK_SUBMISSION_MAX_BYTES:
        out.append(
            "the submission is %d bytes: at most %d (1 MB)" % (size, BANK_SUBMISSION_MAX_BYTES)
        )
    if today + count > BANK_DAY_MAX:
        out.append(
            "%d claims and readings from one submitter today (%d before this one): at most %d a day"
            % (today + count, today, BANK_DAY_MAX)
        )
    return out


# A submission may also carry, beside its claims and readings, the examiner's live findings
# (clinical-cme#713) and the claims a learner's dispute put in doubt (#719). Neither enters the
# bank's claims: the bank keeps them as candidates until its weekly task has read each against
# its page. A finding is a fact the examiner read on a page while grading, in its own words: a
# claim's fields without a standing, an origin, a checked date or an anchor, with the date it was
# read; its id starts CLAIM_FINDING_PREFIX. It never carries an anchor: words of a page would
# reach the public bank before anyone checked whose they are (a library's are private, #406); the
# weekly reader gives one from the page it read when it files the finding. A disputed entry
# names a bank claim and how the dispute on the point it rests on was settled, never a word of
# the debate.

CLAIM_FINDING_PREFIX = "exm-"
CLAIM_FINDING_FIELDS = (
    "id",
    "point",
    "statement",
    "kind",
    "tier",
    "source",
    "url",
    "locator",
    "date",
)
CLAIM_FINDING_OPTIONAL = ("round", "fulltext_url", "type", "rests_on", "authors", "ids")
CLAIM_DISPUTED_FIELDS = ("claim", "point", "round", "date", "outcome")
CLAIM_DISPUTED_OUTCOMES = ("learner_right", "both_defensible")


def claim_finding_problems(finding, points=None):
    """What is wrong with one live finding, as a list of lines (empty when nothing is). `points`
    as in `claim_problems`: the claim the finding would become must pass the entry check of a
    submitted claim."""
    if not isinstance(finding, dict):
        return ["a finding is a JSON object"]
    out = []
    unknown = sorted(set(finding) - set(CLAIM_FINDING_FIELDS) - set(CLAIM_FINDING_OPTIONAL))
    if unknown:
        out.append("fields not in the format: %s" % ", ".join(unknown))
    missing = [f for f in CLAIM_FINDING_FIELDS if f not in finding]
    if missing:
        out.append("missing: %s" % ", ".join(missing))
    fid = finding.get("id")
    if isinstance(fid, str) and not fid.startswith(CLAIM_FINDING_PREFIX):
        out.append("id: a finding's id starts %s" % CLAIM_FINDING_PREFIX)
    if "date" in finding and not claim_date_ok(finding["date"]):
        out.append("date: the date it was read, YYYY-MM-DD")
    if out:
        return out
    return claim_problems(claim_from_finding(finding, library=True), points=points, submission=True)


def claim_from_finding(finding, checked=None, anchor=None, library=False):
    """The claim a finding becomes once a checker has read it against its page: its fields, with
    standing checked and `checked` the day of that check (default: the day it was read). With
    `anchor` (a few words the checker took from the page) its origin is round; with `library`
    (a library document, whose wording stays private, #406) its origin is library and it has no
    anchor. Neither is guessed: without an anchor and not `library` the claim lacks its anchor and
    fails `claim_problems`; ValueError for both."""
    if library and anchor is not None:
        raise ValueError("a library claim has no anchor")
    claim = {k: v for k, v in finding.items() if k not in ("date", "anchor")}
    claim.update(standing="checked", checked=checked or finding.get("date"))
    claim["origin"] = "library" if library else "round"
    if anchor is not None:
        claim["anchor"] = anchor
    return claim


def claim_disputed_problems(entry, points=None):
    """What is wrong with one disputed entry, as a list of lines (empty when nothing is)."""
    if not isinstance(entry, dict):
        return ["a disputed entry is a JSON object"]
    out = []
    unknown = sorted(set(entry) - set(CLAIM_DISPUTED_FIELDS))
    if unknown:
        out.append("fields not in the format: %s" % ", ".join(unknown))
    missing = [f for f in CLAIM_DISPUTED_FIELDS if f not in entry]
    if missing:
        out.append("missing: %s" % ", ".join(missing))
    reading = {k: entry[k] for k in ("claim", "point", "round", "date") if k in entry}
    out.extend(
        p
        for p in claim_reading_problems(dict(reading, verdict="agree"), points=points)
        if not p.startswith("missing: ")
    )
    if "outcome" in entry and entry["outcome"] not in CLAIM_DISPUTED_OUTCOMES:
        out.append("outcome: one of %s" % ", ".join(CLAIM_DISPUTED_OUTCOMES))
    return out


# ---------------------------------------------------------------- standing
#
# The bank as the job that files submissions holds it: {"claims": [record…], "log": [{"kind":
# "done" or "refused", "text"}…] newest first, "changed": [ids the last action changed], "n":
# submissions so far}. A record is a claim with the private fields CLAIM_PRIVATE: the round that
# wrote it (`by`), the rounds whose readings agree (`corroborated_by`), every reading counted
# ({"who", "verdict", "says" when it disagrees, "date" when given, and the bank's own
# CLAIM_READING_MARK when its file has it}, in order), an open dispute,
# whether a signed claim is marked for a second look, how many readings came before its latest
# signature (`signed_at`) and whether it was demoted from signed. They never go into a bank file
# (`claim_line` drops them).
#
# The rules of ADR 0033: a reading counts when its round is not the one that wrote the claim, and
# once a round; one agreeing reading makes a checked claim corroborated; a reading that disagrees
# makes it contested at once, both readings kept (a signed claim stays signed, marked for a second
# look, until the weekly demote rule takes it); readings of a contested claim are counted and
# shown to the physician who settles it, never settle it; any physician of `clinicians` signs any
# claim, the one whose session wrote it included; the weekly demote action makes a signed claim
# contested (demoted) when at least CLAIM_DEMOTE_READERS rounds since its signature read it
# differently and the disagreeing readings outnumber the agreeing ones.
#
# Two sources (#796). That two claims state the same fact is a reader's judgement (`same_as` of its
# reading), kept on both claims as `same_fact`: [{"claim", "point", "round" and "date" of that
# reading, "counts"}]. The two corroborate each other when each has been confirmed by a reading that
# did not write it (corroborated or signed, no open dispute), their figures are the same
# (claim_figures_agree) and their documents are shown to be independent (claim_not_independent).
# What a claim may do is worked out from the two claims themselves each time (claim_uses): a claim
# that is not at hand corroborates nothing. `counts` is the bank's note of it for a reader, worked
# out again (claims_same_fact) whenever both are at hand; nothing is decided by it. A physician's
# edit of either claim ends the judgement, whatever day the edit is dated: the text it was made on
# is gone, so it is taken off both, and one that is left on one claim alone counts for nothing. It
# releases what waits for a second source, never a contested claim, and it is no reading of a
# dose, threshold or figure.
#
# The actions, each a dict with "type" (and "who": the round acting, or the physician signing):
# submit (claim), read (reading: a reading record, as in a readings file), corroborate (id;
# "date" optional), contradict (id, says; "date" optional), review (id, agree; "date" optional),
# dispute (id), new_edition (source: the source's title), demote (the weekly job; "date"
# optional), edit (id, fields: the new values of CLAIM_EDITABLE fields, a null fulltext_url
# removing it; at: when; sign: true signs the edited claim at once, `signed` the date of `at`) and
# comment (id, note, at), both a physician's of `clinicians` (issue #426). An edit keeps the
# claim's id and puts its earlier version on its `history`; the edited claim must pass the entry
# check; not signed, it reads as checked (withdrawn stays withdrawn), its earlier agreeing
# readings no longer corroborate it, and it loses `signed`. `claims_reduce` never raises on a
# refused action: the bank is returned unchanged but for the log.

CLAIM_PRIVATE = (
    "by",
    "corroborated_by",
    "readings",
    "dispute",
    "reread",
    "signed_at",
    "demoted",
)
CLAIMS_LIVE = ("corroborated", "signed")  # read again by a later round at least
CLAIM_DEMOTE_READERS = 3  # later rounds that read a signed claim differently, at least


def claim_record(claim, by=None):
    """A claim as the bank holds it: its fields, then the private ones, fresh. `by`: the round
    that wrote it (its `round` when not given)."""
    record = {"standing": "checked", **copy.deepcopy(claim)}
    record.update(
        by=by if by is not None else claim.get("round"),
        corroborated_by=[],
        readings=[],
        dispute=None,
        reread=False,
        signed_at=0,
        demoted=record["standing"] == "contested" and "signed" in record,
    )
    return record


def new_bank(records=()):
    return {"claims": [copy.deepcopy(r) for r in records], "log": [], "changed": [], "n": 0}


def bank_from_files(claims, readings=()):
    """The bank of claims as read from bank files, with the readings of readings files counted on
    them (in date order; a reading of no claim here, from the round that wrote its claim or a
    second from one round is left out). Standings stay as the files hold them: the nightly merge
    has applied the readings already. `signed_at` counts the readings dated on or before the
    claim's `signed` date."""
    records = [claim_record(c) for c in claims]
    index = {(claim_subtopic(str(r.get("point"))), r["id"]): r for r in records}
    for reading in sorted(readings, key=lambda x: str(x.get("date"))):
        r = index.get((claim_subtopic(str(reading.get("point"))), reading.get("claim")))
        who = reading.get("round")
        if r is None or (r["by"] is not None and who == r["by"]):
            continue
        if any(x["who"] == who for x in r["readings"]):
            continue
        r["readings"].append(_claim_reading_entry(who, reading))
        if reading.get("verdict") == "agree":
            r["corroborated_by"].append(who)
        if r.get("signed") and str(reading.get("date")) <= r["signed"]:
            r["signed_at"] = len(r["readings"])
    return {**new_bank(), "claims": records}  # each made fresh above: not copied again


def _claim_reading_entry(who, reading):
    entry = {"who": who, "verdict": reading.get("verdict")}
    if reading.get("verdict") == "disagree":
        entry["says"] = reading.get("says")
    if reading.get("date"):
        entry["date"] = reading["date"]
    if reading.get(CLAIM_READING_MARK):
        entry[CLAIM_READING_MARK] = reading[CLAIM_READING_MARK]
    return entry


def _bank_find(bank, cid):
    return next((c for c in bank["claims"] if c["id"] == cid), None)


def _bank_done(bank, changed, text):
    return {**bank, "changed": changed, "log": [{"kind": "done", "text": text}] + bank["log"]}


def _bank_refuse(bank, text):
    log = [{"kind": "refused", "text": "Refused: " + text}] + bank["log"]
    return {**bank, "changed": [], "log": log}


def _bank_put(bank, ids, **patch):
    """The bank with `patch` on claim `ids`, or on each of a list of them. A claim that is no longer
    signed or contested loses the date of its signature with that standing: the entry check takes
    `signed` on no other."""
    ids = {ids} if isinstance(ids, str) else set(ids)
    claims = []
    for c in bank["claims"]:
        if c["id"] in ids:
            c = {**c, **patch}
            if c["standing"] not in CLAIM_SIGNED_STANDINGS:
                c.pop("signed", None)
        claims.append(c)
    return {**bank, "claims": claims}


def _claim_title(claim):
    """A source's title as two claims, a new edition and the weekly lapse compare it: case,
    white space and punctuation folded, as a guideline tag is compared (evidence's `_tag_key`),
    so the bank's `ACC AHA ACS 2025` (the library's tag) is the checks' `ACC/AHA ACS 2025`."""
    source = claim.get("source")
    title = source.get("title") if isinstance(source, dict) else source
    return " ".join(re.sub(r"[^\w]+", " ", str(title or "").casefold()).split())


# Whether two documents are independent (#796) is decided on what is shown, never on what is not
# found: every step below that cannot compare says "not shown", and the two count as one source.

# letters that no accent folding takes to ASCII
CLAIM_LETTERS = str.maketrans(
    {
        **{"ø": "o", "đ": "d", "ð": "d", "ł": "l", "ı": "i", "ħ": "h", "ŋ": "n"},
        **{"Ø": "O", "Đ": "D", "Ð": "D", "Ł": "L", "Ħ": "H", "Ŋ": "N"},
        **{"æ": "ae", "œ": "oe", "þ": "th", "ß": "ss", "Æ": "AE", "Œ": "OE", "Þ": "TH"},
    }
)
CLAIM_NAME_BEFORE = re.compile(r"^(?:(?:dr|prof|professor|mr|mrs|ms|sir|dame)\b[.\s]*)+", re.I)
CLAIM_NAME_AFTER = re.compile(
    r"[\s,]+(?:jr|sr|junior|senior|ii|iii|iv|2nd|3rd|ph\.?\s?d|d\.?phil|m\.?sc|b\.?sc|dr\.?med)\.?\Z",
    re.I,
)
# degrees and places that may be taken for initials: what stands alone after a surname is then no
# known initial
CLAIM_NOT_INITIALS = frozenset(re.findall(r"\w+", "MD DO MA BA BS MS MB BM DM RN PA MPH MBA"))
CLAIM_NOT_PERSON = frozenset(re.findall(r"\w+", "UK US USA EU UN NHS WHO"))  # a body's, or a place
CLAIM_NAME_PARTICLES = frozenset(
    re.findall(
        r"\w+",
        "von van der den de del della di da dos das do du la le el al bin ibn ter ten zu af av y e",
    )
)
CLAIM_BODY_WORD = re.compile(  # a word of a body's name, folded: never taken for a surname
    r"^(?:cochrane|diseas|societ|associat|academ|colleg|committ|council|commission|organi[sz]|minist|institut"
    r"|agenc|foundation|federat|network|collaborat|consorti|universit|hospital|department|panel"
    r"|board|investigator|trialist|working|group|task|force|union|authorit|administrat|office"
    r"|leag|initiat|program|guideline|centre|center|national|international|european|american"
    r"|british|nordic|world|health|medic|gesellschaft|sociedad|writing|stud(?:y|ies)|trial|the\Z"
    r"|of\Z|and\Z|for\Z)"
)


def _claim_ascii(text):
    """`text` with its accents and special letters folded to ASCII, its case kept."""
    text = unicodedata.normalize("NFKD", text.translate(CLAIM_LETTERS))
    return "".join(c for c in text if not unicodedata.combining(c))


def _claim_surname(word):
    """A surname's word as it is compared: Muller, Mueller and Müller are one."""
    word = re.sub(r"^mac(?=[a-z]{3})", "mc", word.casefold()).replace("dj", "d")
    return re.sub(r"th", "t", re.sub(r"([aou])e", r"\1", word).replace("aa", "a"))


def _claim_person(name):
    """({the surname's words}, {the initials}) of an author written `Surname AB`; the initials are
    empty when what stands there may be a degree. None for a name in any other form (written in
    full, a body, letters that do not fold): it cannot be compared."""
    text = CLAIM_NAME_BEFORE.sub("", re.sub("['\u2018\u2019\u02bc`\u00b4]", "", name).strip())
    while CLAIM_NAME_AFTER.search(text):
        text = CLAIM_NAME_AFTER.sub("", text)
    text = re.sub("[\u2010-\u2015]", "-", _claim_ascii(text)).replace(".-", "-")
    if not re.match(r"^[A-Za-z .,-]+\Z", text):
        return None
    words, initials = re.sub(r"[.,]", " ", text).split(), []
    while words and re.match(r"^[A-Z]{1,3}(?:-[A-Z])*-?\Z", words[-1]):
        initials.insert(0, words.pop().replace("-", ""))
    parts = [w for word in words for w in word.split("-") if w]
    if (
        not initials
        or CLAIM_NOT_PERSON & set(initials)
        or not any(re.search("[a-z]", w) for w in parts)
    ):
        return None
    if any(CLAIM_BODY_WORD.match(w.casefold()) for w in parts):
        return None
    own = [w for w in parts if w.casefold() not in CLAIM_NAME_PARTICLES] or parts
    surname = {_claim_surname(w) for w in own if len(w) > 1} | {_claim_surname("".join(parts))}
    known = [x for x in initials if x not in CLAIM_NOT_INITIALS]
    return surname, set("".join(known)) if known else set()


def _claim_authors_apart(a, b):
    """Why two documents are not shown to have no author in common, or None."""
    mine, theirs = ([_claim_person(x) for x in c.get("authors") or []] for c in (a, b))
    if not mine or not theirs:
        return "authors not known"
    if None in mine or None in theirs:
        return "authors cannot be compared"
    for names, letters in mine:
        for others, initials in theirs:
            if names & others and (not letters or not initials or letters & initials):
                return "an author in common"
    return None


def _claim_cited(entries):
    """`rests_on` or `ids` as they are compared: [(doi, pmid or tag, the folded text)]. A DOI is
    kept by its letters and digits alone, whatever encoded it."""
    out = []
    for x in entries:
        if not CLAIM_CITED_RE.match(x):
            out.append(("tag", _claim_title({"source": x})))
        elif x.startswith("pmid:"):
            out.append(("pmid", x[5:]))
        else:
            out.append(("doi", _claim_doi(x[4:])))
    return out


def _claim_doi(text):
    for _ in range(3):  # an address may be encoded more than once
        text = unquote(text)
    text = unicodedata.normalize("NFKC", text).casefold()
    # an edition of one document: `.pub3` of a Cochrane review, `v2` of a preprint
    text = re.sub(r"(?<=[a-z0-9])(?:\.pub\d+|\.?v\d+)(?=\Z|[./?#])", "", text)
    return re.sub(r"[^a-z0-9]+", "", text)


def _claim_own_ids(claim):
    """What a claim's own document may be cited as: its ids, and a DOI or PubMed id in its
    addresses."""
    out = _claim_cited(claim.get("ids") or [])
    for url in (claim.get("url"), claim.get("fulltext_url")):
        url = unquote(str(url or ""))
        doi = re.search(r"\b10\.\d{4,9}/[^\s?#]+", url)
        pmid = re.search(r"pubmed\.ncbi\.nlm\.nih\.gov/(\d+)|ncbi\.nlm\.nih\.gov/pubmed/(\d+)", url)
        if doi:
            out.append(("doi", _claim_doi(doi.group(0))))
        if pmid:
            out.append(("pmid", (pmid.group(1) or pmid.group(2)).lstrip("0")))
    return out


def _claim_ids_meet(one, two):
    """Whether two lists of ids name one document. A DOI that only goes on where another ends (a
    version, a part, `/full`) is taken for the same."""
    return any(
        k == j and (x == y or (k == "doi" and (x.startswith(y) or y.startswith(x))))
        for k, x in one
        for j, y in two
    )


def _claim_addresses(claim):
    urls = [urlsplit(str(claim.get(k) or "")) for k in ("url", "fulltext_url")]
    return {
        (re.sub(r"^www\.", "", u.netloc.casefold()), u.path.rstrip("/").casefold(), u.query)
        for u in urls
        if u.netloc
    }


def claim_not_independent(a, b):
    """Why the documents of two claims count as one source (#796), or None when they are shown to be
    independent: both name their authors, what they rest on and an id of one kind (a DOI, or a
    PubMed id), and it is another document, with no author in common, neither resting on the other
    and nothing that both rest on. What is missing on either side, or cannot be compared (a body or
    a name in another form, a DOI against a PubMed id, a study or guideline named without an id),
    is not shown."""
    own = _claim_own_ids(a), _claim_own_ids(b)
    if (
        _claim_title(a) == _claim_title(b)
        or _claim_addresses(a) & _claim_addresses(b)
        or _claim_ids_meet(*own)
    ):
        return "the same document"
    why = _claim_authors_apart(a, b)
    if why:
        return why
    if "rests_on" not in a or "rests_on" not in b:
        return "what they rest on is not known"
    cited = _claim_cited(a["rests_on"]), _claim_cited(b["rests_on"])
    if any(
        _claim_ids_meet(x, ids + [("tag", _claim_title(c))])
        for x, ids, c in ((cited[0], own[1], b), (cited[1], own[0], a))
    ):
        return "one rests on the other"
    if _claim_ids_meet(*cited):
        return "a study or guideline in common"
    kinds = [{k for k, _ in x} for x in own]
    if not kinds[0] or not kinds[1]:
        return "the id of a document is not known"
    if not kinds[0] & kinds[1]:
        return "the ids of the documents cannot be compared"
    said = [{k for k, _ in x} for x in cited]
    if (
        said[0] - kinds[1]  # no document has a tag of its own, so one is never compared
        or said[1] - kinds[0]
        or (said[0] and said[1] and len(said[0] | said[1]) > 1)
    ):
        return "what they rest on cannot be compared"
    return None


def claim_no_second_source(a, b):
    """Why two claims that a reader judged to state the same fact do not corroborate each other,
    whatever their standing, or None."""
    if not claim_figures_agree(a, b):
        return "their figures differ"
    return claim_not_independent(a, b)


def _claim_judged_before_edit(entry, *claims):
    """Whether a claim was edited on or after the day of the judgement that `entry` holds."""
    return any(
        str(h.get("at"))[:10] >= entry["date"] for c in claims for h in c.get("history") or []
    )


def _claim_judged(entry, claim, other):
    """Whether the judgement `entry` of `claim` still holds: `other`, the claim it names, holds it
    too, and neither was edited since."""
    return any(e["claim"] == claim["id"] for e in other.get("same_fact") or []) and not (
        _claim_judged_before_edit(entry, claim, other)
    )


def _claim_lends(claim, other, round=None):
    """Whether `other` is a second source of `claim` now, once they are judged to state one fact."""
    return (
        other.get("standing") in CLAIMS_LIVE
        and not other.get("dispute")
        and not any(
            round and x.get("who") == round and x.get("verdict") == "disagree"
            for x in other.get("readings") or []
        )
        and claim_no_second_source(claim, other) is None
    )


def claims_same_fact(bank, only=None):
    """(the bank with `same_fact` worked out again, [ids of the claims it changed]): `counts` as the
    two claims stand now, and a judgement that no longer holds taken out. One whose other claim is
    not at hand is left as it is noted, unless this claim fell. `only`: the ids that changed (they
    and the claims they name are looked at); None: every claim."""
    index = {c["id"]: c for c in bank["claims"]}
    look = {
        c["id"] for c in bank["claims"] if c.get("same_fact") and (only is None or c["id"] in only)
    }
    look |= {e["claim"] for cid in look for e in index[cid]["same_fact"] if e["claim"] in index}
    changed = {}
    for cid in look:
        c, rows = index[cid], []
        live = c.get("standing") in CLAIMS_LIVE and not c.get("dispute")
        for e in c.get("same_fact") or []:
            x = index.get(e["claim"])
            if x is None:
                if not _claim_judged_before_edit(e, c):
                    rows.append({**e, "counts": e["counts"] and live})
            elif _claim_judged(e, c, x):
                rows.append({**e, "point": x["point"], "counts": live and _claim_lends(c, x)})
        if rows != (c.get("same_fact") or []):
            changed[cid] = rows
    return _claims_put_same_fact(bank, changed), [c for c in index if c in changed]


def _claims_put_same_fact(bank, rows):
    """The bank with `same_fact` as `rows` ({claim id: entries}) says; no entry, no field."""
    if not rows:
        return bank
    claims = []
    for c in bank["claims"]:
        if c["id"] in rows:
            c = {k: v for k, v in c.items() if k != "same_fact"}
            if rows[c["id"]]:
                c["same_fact"] = rows[c["id"]]
        claims.append(c)
    return {**bank, "claims": claims}


def _claims_unjudged(bank, cid):
    """(the bank, [ids of the other claims it changed]) once claim `cid` says something else: every
    judgement made on its text goes, from it and from the claims that name it."""
    rows = {cid: []}
    for c in bank["claims"]:
        if c["id"] != cid and any(e["claim"] == cid for e in c.get("same_fact") or []):
            rows[c["id"]] = [e for e in c["same_fact"] if e["claim"] != cid]
    return _claims_put_same_fact(bank, rows), [x for x in rows if x != cid]


def _claim_second_source(bank, claim, round=None):
    """Whether another claim at hand, from an independent source, corroborates `claim` now. The
    claim's own standing is the caller's to judge (a round's own reading may raise it). One that is
    not in `bank` counts for nothing: nobody can say here how it stands."""
    for e in claim.get("same_fact") or []:
        x = _bank_find(bank, e["claim"])
        if x is not None and _claim_judged(e, claim, x) and _claim_lends(claim, x, round):
            return True
    return False


def _claim_read_refusal(c, who):
    """Why a round's reading of claim `c` does not count, or None."""
    if c.get("by") is not None and c["by"] == who:
        return "the round that wrote a claim cannot corroborate it or read it differently."
    if any(x["who"] == who for x in c["readings"]):
        return "round %s has read %s already; a round's reading counts once." % (who, c["id"])
    if c["standing"] in ("withdrawn", "lapsed"):
        return "%s is %s; it needs a new claim from the current source." % (c["id"], c["standing"])
    return None


def _claims_read(bank, c, who, verdict, says=None, date=None):
    why = _claim_read_refusal(c, who)
    if why:
        return _bank_refuse(bank, why)
    reading = {"verdict": verdict, "says": says}
    if date:
        reading["date"] = date
    readings = c["readings"] + [_claim_reading_entry(who, reading)]
    if verdict == "agree":
        agreed = c["corroborated_by"] + [who]
        text = "%s fetched the source afresh and agrees with %s" % (who, c["id"])
        if c["standing"] == "contested":
            bank = _bank_put(bank, c["id"], readings=readings, corroborated_by=agreed)
            return _bank_done(
                bank,
                [c["id"]],
                text + ". It stays contested: the reading is counted and shown to the physician "
                "who settles it.",
            )
        standing = "corroborated" if c["standing"] == "checked" else c["standing"]
        bank = _bank_put(
            bank, c["id"], readings=readings, corroborated_by=agreed, standing=standing
        )
        return _bank_done(
            bank,
            [c["id"]],
            text + (": now corroborated." if standing != c["standing"] else " (%d)." % len(agreed)),
        )
    if c["standing"] == "signed":
        bank = _bank_put(bank, c["id"], readings=readings, reread=True)
        return _bank_done(
            bank,
            [c["id"]],
            "%s read the source differently from %s. A physician has signed it, so it stays "
            "in use, marked for a second look, until the weekly demote rule takes it."
            % (who, c["id"]),
        )
    bank = _bank_put(bank, c["id"], readings=readings, standing="contested")
    return _bank_done(
        bank,
        [c["id"]],
        "%s read the source differently from %s: contested. Nothing was overwritten; both "
        "readings are kept." % (who, c["id"]),
    )


def claim_demote_due(record):
    """Whether the weekly demote rule takes a signed claim: at least CLAIM_DEMOTE_READERS rounds
    read it differently since its latest signature, and the disagreeing readings since then
    outnumber the agreeing ones."""
    if record.get("standing") != "signed":
        return False
    since = record.get("readings", [])[record.get("signed_at") or 0 :]
    disagree = len({x["who"] for x in since if x.get("verdict") == "disagree"})
    agree = len({x["who"] for x in since if x.get("verdict") == "agree"})
    return disagree >= CLAIM_DEMOTE_READERS and disagree > agree


def _claims_edit(bank, c, who, action, clinicians, points):
    """A physician's edit of claim `c` (claims_reduce's `edit`)."""
    if who not in clinicians:
        return _bank_refuse(bank, "only a reviewing physician edits a claim.")
    if c["standing"] == "lapsed":
        return _bank_refuse(
            bank, "%s has lapsed with its source; write a claim from the new edition." % c["id"]
        )
    fields = action.get("fields")
    at = action.get("at")
    if not isinstance(fields, dict) or not fields or set(fields) - set(CLAIM_EDITABLE):
        return _bank_refuse(bank, "an edit changes only %s." % ", ".join(CLAIM_EDITABLE))
    if not claim_at_ok(at):
        return _bank_refuse(bank, "an edit is dated: at, the date or ISO time.")
    edited = {k: v for k, v in c.items() if k in CLAIM_FIELDS + CLAIM_OPTIONAL}
    for k, v in fields.items():
        if v is None and k == "fulltext_url":
            edited.pop(k, None)
        else:
            edited[k] = copy.deepcopy(v)
    sign = action.get("sign") is True
    edited.pop("signed", None)
    edited["standing"] = "signed" if sign else c["standing"]
    if sign:
        edited["signed"] = at[:10]
    elif c["standing"] != "withdrawn":
        edited["standing"] = "checked"
    if edited["url"] != c.get("url") or _claim_title(edited) != _claim_title(c):
        for k in ("endorsed", "authors", "ids", "rests_on"):  # said of the document it named before
            edited.pop(k, None)
    why = claim_problems(edited, points=points) + claim_url_shell_problems(fields)
    if why:
        return _bank_refuse(bank, "; ".join(why) + ". The claim is as it was.")
    before = {"at": at}
    before.update({k: copy.deepcopy(c[k]) for k in CLAIM_EDITABLE if k in c})
    record = {k: v for k, v in c.items() if k not in CLAIM_FIELDS + CLAIM_OPTIONAL}
    record.update(edited)
    record.update(
        history=list(c.get("history") or []) + [before],
        corroborated_by=[],
        reread=False,
        dispute=None if sign else c.get("dispute"),
        demoted=False,
        signed_at=len(c["readings"]),
    )
    claims = [record if x["id"] == c["id"] else x for x in bank["claims"]]
    bank, others = _claims_unjudged({**bank, "claims": claims}, c["id"])
    return _bank_done(
        {**bank, "alike": sorted(set(bank.get("alike") or []) | set(others))},
        [c["id"]] + others,
        "%s edited %s (%s)%s."
        % (
            who,
            c["id"],
            ", ".join(sorted(fields)),
            " and signed it" if sign else "; it reads as %s until signed" % edited["standing"],
        ),
    )


def claims_reduce(bank, action, clinicians=(), points=None):
    """The bank after one action (a new dict; `bank` is not changed). `clinicians`: the
    physicians who may sign; `points` as in `claim_problems`, for a submission. The claims that
    state the same fact as one it changed are worked out again (claims_same_fact): `changed` names
    those too, and `alike` all that were changed so since the bank was read, whose files a tool must
    write as well."""
    bank = _claims_step(bank, action, clinicians, points)
    if not bank["changed"]:
        return bank
    bank, more = claims_same_fact(bank, bank["changed"])
    if not more:
        return bank
    return {
        **bank,
        "changed": bank["changed"] + [x for x in more if x not in bank["changed"]],
        "alike": sorted(set(bank.get("alike") or []) | set(more)),
    }


def claims_judged(bank, reading):
    """The bank with the judgement of a counted reading that names another claim (`same_as`), kept on
    both. None is kept when the other claim is not at hand, lies elsewhere than the reading says, or
    is one that the reader's round wrote."""
    who, (other, point) = reading["round"], claim_same_as(reading["same_as"])
    c, x = _bank_find(bank, reading["claim"]), _bank_find(bank, other)
    if (
        x is None
        or who in (x.get("by"), x.get("round"))
        or claim_subtopic(x["point"]) != claim_subtopic(point)
    ):
        return bank
    entry = {"round": who, "date": reading["date"], "counts": False}
    rows = {
        one["id"]: [e for e in one.get("same_fact") or [] if e["claim"] != two["id"]]
        + [{"claim": two["id"], "point": two["point"], **entry}]
        for one, two in ((c, x), (x, c))
    }
    bank = _claims_put_same_fact(bank, rows)
    return {**bank, "alike": sorted(set(bank.get("alike") or []) | set(rows))}


def _claims_step(bank, action, clinicians, points):
    """claims_reduce, but for the claims of the same fact."""
    who = action.get("who")
    kind = action.get("type")
    if kind == "read":
        reading = action.get("reading") or {}
        why = claim_reading_problems(reading, points=points)
        if why:
            return _bank_refuse(bank, "; ".join(why) + ".")
        kind, who = (
            "corroborate" if reading["verdict"] == "agree" else "contradict",
            reading["round"],
        )
        if reading.get("same_as"):
            bank = _claims_step(
                bank,
                {"type": "read", "reading": {k: v for k, v in reading.items() if k != "same_as"}},
                clinicians,
                points,
            )
            return claims_judged(bank, reading) if bank["changed"] else bank
        action = {"id": reading["claim"], "says": reading.get("says"), "date": reading["date"]}
    c = _bank_find(bank, action["id"]) if action.get("id") else None
    if kind in ("corroborate", "contradict", "review", "dispute", "edit", "comment") and c is None:
        return _bank_refuse(bank, "no claim %s in the bank." % action.get("id"))

    if kind == "submit":
        claim = {"standing": "checked", **action["claim"]}
        claim.setdefault("id", "X%d" % (bank["n"] + 1))
        why = claim_problems(claim, points=points, submission=True)
        if why:
            return _bank_refuse(bank, "; ".join(why) + ". Nothing entered the bank.")
        if _bank_find(bank, claim["id"]):
            return _bank_refuse(bank, "%s is in the bank already." % claim["id"])
        bank = {**bank, "n": bank["n"] + 1, "claims": bank["claims"] + [claim_record(claim, who)]}
        return _bank_done(bank, [claim["id"]], "%s submitted %s: checked." % (who, claim["id"]))

    if kind == "corroborate":
        return _claims_read(bank, c, who, "agree", date=action.get("date"))

    if kind == "contradict":
        return _claims_read(bank, c, who, "disagree", action.get("says"), action.get("date"))

    if kind == "review":
        if who not in clinicians:
            return _bank_refuse(bank, "only a reviewing physician signs a claim.")
        if c["standing"] == "lapsed":
            return _bank_refuse(
                bank,
                "%s has lapsed with its source; review the claim from the new edition." % c["id"],
            )
        if action.get("agree"):
            patch = dict(
                standing="signed",
                reread=False,
                dispute=None,
                demoted=False,
                signed_at=len(c["readings"]),
            )
            if action.get("date"):
                patch["signed"] = action["date"]
            bank = _bank_put(bank, c["id"], **patch)
            return _bank_done(
                bank, [c["id"]], "%s read %s against its source and signed it." % (who, c["id"])
            )
        bank = _bank_put(bank, c["id"], standing="withdrawn", reread=False, demoted=False)
        return _bank_done(
            bank,
            [c["id"]],
            "%s read %s against its source and rejected it: withdrawn for everyone."
            % (who, c["id"]),
        )

    if kind == "edit":
        return _claims_edit(bank, c, who, action, clinicians, points)

    if kind == "comment":
        if who not in clinicians:
            return _bank_refuse(bank, "only a reviewing physician comments on a claim.")
        entry = {"at": action.get("at"), "note": action.get("note")}
        why = _claim_history_problems({"comments": [entry]}, False)
        if why:
            return _bank_refuse(bank, "; ".join(why) + ".")
        bank = _bank_put(bank, c["id"], comments=list(c.get("comments") or []) + [entry])
        return _bank_done(bank, [c["id"]], "%s commented on %s." % (who, c["id"]))

    if kind == "dispute":
        if c["standing"] in ("withdrawn", "lapsed"):
            return _bank_refuse(bank, "%s is not in use." % c["id"])
        if c["dispute"]:
            return _bank_refuse(bank, "%s already has an open dispute." % c["id"])
        bank = _bank_put(bank, c["id"], dispute={"who": who})
        return _bank_done(
            bank,
            [c["id"]],
            "A learner in %s's session disputed feedback that rests on %s. Open dispute: no key "
            "or card rests on it until it is settled." % (who, c["id"]),
        )

    if kind == "new_edition":
        title = _claim_title({"source": {"title": action["source"]}})
        hit = [
            x["id"]
            for x in bank["claims"]
            if _claim_title(x) == title
            and CLAIM_LAPSES.get(x.get("kind")) != "never"
            and x["standing"] != "withdrawn"
        ]
        if not hit:
            return _bank_done(
                bank,
                [],
                "A new edition of %s appeared. No claim depended on it." % action["source"],
            )
        bank = _bank_put(bank, hit, standing="lapsed")
        return _bank_done(
            bank,
            hit,
            "A new edition of %s appeared: %s lapsed. Trial results and mechanisms from it "
            "would have stayed." % (action["source"], ", ".join(hit)),
        )

    if kind == "demote":
        hit = [x["id"] for x in bank["claims"] if claim_demote_due(x)]
        bank = _bank_put(bank, hit, standing="contested", demoted=True, reread=False)
        if not hit:
            return _bank_done(bank, [], "The weekly demote rule took no signed claim.")
        return _bank_done(
            bank,
            hit,
            "The weekly demote rule took %s: later rounds read the source differently, more "
            "often than they agreed, since the signature. Demoted to contested and back on the "
            "signing page; until signed again it may do only what a corroborated claim may."
            % ", ".join(hit),
        )

    return _bank_refuse(bank, "no action %s." % kind)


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


_SUBJECTS = {}  # {path: labels}: the list is asked for once a file read


def load_subjects(path=SUBJECTS_FILE):
    """The labels a claim's `subjects` may hold, from subjects.txt: one a line ("#" at the start
    of a line starts a comment); None, which checks their form alone, when there is no such file."""
    if path not in _SUBJECTS:
        labels = None
        if os.path.isfile(path):
            with open(path, encoding="utf-8") as fh:
                lines = [line.strip() for line in fh]
            labels = frozenset(x for x in lines if x and not x.startswith("#"))
        _SUBJECTS[path] = labels
    return _SUBJECTS[path]


def cut_subjects(paths, commit, out=SUBJECTS_FILE):
    """Write subjects.txt, the labels alone, from the files of clinical-cme's subject list.
    ValueError for a file that is not one, or a label out of form."""
    labels = []
    for path in paths:
        with open(path, encoding="utf-8") as fh:
            doc = json.load(fh)
        if not isinstance(doc, dict) or not isinstance(doc.get("subjects"), dict):
            raise ValueError("%s is not a subject list" % path)
        labels.extend(doc["subjects"])
    bad = [x for x in labels if not claim_subject_ok(x)]
    if bad or len(set(labels)) != len(labels):
        raise ValueError("a label out of form or in two files: %r" % bad[:3])
    with open(out, "w", encoding="utf-8") as fh:
        fh.write(
            "# The labels of clinical-cme's subject list, one a line, which a claim's `subjects`\n"
            "# are held to. Cut from eliaseythorsson/clinical-cme at %s,\n"
            "# %s, by\n"
            "#   python3 check.py --cut-subjects <clinical-cme>/%s --commit <sha>\n"
            "# Refresh it the same way when the list changes. A label taken off the list makes\n"
            "# every claim that has it refused: change those claims in the same pull request.\n"
            % (commit, SUBJECTS_PATH, SUBJECTS_PATH)
        )
        fh.write("".join(x + "\n" for x in sorted(labels)))
    _SUBJECTS.pop(out, None)
    return labels


# ---------------------------------------------------------------- a standing and its readings
#
# The bank's own check (clinical-cme#687), not the engine's: a claim's standing agrees with the
# readings its sub-topic's readings file holds of it. By the rules above a reading that disagrees
# makes a checked or corroborated claim contested at once, and one that agrees makes a checked
# claim corroborated; so a readings file whose lines never went through `claims_reduce` (an
# audit's, put there by hand) shows as a checked claim with a reading. The readings that count
# are those `bank_from_files` counts (not from the round that wrote the claim, a round's first)
# and, for a claim a physician edited, only those dated after its latest edit: an edit makes the
# claim checked again and its earlier readings no longer bind it (a reading dated on the day of
# the edit may have come before it, so it does not count here either). A signed, contested,
# withdrawn or lapsed claim is not judged: a reading changes none of those standings.
# `tools/audit.py file` applies what this check finds.

CLAIM_STANDINGS_READ = ("checked", "corroborated")  # the standings a reading changes


def claim_counted_readings(claim, readings):
    """The readings among `readings` (a sub-topic's) that bind `claim`'s standing, in date order:
    of this claim, not from the round that wrote it, a round's first, and dated after the
    claim's latest edit when it has one."""
    edits = [str(h.get("at"))[:10] for h in claim.get("history") or [] if isinstance(h, dict)]
    since = max(edits) if edits else ""
    out, seen = [], set()
    mine = [r for r in readings if r.get("claim") == claim.get("id")]
    for r in sorted(mine, key=lambda x: str(x.get("date"))):
        who = r.get("round")
        if who in seen:
            continue
        if claim.get("round") is not None and who == claim.get("round"):
            continue
        seen.add(who)
        if str(r.get("date")) > since:
            out.append(r)
    return out


def claim_standing_due(claim, readings):
    """The standing `claim`'s readings make of it when its own does not agree with them, else
    None: `contested` for a checked or corroborated claim with a reading that disagrees,
    `corroborated` for a checked claim with one that agrees."""
    if claim.get("standing") not in CLAIM_STANDINGS_READ:
        return None
    verdicts = {r.get("verdict") for r in claim_counted_readings(claim, readings)}
    if "disagree" in verdicts:
        return "contested"
    if "agree" in verdicts and claim["standing"] == "checked":
        return "corroborated"
    return None


def readings_by_claim(readings):
    """{claim id: its readings, in their order}: a sub-topic may hold thousands of claims, and
    a claim's standing is judged by its own readings alone."""
    out = {}
    for r in readings:
        out.setdefault(r.get("claim"), []).append(r)
    return out


def standing_problems(claims, readings):
    """One line a claim of `claims` (a sub-topic's, in file order) whose standing does not agree
    with its readings: ids and standings only."""
    out, by_claim = [], readings_by_claim(readings)
    for c in claims:
        due = claim_standing_due(c, by_claim.get(c.get("id"), ()))
        if due:
            out.append(
                "claim %s is %s and its readings make it %s (apply them: tools/audit.py file)"
                % (c.get("id"), c.get("standing"), due)
            )
    return out


# ---------------------------------------------------------------- points left empty
#
# The passage pass (clinical-cme's passage_claims.py, issue #549) records here each decision point
# whose reader finished and wrote no claim of its own, so that its weekly `select` does not take
# the point again every week for nothing: one file per sub-topic beside its claims,
# empty/<DOMAIN>/<sub-topic>.jsonl, a point a line: {"point": "RHEUM-01b#2", "date": the day of
# the pass, "tries": how many passes left it empty, "sources": {each tag its decision names: the
# hash of the library's file read for it (16 hex), or null when the library had none}}. `select`
# leaves the point for eight weeks, or until a document of its sources changes (another hash).
# Ids, tags and hashes only: nothing of a guideline's wording.
EMPTY_FOLDER = "empty"
EMPTY_FIELDS = ("point", "date", "tries", "sources")
EMPTY_TAG_MAX = 200
EMPTY_SHA_RE = re.compile(r"^[0-9a-f]{16}\Z")  # `\Z`: `$` lets a final line end through
EMPTY_POINT_RE = re.compile(
    r"^([A-Z][A-Z0-9]*-[0-9]+[a-z]*)#([1-9][0-9]*)\Z"
)  # CLAIM_POINT_RE's, numbered


def utc_today():
    """Today's date in UTC, the day the weekly run writes into the record."""
    return datetime.datetime.now(datetime.timezone.utc).date()


def bank_empty_path(point):
    """The record's file of a point's sub-topic: empty/RHEUM/RHEUM-01b.jsonl for RHEUM-01b#2."""
    return EMPTY_FOLDER + bank_path(point)[len(BANK_FOLDER) :]


def empty_entry_problems(entry, points=None):
    """What is wrong with one entry of the record of points left empty, as a list of lines."""
    if not isinstance(entry, dict):
        return ["an entry is a JSON object"]
    if set(entry) != set(EMPTY_FIELDS):
        return ["fields: point, date, tries, sources, and nothing else"]
    out = []
    point = entry["point"]
    match = EMPTY_POINT_RE.match(point) if isinstance(point, str) else None
    if not match:
        out.append("point: one decision point of a sub-topic, such as RHEUM-01b#2")
    elif points is not None:
        sid, number = match.group(1), int(match.group(2))
        if sid not in points:
            out.append("point %s is not a sub-topic of the blueprint" % sid)
        elif isinstance(points, dict) and number > points[sid]:
            out.append(
                "point %s is not a decision point of the blueprint: %s has %d"
                % (point, sid, points[sid])
            )
    date = entry["date"]
    good = isinstance(date, str) and bool(CLAIM_DATE_RE.match(date))
    try:
        good = good and bool(datetime.datetime.strptime(date, "%Y-%m-%d"))
    except ValueError:
        good = False
    if not good:
        out.append("date: YYYY-MM-DD, the day of the pass")
    elif datetime.datetime.strptime(date, "%Y-%m-%d").date() > utc_today():
        # it would hold the point until eight weeks after that day, with nothing to stop it
        out.append("date: after today (UTC); the record holds the day of a pass that ran")
    tries = entry["tries"]
    if isinstance(tries, bool) or not isinstance(tries, int) or tries < 1:
        out.append("tries: a whole number, 1 or more")
    sources = entry["sources"]
    if not isinstance(sources, dict) or not sources:
        out.append("sources: the tags the decision names, each with its file's hash or null")
        return out
    for tag, sha in sources.items():
        if not _claim_string(tag):
            out.append("sources: a tag is text")
            continue
        if len(tag) > EMPTY_TAG_MAX:
            out.append("sources: a tag over %d characters" % EMPTY_TAG_MAX)
        out.extend(_claim_text_problems("sources: %s" % tag[:40], tag))
        if sha is not None and not (isinstance(sha, str) and EMPTY_SHA_RE.match(sha)):
            out.append("sources: the hash of %s's file is 16 hex digits, or null" % tag[:40])
    return out


def read_empty_file(text, points=None, point=None):
    """(entries, problems) of a file of the record; `point`: the file's sub-topic."""
    entries, problems, seen = [], [], set()
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except ValueError as e:
            problems.append("line %d: not JSON (%s)" % (n, e))
            continue
        found = empty_entry_problems(entry, points)
        mine = entry.get("point") if isinstance(entry, dict) else None
        if isinstance(mine, str) and point is not None and claim_subtopic(mine) != point:
            found.append("point %s in the file of %s" % (mine, point))
        if isinstance(mine, str):
            if mine in seen:
                found.append("point %s twice in one file" % mine)
            seen.add(mine)
        problems.extend("line %d: %s" % (n, p) for p in found)
        if not found:
            entries.append(entry)
    return entries, problems


def bank_file_point(path, root):
    """(folder, point, problem): the folder (claims, readings or empty) and sub-topic a bank
    file is for, by its place under claims/, readings/ or empty/."""
    rel = os.path.relpath(os.path.abspath(path), root).replace(os.sep, "/")
    parts = rel.split("/")
    folders = (BANK_FOLDER, BANK_READINGS_FOLDER, EMPTY_FOLDER)
    if len(parts) != 3 or parts[0] not in folders or not parts[2].endswith(".jsonl"):
        return (
            None,
            None,
            "a bank file is claims/<DOMAIN>/<sub-topic>.jsonl, readings/<DOMAIN>/<sub-topic>.jsonl"
            " or empty/<DOMAIN>/<sub-topic>.jsonl",
        )
    folder, point = parts[0], parts[2][: -len(".jsonl")]
    where = {
        BANK_FOLDER: bank_path,
        BANK_READINGS_FOLDER: bank_readings_path,
        EMPTY_FOLDER: bank_empty_path,
    }[folder](point)
    if where != rel:
        return folder, point, "the file of %s belongs at %s" % (point, where)
    return folder, point, None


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


def bank_claims(root, subtopic, points=None, cache=None):
    """{id: claim} of the bank file of a sub-topic under `root` (its claims that pass), or None
    when the bank has no file for it."""
    cache = {} if cache is None else cache
    if subtopic not in cache:
        path = os.path.join(root, *bank_path(subtopic).split("/"))
        try:
            with open(path, encoding="utf-8") as fh:
                found = read_bank_file(
                    fh.read(), points=points, point=subtopic, subjects=load_subjects()
                )[0]
            cache[subtopic] = {c["id"]: c for c in found}
        except (OSError, UnicodeDecodeError):
            cache[subtopic] = None
    return cache[subtopic]


def read_text(path, problems):
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except (OSError, UnicodeDecodeError) as e:
        problems.append("%s: cannot be read (%s)" % (path, e))
        return None


def bank_readings(root, subtopic, points=None):
    """The readings of the readings file of a sub-topic under `root` (those that pass), or []
    when the bank has no file for it."""
    path = os.path.join(root, *bank_readings_path(subtopic).split("/"))
    try:
        with open(path, encoding="utf-8") as fh:
            return read_readings_file(fh.read(), points=points, point=subtopic, own=True)[0]
    except (OSError, UnicodeDecodeError):
        return []


def check(paths, submission=False, points=None, root=HERE, readings=(), today=0, standings=True):
    """(problems, claims and readings counted) for bank files or, with `submission`, one
    submitter's submission: claim files `paths` and reading files `readings`; `today`: how many
    claims and readings the submitter submitted earlier today. `standings`: whether a bank
    file's claims are also held against their readings (`standing_problems`), once a sub-topic,
    whichever of its two files is checked; `tools/audit.py file` turns it off to see whether
    the bank is clean but for that."""
    points = load_points() if points is None else points
    problems, count, cache = [], 0, {}
    held = {}  # {claim id: (the real path, the path) of the claims file that holds it}
    if submission:
        texts = []
        for path in list(paths) + list(readings):
            text = read_text(path, problems)
            texts.append(text)
        if problems:
            return problems, 0
        size = sum(len(t.encode("utf-8")) for t in texts)
        lines = sum(1 for t in texts for line in t.splitlines() if line.strip())
        refused = bank_submission_problems(size, lines, today=today)
        if refused:
            return ["submission refused: %s" % p for p in refused], 0
        for path, text in zip(paths, texts):
            claims, found = read_bank_file(
                text, points=points, submission=True, subjects=load_subjects()
            )
            count += len(claims)
            problems.extend("%s:%s" % (path, p[len("line ") :]) for p in found)
        for path, text in zip(readings, texts[len(paths) :]):
            found_readings, found = read_readings_file(text, points=points)
            problems.extend("%s:%s" % (path, p[len("line ") :]) for p in found)
            for n, line in enumerate(text.splitlines(), 1):
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if r not in found_readings:
                    continue
                sub = claim_subtopic(r["point"])
                claims = bank_claims(root, sub, points, cache) or {}
                why = (
                    ["claim %s is not in the bank file of %s" % (r["claim"], sub)]
                    if r["claim"] not in claims
                    else claim_reading_problems(r, claim=claims[r["claim"]])
                )
                problems.extend("%s:%d: %s" % (path, n, w) for w in why)
                count += not why
        return problems, count
    judged = set()  # the sub-topics whose standings were held against their readings
    for path in bank_files(paths):
        folder, point, why = bank_file_point(path, root)
        if why:
            problems.append("%s: %s" % (path, why))
            continue
        if point not in points:
            problems.append("%s: %s is not a sub-topic of the blueprint" % (path, point))
            continue
        text = read_text(path, problems)
        if text is None:
            continue
        mine = theirs = None  # the sub-topic's claims and readings, for the standings
        if folder == BANK_FOLDER:
            found_items, found = read_bank_file(
                text, points=points, point=point, subjects=load_subjects()
            )
            mine = found_items
            if os.path.realpath(path) == os.path.realpath(
                os.path.join(root, *bank_path(point).split("/"))
            ):
                cache[point] = {c["id"]: c for c in found_items}  # its readings file asks for them
            theirs = bank_readings(root, point, points) if standings and point not in judged else ()
            # an id is one claim's in the whole bank: `claims_reduce` and the tools find and
            # patch a claim by its id alone (clinical-cme#689); a file is the file it is, not its
            # path's spelling, so one folder given twice holds no id twice
            real = os.path.realpath(path)
            for claim in found_items:
                if held.setdefault(claim["id"], (real, path))[0] != real:
                    problems.append(
                        "%s: id %s is also in %s: an id is one claim's in the whole bank"
                        % (path, claim["id"], held[claim["id"]][1])
                    )
        elif folder == EMPTY_FOLDER:
            found_items, found = read_empty_file(text, points=points, point=point)
        else:
            claims = bank_claims(root, point, points, cache)
            if claims is None:
                problems.append("%s: no claims file %s for its readings" % (path, bank_path(point)))
                continue
            found_items, found = read_readings_file(
                text, points=points, point=point, claims=claims, own=True
            )
            mine, theirs = list(claims.values()), found_items
        count += len(found_items)
        problems.extend("%s:%s" % (path, p[len("line ") :]) for p in found)
        if standings and mine is not None and point not in judged:
            judged.add(point)
            where = os.path.join(root, *bank_path(point).split("/"))
            problems.extend("%s: %s" % (where, p) for p in standing_problems(mine, theirs))
    return problems, count


SUCCESSORS_FILE = "successors.json"  # at the bank's root: the editions the owner confirmed


def successors_problems(root=HERE):
    """Why the bank's successors.json would be refused by `tools/audit.py lapse` ([] when it
    reads, or when the bank has none): the reader is tools/audit.py's own, never restated here
    (clinical-cme#691)."""
    path = os.path.join(root, SUCCESSORS_FILE)
    if not os.path.isfile(path):
        return []
    tools = os.path.join(HERE, "tools")
    if tools not in sys.path:
        sys.path.insert(0, tools)
    import audit  # tools/audit.py; here, not above: it imports this module

    try:
        audit.read_successors(path)
    except ValueError as e:
        return [str(e)]
    return []


def main(argv=None):
    parser = argparse.ArgumentParser(description="Check claims bank files or a submission.")
    parser.add_argument("paths", nargs="*", help="bank files or folders (default: the bank)")
    parser.add_argument("--submission", action="store_true", help="the files are a submission")
    parser.add_argument("--readings", nargs="+", default=[], help="a submission's reading files")
    parser.add_argument(
        "--submitted-today",
        type=int,
        default=0,
        metavar="N",
        help="claims and readings the submitter submitted earlier today",
    )
    parser.add_argument("--cut-points", metavar="BLUEPRINT", help="write decision_points.txt")
    parser.add_argument(
        "--cut-subjects", nargs="+", metavar="SUBJECTS", help="write subjects.txt from its files"
    )
    parser.add_argument("--commit", help="the clinical-cme commit the file cut is from")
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
    if args.cut_subjects:
        if not args.commit:
            parser.error("--cut-subjects needs --commit, the clinical-cme commit it is cut from")
        print("subjects.txt: %d labels" % len(cut_subjects(args.cut_subjects, args.commit)))
        return 0
    if args.readings and not args.submission:
        parser.error("--readings is part of a submission: give --submission")
    if args.submission and not (args.paths or args.readings):
        parser.error("--submission needs the submitted files")
    if args.submission:
        problems, count = check(
            args.paths, submission=True, readings=args.readings, today=args.submitted_today
        )
    else:
        default = [os.path.join(HERE, f) for f in (BANK_FOLDER, BANK_READINGS_FOLDER, EMPTY_FOLDER)]
        paths = args.paths or [p for p in default if os.path.isdir(p)]
        problems, count = check(paths)
        if not args.paths:
            problems.extend(successors_problems())
    for line in problems:
        print(line)
    print("%d claims, readings and points left empty read; %d problems" % (count, len(problems)))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
