# SPDX-License-Identifier: MIT
"""The whole bank as committed, checked once for every test that asks (the workflow checks it in a
step of its own too): of 150,000 claims one check takes a quarter of a minute."""

import contextlib
import functools
import io
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import check  # noqa: E402 -- check.py sits at the repository's root, above tests/


@functools.lru_cache(maxsize=None)
def checked():
    """(the exit code of `python3 check.py`, what it printed)."""
    with contextlib.redirect_stdout(io.StringIO()) as out:
        code = check.main([])
    return code, out.getvalue()
