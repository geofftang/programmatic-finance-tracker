#!/usr/bin/env python3
"""
List all SimpleFin accounts with their IDs.
Run this after setup-simplefin.py to get the IDs you need for importers/account-map.json.

Usage:
  .venv/bin/python3 scripts/list-simplefin-accounts.py
"""
import json
import os
import sys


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
    load_env()
    try:
        from simplefin.client import SimpleFINClient
    except ImportError:
        print("Run with: .venv/bin/python3 scripts/list-simplefin-accounts.py")
        sys.exit(1)

    access_url = os.environ.get("SIMPLEFIN_ACCESS_URL")
    if not access_url:
        print("SIMPLEFIN_ACCESS_URL not set. Run setup-simplefin.py first.")
        sys.exit(1)

    client = SimpleFINClient(access_url=access_url)
    accounts = client.get_accounts()

    print(f"\nFound {len(accounts)} account(s):\n")
    for acc in accounts:
        org = acc.get("org", {}).get("name", "Unknown")
        name = acc.get("name", "")
        acc_id = acc.get("id", "")
        balance = acc.get("balance", "?")
        currency = acc.get("currency", "USD")
        print(f"  Org:     {org}")
        print(f"  Name:    {name}")
        print(f"  ID:      {acc_id}")
        print(f"  Balance: {balance} {currency}")
        print()

    print("Copy the IDs above into importers/account-map.json")


if __name__ == "__main__":
    main()
