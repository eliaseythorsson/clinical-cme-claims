# SPDX-License-Identifier: MIT
"""A made-up bank for the tests of the tools that push and copy it (clinical-cme#835, #836): real
git repositories in a temporary folder, this repository's own tools, and stand-ins for what the
machine or the network would give (`gh`, `ruff`, pytest, clinical-cme). Everything is about
widgets."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

OWNER = "widget-owner"
CME_TESTS = "tests/test_passage_editions.py"
# `gh api repos/<name> --jq .private`: the answer is the file named after the repository
GH = '#!/bin/sh\nf="$ANSWERS/$(basename "$2")"\n[ -f "$f" ] || exit 1\ncat "$f"\n'
RUFF = (
    '#!/bin/sh\n[ "$1" = --version ] && { echo "ruff 0.16.9"; exit 0; }\nexit "${RUFF_EXIT:-0}"\n'
)
# the made-up GitHub, reached as git reaches the real one over ssh: the last argument is the command
# to run there. SSH_LOST=took: the connection ends in an error after the command did its work;
# SSH_LOST=all: also for whatever comes after it
SSH = """#!/bin/sh
for a; do :; done
[ -f "$ANSWERS/../lost" ] && exit 1
cd "$ANSWERS/.." && sh -c "$(echo "$a" | sed "s#'widget-owner/#'#")"
code=$?
case "$a$SSH_LOST" in
  git-receive-pack*took) exit 1;;
  git-receive-pack*all) touch lost; exit 1;;
esac
exit $code
"""
PYTEST = "import os, sys\nprint(os.environ.get('PYTEST_SAYS', '9 passed'))\n"


def claim(cid, statement="A widget has 3 teeth.", **fields):
    out = {
        "id": cid,
        "point": "RHEUM-01b#2",
        "statement": statement,
        "kind": "mechanism",
        "tier": 1,
        "source": {"title": "Widget Society gears 2030", "body": "Widget Society", "year": 2030},
        "url": "https://example.org/gears",
        "locator": "Section 1",
        "anchor": "three teeth",
        "standing": "checked",
        "origin": "round",
        "checked": "2026-12-01",
    }
    out.update(fields)
    return out


def reading(cid, n, verdict="agree", **fields):
    out = {"claim": cid, "point": "RHEUM-01b#2", "round": "%016x" % n, "date": "2026-12-02"}
    out["verdict"] = verdict
    out.update(fields)
    return out


CLAIMS = "claims/RHEUM/RHEUM-01b.jsonl"
READINGS = "readings/RHEUM/RHEUM-01b.jsonl"


def lines(entries):
    return "".join(json.dumps(e) + "\n" for e in entries)


class MadeUpBank(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        for name, text in (("gh", GH), ("ruff", RUFF), ("ssh", SSH)):
            self.put("bin/" + name, text)
            os.chmod(self.at("bin/" + name), 0o755)
        self.put("lib/pytest.py", PYTEST)
        os.makedirs(self.at("answers"))
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "CLINICAL"))}
        self.env.update(
            PATH=self.at("bin") + os.pathsep + os.environ["PATH"],
            PYTHONPATH=self.at("lib"),
            PYTHONDONTWRITEBYTECODE="1",
            ANSWERS=self.at("answers"),
            GIT_CONFIG_GLOBAL=self.at("gitconfig"),
            GIT_CONFIG_NOSYSTEM="1",
            GIT_SSH=self.at("bin/ssh"),
            GIT_SSH_VARIANT="ssh",
        )
        self.put("gitconfig", "[user]\nname = Widget\nemail = widget@example.org\n")
        self.put("cme/" + CME_TESTS, "")
        self.repository("cme")

    def at(self, *rel):
        return os.path.join(self.tmp, *"/".join(rel).split("/"))

    def put(self, rel, text):
        os.makedirs(os.path.dirname(self.at(rel)), exist_ok=True)
        with open(self.at(rel), "w", encoding="utf-8") as fh:
            fh.write(text)

    def read(self, rel):
        with open(self.at(rel), encoding="utf-8") as fh:
            return fh.read()

    def git(self, folder, *argv):
        done = subprocess.run(
            ["git", "-C", self.at(folder)] + list(argv), env=self.env, capture_output=True
        )
        self.assertEqual(done.returncode, 0, done.stderr.decode())
        return done.stdout.decode().strip()

    def repository(self, folder):
        self.git(folder, "init", "-q")
        self.git(folder, "symbolic-ref", "HEAD", "refs/heads/main")
        self.commit(folder, "The first")

    def commit(self, folder, text="A change"):
        self.git(folder, "add", "-A")
        self.git(folder, "commit", "-q", "-m", text)
        return self.git(folder, "rev-parse", "HEAD")

    def on_github(self, name, private, folder):
        """Put `folder` up as github.com/<OWNER>/<name>: a bare repository beside it, reached by
        its GitHub address, of which `gh` says whether it is private (None: `gh` fails)."""
        self.git(".", "init", "-q", "--bare", self.at(name + ".git"))
        self.git(name + ".git", "symbolic-ref", "HEAD", "refs/heads/main")
        address = "git@github.com:%s/%s.git" % (OWNER, name)
        if private is not None:
            self.put("answers/" + name, "true\n" if private else "false\n")
        self.git(folder, "remote", "add", "origin", address)
        self.git(folder, "push", "-q", "origin", "main")
        self.git(folder, "fetch", "-q", "origin")

    def tools(self, folder, *names):
        for rel in ("check.py", "decision_points.txt", "pyproject.toml", ".gitattributes"):
            shutil.copy(os.path.join(ROOT, rel), self.at(folder, rel))
        os.makedirs(self.at(folder, "tools"), exist_ok=True)
        for name in names:
            shutil.copy(os.path.join(ROOT, "tools", name), self.at(folder, "tools", name))

    def tool(self, folder, name, *argv, **env):
        """(exit, the JSON line printed, stderr) of a tool run in the clone `folder`."""
        done = subprocess.run(
            [sys.executable, self.at(folder, "tools", name)] + list(argv),
            env=dict(self.env, **env),
            cwd=self.tmp,
            capture_output=True,
        )
        err = done.stderr.decode()
        self.assertTrue(done.stdout, err)
        return done.returncode, json.loads(done.stdout.decode()), err
