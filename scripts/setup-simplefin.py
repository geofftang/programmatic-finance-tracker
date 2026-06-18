#!/usr/bin/env python3
"""
Convert a SimpleFin setup token to an access URL.
Run once when you first sign up for SimpleFin Bridge.

Usage:
  python3 scripts/setup-simplefin.py

You'll be prompted to paste your setup token from bridge.simplefin.org.
The access URL is saved to .env (gitignored).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

VENV_PYTHON = os.path.join(os.path.dirname(os.path.dirname(__file__)), ".venv", "bin", "python3")
ENV_FILE = os.path.join(os.path.dirname(os.path.dirname(__file__)), ".env")


def main():
    try:
        from simplefin.client import SimpleFINClient
    except ImportError:
        print("ERROR: Run from inside the project venv: .venv/bin/python3 scripts/setup-simplefin.py")
        sys.exit(1)

    if os.path.exists(ENV_FILE):
        with open(ENV_FILE) as f:
            if "SIMPLEFIN_ACCESS_URL" in f.read():
                print(".env already has SIMPLEFIN_ACCESS_URL. Delete the line to re-run setup.")
                sys.exit(0)

    print("Paste your SimpleFin setup token (from bridge.simplefin.org > 'Connect'):")
    token = input("> ").strip()

    if not token:
        print("No token entered.")
        sys.exit(1)

    print("Claiming access URL...")
    try:
        access_url = SimpleFINClient.get_access_url(token)
    except Exception as e:
        print(f"ERROR: {e}")
        sys.exit(1)

    with open(ENV_FILE, "a") as f:
        f.write(f"SIMPLEFIN_ACCESS_URL={access_url}\n")

    print(f"Done. Access URL saved to .env")
    print("Next: python3 scripts/list-simplefin-accounts.py  (to get your account IDs)")


if __name__ == "__main__":
    main()
