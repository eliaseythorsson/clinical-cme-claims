# SPDX-License-Identifier: MIT
"""clinical-cme#844: the check, the signing page's list, the bundle and the weekly task on a
made-up bank of 50,000 claims, each within a limit of processor time. The limits are several times
what was measured, so that only a step that began to grow with the square of the bank breaks them.

    python3 -m unittest tests.test_scale
    python3 tests/test_scale.py 150000     the measurements themselves, at any size"""

import json
import os
import resource
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
for folder in (ROOT, HERE):
    if folder not in sys.path:
        sys.path.insert(0, folder)

import big_bank  # noqa: E402 -- beside this file

import check  # noqa: E402 -- at the repository's root

# seconds of processor time at 50,000 claims
LIMITS = {
    "check": 30,
    "queue": 30,
    "bundle": 40,
    "sample": 30,
    "file": 60,
    "lapse": 60,
    "demote": 60,
}
CHECK = (
    "import sys; sys.path.insert(0, %r); import check, os; r = sys.argv[1]\n"
    "p, n = check.check([os.path.join(r, f) for f in ('claims', 'readings')],"
    " points=check.load_points(), root=r)\n"
    "print(n, len(p), p[:3]); sys.exit(bool(p))" % ROOT
)


def measured(root, n):
    """({step: seconds of processor time}, sizes) of the bank's tools on a bank of `n` claims."""
    claims, readings = big_bank.made_up(n, check.load_points())
    big_bank.write(root, claims, readings)
    every = [c for sub in sorted(claims) for c in claims[sub]]
    held = {r["claim"] for rows in readings.values() for r in rows}
    new = [c for c in every if c["id"] not in held and c["standing"] == "checked"][:: n // 60][:50]
    path = {k: os.path.join(root, k) for k in ("queue", "bundle", "sample", "new", "successors")}
    with open(path["new"], "w", encoding="utf-8") as fh:
        rows = [
            {"claim": c["id"], "point": c["point"], "round": "ab" * 8, "date": "2026-12-23"}
            for c in new
        ]
        fh.write(big_bank.lines(dict(r, verdict="agree") for r in rows))
    with open(path["successors"], "w", encoding="utf-8") as fh:
        titles = sorted({c["source"]["title"] for c in every})[:20]
        json.dump([{"tag": t, "successor": "The new " + t} for t in titles], fh)
    tool = [sys.executable, os.path.join(ROOT, "tools", "audit.py"), "--root", root]
    day = ["--date", "2026-12-24"]

    def script(name, *args):
        return [sys.executable, os.path.join(ROOT, "tools", name), "--root", root] + list(args)

    seconds, sizes = {}, {"largest": max(map(len, claims.values())), "readings": len(held)}
    for name, argv in (
        ("check", [sys.executable, "-c", CHECK, root]),
        ("queue", script("build_queue.py", "--out", path["queue"])),
        ("bundle", script("build_bundle.py", "--out", path["bundle"])),
        ("sample", tool + ["sample", "--seed", "2026-12-24", "--out", path["sample"]] + day),
        ("file", tool + ["file", "--readings", path["new"]]),
        ("lapse", tool + ["lapse", "--successors", path["successors"]] + day),
        ("demote", script("demote.py", *day)),
    ):
        before, clock = resource.getrusage(resource.RUSAGE_CHILDREN), time.time()
        run = subprocess.run(argv, capture_output=True, text=True)
        after = resource.getrusage(resource.RUSAGE_CHILDREN)
        if run.returncode:
            raise AssertionError("%s: %s" % (name, (run.stdout + run.stderr)[-600:]))
        spent = after.ru_utime + after.ru_stime - before.ru_utime - before.ru_stime
        seconds[name] = round(spent, 2)
        sizes[name + "_clock"] = round(time.time() - clock, 2)
    sizes["queue_kb"] = os.path.getsize(path["queue"]) // 1024
    sizes["memory_mb"] = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss // 1024
    return seconds, sizes


class AtFiftyThousandClaims(unittest.TestCase):
    def test_the_check_the_list_the_bundle_and_the_weekly_task_stay_within_their_limits(self):
        root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, root)
        seconds, sizes = measured(root, 50000)
        over = {k: v for k, v in seconds.items() if v > LIMITS[k]}
        self.assertEqual(over, {}, (seconds, sizes))
        self.assertLess(sizes["queue_kb"], 600)  # what the page loads does not grow with the bank


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        print(json.dumps(measured(folder, int(sys.argv[1]))))
