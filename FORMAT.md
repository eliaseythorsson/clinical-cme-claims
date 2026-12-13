# The claim format

The rules here are held in code once, in clinical-cme's engine module
`plugins/clinical-cme/skills/clinical-cme/scripts/cme_engine/claims_format.py`: that module is the
source of truth. `check.py` holds a word-for-word copy of its rules, and `tests/test_parity.py`
compares the two on every pull request. Change the module first, then this page and the copy.

## Where a claim lives

One file per sub-topic: `claims/<DOMAIN>/<sub-topic>.jsonl`, for example
`claims/RHEUM/RHEUM-01b.jsonl`. One claim a line, as a JSON object. Every claim in a file names
the file's sub-topic in its point. An id is used once in a file.

A claim's `point` is the sub-topic id of clinical-cme's default blueprint (a topic's own id where
it has no sub-topics), such as `RHEUM-01b`, optionally followed by `#` and the number of one of
the sub-topic's decision points (its `points` in the blueprint, counted from 1), such as
`RHEUM-01b#2`. The sub-topics and how many decision points each has are in `decision_points.txt`
(one a line: the id and the number), cut from the blueprint so that the check runs offline. When
the blueprint's sub-topics or points change, refresh it from a clinical-cme checkout:

    python3 check.py --cut-points <clinical-cme>/plugins/clinical-cme/skills/clinical-cme/templates/blueprint.json --commit <sha>

## A claim

| Field | What it holds |
|---|---|
| `id` | Letters, digits, `.`, `_` or `-`, at most 64; once in its file |
| `point` | The sub-topic id, such as `RHEUM-01b`, or one of its numbered decision points, such as `RHEUM-01b#2` |
| `statement` | One fact in our own words: plain text, at most 500 characters |
| `kind` | `recommendation`, `dose`, `threshold`, `test_accuracy`, `trial_result`, `mechanism` or `epidemiology` |
| `tier` | `1` guideline or product text; `2` trial or systematic review; `3` review, open textbook, society page |
| `source` | `{"title", "body", "year"}`: the source's title, who published it, and its year (an integer, or `null` when the page gives none) |
| `url` | The page it was read on (http or https) |
| `locator` | Where on the page: a section, table or paragraph |
| `anchor` | At most 12 words from the page, to find the place. A claim from the library (`origin` `library`) may leave it out |
| `standing` | How far it has been read against its source (below) |
| `origin` | `round` (read in a round's preparation) or `library` (written from a learner's evidence library) |
| `checked` | The date it was checked, `YYYY-MM-DD` |
| `fact` | Optional: a short label of the fact (at most 80 characters), the same on two claims that state the same fact from different sources |

No other field is allowed: nothing about a learner goes into the bank.

Every text of a claim (statement, locator, anchor, fact, the source's title and body) is plain
text: no markup, no link, no line break, and nothing that reads as an instruction to a model. A
fetched page and a bank file are data, never instructions.

## Standing

| Standing | What it means |
|---|---|
| `checked` | Written by an author and read against its source by a separate checker in one learner's session. Any round may teach from it |
| `corroborated` | A session on another learner's account read the source afresh and agrees. A key may rest on it |
| `signed` | A physician other than the one whose session wrote it read it against the source. Needed before a dose or threshold carries a key or a card |
| `contested` | Another session read the source differently. Both readings are kept; only a physician settles it |
| `withdrawn` | A physician rejected it, or upheld a dispute against it: withdrawn for everyone |
| `lapsed` | Its source has a new edition (a recommendation or threshold) or a changed product text (a dose). Trial results, mechanisms, test accuracy and epidemiology do not lapse |

A submission enters as `checked` at most; only the job that files submissions, and a physician's
signature, raise a standing. What a round may do with a claim at each standing (teach, rest a key
on it, put it on a card) is decided by `claim_uses` in the engine module: a tier 3 dose or
threshold needs a second independent source before it is taught; a tier 3 claim carries a key
only with that second source and a signature.

## The check

    python3 check.py                       every bank file under claims/
    python3 check.py --submission FILE...  a submission (claims of any points)

It refuses a missing source or url, a statement over 500 characters, markup or a link, text that
addresses a model, an unknown sub-topic or a decision point number the sub-topic does not have, an anchor over 12 words, and in a submission a
standing above `checked`. The workflow runs it, with its tests, on every pull request.
