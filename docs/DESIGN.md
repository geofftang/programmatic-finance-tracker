# Design rationale

Why this system is plain-text Beancount with a read-only SQLite mirror and a SimpleFIN feed, rather than a finance app. This is a sanitized port of the original architecture decision record; the comparison below was made *before* the system was built, across two rounds of cross-model review, so the alternatives are choices that were actually weighed — not a table assembled after the fact to justify a default.

## Problem

Replace a cloud aggregator (broken connections, weak spend visibility, a thin investment view, and no way to query it from an AI agent) with a self-hosted, local-first, privacy-first system whose north-star feature is **semantic querying by an AI agent** — covering both spending and investments — without exposing that agent to the [lethal-trifecta](https://simonwillison.net/2025/Jun/16/the-lethal-trifecta/) (private data + untrusted content + an exfiltration channel, in one context).

## Decision

Plain-text double-entry accounting as the backbone, not an app.

- **Canonical store:** Beancount (`.beancount` text files) — the source of truth.
- **Human GUI (optional):** Fava — a local web UI; git diffs give a free audit trail.
- **AI query surface:** a deterministically generated **read-only SQLite mirror**. LLMs do text-to-SQL on a flat SQLite schema far more reliably than they parse raw ledger files, so the mirror is flattened/denormalized with pre-computed balances.
- **Sync / import:** **SimpleFIN** as the automated importer, run as a *local script*, not a second app. Per-account fallback to OFX Direct Connect or manual CSV for any institution SimpleFIN doesn't cover.
- **Categorization:** a deterministic rule engine (regex flowchart, first-match-wins). No LLM in the write path.

## Options considered

| Option | Spending | Investments | AI-legibility | Status | Why not (as canonical) |
|---|---|---|---|---|---|
| **Beancount + Fava + SQLite mirror** ✅ | native | native (lots, cost basis, multi-currency, crypto) | files + flattened SQLite | healthy, "boring" | **Chosen** |
| hledger | native | native | looser syntax | healthy | Viable alternative; Beancount wins on Fava + query language + AI/audit fit. Friendlier if you hand-edit a lot. |
| Actual + Ghostfolio (two apps) | excellent | excellent | DB/API ×2 | both maintained | Splits data across two DBs → worsens querying; two maintenance surfaces; no unified view. |
| Firefly III | strong | **none** (defers to Portfolio Performance) | DB/API | maintained | Fails the "both domains in one place" requirement. |
| Maybe Finance | yes | yes | DB/API | **archived 2025** | Dead project; no security patches. |
| Treeline | yes | yes | DuckDB-native | **beta** | Too young to be canonical. |
| Cloud aggregator (export-based) | yes | yes | poor | — | The status quo being replaced; violates local-first; "free" is paid for with your data plus an assets-under-management sales funnel. |

## Why plain-text won (the reframe)

The going-in question was "which finance *app*?" The north star is AI *querying*, and that inverts the evaluation. An app stores data behind a DB or API that the agent has to reverse-engineer; plain-text files **are** the data, and double-entry **guarantees totals balance**, so the agent cannot silently produce wrong sums. Plain-text's usual downside — manual and fiddly — is exactly the work an AI operator absorbs (importing, categorizing, formatting), so the objection that normally sinks plain-text doesn't apply here.

## Sync approach and cost

The US has no free universal consumer bank API (open-banking / CFPB 1033 rules are still rolling out), so automated sync costs *something* — money (an aggregator), effort (manual CSV), or fragility (scraping).

**SimpleFIN over Plaid.** SimpleFIN is read-only by design, more privacy-respecting than Plaid, and has native Beancount importers. At roughly $15/yr the subscription buys connection maintenance and coverage, not software — you re-authenticate (MFA) either way, so the fee only offloads scraper upkeep. Everything else is free: Beancount, Fava, the importers, the SQLite mirror, price data at a monthly cadence, and hosting (your own machine). No tiers, no feature walls.

## Deprecation resilience

A deliberate hedge against any single tool dying:

- **Data:** plain text outlives any one tool. If Beancount development stopped tomorrow, the `.beancount` files still work and port to hledger trivially. Apps trap data in their database.
- **Security:** an unmaintained *app* is dangerous because it's a running networked service (web server, open port, auth, dependencies) that accumulates unpatched CVEs an attacker can reach. **Beancount is a local library/parser** — no listening port, no web surface — so the dead-app CVE classes mostly don't apply (the residual risk is a parser bug on *trusted* input, which is low). The deprecation-security risk therefore lives in the **sync layer**, not the ledger — so that's the part to monitor.

## Security model — built vs. planned

The threat being designed against is the lethal-trifecta: an agent with access to private financial data should never also have the ability to read untrusted content and exfiltrate.

**Built today:**

- The **import/write path is deterministic and non-LLM.** Categorization is a regex rule engine; every ledger write traces to a rule you can read and version-control. No model output reaches the ledger.
- The AI query surface is a **read-only mirror** (`chmod 0444`, regenerated from the ledger). A bad query can't corrupt the source of truth.
- Privacy is a **directory partition**: real ledger, data, account map, and private rules are gitignored and never enter version control. Sharing the system means sharing code and example templates only (this repo), never the data.

**Planned (principle, not yet shipped):**

- A separate **no-egress finance profile** for the query agent, whose tool manifest physically omits any send/web/HTTP capability, with **taint as a hard session boundary** — a session that has read untrusted content can never then load financial data. This is the agentic-query phase and is gated on the broader no-egress profile work; the current system stops at the deterministic mirror, which the agent reads manually.
- Any future ML/LLM categorizer would be **suggestion-only and sandboxed**, never writing to the ledger directly.

## Knowledge layer

A small, capped policy file (target allocation, risk tolerance, account list, category taxonomy, thresholds) is the only finance "knowledge" the agent needs, because questions like "is my allocation on target?" can't be answered without those parameters. General finance theory is excluded, so the agent reasons over your own numbers rather than a textbook.

## Privacy and custody notes

- Decommissioning a prior aggregator means revoking its connections at the source (e.g. an aggregator's own connection manager), not just deleting the app — more than one service may hold a live connection.
- Multi-person/family support is possible (per-person account trees) but raises blast radius and custody responsibility; full-disk encryption and encrypted backups become non-optional the moment another person's data is involved. Out of scope for the single-user system here.

## Consequences

- Migration is cheap — plain text ports anywhere — so future complexity routes to a deliberate re-evaluation against named triggers, not a rebuild.
- Off-site durability comes from encrypted backups of the private data, not from pushing the ledger to a remote. The repository git history would otherwise hold real transactions, which is precisely why the public, shareable artifact is this code-and-templates repo with zero real data.
