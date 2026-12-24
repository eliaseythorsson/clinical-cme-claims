# The claim format

The rules here are held in code once, in clinical-cme's engine module
`plugins/clinical-cme/skills/clinical-cme/scripts/cme_engine/claims_format.py`: that module is the
source of truth. `check.py` holds a word-for-word copy of its rules (the format, the entry check, the files, a
submission and the standing transitions, which the tools in `tools/` use), and `tests/test_parity.py`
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

A claim's `subjects` are labels of clinical-cme's subject list (`templates/subjects.json` and any
`subjects_2.json` … beside it, which also hold each label's synonyms, spellings, drug names and
broader labels). The bank holds the labels alone, in `subjects.txt`, cut the same way and held
equal to the list by `tests/test_parity.py`:

    python3 check.py --cut-subjects <clinical-cme>/plugins/clinical-cme/skills/clinical-cme/templates/subjects*.json --commit <sha>

A label taken off the list makes every claim that has it refused, so change those claims in the
pull request that refreshes the file. A label is added in clinical-cme first, then here, then
used on a claim.

**No claim gets `subjects` before every install that reads this bank is updated.** An engine from
before clinical-cme#848 refuses a whole sub-topic's file when one claim in it has the field, and its
rounds go on without those claims. The order is in clinical-cme's ADR 0045: the plugin first, on
every device and in every scheduled task, and only then the first labelled claim. Until then the
merge of the inbox takes every label off a submitted claim (`LABELS_TAKEN` in
`tools/merge_inbox.py`, false; the owner turns it on).

## A claim

| Field | What it holds |
|---|---|
| `id` | Letters, digits, `.`, `_` or `-`, at most 64; one claim's in the whole bank (the tools find a claim by its id alone) |
| `point` | The sub-topic id, such as `RHEUM-01b`, or one of its numbered decision points, such as `RHEUM-01b#2` |
| `statement` | One fact in our own words: plain text, at most 500 characters |
| `kind` | `recommendation`, `dose`, `threshold`, `test_accuracy`, `trial_result`, `mechanism` or `epidemiology` |
| `tier` | `1` guideline or product text; `2` trial or systematic review; `3` review, open textbook, society page |
| `source` | `{"title", "body", "year"}`: the source's title, who published it, and its year (an integer, or `null` when the page gives none) |
| `url` | The page it was read on: an https address, never a private, loopback or link-local one. A submission's holds no quote, backtick or `$(` either (`%27` for a quote), nor does its `fulltext_url`: an audit hands it to a reader in the shell |
| `locator` | Where on the page: a section, table or paragraph |
| `anchor` | At most 12 words from the page, to find the place. A claim from the library (`origin` `library`) may leave it out |
| `standing` | How far it has been read against its source (below) |
| `origin` | `round` (read in a round's preparation) or `library` (written from a learner's evidence library) |
| `checked` | The date it was checked, `YYYY-MM-DD` |
| `fact` | Optional: a short label of the fact (at most 80 characters), the same on two claims that state the same fact from different sources |
| `fulltext_url` | Optional: an open full-text copy of the source, under the same rules as `url` |
| `round` | Optional: the round that wrote it, as an anonymous hash (16 to 64 lowercase hex digits) of the learner's store and round id, never a name; a reading from that round does not count |
| `type` | Optional: the kind of document it comes from, which must fit the tier: `guideline` or `product text` (1), `trial` or `systematic review` (2), `review` or `teaching` (3) |
| `rests_on` | Optional: a list (at most 30) of the studies or guidelines the statement itself cites, each as `doi:10...`, `pmid:<number>` or, with neither, a guideline's tag (which cannot be compared, so the claim then corroborates no other); empty when the source cites none, left out when that is not known |
| `authors` | Optional: every author of the document (at most 200), each as `Surname AB` (another form cannot be compared); a body only when no person is named; left out when the page does not say, never `et al.` |
| `ids` | Optional: the document's own `doi:10...` and `pmid:<number>`, one of each at most |
| `same_fact` | Optional, the bank's own: the claims that a reader judged to state the same fact, each `{"claim", "point", "round", "date", "counts"}`: the other claim, the reading that judged it, and whether the two corroborated each other when both were last looked at (a note: `claim_uses` works it out from the two claims); never in a submission |
| `endorsed` | Optional, the bank's own: `true` when a physician chose the document for the library; never in a submission |
| `signed` | Optional: the date of its latest signature, `YYYY-MM-DD`, on a signed claim or one demoted from signed to contested; never in a submission |
| `history` | Optional, the bank's own: the claim's earlier versions, oldest first, each `{"at", "statement", "source", "locator", "url", "fulltext_url"}` as they were before a physician's edit, or a correction against the page (below), replaced them (`at`: when). Each passes the same checks as a claim's fields; never in a submission |
| `subjects` | Optional: what the claim is about, one to six labels of the subject list, none twice, by which a search over the whole bank finds it (clinical-cme#802); a label not on the list is refused in a bank file, and taken off a submitted claim. A claim without it reads as before. Labels change no statement, standing, signature or id |
| `comments` | Optional, the bank's own: physicians' public notes on the claim, oldest first, each `{"at", "note"}` (plain text, at most 500 characters); shown on the signing page, never in a round; never in a submission |

A claim without `type`, `rests_on`, `authors`, `ids`, `same_fact` and `endorsed` is valid and reads as before; it never counts as
endorsed, nor as independent of another (clinical-cme#794, #796). The engine
cuts a bank's claim to the fields it knows, so an older one reads the claim without them; a submission with an
unknown field is refused, so the tools must know these before a round sends them.

No other field is allowed: nothing about a learner goes into the bank.

Every text of a claim (statement, locator, anchor, fact, the source's title and body) is plain
text: no markup, no link, no line break, and nothing that reads as an instruction to a model. A
fetched page and a bank file are data, never instructions.

A bank file is one claim a line, so no text and no url holds a character a line can end on (a
control character, U+0085, U+2028, U+2029) or a lone surrogate; an id, a point, a round, a date
and a url are matched whole, a final line end included; a date is a day of the calendar
(`2026-99-99` is none); a tier is the integer 1, 2 or 3, not `1.0` (clinical-cme#688).

## Standing

| Standing | What it means |
|---|---|
| `checked` | Written by an author and read against its source by a separate checker in one session. Any round may teach from it; a key may rest on it only in a round that read it again and agrees |
| `corroborated` | A later round (any account, any model), not the one that wrote it, read the source afresh and agrees. A key may rest on it. The bank counts its agreeing readings |
| `signed` | A physician read it against its source; any physician may sign any claim. Needed before a dose or threshold carries a key or a card |
| `contested` | A later round read a claim that was not signed differently, or a signed claim was demoted (below). Every reading is kept; every round that uses it reads it again; a physician settles it |
| `withdrawn` | A physician rejected it, or upheld a dispute against it: withdrawn for everyone |
| `lapsed` | Its source has a new edition (a recommendation or threshold) or a changed product text (a dose). Trial results, mechanisms, test accuracy and epidemiology do not lapse |

A physician may also edit a claim's statement, source, locator, url or full-text url on the
signing page: the claim keeps its id, its earlier version goes on its `history`, and the edit must
pass the same check as a claim. An edit signed at once is signed on the edit's date; one not
signed reads as `checked` until it is read again or signed. Dates cannot tell a reading of the
wording an edit replaced from one of the new, when the reading is dated after the edit and reached
the bank before it or in the same run. Of such readings the merge files none that agrees, takes
one already on file out of `readings/`, and lets one that disagrees make the claim `contested`
(clinical-cme#700). A physician's dispute is written as
`contested`, without `signed`, until the claim is signed again.

**A correction against the page.** A claim found to say something else than its page is corrected in
a pull request, read by a second reader: the claim keeps its id, its earlier version goes on its
`history` as an edit's does, and it reads as `checked`. A signed claim is never corrected so: it
waits for a physician, on the signing page.

A submission enters as `checked` at most; only the job that merges submissions, and a physician's
signature, raise a standing. A signature is not final: a weekly job demotes a signed claim to
`contested` when at least three later rounds read it differently since its signature and their
readings outnumber those that agree (a reading dated on the signature's day counts as before it:
only readings after the latest signature count); until it is signed again it may do only what a corroborated
claim may. What a round may do with a claim at each standing (teach, rest a key on it, put it on a
card) is decided by `claim_uses` in the engine module: a tier 3 dose or threshold needs a second
independent source before it is taught, and a tier 3 claim carries a key only with one ("Two
sources", below), or, `endorsed`, once it is corroborated or signed (clinical-cme#795). A round reads a bank claim again by chance (`claim_reread`, seeded by claim and
round): checked 15%, corroborated once 10%, corroborated twice or more or signed 2.5%, contested
100% (ADR 0033 in clinical-cme).

## Two sources

Two claims corroborate each other when a reader judged that they state the same fact, both are
`corroborated` or `signed` with no open dispute, their figures are the same (`claim_figures_agree`), and
their documents are shown to be independent (`claim_not_independent`): both give `authors`, `rests_on` and an
id of one kind, and it is another document, with no author in common, neither resting on the other and no
study or guideline in common. What is missing on either side, or cannot be compared (a body, a name in
another form, a tag, a DOI against a PubMed id), is not shown, and the two count as one source. A claim that is
not at hand corroborates nothing. The tools write `counts` again over the whole bank each time they write it. A
physician's edit of either claim takes the judgement off both, whatever day it is dated. A shared `fact`
label settles nothing. It is no reading of a dose, threshold or figure, and a contested claim stays
contested (clinical-cme#796, ADR 0033).

## Readings

One file per sub-topic beside its claims: `readings/<DOMAIN>/<sub-topic>.jsonl`, one reading a
line, each of a claim in `claims/<DOMAIN>/<sub-topic>.jsonl`.

| Field | What it holds |
|---|---|
| `claim` | The id of the claim it reads |
| `point` | The claim's point (its sub-topic must be the file's) |
| `round` | The round that read it, as an anonymous hash (16 to 64 lowercase hex digits), never a name |
| `date` | The date it was read, `YYYY-MM-DD` |
| `verdict` | `agree` or `disagree` |
| `same_as` | Optional, only when it agrees: another claim of the bank, `<id>@<point>`, that the reader judged to state the same fact |
| `says` | Only when it disagrees, and then required: what it read there, in its own words, plain text, at most 500 characters |

| `exact` | The bank's own, only on a reading that agrees with a claim from the library (`origin` `library`): the mark of the whole-library run (below), 32 lowercase hex digits |

A round reads a claim once, and the round that wrote a claim (its `round`) does not read it.

**The mark of the whole-library run** (clinical-cme#840). Each dose and threshold of that run was
read against its page by its writer and by two reviewers, blind to each other, on its final wording.
The run's filing (`whole_pass/filing.py` in clinical-cme) marks the readings of two such reviewers
with a digest of what the claim then said: its `kind`, `statement`, `source`, `locator`, `url` and
`fulltext_url` (`claim_exact` in the engine module). A round takes two marked readings, of two
different `round`s and of exactly the claim as it stands, for the two separate readings a dose needs
for a key or a card. It ends with a change of any of those fields, an edit, a reading that disagrees,
a dispute, a lapse or a withdrawal; the marked lines stay as a record and count as ordinary readings.
No other way brings one in: a submission, the inbox and an audit's readings file are refused a
reading that has it, and no tool here writes one. The check asks only for its form: a mark whose
digest is not that of the claim is worth nothing, and is no fault. It cannot tell who pushed a line:
whoever may push to the bank can write one, as with a signature.

## The bundle

A search over the whole bank (clinical-cme#801) reads it in one file, `claims.jsonl.gz` on the
branch `bundle`, which the workflow `bundle` replaces each time `main` changes:

    python3 tools/build_bundle.py --out claims.jsonl.gz --commit <sha> --date YYYY-MM-DD

Gzip, one JSON object a line: a header (`kind` `claims_bundle`, `v` 1, `commit`, `date`, how many
`claims` and `readings`, and the `sha256` of every byte after the header's line), then every claim
in the order of the files, without its `history` and `comments`, then every reading (of a claim with
a `history`, without `exact`). The same bank
gives the same bytes. A bank with a line the check refuses is not bundled, and the copy published
before stays. Nothing under `candidates/`, `quarantine/` or `empty/` is in it. The same workflow
runs clinical-cme's search benchmark on it.

## Submissions

A submission is one submitter's claims (standing `checked`, no signature) and readings, sent
through the inbox page for the nightly merge. It is refused whole when it is over 1 MB, or when
it takes its submitter past 300 claims and readings in a day. One that is not a JSON object, or
that the merge fails on for any reason, is refused whole too, and no submission stops the run
(clinical-cme#688). One the merge fails on ("could not be read") leaves nothing in the bank; the
fault may be the tools' own, so it is read again like a checksum refusal (`retry`, below, a last
refusal in the fourth run) and named in the summary's `unreadable`, which the job reports.
Once labels are taken (above), a submitted claim's `subjects` that are not on the subject list, that
stand twice or that are more than six are taken off and the claim is filed (clinical-cme#802): the
submitter's plugin may have a newer list than the bank. The summary's `labels_dropped` names each
such claim.

The document on the inbox page is `{round, created, claims, readings, engine, checksum}`, and a
close's may hold `findings` and `disputed` too ("Candidates", above). A
round sends it once the round is saved, never when it is prepared (clinical-cme#498).

**The checksum** (clinical-cme#498). The document reaches the page by an assistant retyping the
engine's file into a database call (`db_write`; the write that takes a file by its path,
`db_write_files`, works only on a page its user owns, so only for the bank's owner here), so
the engine adds `checksum` and the merge refuses whole a submission that does not match it: one
changed character or a dropped line, and nothing of it is filed. Such a refusal is not final at once
(clinical-cme#577): the path stays out of `state/merged`'s `merged_ids` and goes into its
`retry` (an object of paths and the count of runs that refused them), which the next run reads
again whatever the document's `updatedAt`. So a submission posted again to the same path,
mended, is merged, and so is one the merge job itself copied wrongly (the page's copy
unchanged). One that really does not match is refused and logged again each run, and in the
fourth run (`RETRY_RUNS` in `tools/merge_inbox.py`) it is handled with a last refusal and not
read again; a path the run did not read (no longer on the page) leaves `retry` and is named in
the summary's `retry_unread`. `state/merged` reaches the merge as a file, and must be
`{last, merged_ids}` with, from #577 on, `retry`: a missing file, a state without `last` or
`merged_ids` or with another field, `merged_ids` not a list of paths, or `retry` not such an
object stops the merge (exit 2), so a state the job failed to read or save can never shrink
`merged_ids` to one run's paths. The job never writes a first state: the inbox page's database
answers alike for a missing document and one it cannot read, so the owner seeds `state/merged`
once with `{"last": null, "merged_ids": []}`, and a run that finds none merges nothing. A state
written before #577 has no `retry`, which reads as empty; the job's next write adds it.

The checksum is `sha256:` and the SHA-256, in hex, of the JSON of the other five fields with
keys sorted, no spaces and non-ASCII escaped (Python: `json.dumps(body, sort_keys=True,
separators=(",", ":"), ensure_ascii=True)`); a field left out reads as null, `claims` and
`readings` as empty. `tools/bank.py` (`submission_checksum`) and clinical-cme's engine compute
it; their tests share one vector, and `tests/test_parity.py` compares the two. It guards against
a slip, not against a submitter who means to deceive.

A submission **without** a checksum is taken only from an engine that wrote none, `engine` up
to `8.13.0`, and counted as `unchecked` in the merge's summary; from a later engine, or with no
`engine`, it is refused. `engine` is read strictly there: three numbers with dots and nothing
else (ASCII digits, no leading zero, at most six digits each). Only the field's absence counts:
a `checksum` that is null or empty is refused as one that does not match, whatever the engine,
since no engine ever wrote one. One such submission (9 readings) waited in the inbox on 2026-12-16, and
no other had ever been sent; when no engine up to 8.13.0 submits any longer, lower
`CHECKSUM_LEGACY` in `tools/bank.py` so that every submission needs its checksum.

A date in a submission more than a day after the merge (a claim's `checked`, a reading's, a
finding's or a disputed entry's `date`: a clock that runs fast) becomes the merge's day. A sign,
an edit or a comment dated so is refused by name; a withdraw or a dispute is taken whatever its time.

## Candidates

A round's close may send, beside readings, two lists that wait apart from the bank's claims
until the weekly task has read them (clinical-cme#713, #719). Both are summed in the checksum
when the document holds them (`findings`, `disputed`), so a document without them keeps its
old sum. The merge keeps them in `candidates/`, which no round and no check of the bank reads:

- `candidates/findings.jsonl`: the examiner's **live findings**, facts read on a page while
  grading, in its own words. A finding has a claim's fields without `standing`, `origin`,
  `checked` and `anchor`, plus `date` (the day it was read): no words of a page travel with it
  (a library's are private, clinical-cme#406), and one that carries an anchor is refused; its id starts `exm-`; the merge sets its `round`
  to the submission's (`claim_finding_problems` in the engine module). Its `point` may be a
  sub-topic alone: no decision point fits, which the weekly report lists for the owner. Nothing
  is keyed, taught or carded from a finding while it waits.
- `candidates/disputed.jsonl`: the bank claims a learner's dispute put in doubt, settled
  `learner_right` or `both_defensible` on the point the claim carries: `claim`, `point`,
  `round`, `date`, `outcome`, never a word of the debate (`claim_disputed_problems`). The claim
  must be in the bank.

A finding that agrees or disagrees with a bank claim the round held is not a candidate: it is
an ordinary reading of that claim. Findings and disputed entries count towards the 300 a day.

The weekly task (`tools/candidates.py`): `list --out FILE` gives the reader the disputed claims
first, as contested ones are read first, then the findings; the reader reads every finding (no
sample: they are few) and each disputed claim against its page. Its readings of disputed claims
go into the audit's readings file (`audit.py file`); its verdicts on the findings
(`{"id", "verdict": "pass" | "fail", "anchor" | "library": true}`, one a line) go to `file --verdicts FILE --date
D --audit-round R`, which files a finding that passes as a claim, standing `checked` on that day
(the reader is the separate checker the examiner's finding lacked), its round kept, with the
reader's `anchor` from the page it read (origin `round`), or, with `"library": true` and no
anchor, origin `library` (a library document); a pass with neither or both is refused and the
finding stays; one that fails is dropped. A disputed entry leaves the file
once its claim is read again on or after the entry's date by the audit (`R`), by another round's
disagreeing reading, or by a signature: an ordinary round's agreeing reading leaves it waiting.

## The signing page's queue

Many more claims wait for a physician than one reads, and the page loads its queue whole. So
`tools/build_queue.py` writes at most 400 claims (about 350 KB) to `data/queue.json`: the contested
first (at most half while others wait; of them those named by `--keep`, then those demoted from
signed), then the claims with a suggested edit open on the page (`--keep`), then those a round wrote
itself, the newest first, since a card may wait for them (at most a quarter), then the most used (at
most a quarter), then a fair spread over domains, sub-topics and
kinds, the sub-topics with the fewest signed claims first. A claim that is signed makes room for the
next. `count` is how many wait in all, `shown` how many the file holds, `waiting` the count by
reason. A claim outside the queue waits as before: nothing about it changes, and it can be signed on
its card in the owner's deck.

## How large the bank may grow

Tried on 150,000 invented claims (2026-12-23; 84 MB of lines, 3,570 in the largest sub-topic),
processor time on a shared two-core machine: `check.py` 11 seconds, all tests 45, a merge of 960
claims, 480 readings and 300 signatures 27, the demote 24, a lapse of 20 guidelines 29, with less
than 800 MB of memory. All of it grows in step with the claims, so the required checks would pass
three minutes near a million. The repository packs to 18 MB. The largest claims file is 2 MB, far
from the 50 MB GitHub warns at; a round fetches one such file, and one of readings, for each
sub-topic it plans. What does not grow is reading: the audit reads 50 claims a week and one
physician signs some hundreds, so most claims stay `checked`, taught but not keyed or carded until
a round reads them again.

## The nightly merge and the weekly demote

The owner's scheduled tasks run them (`tools/nightly_prompt.md`, `tools/weekly_prompt.md`), each
ending in one pull request merged when the checks pass:

    python3 tools/merge_inbox.py DUMP.json --refusals REFUSALS.json
    python3 tools/demote.py

`merge_inbox.py` files the inbox's new submissions (claims with standing `checked` and their
submission's `round`; readings, a round's second reading of a claim dropped) and the signing
page's signatures (sign, withdraw, dispute, edit, and a comment: public, since the signing page
keeps a private one in its own `private` collection, which the job never reads; a note on a
sign, withdraw or dispute is not merged; nothing else of a signature is read; those the owner made on
the cards of his own flashcard deck are merged with them in the order of their times, a sign or an
edit only while the claim still says what the card showed and is in no doubt (only from a deck that
nobody else may open or write), clinical-cme#757; a submitter's 300 a
day counted by the database's time, never the submission's own), runs the check over the whole bank, and writes one refusal for each
thing it refused. Beyond `check.py`, it resolves each source's host (DNS, in the job only) and
refuses a claim whose host does not resolve or resolves to a private, loopback, link-local or
reserved address. `demote.py` runs the weekly demote rule over every signed claim with its
readings. Both are standard library only; `tests/test_tools.py` holds their tests.

Both rewrite the files they touch from the bank as read (`tools/bank.py` `read_bank`), and so
do the audit's `lapse` and `file`. A line the check refuses is not in what is read and would be gone
after the rewrite, with the check then passing because it is gone. So the read refuses a bank
with any refused claims or readings line, or an id held by two claims files
(clinical-cme#690, #689): the tool writes nothing, prints them as `problems` and exits 1
(`lapse` and `file`: 2). Only a tool that writes nothing to the
bank reads in part (the audit's sample, a dry run, `build_queue.py`, `suggest_check.py`).

### Lines set aside

One refused line would so stop every merge until someone mended it. The inbox merge therefore
sets such lines aside and goes on (`tools/quarantine.py`, which `merge_inbox.py` runs itself
when its read refuses the bank; the owner's decision of 2026-12-19):

    python3 tools/quarantine.py [--max 5] [--dry-run]

A refused claims or readings line moves, word for word, to the end of `quarantine/<its file's
path>` (`quarantine/claims/RHEUM/RHEUM-01b.jsonl`), the readings of a claim that goes move with
it, and `quarantine/log.jsonl` gets a line for each (`at`, `file`, `line`, `claim`, `why`: the
check's reasons, `follows`: a line that left only with another, which is a reading of a claim
set aside or a later piece of a text that a line separator cut). The quarantine's files are
written first and the bank's last, and a write that fails puts every file back: a line leaves
its file only once it is kept. A file whose every line is set aside is removed, not left empty
(putting a line back makes it again). The merge's
summary names them under `quarantined`, and the job's report and pull request say how many.
Nothing under `quarantine/` is read by the check, a tool or a round: a claim set aside is out
of the bank until it is put back. To put one back, mend the line and move it from the
quarantine file into its own file by a pull request, with the readings that followed it (the
check then reads them again); the log keeps its lines. While a claim is set aside, a reading
or a signature of it that reaches the inbox is refused and logged as any reading of no claim
is, and is not read again once the claim is back; and no new claim or finding is filed under its
id: one that a submission sends, or that the weekly task would file from a finding, is refused
and logged (clinical-cme#700), so the line goes back under the id it had.

A claim's readings follow it only when its line still says whose it is: a whole JSON line, a
text cut by a line separator, or a line cut short that still names its id. The readings of a
line that names no id count as faults of their own.

Two limits, beyond which nothing is set aside and the merge stops as above:

- at most five lines with a fault of their own at once (lines that only follow another are
  not counted): more means the check changed or a tool is at fault, not the lines, and a
  person looks first;
- the bank must check clean once they are out. An id held by two files, a file in the wrong
  place, a file that cannot be read or that starts with a byte order mark (the check reads the
  mark as a fault of the first line, whose claim may be sound), or a standing its readings do
  not show is not a line's fault: nothing is set aside, or every file is put back as it was.
  Mend that by a pull request first.

The weekly demote and the audit's `file` and `lapse` set nothing aside: they stop on a refused
line until a merge has set it aside.

## The weekly audit

The weekly task checks a sample of the bank against its sources and lapses what a new edition
replaced (`tools/audit.py`; it prints ids and counts only):

    python3 tools/audit.py sample --n 50 --seed YYYY-MM-DD --out FILE [--exclude-weeks 8] [--date YYYY-MM-DD]
    python3 tools/audit.py file [--readings FILE] [--sample FILE] [--dry-run]
    python3 tools/audit.py pairs --out FILE [--n 5]
    python3 tools/audit.py rates
    python3 tools/audit.py lapse --date YYYY-MM-DD [--checks FILE] [--successors FILE] [--dry-run]

`sample` draws claims at random, in proportion to each `kind` (at least one of each kind present),
the same for the same bank, seed and date. It leaves out claims that are `withdrawn` or `lapsed`
and claims with a reading dated in the last 8 weeks. It prints `sampled`, `by_kind`, `by_tier`, `pool`,
`excluded_recent` and `ids`; FILE is a JSON object with those keys and `claims`, a list of `id`,
`point`, `kind`, `tier`, `source`, `url`, `fulltext_url` and `locator`, nothing else, for a reader to
check: in the library's text where it holds the document, otherwise on the claim's own page, opened with
the shell reader. The readings that come back
are written as ordinary readings, one a line, into a file of their own.

Until 72 claims of a kind have been read, a **dose** and a **threshold** each get two fifths of the
sample (20 of 50 each; the size stays `--n`, and every other kind keeps at least one), so that their
own error rate becomes known (clinical-cme#756); then each goes back to its share of the pool.

At least five of the sample are of **tier 2 or 3** while the pool has as many (clinical-cme#806). Each
takes the place of a tier 1 claim of its kind, so the size and the share of doses and thresholds stay.

`pairs` lists claims that may state the same fact from two independent sources and that nobody has judged
("Two sources", above). It judges nothing: a reader who agrees with the first against its page, and finds
that the other states the same fact, writes `same_as` in that reading. Only claims that name their
authors, an id of their own and what they rest on, and that give the same figures, can be paired; `without_authors` counts the others.

`rates` prints how often a later reader disagreed, by kind of claim, and writes nothing. It counts
claims, not readings: of the claims with a reading, those with at least one that disagrees, with the
exact 95% interval (Clopper-Pearson) and `enough_read`, false under 72 claims read ("too few to
say": with 72 read and none differing, the interval ends just under 5%, the passage pass's own stop
rule). **Enough read is not safe**: one that differs of 72 leaves up to 7.5% wrong not ruled out, and
the line says so. Beside the rate, not in it: how many of the claims read a physician later withdrew,
and how many he later edited. It says whose claims were read (`origin`): a figure from claims written
from the library's text says nothing of those a round wrote from the web. `types` gives the same rate by
type of document (a claim's `type`, or its tier where it gives none). The total is of the claims
read, not the bank's own rate, since doses and thresholds are sampled above their share. `lines`
holds all of it as one line each, for the weekly report. A claim whose page the reader could not find
has no reading; a claim retired by a pull request that removes its reading with it leaves no trace in
the figure; readings in `quarantine/` are counted apart and named; and a bank the check refuses
gets no figure (exit 2), since a disagreement could be on the refused line.

`file --readings FILE` files them (clinical-cme#687): each reading is counted on its claim by the
format's own transition (`claims_reduce` `read`), as the nightly merge counts a submission's, so
one that agrees makes a `checked` claim `corroborated` and one that disagrees makes it `contested`
at once; the reading is appended to its readings file and the claims file is written when a
standing changed. A round's second reading of a claim is dropped; a reading of no bank claim, of
a `withdrawn` or `lapsed` one, from the round that wrote the claim, or dated after today (UTC) is
refused and reported, and not written. No session copies a reading into `readings/` or edits a standing by hand. An audit's
reading counts as any round's reading does (the audit's round is a hash of the run's name).
With `--sample` (the file `sample` wrote) it reports the sampled claims that came back with no reading,
`not_read`, by type of document: a page that could not be opened gives no reading.
Without `--readings` the command applies the readings already in `readings/` that a standing does
not show, and nothing else.

`check.py` holds every claim's standing against its readings: a `checked` or `corroborated` claim
has no reading that disagrees, and a `checked` claim none that agrees. The readings that count
are those of other rounds than the one that wrote the claim, a round's first, and, for a claim a
physician edited, those dated after its latest edit (the edit made it `checked` again). So a
pull request that adds a reading without its standing fails the check.

`lapse` never guesses, and reads its two sources itself (clinical-cme#517):

- **`successors.json`** at the bank's root: the newer editions the owner has confirmed. It is the
  one place a confirmation is recorded, so a scheduled run sees it. A JSON list,
  `[{"tag": "<superseded tag>", "successor": "<new tag>", "confirmed": "YYYY-MM-DD"}]`; `tag` is
  a source title the bank holds (a test refuses any other), `confirmed` the day the owner said so.
  Tags only, never a guideline's wording. `--successors FILE` reads another file in its place.
- **`--checks FILE`**: clinical-cme's central guideline checks (`templates/guideline_checks.json`).
  A tag lapses from them only when every set's edition answer says `superseded`: a new edition
  is new everywhere, while a guideline more appropriate for one region replaces the tag in that
  set alone, so a record superseded by a region (`why: region`, or `why: set`: a set's own line
  that may be one) is left out of the vote and its successor is never taken (clinical-cme#583).
  Such a tag is printed under `one_set_only` and waits for the owner, as is one whose edition
  answers name different successors (clinical-cme#663). Where both sources
  name a tag, the owner's row holds.

**Confirming an edition** is done in a session with the owner, never by a scheduled task: he
names the old tag and the new one (the weekly task's report lists the pairs it found, `to_confirm`;
so does a library update); the session adds the row to `successors.json` with today's date, runs
the tests, and opens a pull request "Confirm new edition: <old> → <new>" with auto-merge on. The
next weekly audit lapses the claims. A row stays after its claims have lapsed: it is the record
of why.

A claim whose `source.title` is the old tag (case, spacing and punctuation ignored, nothing looser) and whose
kind lapses with an edition (`recommendation`, `threshold`) becomes `lapsed`. A dose lapses only on
a changed product text, so never here; trial results, mechanisms, test accuracy and epidemiology
never lapse. A withdrawn or lapsed claim, and a claim from the successor, stay as they are. No
successor record, no lapse. The format's own transition (`new_edition`) does the change, one
sub-topic at a time. A bank with a line the check refuses is refused before anything is written
(the shared read's guard, above).
It prints the first 100 ids it lapsed (`lapsed`) and counts them all (`lapsed_count`, `by_tag`).
`--date` is the day of the run, printed in the report only: the format has no lapse date (a
claim's `checked` stays the day it was checked; the commit dates the lapse). `--dry-run` writes
nothing.

## Points left empty

The passage pass of clinical-cme (`passage_claims.py`, `docs/passage-claims-pass.md`) records
each decision point whose reader finished and wrote no claim of its own, so that its weekly
`select` does not take the point again every week for nothing (clinical-cme#549). One file a
sub-topic, beside its claims: `empty/<DOMAIN>/<sub-topic>.jsonl`, one point a line:

    {"point": "RHEUM-01b#2", "date": "2026-12-20", "tries": 1,
     "sources": {"<a tag the decision names>": "<the hash of the library's file for it>", "<another>": null}}

`date` is the day of the last pass that left it empty and `tries` how many passes did; each
source is a tag the point's decision names, with the 16-hex hash of the file the library read
for it (the newest edition on record), or null when the library held none. `select` leaves the
point for eight weeks after `date`, or until a source's file changes (another hash, a source
added, a new edition on record, or the decision naming other sources). A point left empty a
second time goes on the owner's list in the weekly report. The weekly run writes the record in
one PR, "Passage claims w<date>: points left empty", with auto-merge on; a point that later gets
a claim of its own is taken out of it. Ids, tags and hashes only: never a guideline's wording.

## Points proposed

In the owner's private bank alone, `proposals/points.jsonl` holds the decision points proposed to him
(clinical-cme#808; its `docs/tasks/point-proposals.md`), one a line: `id`, `subtopic`, `subject` (the
label the claims share), `text` (what is to be decided), `tag` (what it rests on: only what the
blueprint cites already, empty when it cites none of it), `uncited` (how many of its claims rest on a
guideline the blueprint does not cite), `claims` (the ids behind it), `proposed` (the day), `state` (`open`, `approved`, `rejected` or `filed`), and once he has
answered `decided`, and once filed `point`. `tools/point_proposals.py` writes it and nothing else
does. A rejected line stays: it is what keeps the proposal from coming back. The check does not read
this folder, no round does, and it is in no bundle. The tool refuses to write in a repository that
GitHub does not call private.

Its `file` also cuts `decision_points.txt` again when the blueprint has a new point. The copy from the
public bank then leaves that file as it is there.

## The check

    python3 check.py                       every bank file under claims/, readings/ and empty/
    python3 check.py --submission FILE... [--readings FILE...] [--submitted-today N]
                                           a submission (claims of any points, readings)

It refuses a missing source or url, a url that is not https or names a private address, a
statement over 500 characters, markup or a link, text that addresses a model, an unknown
sub-topic or a decision point number the sub-topic does not have, an anchor over 12 words, a
reading of no claim of its sub-topic, by the round that wrote the claim or twice from one round,
an id held by two claims (in one file or in two),
and in a submission a standing above `checked`, a signature, more than 1 MB or more than 300 a
submitter a day. In `empty/` it refuses an entry without exactly its four fields, a point that
is not a numbered decision point of the file's sub-topic or comes twice, a date that is not
YYYY-MM-DD or is after today (UTC: it would hold the point with nothing to stop it), `tries` under 1, and a source that is not plain text or whose hash is not 16 hex
digits or null. Over the whole bank it also reads `successors.json` as `tools/audit.py lapse` does. The workflow runs it, with its tests, on every pull request.

## Checked in the session

In a private bank GitHub runs no check on a change: a private repository's Actions draw on a
monthly allowance (clinical-cme#835, ADR 0049 there). The session that writes runs them itself, and
one command checks and pushes:

    python3 tools/bank_push.py            check what is committed here, push this branch
    python3 tools/bank_push.py --main     check it, make it the bank's `main`
    python3 tools/bank_push.py --check    check it, push nothing

It runs ruff, `check.py`, the bank's tests and the parity with clinical-cme, and pushes nothing when
one fails or cannot run. What ran is recorded in one commit on top that changes no file; its line
`Bank-checked: {...}` names the commit and the tree that were checked. A pull request there is
merged by running `--main` on its branch: GitHub then shows it as merged. The merge button would
take in a combination nobody checked.

Two sessions may write at once. `main` is never forced: the second push is refused, the command
brings the first one's work in and checks both together. It joins the files entry by entry
(`tools/merge_lines.py`, `.gitattributes`): a claim by its id, a reading by its claim and round. A
claim that both changed stops it, with nothing pushed: do the change again on the new `main`.

`private_bank/` holds what a private bank has in place of this repository's own files. Its one
workflow (`safety.yml`) runs the same command with `--check` once a week, on Python 3.8.

## The copy into a private bank

This bank is moving into its owner's private repository (clinical-cme#821, #836). In a clone of this
repository at its newest `main`, with a clone of the private one at its newest `main` beside it (a new branch made there is fine):

    python3 tools/copy_bank.py --to DIR [--replace PATH]    copy, or bring what changed since
    python3 tools/copy_bank.py --to DIR --compare           count both, name every difference

Everything goes along line for line, ids unchanged; `README.md` and the workflow come from
`private_bank/`. The copy refuses a target that GitHub does not call private, commits nothing, and
leaves alone what the private repository holds besides. What was added or changed there since stays;
an entry that both changed stops the copy. Commit the result there and push it with its own
`tools/bank_push.py`. Until this repository is retired, the tools, the tests and this page are
changed here and reach the private bank with the next copy.
