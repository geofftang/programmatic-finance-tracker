"""Transform-level unit tests for the per-institution CSV sign conventions.

These pin the single highest-bug-risk transform in the backfill importer: the
sign-negation each parser applies to land on the canonical CsvRecord.amount
(signed effect on the beancount account, where liabilities are stored negative —
a purchase posts negative, a payment posts positive).

A silent flip here would double or zero out a whole category AND pass every other
test (the running-balance reconciler only guards deposit accounts; credit-card
parsers have no such oracle). Each test feeds a canned 2-row CSV — one purchase,
one payment — and asserts the signed amount directly.
"""
from decimal import Decimal

from importers.backfill_importer import (
    parse_citi,
    parse_apple,
    parse_wells_fargo,
    parse_chase_credit,
)


def _write(tmp_path, name, text):
    p = tmp_path / name
    p.write_text(text)
    return p


def _by_desc(records):
    return {r.description: r.amount for r in records}


def test_citi_negates_debit_and_credit(tmp_path):
    """Citi stores Debit as a positive purchase and Credit as a NEGATIVE payment/refund
    (verified against real Citi CSV: Debit '40.00', Credit '-366.30'). The parser applies
    a uniform negation so a purchase posts negative and a payment posts positive."""
    csv = (
        "Status,Date,Description,Debit,Credit\n"
        "Cleared,01/05/2026,STORE PURCHASE,45.22,\n"
        "Cleared,01/06/2026,PAYMENT THANK YOU,,-100.00\n"
    )
    records = parse_citi(_write(tmp_path, "citi.csv", csv), "Liabilities:CreditCard:Citi:DoubleCash")
    amounts = _by_desc(records)
    assert amounts["STORE PURCHASE"] == Decimal("-45.22"), "purchase (Debit) must post negative"
    assert amounts["PAYMENT THANK YOU"] == Decimal("100.00"), "payment (Credit, stored negative) must post positive"


def test_apple_negates_amount(tmp_path):
    """Apple Amount (USD) is positive for charges, negative for payments/credits;
    the parser negates to the liability-posting sign."""
    csv = (
        "Transaction Date,Clearing Date,Description,Merchant,Category,Type,Amount (USD),Purchased By\n"
        "01/05/2026,01/06/2026,COFFEE SHOP,Coffee Shop,Food,Purchase,52.30,Me\n"
        "01/10/2026,01/11/2026,ACH DEPOSIT INTERNET TRANSFER,Apple Card,Payment,Payment,-200.00,Me\n"
    )
    records = parse_apple(_write(tmp_path, "apple.csv", csv), "Liabilities:CreditCard:AppleCard")
    amounts = _by_desc(records)
    assert amounts["COFFEE SHOP"] == Decimal("-52.30"), "purchase must post negative"
    assert amounts["ACH DEPOSIT INTERNET TRANSFER"] == Decimal("200.00"), "payment must post positive"


def test_wells_fargo_uses_sign_as_is(tmp_path):
    """Wells Fargo already uses our convention (purchase < 0, payment > 0) — no negation."""
    csv = (
        "DATE,DESCRIPTION,AMOUNT,CHECK #,STATUS\n"
        "01/05/2026,GROCERY STORE,-30.00,,posted\n"
        "01/10/2026,ONLINE PAYMENT,250.00,,posted\n"
    )
    records = parse_wells_fargo(_write(tmp_path, "wf.csv", csv), "Liabilities:CreditCard:WellsFargo:Autograph")
    amounts = _by_desc(records)
    assert amounts["GROCERY STORE"] == Decimal("-30.00"), "purchase sign must pass through unchanged"
    assert amounts["ONLINE PAYMENT"] == Decimal("250.00"), "payment sign must pass through unchanged"


def test_chase_credit_uses_sign_as_is(tmp_path):
    """Control: Chase credit CSVs already match our convention — no negation, so a
    regression in the negating parsers above can't be mistaken for a global sign choice."""
    csv = (
        "Transaction Date,Post Date,Description,Category,Type,Amount,Memo\n"
        "01/05/2026,01/06/2026,BOOKSTORE,Shopping,Sale,-18.50,\n"
        "01/10/2026,01/11/2026,AUTOPAY THANK YOU,,Payment,300.00,\n"
    )
    records = parse_chase_credit(_write(tmp_path, "chase.csv", csv), "Liabilities:CreditCard:Chase:SapphireReserve")
    amounts = _by_desc(records)
    assert amounts["BOOKSTORE"] == Decimal("-18.50")
    assert amounts["AUTOPAY THANK YOU"] == Decimal("300.00")
