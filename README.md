# programmatic-finance-tracker

Private, self-hosted personal finance that maintains itself through code instead of discipline — automated read-only bank sync, deterministic rule-based categorization, and a plain-text double-entry ledger an LLM can query over SQL. No cloud aggregator holding your data, no manual spreadsheet.

Built for my own finances (and a couple of friends') to replace a cloud aggregator with broken bank connections and no real spend visibility. This public version runs entirely on **synthetic data** (see [Synthetic data](#synthetic-data)), so it clones and runs with zero credentials — no real transactions, tokens, or account numbers are in this repo or its history.

```
SimpleFIN sync + CSV backfill → beancount ledger (plain-text, source of truth) → read-only SQLite mirror → LLM text-to-SQL · Fava web UI
```

The design rationale — a 7-option comparison, why plain-text won, the security model — lives in [docs/DESIGN.md](docs/DESIGN.md).

---

## How it works

The ledger is plain-text [Beancount](https://beancount.github.io/): double-entry accounting in version-controlled `.beancount` files. The files *are* the data, and double-entry guarantees every transaction balances, so nothing can silently appear or vanish. Two import paths feed it:

- **SimpleFIN sync** (`scripts/fetch-simplefin.py` → `importers/import.py`) — the ongoing path. Pulls a read-only JSON dump from [SimpleFIN Bridge](https://bridge.simplefin.org) and extracts beancount transactions via [beangulp](https://github.com/beancount/beangulp), deduplicating on each transaction's stable SimpleFIN id.
- **CSV backfill** (`importers/backfill_importer.py`) — the one-time history path. A format-agnostic core plus thin per-bank parsers (Chase / Citi / Apple Card / Wells Fargo) read exported CSVs, normalize them to one signed convention, and write the historical tail. The two paths meet at a date *seam* so neither double-counts the other.

Categorization is a deterministic regex flowchart (`importers/categories.py`), first-match-wins, shared by both the importer and the retroactive `scripts/recategorize.py` — so there's exactly one source of categorization truth, and **no LLM ever writes to the ledger**.

For querying, `scripts/build_sqlite_mirror.py` deterministically projects the ledger into a flattened, read-only SQLite file (`data/finance.db`, `chmod 0444`) with pre-computed balances. LLMs do text-to-SQL on a flat SQLite schema far more reliably than they parse raw ledger files, and the mirror is a derived artifact — regenerate it any time; the ledger stays authoritative. [Fava](https://github.com/beancount/fava) serves the same ledger as a human web UI.

## Why this stack

Each choice, with its exit cost (full evaluation in [docs/DESIGN.md](docs/DESIGN.md)):

- **Beancount plain-text over a finance app** — the AI query surface inverts the usual "which app?" question: apps trap data behind a DB/API the agent must reverse-engineer, whereas plain-text files are queryable as-is and double-entry guarantees totals balance. Ports to hledger trivially if Beancount is ever abandoned.
- **SimpleFIN over Plaid** — read-only by design, more privacy-respecting, native beancount importers, ~$15/yr for connection maintenance. Per-account fallback to OFX or manual CSV, so no single point of lock-in.
- **Read-only SQLite mirror as the AI surface** — text-to-SQL on a flat schema is the reliable path for an LLM; the mirror is regenerated from the ledger and never authoritative, so a wrong query can't corrupt anything.
- **Deterministic regex categorizer (no LLM in the write path)** — every ledger write traces to a rule you can read and version-control, and the query agent never touches the import path (keeping it off the [lethal-trifecta](https://simonwillison.net/2025/Jun/16/the-lethal-trifecta/) attack surface).

## Running locally

Clones and runs with **no credentials** — the test suite and the demo below use only synthetic data.

**Prerequisites:** Python 3.11+.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# 16 tests, all green on a fresh clone — synthetic fixtures, no real data
.venv/bin/python -m pytest -q

# see the human GUI immediately, on the synthetic fixture ledger
.venv/bin/fava tests/fixtures/ledger/main.beancount   # → http://localhost:5000
```

### Pointing it at your own accounts

The privacy boundary is a clean directory partition: your real data (`data/`, `ledger/`, `importers/account-map.json`, `importers/categories_rules.py`, `.env`) is gitignored and never enters git. You fill in the plug-in slots from the committed `.example` templates.

**1 — SimpleFIN setup** (one time):

```bash
cp .env.example .env
# Sign up at https://bridge.simplefin.org, connect your banks, and copy the one-time setup token.

.venv/bin/python scripts/setup-simplefin.py        # paste the token → exchanges it for a read-only access URL, saved to .env
.venv/bin/python scripts/list-simplefin-accounts.py   # prints each account's SimpleFIN id + balance
```

**2 — Map accounts to your ledger:**

```bash
cp importers/account-map.example.json importers/account-map.json
# Edit: paste the ACT-… ids from the step above and name each beancount account
# (e.g. Assets:Cash:MyBank:Checking, Liabilities:CreditCard:MyBank:Rewards).
```

**3 — Sync, categorize, query:**

```bash
.venv/bin/python scripts/fetch-simplefin.py          # → data/simplefin-YYYY-MM-DD.json (--lookback-days, default 45; run daily via cron/launchd)
.venv/bin/python importers/import.py extract --existing ledger/main.beancount data/simplefin-*.json
#   ↑ extracts deduplicated beancount entries; review, then append to your ledger/transactions/

cp importers/categories_rules_example.py importers/categories_rules.py   # then edit for your banks/merchants
.venv/bin/python scripts/recategorize.py             # applies the rules across the whole ledger, retroactively

.venv/bin/python scripts/build_sqlite_mirror.py      # → data/finance.db (read-only) for LLM text-to-SQL
```

Your ledger structure (account declarations, `main.beancount` includes) is yours to create — `tests/fixtures/ledger/main.beancount` shows the expected shape. The backfill importer reads bank CSV exports placed under `data/bronze/<institution>/` with a small `manifest.json`; see its module docstring for the format.

## Tests

The suite is **hermetic** — it runs entirely against committed synthetic fixtures, so `pytest` is green on a fresh clone with no real ledger present. The invariants are chosen to catch silent appear/vanish-money bugs that a clean parse or a green import would miss:

- **`test_double_entry_conserved`** — every posting across the ledger sums to ~0 per currency. If money silently appears or vanishes, this fails.
- **`test_clearing_residual_nets_to_zero`** — `Assets:Transfers` (the clearing account every inter-account transfer routes through) must net to ~0; a nonzero residual means an unmatched or one-sided transfer slipped in.
- **`test_reimport_is_idempotent` + `test_fresh_id_recurring_identical_not_collapsed`** — re-importing a dump already in the ledger yields **0 net-new entries**, *and* a genuinely new transaction with the same date/amount/description as an old one is never collapsed. This is the property the SimpleFIN-id dedup buys over beangulp's default fuzzy matcher (which silently drops, say, three separate $1.50 subway rides as "duplicates").
- **`test_*_raises` (schema contract)** — the importer fails loud on SimpleFIN schema drift (a missing/renamed `amount`, `id`, or top-level `accounts` key) instead of writing $0 or null postings.
- **`test_mirror_s1_matches_ledger`** — the SQLite mirror's spending-by-category projection equals the ledger's, to the cent. If the AI's query surface disagrees with the source of truth, every answer it gives is wrong.
- **`test_*_negates_*` (parser sign conventions)** — each bank parser maps its CSV to the canonical sign (purchase posts negative to a liability, payment positive). A silent flip here would double or zero out a whole category and pass every other test, so each parser is pinned against a canned two-row CSV verified against a real export.

```bash
.venv/bin/python -m pytest -q     # → 16 passed
```

## What the guards catch

This is a personal tool, not a client engagement, so the "outcomes" are the failure classes the design prevents rather than a list of dollars saved — each one is demonstrated by a named test above, on synthetic data:

- **Recurring-identical collapse** — keying dedup on the bank-assigned SimpleFIN id (not fuzzy date+amount) means legitimately repeated charges survive re-import. The fuzzy default would have dropped them.
- **Silent schema drift** — a renamed or missing source field stops the import with a loud error instead of quietly producing zero-value postings that balance but are wrong.
- **Independent reconciliation oracle** — for deposit accounts, the backfill importer verifies each row against the bank's own running-balance column (`balance[i+1] == balance[i] + amount[i+1]`), catching a misparsed or dropped transaction without trusting the parser to be right.
- **Unmatched transfers** — money moved between your own accounts routes through one clearing account; matching halves net to zero, so any leftover balance is a flag, not a guess.

## Synthetic data

The repo ships no real data. `tests/fixtures/` holds a small fake ledger, a fake account map, and one frozen fake SimpleFIN dump — all invented accounts, amounts, and merchants. The fixture ledger is structurally complete (both legs of every transfer present), so the clearing account nets to exactly 0 and the dedup fixtures' eight transaction ids re-import to 0 net-new. Your real data lives in `data/` and `ledger/`, both gitignored, and never enters git.

## Deliberately out of scope

Noted so each absence reads as a decision, not an oversight:

- **No multi-user / family accounts.** Single-user by design. Multiple people's data raises blast radius and custody responsibility — full-disk encryption and encrypted backups stop being optional — so it's deferred rather than half-built.
- **No real-time/streaming layer.** SimpleFIN is pull-based (no webhooks or push), so you sync on whatever schedule you want — a daily `cron`/`launchd` job is typical. The `--lookback-days` window (default 45) is just how far back each fetch reaches, not a cadence; idempotent `simplefin_id` dedup makes overlapping or frequent pulls safe — re-importing already-seen transactions yields zero net-new, so nothing is missed or double-counted. A streaming layer would add complexity the use case doesn't need.
- **No LLM in the write path.** Categorization is deterministic regex, and the AI only ever reads the SQLite mirror. A model could *suggest* categorizations, but it would be suggestion-only and sandboxed — keeping the ledger fully auditable and the agent off the lethal-trifecta. See [docs/DESIGN.md](docs/DESIGN.md#security-model--built-vs-planned).

## License

[MIT](LICENSE).
