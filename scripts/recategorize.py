#!/usr/bin/env python3
"""Apply categories.py rules to the existing ledger, retroactively.

Reads ledger/transactions/2026.beancount, reassigns each Expenses:Uncategorized
plug posting per the rules in importers/categories.py, and writes the file back.
Re-runnable: edit the rules, re-run this, the whole ledger re-categorizes.

Only the plug (Uncategorized) leg is ever touched — the real bank/card posting and
the simplefin_id metadata are preserved. Unmatched transactions stay Uncategorized.

  .venv/bin/python3 scripts/recategorize.py            # apply
  .venv/bin/python3 scripts/recategorize.py --dry-run  # report only, no write
"""
import os
import sys

from beancount.parser import parser, printer
from beancount.core import data

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from importers.categories import categorize

TXN_FILE = os.path.join(HERE, "ledger", "transactions", "2026.beancount")
HEADER = (
    "; 2026.beancount — transactions for calendar year 2026\n"
    "; Imported via SimpleFin; categorized by scripts/recategorize.py (rules: importers/categories.py)\n"
    "; Unmatched transactions remain Expenses:Uncategorized — add a rule + re-run to fix.\n\n"
)
PLUG = "Expenses:Uncategorized"
ACCOUNT_MAP = os.path.join(HERE, "importers", "account-map.json")


def bank_accounts():
    """The mapped SimpleFin/bank accounts — the 'real' side of every imported txn.
    The plug (categorizable) leg is whichever posting is NOT one of these."""
    import json
    with open(ACCOUNT_MAP) as f:
        cfg = json.load(f)
    return {a["beancount_account"] for a in cfg.get("accounts", [])
            if not a.get("simplefin_id", "").startswith("TODO_")}


def main():
    dry = "--dry-run" in sys.argv
    bank = bank_accounts()
    entries, errors, _ = parser.parse_file(TXN_FILE)
    if errors:
        print(f"parse errors in {TXN_FILE}:", file=sys.stderr)
        for e in errors:
            print(f"  {e.message}", file=sys.stderr)
        sys.exit(1)

    changed = 0
    still_uncat = []
    out = []
    for e in entries:
        if not isinstance(e, data.Transaction):
            out.append(e)
            continue
        # real = bank/card side (a mapped account); plug = the categorizable leg (the other).
        # Identify by account-set, not units — the printer fills elided amounts after the first
        # pass. Re-derive the plug EVERY run so rule edits apply idempotently, including
        # re-categorizing something already assigned to a different category.
        real = next((p for p in e.postings if p.account in bank), None)
        plug = next((p for p in e.postings if p.account not in bank), None)
        if plug is None or real is None:
            out.append(e)
            continue
        target = categorize(e.narration, e.payee, real.account,
                            real.units.number if real.units else None) or PLUG
        new_postings = [p._replace(account=target) if p is plug else p
                        for p in e.postings]
        out.append(e._replace(postings=new_postings))
        if target == PLUG:
            still_uncat.append(f"  {e.date} {(e.narration or '')[:55]}")
        else:
            changed += 1

    print(f"{changed} categorized, {len(still_uncat)} left Uncategorized"
          + (" (dry-run)" if dry else ""))
    if still_uncat:
        print("Still uncategorized (add rules in importers/categories.py):")
        print("\n".join(still_uncat))

    if not dry:
        with open(TXN_FILE, "w") as f:
            f.write(HEADER)
            printer.print_entries(out, file=f)
        print(f"\nWrote {TXN_FILE}")


if __name__ == "__main__":
    main()
