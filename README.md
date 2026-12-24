# clinical-cme-claims

The public claims bank of [clinical-cme](https://github.com/eliaseythorsson/clinical-cme): facts
in our own words, each read on a named page and written for one decision point of the blueprint,
which every learner's rounds read from and add to (ADRs 0032 and 0033 in clinical-cme).

- `claims/<DOMAIN>/<sub-topic>.jsonl`: the claims, one file per sub-topic, one claim a line,
  each naming its decision point (`RHEUM-01b`, or `RHEUM-01b#2` for the sub-topic's second)
- `readings/<DOMAIN>/<sub-topic>.jsonl`: later rounds' readings of those claims against their
  sources (agree or disagree), beside the claims (ADR 0033 in clinical-cme)
- `FORMAT.md`: the claim and reading formats, the standings and a submission's guards
- `check.py`: the check every bank file and every submission passes (Python 3.8+, standard
  library only); `python3 check.py`
- `decision_points.txt`: the sub-topics the check knows, each with its number of decision
  points, cut from clinical-cme's default blueprint
- `subjects.txt`: the labels a claim's `subjects` may hold, cut from clinical-cme's subject list
- `tools/build_bundle.py`: every claim and reading in one compressed file, which the workflow
  `bundle` publishes to the branch `bundle` each time `main` changes and a round fetches to
  search the whole bank (clinical-cme#801; FORMAT.md, "The bundle")
- `tools/`: the owner's nightly merge of the claims inbox (`merge_inbox.py`) and weekly demote
  (`demote.py`), with the scheduled tasks' prompts (`nightly_prompt.md`, `weekly_prompt.md`)
- `tools/quarantine.py` and `quarantine/`: a bank line the check refuses is set aside, word for
  word, so that the merge goes on; at most five at once, and only when the rest then checks
  clean (FORMAT.md, "Lines set aside"). Nothing under `quarantine/` is read by the check or a
  round
- `tools/audit.py`: the weekly audit (clinical-cme#457): `sample` draws 50 claims for a reader to
  check against their source, stratified by kind, leaving out those read in the last 8 weeks
  (doses and thresholds get more of it until enough of them are read);
  `rates` reports how often a later reader disagreed, by kind of claim (clinical-cme#756);
  `file` files the readings that come back through the format's own transition, which raises
  or contests the standings (clinical-cme#687);
  `lapse` lapses the recommendation and threshold claims of a guideline with a new edition: one
  the owner confirmed (`successors.json`) or one the central guideline checks found superseded in
  every set's edition answer, a region's own guideline left out (`--checks`; FORMAT.md, "The
  weekly audit")
- `empty/<DOMAIN>/<sub-topic>.jsonl`: the decision points a passage pass left with no claim of
  their own, with the hashes of their sources' files, so that the next passes leave them until
  a document changes or eight weeks pass (clinical-cme#549; FORMAT.md, "Points left empty")
- `candidates/` and `tools/candidates.py`: what a round's close sends that waits for the weekly
  task to read it (clinical-cme#713, #719): the examiner's live findings (`exm-` ids), filed as
  claims once a reader has checked each against its page, and the claims a learner's dispute put
  in doubt, read again first (FORMAT.md, "Candidates")
- `successors.json`: the newer editions the owner has confirmed, old tag and new tag, added only
  in a session with him (clinical-cme#517)
- `tools/build_queue.py`: the signing page's queue, the 400 most useful of the claims waiting for a
  physician (contested, then a round's own, then most used, then a fair spread) and how many wait in all
  (clinical-cme#427); `python3 tools/build_queue.py --out queue.json`
- `tools/comment_review_prompt.md`: the owner's private review of his comments on the signing
  page, which drafts suggested edits there for him to accept or reject (clinical-cme#436); it
  never writes to the bank; it reads guideline text from the private `cme-library` and runs as a step of the weekly claims task (clinical-cme#459). `tools/suggest_check.py` checks a drafted edit with `check.py`'s rules
  and the eight-word test against the source and the comment
- `tools/bank_push.py`: the checks a session runs before it pushes, for a private bank, where
  GitHub runs none (clinical-cme#835; FORMAT.md, "Checked in the session"); `private_bank/`: what
  a private bank has in place of this repository's own files
- `tools/copy_bank.py`: copies the whole bank into its owner's private one, again as often as
  needed, and compares the two (clinical-cme#836; FORMAT.md, "The copy into a private bank")
- `tools/signatures_prompt.md`: the owner's signatures into a private bank, a step of the weekly
  task there (clinical-cme#843); this public bank keeps `nightly_prompt.md`
- `tests/`: the check's and the tools' tests, `python3 -m unittest discover -s tests`; the
  workflow also runs ruff 0.16.9 (`ruff format . && ruff check .`, settings in `pyproject.toml`)

No session writes the bank: sessions submit, and a job checks each submission and files it.
Nothing here holds a source's wording beyond a claim's anchor, or anything about a learner.

Licences: claims and text CC BY-NC 4.0, code MIT (`LICENSE.md`). Not medical advice.
