# A private claims bank

The owner's own bank for [clinical-cme](https://github.com/eliaseythorsson/clinical-cme): facts in
our own words, each read on a named page and written for one decision point, which his rounds read
from and add to. **Keep this repository private.** No claim, reading or list of sources of it may
appear in a public repository, an issue, a pull request or a comment elsewhere.

- `claims/`, `readings/`, `empty/`, `quarantine/`, `candidates/`, `successors.json`, `runs/`: the
  bank, as `FORMAT.md` says
- `check.py`: the check every bank file passes
- `COPIED_FROM.json`: the commit of the public bank, `clinical-cme-claims`, that was last copied
  here with `tools/copy_bank.py`. Everything the public bank held is here under the same ids

**To change the bank**: clone it, make a branch, commit, then `python3 tools/bank_push.py` for the
branch, or `python3 tools/bank_push.py --main` for `main` (`FORMAT.md`, "Checked in the session").
It runs every check here first: GitHub runs none on a change. Never push another way, never force,
and never use GitHub's merge button. `.github/workflows/safety.yml` looks at `main` once a week.

**While the public bank exists, the tools, tests, `FORMAT.md` and this page are changed there and
come here with the next copy**, never here. What they say of the public bank's inbox, its nightly
merge and its auto-merge is about that bank: nothing here is fed by an inbox, and the prompts in
`tools/` name the public bank until the scheduled tasks are moved (clinical-cme#843).

`LICENSE.md` came with the claims that were public. A claim added here is under no licence. Not
medical advice.
