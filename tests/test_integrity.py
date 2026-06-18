"""Accounting-integrity invariants (P1 of architecture-audit-and-hardening).

These are the "the math is right" tests — the ones that catch silent
appear/vanish-money bugs that a passing parse or a green import would miss.
"""
from collections import defaultdict
from decimal import Decimal

from beancount.core import data

def test_double_entry_conserved(ledger):
    """Across the whole ledger, postings sum to ~0 per currency. If money silently
    appears or vanishes, this is the test that fails."""
    entries, _, _ = ledger
    totals = defaultdict(Decimal)
    for e in entries:
        if isinstance(e, data.Transaction):
            for p in e.postings:
                if p.units:
                    totals[p.units.currency] += p.units.number
    for currency, total in totals.items():
        assert abs(total) < Decimal("0.005"), (
            f"{currency} postings sum to {total}, not 0 — double-entry conservation broken"
        )


# Assets:Transfers is a clearing account: every transfer between your own accounts
# posts one leg here on each side, and matching halves net to ~0. In a COMPLETE ledger
# the residual is therefore 0. The synthetic fixture is complete (both legs of every
# transfer present), so we assert exactly that — no magic constant.
#
# (A real ledger can carry a small, fully-explained nonzero residual from history-edge
# effects — e.g. a card payment whose source-account leg predates that account's CSV
# start. When that happens, pin the expected value here with a written breakdown and
# treat any further drift as a new unmatched transfer to investigate.)
_TRANSFERS_TOLERANCE = Decimal("0.01")


def test_clearing_residual_nets_to_zero(ledger):
    """Assets:Transfers should net to ~0 — every transfer leg has a matching counter-leg.

    Fails if a transfer is one-sided (an unmatched/asymmetric transfer appeared), which
    is exactly the silent-balance bug this clearing account exists to surface.
    """
    entries, _, _ = ledger
    residual = Decimal(0)
    for e in entries:
        if not isinstance(e, data.Transaction):
            continue
        for p in e.postings:
            if p.account.startswith("Assets:Transfers") and p.units:
                residual += p.units.number
    assert abs(residual) < _TRANSFERS_TOLERANCE, (
        f"Assets:Transfers residual is {residual:.2f}, not 0 — an unmatched/asymmetric "
        f"transfer appeared. Investigate the unmatched leg before trusting balances."
    )
