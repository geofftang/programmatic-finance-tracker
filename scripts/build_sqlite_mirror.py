#!/usr/bin/env python3
"""Build a deterministic, read-only SQLite mirror of the Beancount ledger.

The mirror is flattened/denormalized with pre-computed balances so an LLM can do
text-to-SQL reliably (far easier than parsing raw .beancount files). It is a
*derived artifact* — the ledger text files remain the source of truth. Rebuild
any time with:  .venv/bin/python3 scripts/build_sqlite_mirror.py

Output: data/finance.db (chmod 0444 — read-only at the filesystem level).

Tables
  metadata          build info (key/value)
  accounts          one row per declared account, split into type/category/subcategory
  transactions      one row per transaction, with year/month/ym helpers
  postings          wide fact table: one row per posting, transaction fields denormalized in
  account_balances  pre-computed current balance per account per currency
  prices            commodity prices (empty until price entries exist)

Typical queries
  S1 spending-by-category (Expenses postings are positive; income misfiled into an
  expense account nets out, so SUM(amount) is true net spend):
    SELECT category, ROUND(SUM(amount),2) AS spent
    FROM postings WHERE account_type='Expenses'
    GROUP BY category ORDER BY spent DESC;
"""
import os
import sqlite3
import sys
from collections import defaultdict
from datetime import datetime

from beancount import loader
from beancount.core import data
from beancount.core.inventory import Inventory

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LEDGER = os.path.join(HERE, "ledger", "main.beancount")
OUT = os.path.join(HERE, "data", "finance.db")


def split_account(name):
    """Assets:Cash:Chase:Checking -> (Assets, Cash, Chase, Checking) padded to 4.

    Returns (account_type, category, subcategory) where category is the 2nd
    component and subcategory the 3rd — the natural grouping levels.
    """
    parts = name.split(":")
    acct_type = parts[0]
    category = parts[1] if len(parts) > 1 else None
    subcategory = parts[2] if len(parts) > 2 else None
    return acct_type, category, subcategory


def main():
    entries, errors, options = loader.load_file(LEDGER)
    if errors:
        print(f"ERROR: ledger has {len(errors)} errors — refusing to build mirror.",
              file=sys.stderr)
        for e in errors[:10]:
            print(f"  {e.message}", file=sys.stderr)
        sys.exit(1)

    # Build to a temp path first, then atomically replace + lock read-only.
    tmp = OUT + ".tmp"
    if os.path.exists(tmp):
        os.chmod(tmp, 0o644)
        os.remove(tmp)
    if os.path.exists(OUT):
        os.chmod(OUT, 0o644)  # allow overwrite of a previous read-only build

    conn = sqlite3.connect(tmp)
    cur = conn.cursor()
    cur.executescript(
        """
        CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE accounts (
            name TEXT PRIMARY KEY,
            account_type TEXT,
            category TEXT,
            subcategory TEXT,
            open_date TEXT,
            currencies TEXT
        );
        CREATE TABLE transactions (
            id INTEGER PRIMARY KEY,
            date TEXT, year INTEGER, month INTEGER, ym TEXT,
            flag TEXT, payee TEXT, narration TEXT, num_postings INTEGER
        );
        CREATE TABLE postings (
            id INTEGER PRIMARY KEY,
            txn_id INTEGER,
            date TEXT, year INTEGER, month INTEGER, ym TEXT,
            flag TEXT, payee TEXT, narration TEXT,
            account TEXT,
            account_type TEXT, category TEXT, subcategory TEXT,
            amount REAL, currency TEXT, abs_amount REAL,
            cost_number REAL, cost_currency TEXT,
            FOREIGN KEY (txn_id) REFERENCES transactions(id)
        );
        CREATE TABLE account_balances (
            account TEXT, account_type TEXT, currency TEXT, balance REAL,
            PRIMARY KEY (account, currency)
        );
        CREATE TABLE prices (
            date TEXT, commodity TEXT, price REAL, currency TEXT
        );
        """
    )

    # --- accounts ---
    open_dates = {}
    open_currencies = {}
    for e in entries:
        if isinstance(e, data.Open):
            open_dates[e.account] = e.date.isoformat()
            open_currencies[e.account] = ",".join(e.currencies) if e.currencies else None

    # --- transactions + postings + running balances ---
    balances = defaultdict(Inventory)  # account -> Inventory
    txn_id = 0
    posting_id = 0
    seen_accounts = set()
    for e in entries:
        if not isinstance(e, data.Transaction):
            continue
        txn_id += 1
        ym = e.date.strftime("%Y-%m")
        cur.execute(
            "INSERT INTO transactions VALUES (?,?,?,?,?,?,?,?,?)",
            (txn_id, e.date.isoformat(), e.date.year, e.date.month, ym,
             e.flag, e.payee, e.narration, len(e.postings)),
        )
        for p in e.postings:
            posting_id += 1
            seen_accounts.add(p.account)
            acct_type, category, subcategory = split_account(p.account)
            amt = float(p.units.number) if p.units else None
            ccy = p.units.currency if p.units else None
            cost_number = float(p.cost.number) if p.cost and p.cost.number else None
            cost_currency = p.cost.currency if p.cost else None
            cur.execute(
                "INSERT INTO postings VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (posting_id, txn_id, e.date.isoformat(), e.date.year, e.date.month, ym,
                 e.flag, e.payee, e.narration, p.account,
                 acct_type, category, subcategory,
                 amt, ccy, abs(amt) if amt is not None else None,
                 cost_number, cost_currency),
            )
            if p.units:
                balances[p.account].add_position(p)

    # --- accounts table (union of Open declarations + accounts seen in postings) ---
    for name in sorted(set(open_dates) | seen_accounts):
        acct_type, category, subcategory = split_account(name)
        cur.execute(
            "INSERT INTO accounts VALUES (?,?,?,?,?,?)",
            (name, acct_type, category, subcategory,
             open_dates.get(name), open_currencies.get(name)),
        )

    # --- pre-computed balances (units per account per currency) ---
    for account_name, inv in sorted(balances.items()):
        acct_type, _, _ = split_account(account_name)
        for pos in inv:
            cur.execute(
                "INSERT INTO account_balances VALUES (?,?,?,?)",
                (account_name, acct_type, pos.units.currency, float(pos.units.number)),
            )

    # --- prices ---
    for e in entries:
        if isinstance(e, data.Price):
            cur.execute(
                "INSERT INTO prices VALUES (?,?,?,?)",
                (e.date.isoformat(), e.currency, float(e.amount.number), e.amount.currency),
            )

    # --- indexes for common GROUP BY / filter paths ---
    cur.executescript(
        """
        CREATE INDEX idx_postings_type ON postings(account_type);
        CREATE INDEX idx_postings_account ON postings(account);
        CREATE INDEX idx_postings_ym ON postings(ym);
        CREATE INDEX idx_postings_category ON postings(account_type, category);
        """
    )

    # --- metadata ---
    meta = {
        "built_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source_file": os.path.relpath(LEDGER, HERE),
        "operating_currency": ",".join(options.get("operating_currency", [])),
        "num_transactions": str(txn_id),
        "num_postings": str(posting_id),
        "num_accounts": str(len(set(open_dates) | seen_accounts)),
        "schema_version": "1",
    }
    for k, v in meta.items():
        cur.execute("INSERT INTO metadata VALUES (?,?)", (k, v))

    conn.commit()
    conn.close()

    os.replace(tmp, OUT)
    os.chmod(OUT, 0o444)  # read-only at the filesystem level

    print(f"Built {os.path.relpath(OUT, HERE)} "
          f"({meta['num_transactions']} txns, {meta['num_postings']} postings, "
          f"{meta['num_accounts']} accounts) — read-only (0444)")


if __name__ == "__main__":
    main()
