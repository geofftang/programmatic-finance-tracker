"""SQLite mirror fidelity (P1 of architecture-audit-and-hardening).

The mirror is the AI query surface; if it disagrees with the ledger, every
answer the agent gives is wrong. This builds the mirror to a temp path and
asserts the S1 spending-by-category projection matches the ledger exactly.
"""
import sqlite3
from collections import defaultdict

from beancount.core import data

import scripts.build_sqlite_mirror as build_mod


def _ledger_spend_by_category(entries):
    """Recompute S1 directly from the ledger using the mirror's own category split."""
    expected = defaultdict(float)
    for e in entries:
        if isinstance(e, data.Transaction):
            for p in e.postings:
                if not p.units:
                    continue
                acct_type, category, _ = build_mod.split_account(p.account)
                if acct_type == "Expenses":
                    expected[category] += float(p.units.number)
    return expected


def test_mirror_s1_matches_ledger(tmp_path, ledger_path, ledger, monkeypatch):
    entries, _, _ = ledger
    out = tmp_path / "test_finance.db"
    # Build to a temp path — never touch the served data/finance.db.
    monkeypatch.setattr(build_mod, "OUT", str(out))
    monkeypatch.setattr(build_mod, "LEDGER", ledger_path)
    build_mod.main()

    conn = sqlite3.connect(f"file:{out}?mode=ro", uri=True)
    rows = conn.execute(
        "SELECT category, SUM(amount) FROM postings "
        "WHERE account_type='Expenses' GROUP BY category"
    ).fetchall()
    conn.close()
    actual = {cat: val for cat, val in rows}

    expected = _ledger_spend_by_category(entries)
    assert set(actual) == set(expected), (
        f"category sets differ: mirror-only={set(actual)-set(expected)}, "
        f"ledger-only={set(expected)-set(actual)}"
    )
    for cat, exp in expected.items():
        assert round(actual.get(cat, 0.0), 2) == round(exp, 2), (
            f"category {cat!r}: mirror={actual.get(cat)} != ledger={exp}"
        )
