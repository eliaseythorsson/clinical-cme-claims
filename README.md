# clinical-cme-claims

The public claims bank of [clinical-cme](https://github.com/eliaseythorsson/clinical-cme): facts
in our own words, each read on a named page and written for one decision point of the blueprint,
which every learner's rounds read from and add to (ADR 0032 in clinical-cme).

- `claims/<DOMAIN>/<point>.jsonl`: the claims, one file per decision point, one claim a line
- `FORMAT.md`: the claim format and the standings
- `check.py`: the check every bank file and every submission passes (Python 3.8+, standard
  library only); `python3 check.py`
- `decision_points.txt`: the decision point ids the check knows, cut from clinical-cme's default
  blueprint
- `tests/`: the check's tests, `python3 -m unittest discover -s tests`

No session writes the bank: sessions submit, and a job checks each submission and files it.
Nothing here holds a source's wording beyond a claim's anchor, or anything about a learner.

Licences: claims and text CC BY-NC 4.0, code MIT (`LICENSE.md`). Not medical advice.
