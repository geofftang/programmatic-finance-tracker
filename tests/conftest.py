"""Shared fixtures for the finance test suite.

The suite is hermetic: it runs entirely against committed synthetic fixtures in
tests/fixtures/ (a small fake ledger, a fake account map, and one frozen fake
SimpleFin dump), so `pytest` is green on a fresh clone with no real ledger or
dumps present. The tests assert structural invariants (double-entry conservation,
dedup idempotency, schema-drift guarding, mirror==ledger) — none of which depend
on the specific values, only on the structure that the synthetic data reproduces.

Nothing here mutates the fixtures; the mirror test builds to a temp path.
"""
import json
import os
import sys

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = os.path.join(REPO, "tests", "fixtures")
sys.path.insert(0, REPO)

from beancount import loader  # noqa: E402  (after sys.path setup)


@pytest.fixture(scope="session")
def repo_root():
    return REPO


@pytest.fixture(scope="session")
def ledger_path():
    return os.path.join(FIXTURES, "ledger", "main.beancount")


@pytest.fixture(scope="session")
def ledger(ledger_path):
    """(entries, errors, options) from the synthetic ledger. Fails if it won't load clean."""
    entries, errors, options = loader.load_file(ledger_path)
    assert not errors, f"ledger has {len(errors)} load errors: {[e.message for e in errors[:5]]}"
    return entries, errors, options


@pytest.fixture(scope="session")
def account_map():
    """{simplefin_id: {beancount_account, default_expense}} — same shape import.py builds."""
    path = os.path.join(FIXTURES, "account-map.json")
    cfg = json.load(open(path))
    return {
        a["simplefin_id"]: a
        for a in cfg["accounts"]
        if not a["simplefin_id"].startswith("TODO_")
    }


@pytest.fixture(scope="session")
def latest_dump():
    """Path to the frozen synthetic SimpleFin dump (raw/bronze).

    Bound to a single committed fixture, not the newest dump on disk — so the
    idempotency test is reproducible (every txn in this dump is already reflected
    in the synthetic ledger, so re-import yields 0 net new).
    """
    return os.path.join(FIXTURES, "simplefin-2026-01-15.json")
