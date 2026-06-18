#!/usr/bin/env python3
"""
Fetch all accounts + transactions from SimpleFin Bridge and save to data/.

Usage:
  .venv/bin/python3 scripts/fetch-simplefin.py [--lookback-days N]

Default lookback: 45 days (covers any 30-day billing cycle plus buffer).
Output: data/simplefin-YYYY-MM-DD.json
"""
import argparse
import json
import os
import sys
from datetime import date, timedelta


def load_env():
    env_file = os.path.join(os.path.dirname(os.path.dirname(__file__)), ".env")
    if os.path.exists(env_file):
        with open(env_file) as f:
            for line in f:
                line = line.strip()
                if "=" in line and not line.startswith("#"):
                    k, _, v = line.partition("=")
                    os.environ.setdefault(k.strip(), v.strip())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--lookback-days", type=int, default=45)
    args = parser.parse_args()

    load_env()
    try:
        from simplefin.client import SimpleFINClient
    except ImportError:
        print("Run with: .venv/bin/python3 scripts/fetch-simplefin.py")
        sys.exit(1)

    access_url = os.environ.get("SIMPLEFIN_ACCESS_URL")
    if not access_url:
        print("SIMPLEFIN_ACCESS_URL not set. Run setup-simplefin.py first.")
        sys.exit(1)

    client = SimpleFINClient(access_url=access_url)
    start_date = date.today() - timedelta(days=args.lookback_days)

    print(f"Fetching accounts... (start date: {start_date})")
    accounts = client.get_accounts()
    print(f"Found {len(accounts)} account(s). Fetching transactions...")

    all_data = {"accounts": []}
    for acc in accounts:
        acc_id = acc["id"]
        org = acc.get("org", {}).get("name", "?")
        name = acc.get("name", "?")
        print(f"  {org} / {name} ({acc_id})")
        txns = client.get_transactions(acc_id, start_date)
        acc["transactions"] = [
            {
                "id": t.get("id"),
                "posted": t["posted"].isoformat() if hasattr(t["posted"], "isoformat") else str(t["posted"]),
                "transacted_at": t["transacted_at"].isoformat() if t.get("transacted_at") and hasattr(t["transacted_at"], "isoformat") else None,
                "amount": t.get("amount"),
                "description": t.get("description", ""),
                "payee_name": t.get("payee_name"),
            }
            for t in txns
        ]
        all_data["accounts"].append(acc)

    out_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data")
    os.makedirs(out_dir, exist_ok=True)
    out_file = os.path.join(out_dir, f"simplefin-{date.today()}.json")
    with open(out_file, "w") as f:
        json.dump(all_data, f, indent=2, default=str)

    total_txns = sum(len(a["transactions"]) for a in all_data["accounts"])
    print(f"\nSaved {total_txns} transactions across {len(accounts)} accounts → {out_file}")
    print("Next: .venv/bin/python3 importers/import.py extract")


if __name__ == "__main__":
    main()
