#!/usr/bin/env python3
"""
Main import runner. Uses beangulp to extract transactions from SimpleFin JSON.

Usage:
  # Preview what would be imported:
  .venv/bin/python3 importers/import.py extract data/simplefin-YYYY-MM-DD.json

  # Extract with deduplication against existing ledger:
  .venv/bin/python3 importers/import.py extract --existing ledger/main.beancount data/simplefin-YYYY-MM-DD.json

Run from the repository root.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from importers.simplefin_importer import SimpleFINImporter
import beangulp


def load_account_map():
    map_file = os.path.join(os.path.dirname(__file__), "account-map.json")
    with open(map_file) as f:
        cfg = json.load(f)

    account_map = {}
    for acc in cfg.get("accounts", []):
        sid = acc.get("simplefin_id", "")
        if sid.startswith("TODO_"):
            print(f"WARNING: {acc['beancount_account']} has no SimpleFin ID yet — skipping.")
            continue
        account_map[sid] = {
            "beancount_account": acc["beancount_account"],
            "default_expense": acc.get("default_expense", "Expenses:Uncategorized"),
        }
    return account_map


if __name__ == "__main__":
    account_map = load_account_map()
    if not account_map:
        print("No configured accounts. Fill in account-map.json first.")
        sys.exit(1)
    importer = SimpleFINImporter(account_map)
    ingest = beangulp.Ingest([importer])
    ingest.cli()
