"""Deterministic categorization engine — the "flowchart categorizer".

Applies an ordered list of (pattern, account) rules to a transaction narration;
first match wins. This is the engine; the rules themselves live in a separate
module so your real rules (which often name real people and local merchants) stay
private:

  categories_rules.py          your real rules — gitignored, never committed
  categories_rules_example.py  committed examples / template + clone-and-run fallback

`categorize()` imports `categories_rules.py` if present and falls back to the example
rules otherwise, so a fresh clone runs with no private file. To make it yours:
`cp importers/categories_rules_example.py importers/categories_rules.py` and edit.

No LLM in this path — deterministic by design, which keeps automated categorization
safe and auditable (nothing reaches the ledger except via rules you can read and
version-control). Shared by both the importer (new transactions) and
`recategorize.py` (existing ones), so there is exactly one source of categorization
truth.
"""
import re

try:
    from importers.categories_rules import RULES  # your private, gitignored rules
except ModuleNotFoundError:
    from importers.categories_rules_example import RULES  # committed fallback (examples)

_COMPILED = [(re.compile(p, re.IGNORECASE), acct) for p, acct in RULES]


def categorize(narration, payee=None, source_account=None, amount=None):
    """Return the target account for the plug posting, or None to leave Uncategorized.

    narration: transaction description (primary match target)
    payee/source_account/amount: available for future direction- or account-aware rules.
    """
    text = narration or ""
    if payee:
        text = f"{text} {payee}"
    text = re.sub(r"\s+", " ", text)  # normalize runs of whitespace so multi-space bank descriptions match
    for rx, acct in _COMPILED:
        if rx.search(text):
            return acct
    return None
