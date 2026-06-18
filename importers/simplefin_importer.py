"""
SimpleFin → Beancount beangulp importer.
Single importer handles all accounts from one JSON dump.
Reads data/simplefin-YYYY-MM-DD.json produced by scripts/fetch-simplefin.py.
"""
import json
import os
import re
from decimal import Decimal, InvalidOperation
from datetime import datetime

from beancount.core import data, amount as amount_mod
import beangulp
from beangulp.extract import DUPLICATE

# Data contract — fields the importer requires from each SimpleFin record. If SimpleFin
# (or the fetch script) drops/renames one, fail loud instead of silently producing $0/null
# postings. Empirically every field below is present on 100% of records in real dumps.
REQUIRED_ACCOUNT_KEYS = ("id", "currency", "transactions")
REQUIRED_TXN_KEYS = ("id", "amount", "description")


def _require_keys(record, keys, context):
    """Raise ValueError if any required key is absent (schema-drift guard)."""
    missing = [k for k in keys if k not in record]
    if missing:
        raise ValueError(
            f"SimpleFin schema drift: {context} missing required field(s) {missing}. "
            f"Refusing to import to avoid silent data loss. Present keys: {sorted(record)}"
        )


class SimpleFINImporter(beangulp.Importer):
    """Extract transactions for all mapped accounts from a SimpleFin JSON dump."""

    def __init__(self, account_map: dict):
        # account_map: {simplefin_id: {"beancount_account": str, "default_expense": str}}
        self._account_map = account_map

    @property
    def name(self) -> str:
        return "simplefin.AllAccounts"

    def identify(self, filepath: str) -> bool:
        return bool(re.match(r"simplefin-\d{4}-\d{2}-\d{2}\.json$", os.path.basename(filepath)))

    def account(self, filepath: str) -> str:
        # Required by beangulp; used for archiving only
        return "Assets"

    def extract(self, filepath: str, existing: data.Entries) -> data.Entries:
        with open(filepath) as f:
            raw = json.load(f)

        if "accounts" not in raw:
            raise ValueError(
                "SimpleFin schema drift: top-level 'accounts' key missing — refusing to "
                f"import. Present keys: {sorted(raw)}"
            )

        entries = []
        for acc in raw["accounts"]:
            acc_id = acc.get("id", "")
            cfg = self._account_map.get(acc_id)
            if not cfg:
                continue  # account we don't ingest — not our contract to enforce

            _require_keys(acc, REQUIRED_ACCOUNT_KEYS, f"account {acc_id!r}")
            beancount_account = cfg["beancount_account"]
            default_expense = cfg["default_expense"]
            currency = acc["currency"]

            for txn in acc["transactions"]:
                _require_keys(txn, REQUIRED_TXN_KEYS,
                              f"account {acc_id!r} txn {txn.get('id', '?')!r}")
                txn_id = txn["id"]
                date_str = txn.get("posted") or txn.get("transacted_at")
                if not date_str:
                    raise ValueError(
                        f"SimpleFin data error: txn {txn_id!r} has neither 'posted' nor "
                        "'transacted_at' — cannot date the transaction."
                    )

                try:
                    txn_date = datetime.fromisoformat(date_str).date()
                except ValueError as exc:
                    raise ValueError(
                        f"SimpleFin data error: txn {txn_id!r} date {date_str!r} is not ISO format."
                    ) from exc

                try:
                    raw_amount = Decimal(str(txn["amount"]))
                except InvalidOperation as exc:
                    raise ValueError(
                        f"SimpleFin data error: txn {txn_id!r} amount {txn['amount']!r} is not numeric."
                    ) from exc

                amt = amount_mod.Amount(raw_amount, currency)
                payee = txn.get("payee_name") or None
                narration = txn.get("description", "")

                meta = data.new_metadata(filepath, 0)
                meta["simplefin_id"] = txn_id

                entry = data.Transaction(
                    meta=meta,
                    date=txn_date,
                    flag="*",
                    payee=payee,
                    narration=narration,
                    tags=frozenset(),
                    links=frozenset(),
                    postings=[
                        data.Posting(beancount_account, amt, None, None, None, None),
                        data.Posting(default_expense, None, None, None, None, None),
                    ],
                )
                entries.append(entry)

        entries.sort(key=lambda e: e.date)
        return entries

    def deduplicate(self, entries: data.Entries, existing: data.Entries) -> None:
        """Mark duplicates by exact SimpleFin transaction id, not fuzzy matching.

        SimpleFin assigns every transaction a stable unique id, stored on each
        extracted entry as meta['simplefin_id']. Keying dedup on that id is
        deterministic and immune to the recurring-identical collapse that
        beangulp's default similarity matcher causes — e.g. several genuinely
        distinct $1.50 MTA rides on nearby dates all matching one prior ride and
        being silently dropped. An extracted entry is a duplicate iff its
        simplefin_id already exists in the ledger.

        Entries without a simplefin_id (none expected from SimpleFin) are left
        unmarked rather than fuzzy-matched, so nothing is dropped on a guess.
        """
        existing_ids = {
            e.meta["simplefin_id"]: e
            for e in existing
            if isinstance(e, data.Transaction)
            and e.meta
            and e.meta.get("simplefin_id")
        }
        for entry in entries:
            sfid = entry.meta.get("simplefin_id") if entry.meta else None
            if sfid and sfid in existing_ids:
                entry.meta[DUPLICATE] = existing_ids[sfid]
