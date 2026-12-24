#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""The bank's checks, run in the session that writes, then the push (clinical-cme#835, ADR 0049
there). Standard library only, Python 3.8+.

    python3 tools/bank_push.py                 check the commits here, push this branch
    python3 tools/bank_push.py --main          check them, make them the bank's main
    python3 tools/bank_push.py --check         check them, push nothing
        [--cme DIR]   a checkout of clinical-cme; without it a fresh one is fetched

In a private bank GitHub runs no check on a change (a private repository's Actions draw on a monthly
allowance), so this command stands in their place. Commit first; then it

1. brings in what others pushed to `main` since, entry by entry (tools/merge_lines.py). A claim that
   both changed stops it: nothing is pushed and your commits stay as they are;
2. runs `lint` (ruff at the pinned version), `check` (check.py on the whole bank), `tests` (the
   bank's) and `parity` (the copied rules against clinical-cme, and its own tests against this bank).
   One that fails, or cannot run, stops it: nothing is pushed;
3. records what ran: one empty commit on top, whose last line `Bank-checked: {...}` names the commit
   and the tree that were checked, clinical-cme's commit, the versions and the results;
4. pushes, never with force. When somebody else pushed first, GitHub refuses, and it starts again at
   1 on top of their work (`--tries`, 5). So two sessions can write at once and neither loses.

A bank that was copied from the public one (it has COPIED_FROM.json) is pushed only where GitHub
says the repository is private. Prints one JSON line. Exit 0 when done, 1 when anything stopped it
(`error`), 2 on a usage error; what a failed check printed is on stderr."""

import argparse
import importlib.util
import json
import os
import re
import shutil
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from repo import (  # noqa: E402 -- beside this file
    COPIED,
    Stop,
    clean,
    git,
    must_be_private,
    run,
    said,
    try_git,
)

RUFF = "0.16.9"  # as in .github/workflows/check.yml and clinical-cme
CME = "https://github.com/eliaseythorsson/clinical-cme"
# clinical-cme's own tests of what it shares with this bank's tools; they need a bank to run
LINTED = ["check.py", "tools", "tests"]  # never a file of the owner's own beside the bank
CME_TESTS = ["tests/test_passage_editions.py", "-k", "banks_lapse or banks_check"]


def _ruff():
    found = shutil.which("ruff")
    if found and run([found, "--version"]).stdout.decode().split()[-1:] == [RUFF]:
        return [found]
    if shutil.which("uvx"):
        return ["uvx", "ruff@" + RUFF]
    raise Stop("lint cannot run: no ruff %s and no uvx here (pip install ruff==%s)" % (RUFF, RUFF))


def _pytest():
    if importlib.util.find_spec("pytest"):
        return [sys.executable, "-m", "pytest"]
    if shutil.which("uvx"):
        return ["uvx", "--python", sys.executable, "pytest"]
    raise Stop("parity cannot run: no pytest and no uvx here (pip install pytest)")


def _step(name, commands, env=None, none_skipped=False):
    for argv in commands:
        done = run(argv, cwd=ROOT, env=dict({"PYTHONDONTWRITEBYTECODE": "1"}, **(env or {})))
        text, why = said(done), None
        if done.returncode:
            why = "exit %d" % done.returncode
        # a parity test that was skipped compared nothing, and must not pass for one that did
        elif none_skipped and re.search(r"skipped=\d|\d+ skipped|Ran 0 tests", text):
            why = "a test was skipped"
        if why:
            print("%s failed (%s):\n%s" % (name, why, text[-4000:]), file=sys.stderr)
            return False
    return True


def checks(cme):
    """Run all four, whatever one of them says: {name: True | False}."""
    unit = [sys.executable, "-m", "unittest"]
    ruff, pytest = _ruff(), _pytest()
    theirs = pytest + ["-q", "-rs", "-p", "no:cacheprovider", "--rootdir", cme]
    theirs += [os.path.join(cme, CME_TESTS[0])] + CME_TESTS[1:]
    return {
        "lint": _step("lint", [ruff + ["check"] + LINTED, ruff + ["format", "--check"] + LINTED]),
        "check": _step("check", [[sys.executable, "check.py"]]),
        "tests": _step("tests", [unit + ["discover", "-s", "tests"]]),
        "parity": _step(
            "parity",
            [unit + ["tests.test_parity"], theirs],
            env={"CLINICAL_CME": cme, "CLAIMS_BANK": ROOT},
            none_skipped=True,
        ),
    }


def checked(cme):
    """Check the commit that stands here. The record of it; Stop when something failed."""
    start, head = time.time(), git(ROOT, "rev-parse", "HEAD")
    results = checks(cme)
    failed = sorted(k for k, ok in results.items() if not ok)
    if failed:
        raise Stop("failed: %s; nothing was pushed" % ", ".join(failed))
    if git(ROOT, "rev-parse", "HEAD") != head or not clean(ROOT):
        raise Stop("the files changed while they were checked; nothing was pushed")
    return {
        "commit": head,
        "tree": git(ROOT, "rev-parse", "HEAD^{tree}"),
        "ran": sorted(results),
        "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "seconds": round(time.time() - start),
        "python": sys.version.split()[0],
        "ruff": RUFF,
        "clinical_cme": git(cme, "rev-parse", "HEAD") + ("" if clean(cme) else " with changes"),
    }


def _holds(commit, ref):
    """Whether `ref` is known here and `commit` is built on it."""
    return try_git(ROOT, "merge-base", "--is-ancestor", ref, commit).returncode == 0


def bring_in(ref):
    """Merge `ref` into the branch here, entry by entry; a conflict leaves the branch as it was."""
    if _holds("HEAD", ref):
        return
    driver = '"%s" "%s" %%O %%A %%B %%P' % (sys.executable, os.path.join(HERE, "merge_lines.py"))
    done = try_git(
        ROOT, "-c", "merge.bank.driver=" + driver, "merge", "--no-edit", "--no-ff", "-q", ref
    )
    if done.returncode:
        try_git(ROOT, "merge", "--abort")
        raise Stop(
            "main moved and cannot be brought in; nothing was pushed, and your commits are as "
            "they were. Do this change again on the new main. " + said(done)
        )


def push(target, cme, tries):
    branch = "refs/heads/" + target
    for n in range(tries):
        git(ROOT, "fetch", "-q", "origin", "+refs/heads/main:refs/remotes/origin/main")
        bring_in("refs/remotes/origin/main")
        record = checked(cme)
        text = "Checked in the session: %s (%s)\n\nBank-checked: %s\n" % (
            record["commit"][:12],
            ", ".join(record["ran"]),
            json.dumps(record, sort_keys=True),
        )
        top = git(ROOT, "commit-tree", record["tree"], "-p", record["commit"], "-m", text)
        done = try_git(ROOT, "push", "-q", "origin", "%s:%s" % (top, branch))
        seen = try_git(ROOT, "ls-remote", "origin", branch) if done.returncode else None
        there = seen.stdout.decode().split("\t")[0] if seen else top
        # it counts as pushed when the commit is there, whatever the push said: a connection can
        # break after GitHub took it
        if there == top:
            git(ROOT, "merge", "-q", "--ff-only", top)
            return dict(record, ok=True, pushed=target, record=top, tries=n + 1)
        if seen.returncode:
            # the record stays here, so that the next run is built on it if GitHub did take it
            git(ROOT, "merge", "-q", "--ff-only", top)
            raise Stop("GitHub cannot be reached, and may have taken the push: run this again")
        if not there or _holds(top, there):  # nobody else's work is in the way
            raise Stop("the push was refused; nothing was changed there. " + said(done))
        if target != "main":
            raise Stop("branch %s holds commits that are not here; nothing was pushed" % target)
    raise Stop("main moved %d times while this was checked; nothing was pushed" % tries)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    what = ap.add_mutually_exclusive_group()
    what.add_argument("--main", action="store_true", help="make these commits the bank's main")
    what.add_argument("--check", action="store_true", help="check only, push nothing")
    ap.add_argument("--cme", metavar="DIR", help="a checkout of clinical-cme")
    ap.add_argument("--tries", type=int, default=5, metavar="N")
    args = ap.parse_args(argv)
    tmp = None
    try:
        if not clean(ROOT):
            raise Stop("there are changes that are not committed: commit them first")
        branch = git(ROOT, "rev-parse", "--abbrev-ref", "HEAD")
        if not args.check and not args.main and branch in ("main", "HEAD"):
            raise Stop("you are on no branch of your own: name --main to change the bank's main")
        if not args.check and os.path.exists(os.path.join(ROOT, COPIED)):
            must_be_private(ROOT)
        cme = os.path.abspath(args.cme) if args.cme else None
        if not cme:
            tmp = tempfile.mkdtemp(prefix="bank-push-")
            cme = os.path.join(tmp, "clinical-cme")
            git(ROOT, "clone", "-q", "--depth", "1", CME, cme)
        if args.check:
            out = dict(checked(cme), ok=True, pushed=None)
        else:
            out = push("main" if args.main else branch, cme, max(1, args.tries))
    except (Stop, OSError) as e:
        out = {"ok": False, "pushed": None, "error": str(e)}
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
    print(json.dumps(out))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
