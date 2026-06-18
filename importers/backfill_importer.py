"""
CSV → Beancount backfill importer (multi-institution).

One format-agnostic core + thin per-format parsers. Each parser reads a bank's CSV
layout and emits canonical CsvRecord rows; the core partitions at the SimpleFin seam,
merges chunk overlaps, reconciles, and writes beancount. Adding an institution = one
more parser function + a manifest, not a new pipeline.

Formats (column layouts), registered in FORMAT_PARSERS:
  chase_deposit : Details,Posting Date,Description,Amount,Type,Balance,Check or Slip #
  chase_credit  : Transaction Date,Post Date,Description,Category,Type,Amount,Memo
  citi          : Status,Date,Description,Debit,Credit
  apple         : Transaction Date,Clearing Date,Description,Merchant,Category,Type,Amount (USD),Purchased By

Sign convention (canonical CsvRecord.amount = effect on the beancount account, where
liabilities are stored negative): a purchase posts negative to a credit-card liability
(more owed), a payment posts positive (less owed). Chase credit CSVs already use this
sign; Citi/Apple express amounts as "cardholder owes" (purchase positive) so their
parsers negate.

Seam: backfill owns post_date < SEAM; SimpleFin owns >= SEAM.
Output: ledger/transactions/backfill/{slug}.beancount (replace disposition — idempotent).
Provenance: every transaction carries csv_source + csv_line metadata.

Usage:
    .venv/bin/python3 importers/backfill_importer.py [--institution NAME] [--account SLUG]
    Default: process every institution manifest under data/bronze/*/manifest.json.
"""

import argparse
import csv
import glob
import json
import os
import sys
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Optional

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from importers.categories import categorize

SEAM = date(2026, 4, 21)  # SimpleFin owns >= this; backfill owns <

REPO = Path(__file__).resolve().parent.parent
BRONZE_ROOT = REPO / "data" / "bronze"
OUTPUT_DIR = REPO / "ledger" / "transactions" / "backfill"


@dataclass
class CsvRecord:
    account: str
    txn_date: date
    post_date: date
    amount: Decimal                     # canonical: signed effect on the beancount account
    description: str
    category: Optional[str]             # bank-provided category, if any (informational)
    running_balance: Optional[Decimal]  # deposit accounts only; None for cards
    csv_source: str                     # basename of source file
    csv_line: int                       # 1-based line number


# ---------------------------------------------------------------------------
# Per-format parsers. Each returns oldest-first list[CsvRecord].
# ---------------------------------------------------------------------------

def _money(s: str) -> Decimal:
    """Parse a money string that may carry $ , and surrounding whitespace."""
    return Decimal(s.strip().replace("$", "").replace(",", ""))


def parse_chase_deposit(filepath: Path, account: str) -> list:
    """Chase deposit CSV (Checking / Savings). Carries a running Balance per row."""
    records = []
    with open(filepath, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for lineno, row in enumerate(reader, start=2):
            try:
                post_date = datetime.strptime(row["Posting Date"].strip(), "%m/%d/%Y").date()
                amount = _money(row["Amount"])
                description = row["Description"].strip()
                balance = _money(row["Balance"])
            except (KeyError, ValueError, InvalidOperation) as exc:
                raise ValueError(f"{filepath.name}:{lineno}: parse error — {exc}") from exc
            records.append(CsvRecord(
                account=account, txn_date=post_date, post_date=post_date, amount=amount,
                description=description, category=None, running_balance=balance,
                csv_source=filepath.name, csv_line=lineno,
            ))
    records.reverse()
    return records


def parse_chase_credit(filepath: Path, account: str) -> list:
    """Chase credit-card CSV. Amount sign already matches our convention (purchase < 0)."""
    records = []
    with open(filepath, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for lineno, row in enumerate(reader, start=2):
            try:
                txn_date = datetime.strptime(row["Transaction Date"].strip(), "%m/%d/%Y").date()
                post_date = datetime.strptime(row["Post Date"].strip(), "%m/%d/%Y").date()
                amount = _money(row["Amount"])
                description = row["Description"].strip()
                category = (row.get("Category") or "").strip() or None
            except (KeyError, ValueError, InvalidOperation) as exc:
                raise ValueError(f"{filepath.name}:{lineno}: parse error — {exc}") from exc
            records.append(CsvRecord(
                account=account, txn_date=txn_date, post_date=post_date, amount=amount,
                description=description, category=category, running_balance=None,
                csv_source=filepath.name, csv_line=lineno,
            ))
    records.reverse()
    return records


def parse_citi(filepath: Path, account: str) -> list:
    """Citi CSV: Status,Date,Description,Debit,Credit.

    Debit = purchase (positive), Credit = payment/refund (negative). Citi expresses both
    from the "owed" perspective; negate to get the liability-posting sign (purchase → < 0).
    Single date column (no separate post date).
    """
    records = []
    with open(filepath, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for lineno, row in enumerate(reader, start=2):
            try:
                d = datetime.strptime(row["Date"].strip(), "%m/%d/%Y").date()
                debit = row.get("Debit", "").strip()
                credit = row.get("Credit", "").strip()
                if debit and credit:
                    raise ValueError("row has both Debit and Credit populated")
                if not debit and not credit:
                    raise ValueError("row has neither Debit nor Credit")
                raw = _money(debit) if debit else _money(credit)
                amount = -raw  # negate: Citi positive=charge → liability more negative
                description = row["Description"].strip()
            except (KeyError, ValueError, InvalidOperation) as exc:
                raise ValueError(f"{filepath.name}:{lineno}: parse error — {exc}") from exc
            records.append(CsvRecord(
                account=account, txn_date=d, post_date=d, amount=amount,
                description=description, category=None, running_balance=None,
                csv_source=filepath.name, csv_line=lineno,
            ))
    records.reverse()
    return records


def parse_apple(filepath: Path, account: str) -> list:
    """Apple Card CSV.

    Columns: Transaction Date, Clearing Date, Description, Merchant, Category, Type,
    Amount (USD), Purchased By. Amount sign encodes direction fully (positive = increases
    balance owed, e.g. Purchase / Daily-Cash clawback; negative = decreases, e.g. Payment /
    Credit / refund). Negate to get the liability-posting sign — Type is informational only.
    """
    records = []
    with open(filepath, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for lineno, row in enumerate(reader, start=2):
            try:
                txn_date = datetime.strptime(row["Transaction Date"].strip(), "%m/%d/%Y").date()
                clearing = (row.get("Clearing Date") or "").strip()
                post_date = datetime.strptime(clearing, "%m/%d/%Y").date() if clearing else txn_date
                amount = -_money(row["Amount (USD)"])  # negate: Apple positive=charge
                description = row["Description"].strip()
                category = (row.get("Category") or "").strip() or None
            except (KeyError, ValueError, InvalidOperation) as exc:
                raise ValueError(f"{filepath.name}:{lineno}: parse error — {exc}") from exc
            records.append(CsvRecord(
                account=account, txn_date=txn_date, post_date=post_date, amount=amount,
                description=description, category=category, running_balance=None,
                csv_source=filepath.name, csv_line=lineno,
            ))
    records.reverse()
    return records


def parse_wells_fargo(filepath: Path, account: str) -> list:
    """Wells Fargo credit-card CSV: DATE, DESCRIPTION, AMOUNT, CHECK #, STATUS.

    Amount sign already matches our convention (purchase < 0, payment > 0) — like the Chase
    credit format, use directly without negation. Single date column; no running balance.
    Newest-first in the file (reversed to oldest-first like the other parsers).
    """
    records = []
    with open(filepath, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        for lineno, row in enumerate(reader, start=2):
            try:
                d = datetime.strptime(row["DATE"].strip(), "%m/%d/%Y").date()
                amount = _money(row["AMOUNT"])
                description = row["DESCRIPTION"].strip()
            except (KeyError, ValueError, InvalidOperation) as exc:
                raise ValueError(f"{filepath.name}:{lineno}: parse error — {exc}") from exc
            records.append(CsvRecord(
                account=account, txn_date=d, post_date=d, amount=amount,
                description=description, category=None, running_balance=None,
                csv_source=filepath.name, csv_line=lineno,
            ))
    records.reverse()
    return records


FORMAT_PARSERS = {
    "chase_deposit": (parse_chase_deposit, "deposit"),
    "chase_credit": (parse_chase_credit, "credit"),
    "citi": (parse_citi, "credit"),
    "apple": (parse_apple, "credit"),
    "wells_fargo": (parse_wells_fargo, "credit"),
}


# ---------------------------------------------------------------------------
# Format-agnostic core.
# ---------------------------------------------------------------------------

def reconcile_deposit(records: list) -> None:
    """Verify the per-row running balance is internally consistent (deposit accounts).

    Invariant (oldest-first): balance[i+1] == balance[i] + amount[i+1]. Raises on first
    mismatch beyond a $0.01 tolerance. This is the self-verifying error-detection gate.
    """
    for i in range(len(records) - 1):
        expected = records[i].running_balance + records[i + 1].amount
        actual = records[i + 1].running_balance
        if abs(expected - actual) > Decimal("0.01"):
            r = records[i + 1]
            raise ValueError(
                f"Running balance mismatch at {r.csv_source}:{r.csv_line} ({r.post_date}): "
                f"prev_balance={records[i].running_balance:.2f} + amount={r.amount:.2f} = "
                f"{expected:.2f}, CSV shows {actual:.2f}"
            )


def merge_chunks(groups: list) -> list:
    """Merge records from multiple chunk files, dropping cross-file boundary overlaps.

    A record in a later group is suppressed only if an earlier group already holds an
    equal count of the same (txn_date, post_date, amount, description). Same-file identical
    rows (e.g. two MTA rides on one day) are both kept.
    """
    seen_counts = {}
    result = []
    for group in groups:
        group_counts = {}
        for r in group:
            key = (r.txn_date, r.post_date, r.amount, r.description)
            group_counts[key] = group_counts.get(key, 0) + 1
        this_group_seen = {}
        for r in group:
            key = (r.txn_date, r.post_date, r.amount, r.description)
            this_group_seen[key] = this_group_seen.get(key, 0) + 1
            if this_group_seen[key] > seen_counts.get(key, 0):
                result.append(r)
        for key, cnt in group_counts.items():
            seen_counts[key] = max(seen_counts.get(key, 0), cnt)
    # Within same date: descending csv_line so older rows (higher line in a newest-first
    # file) precede newer ones — keeps the running-balance walk monotonic.
    result.sort(key=lambda r: (r.post_date, r.txn_date, r.csv_source, -r.csv_line))
    return result


def _esc(s: str) -> str:
    return s.replace("\\", "\\\\").replace('"', '\\"')


def emit_beancount(records: list, output_path: Path, slug: str) -> int:
    """Write backfill transactions (post_date < SEAM) to a beancount file. Returns count."""
    backfill = [r for r in records if r.post_date < SEAM]
    lines = [
        f"; backfill/{slug}.beancount — CSV backfill, post_date < {SEAM}",
        "; Generated by importers/backfill_importer.py — replace disposition, re-run to regenerate",
        f"; {len(backfill)} transactions",
        "",
    ]
    for r in backfill:
        cat = categorize(r.description, source_account=r.account, amount=r.amount) \
            or "Expenses:Uncategorized"
        lines.append(f'{r.post_date} * "{_esc(r.description)}"')
        lines.append(f'  csv_source: "{r.csv_source}"')
        lines.append(f'  csv_line: {r.csv_line}')
        lines.append(f'  {r.account}  {r.amount:.2f} USD')
        lines.append(f'  {cat}')
        lines.append("")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text("\n".join(lines))
    return len(backfill)


def process_account(slug: str, entry: dict, bronze_dir: Path) -> dict:
    """Parse, reconcile, and emit one logical account. Returns a summary dict."""
    account = entry["account"]
    fmt = entry["format"]
    if fmt not in FORMAT_PARSERS:
        raise ValueError(f"{slug}: unknown format {fmt!r}. Known: {sorted(FORMAT_PARSERS)}")
    parser, kind = FORMAT_PARSERS[fmt]

    groups = []
    for filename in entry["files"]:
        filepath = bronze_dir / filename
        if not filepath.exists():
            raise FileNotFoundError(f"Bronze file not found: {filepath}")
        groups.append(parser(filepath, account))

    all_records = merge_chunks(groups)
    summary = {"slug": slug, "account": account, "total_rows": len(all_records)}

    if kind == "deposit":
        reconcile_deposit(all_records)
        summary["reconciled"] = "running_balance_ok"

    n = emit_beancount(all_records, OUTPUT_DIR / f"{slug}.beancount", slug)
    backfill = [r for r in all_records if r.post_date < SEAM]
    summary["written"] = n
    summary["date_range"] = (
        f"{backfill[0].post_date} to {backfill[-1].post_date}" if backfill else "empty"
    )
    if backfill:
        summary["required_pad_date"] = str(backfill[0].post_date - timedelta(days=1))
    return summary


def discover_manifests(institution: Optional[str]) -> list:
    """Return [(institution_name, manifest_dict, bronze_dir)] for the requested scope."""
    if institution:
        paths = [BRONZE_ROOT / institution / "manifest.json"]
    else:
        paths = [Path(p) for p in sorted(glob.glob(str(BRONZE_ROOT / "*" / "manifest.json")))]
    out = []
    for p in paths:
        if not p.exists():
            raise FileNotFoundError(f"Manifest not found: {p}")
        out.append((p.parent.name, json.load(open(p)), p.parent))
    return out


def main():
    ap = argparse.ArgumentParser(description="CSV → beancount backfill importer")
    ap.add_argument("--institution", help="Limit to one institution (bronze subdir name)")
    ap.add_argument("--account", help="Limit to one account slug")
    args = ap.parse_args()

    print(f"Seam: backfill < {SEAM} | SimpleFin >= {SEAM}")
    print(f"Output: {OUTPUT_DIR}/\n")

    any_error = False
    pad_updates = []
    for inst, manifest, bronze_dir in discover_manifests(args.institution):
        accounts = manifest["accounts"]
        if args.account:
            accounts = {k: v for k, v in accounts.items() if k == args.account}
            if not accounts:
                continue
        print(f"[{inst}]")
        for slug, entry in accounts.items():
            try:
                s = process_account(slug, entry, bronze_dir)
                status = "✓" if "reconciled" in s else " "
                print(f"  [{status}] {slug}: {s['written']} txns  {s['date_range']}")
                if "required_pad_date" in s:
                    pad_updates.append((s["account"], s["required_pad_date"]))
            except Exception as exc:
                print(f"  [!] {slug}: FAILED — {exc}", file=sys.stderr)
                any_error = True

    if pad_updates:
        print("\nPad dates for ledger/accounts/accounts.beancount (move each existing pad here;")
        print("bean-check will flag any that are unused → then $0 opening, remove the pad):")
        for account, pad_date in pad_updates:
            print(f"  {pad_date} pad {account}  Equity:Opening-Balances")

    print()
    if any_error:
        sys.exit(1)
    print("Next: update pad dates, add backfill includes to main.beancount, run bean-check.")


if __name__ == "__main__":
    main()
