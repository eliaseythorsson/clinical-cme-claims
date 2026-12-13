# clinical-cme-claims

The public claims bank of [clinical-cme](https://github.com/eliaseythorsson/clinical-cme): facts
in our own words, each read on a named page and written for one decision point of the blueprint,
which every learner's rounds read from and add to (ADR 0032 in clinical-cme).

- `claims/<DOMAIN>/<sub-topic>.jsonl`: the claims, one file per sub-topic, one claim a line,
  each naming its decision point (`RHEUM-01b`, or `RHEUM-01b#2` for the sub-topic's second)
- `FORMAT.md`: the claim format and the standings
- `check.py`: the check every bank file and every submission passes (Python 3.8+, standard
  library only); `python3 check.py`
- `decision_points.txt`: the sub-topics the check knows, each with its number of decision
  points, cut from clinical-cme's default blueprint
- `tests/`: the check's tests, `python3 -m unittest discover -s tests`

No session writes the bank: sessions submit, and a job checks each submission and files it.
Nothing here holds a source's wording beyond a claim's anchor, or anything about a learner.

Licences: claims and text CC BY-NC 4.0, code MIT (`LICENSE.md`). Not medical advice.
