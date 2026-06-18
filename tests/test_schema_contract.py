"""Source-schema contract guard (P2 of architecture-audit-and-hardening).

The importer must fail loud on SimpleFin schema drift (a renamed/missing field)
instead of silently producing $0 or null postings — the "trusting source schemas
without contracts" anti-pattern. These tests pin that behavior.
"""
import json

import pytest

from importers.simplefin_importer import SimpleFINImporter


def _dump(tmp_path, payload):
    p = tmp_path / "simplefin-test.json"
    p.write_text(json.dumps(payload))
    return str(p)


def _mapped_id(account_map):
    return next(iter(account_map))


def test_missing_amount_raises(account_map, ledger, tmp_path):
    entries, _, _ = ledger
    payload = {"accounts": [{"id": _mapped_id(account_map), "currency": "USD", "transactions": [
        {"id": "X1", "posted": "2026-06-01T00:00:00+00:00", "description": "d"}  # no amount
    ]}]}
    imp = SimpleFINImporter(account_map)
    with pytest.raises(ValueError, match="amount"):
        imp.extract(_dump(tmp_path, payload), entries)


def test_missing_id_raises(account_map, ledger, tmp_path):
    entries, _, _ = ledger
    payload = {"accounts": [{"id": _mapped_id(account_map), "currency": "USD", "transactions": [
        {"amount": "1.00", "posted": "2026-06-01T00:00:00+00:00", "description": "d"}  # no id
    ]}]}
    imp = SimpleFINImporter(account_map)
    with pytest.raises(ValueError, match="id"):
        imp.extract(_dump(tmp_path, payload), entries)


def test_missing_top_level_accounts_raises(account_map, ledger, tmp_path):
    entries, _, _ = ledger
    imp = SimpleFINImporter(account_map)
    with pytest.raises(ValueError, match="accounts"):
        imp.extract(_dump(tmp_path, {"transactions": []}), entries)


def test_non_numeric_amount_raises(account_map, ledger, tmp_path):
    entries, _, _ = ledger
    payload = {"accounts": [{"id": _mapped_id(account_map), "currency": "USD", "transactions": [
        {"id": "X1", "amount": "not-a-number", "posted": "2026-06-01T00:00:00+00:00", "description": "d"}
    ]}]}
    imp = SimpleFINImporter(account_map)
    with pytest.raises(ValueError, match="numeric"):
        imp.extract(_dump(tmp_path, payload), entries)


def test_wellformed_minimal_extracts(account_map, ledger, tmp_path):
    entries, _, _ = ledger
    payload = {"accounts": [{"id": _mapped_id(account_map), "currency": "USD", "transactions": [
        {"id": "OK1", "amount": "1.23", "posted": "2026-06-01T00:00:00+00:00", "description": "d"}
    ]}]}
    imp = SimpleFINImporter(account_map)
    out = imp.extract(_dump(tmp_path, payload), entries)
    assert len(out) == 1
    assert out[0].meta["simplefin_id"] == "OK1"


def test_unmapped_account_is_not_validated(account_map, ledger, tmp_path):
    """An account we don't ingest can be malformed without tripping the guard."""
    entries, _, _ = ledger
    payload = {"accounts": [{"id": "ACT-not-in-our-map", "garbage": True}]}
    imp = SimpleFINImporter(account_map)
    assert imp.extract(_dump(tmp_path, payload), entries) == []
