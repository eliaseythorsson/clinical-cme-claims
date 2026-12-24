# SPDX-License-Identifier: MIT
"""git, and what GitHub says of a repository, for the tools that push or copy the bank
(clinical-cme#835, #836). Standard library only, Python 3.8+."""

import os
import re
import subprocess

COPIED = "COPIED_FROM.json"  # only a private bank has it: the copy from the public one writes it
# a stalled connection ends, and git never waits for a password nobody will type
_STALL = ["-c", "http.lowSpeedLimit=1000", "-c", "http.lowSpeedTime=60"]
_GITHUB = re.compile(
    r"^(?:https://(?:[^/@]*@)?github\.com/|(?:ssh://)?git@github\.com[:/])"
    r"([A-Za-z0-9-]+/[A-Za-z0-9._-]+?)(?:\.git)?/?$"
)


class Stop(Exception):
    """Nothing more is done; the text says why, for the one who ran the command."""


def run(argv, cwd=None, env=None):
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never", **(env or {}))
    return subprocess.run(argv, cwd=cwd, env=env, capture_output=True)


def said(done):
    return (done.stdout + done.stderr).decode("utf-8", "replace").strip()


def try_git(root, *argv):
    """The finished process, whatever its exit."""
    return run(["git", "-C", root] + _STALL + list(argv))


def git(root, *argv):
    """git's output as text, without the last line end; Stop when it fails."""
    done = try_git(root, *argv)
    if done.returncode:
        raise Stop("git %s failed: %s" % (argv[0], said(done).split("\n")[-1]))
    return done.stdout.decode("utf-8", "replace").rstrip("\n")


def clean(root):
    return not git(root, "status", "--porcelain")


def origins(root):
    """The owner/name of every address `origin` is fetched from or pushed to, as git itself will
    use them (a setting such as `pushInsteadOf` can turn one into another). Stop when there is
    none, or one that is not on GitHub: nobody could then say whether it is private."""
    urls = []
    for argv in (["--all"], ["--push", "--all"]):
        urls += try_git(root, "remote", "get-url", *(argv + ["origin"])).stdout.decode().split()
    names = [_GITHUB.match(u) for u in urls]
    if not names or not all(names):
        raise Stop("origin is no repository on GitHub, so GitHub cannot say that it is private")
    return sorted({m.group(1) for m in names})


def must_be_private(root):
    """Stop unless GitHub itself answers that every address of `origin` is private. No answer (no
    `gh`, no network, no access) is a refusal too."""
    for name in origins(root):
        try:
            done = run(["gh", "api", "repos/%s" % name, "--jq", ".private"])
        except OSError:
            raise Stop("no gh here to ask GitHub whether %s is private" % name) from None
        answer = done.stdout.decode("utf-8", "replace").strip()
        if done.returncode or answer not in ("true", "false"):
            raise Stop("GitHub did not say whether %s is private" % name)
        if answer == "false":
            raise Stop("%s is public: a private bank is never sent there" % name)
