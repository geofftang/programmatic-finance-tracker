"""Dedup regression locks (P1 of architecture-audit-and-hardening).

The importer deduplicates on exact SimpleFin transaction id, not beangulp's
default fuzzy date+amount matcher. These tests pin both properties that change
buys us: re-import is idempotent, AND genuinely-new recurring-identical
transactions are never collapsed (the bug the fuzzy matcher caused).
"""
import copy

from beangulp.extract import DUPLICATE

from importers.simplefin_importer import SimpleFINImporter


def _net_new(entries):
    return [e for e in entries if not (e.meta and DUPLICATE in e.meta)]


def test_reimport_is_idempotent(account_map, ledger, latest_dump):
    """Re-extracting a dump already in the ledger marks everything duplicate → 0 net new."""
    entries, _, _ = ledger
    imp = SimpleFINImporter(account_map)
    extracted = imp.extract(latest_dump, entries)
    assert extracted, "extract returned nothing — fixture/account-map drift"
    imp.deduplicate(extracted, entries)
    assert _net_new(extracted) == [], "re-import produced net-new entries; dedup is not idempotent"


def test_fresh_id_recurring_identical_not_collapsed(account_map, ledger, latest_dump):
    """A new txn with a fresh id but identical date/amount/narration to an existing one
    must NOT be marked duplicate (the recurring-identical collapse the fuzzy matcher caused)."""
    entries, _, _ = ledger
    imp = SimpleFINImporter(account_map)
    extracted = imp.extract(latest_dump, entries)
    clone = copy.deepcopy(extracted[0])
    clone.meta["simplefin_id"] = "TEST-FRESH-ID-not-in-ledger-0001"
    batch = extracted + [clone]
    imp.deduplicate(batch, entries)
    assert DUPLICATE not in clone.meta, (
        "a genuinely-new transaction with a fresh simplefin_id was collapsed as a duplicate"
    )


def test_known_id_is_marked_duplicate(account_map, ledger, latest_dump):
    """An entry whose simplefin_id already exists in the ledger IS marked duplicate."""
    entries, _, _ = ledger
    imp = SimpleFINImporter(account_map)
    extracted = imp.extract(latest_dump, entries)
    imp.deduplicate(extracted, entries)
    assert extracted[0].meta and DUPLICATE in extracted[0].meta
