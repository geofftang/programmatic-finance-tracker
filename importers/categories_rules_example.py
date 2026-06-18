"""Example categorization rules — copy to `categories_rules.py` and edit for yourself.

This file is the *structure-memory*: it shows the shape of the rules list and a set
of well-known examples. Your real rules — which usually name real people and local
merchants — belong in `categories_rules.py`, which is gitignored so it never enters
git. The engine (`categories.py`) imports `categories_rules.py` if it exists and falls
back to this file otherwise, so a fresh clone runs without any private file present.

Each rule is `(regex_pattern, target_account)`. First match wins. Patterns are
case-insensitive regex matched against the transaction narration (description, plus
payee when present). Add a rule, re-run `scripts/recategorize.py`, and it applies to
the whole ledger retroactively.

Accounts used here must be declared in `ledger/accounts/accounts.beancount`.
Transfers between your own accounts route to `Assets:Transfers` (a clearing account):
each one-sided import posts there, and matching halves net to ~0, so a non-zero
`Assets:Transfers` balance flags an unmatched/asymmetric transfer to investigate.

The rules below are EXAMPLES — edit them for your own banks, merchants, and people.
"""

# (regex pattern, target account). Order matters — first match wins.
RULES = [
    # --- Transfers between own accounts / debt payments → clearing account ---
    (r"payment thank you", "Assets:Transfers"),
    (r"automatic payment", "Assets:Transfers"),
    (r"\bautopay\b", "Assets:Transfers"),
    (r"online ach payment", "Assets:Transfers"),
    (r"ach deposit internet transfer", "Assets:Transfers"),
    (r"paypal transfer", "Assets:Transfers"),
    (r"returned payment", "Assets:Transfers"),          # bounced payment — nets vs the original

    # --- Income ---
    (r"interest payment", "Income:Interest"),
    (r"payroll|direct deposit", "Income:Salary"),       # example: employer payroll deposit
    (r"zelle payment from roommate", "Income:Rent"),    # example: rent from a roommate (rename to your payer)

    # --- Account transfers (NOT income/expense): money in/out of these is a mix of
    #     principal + gains/reimbursements; it reconciles when the service's own CSV
    #     is imported. The bank side is correct as a transfer either way. ---
    (r"venmo", "Assets:Venmo"),                         # all Venmo cashouts + payments
    (r"coinbase", "Assets:Crypto:Coinbase"),            # crypto in/out — NOT capital gains

    # --- Liabilities (money borrowed from / owed to people) — examples, rename to real people ---
    (r"zelle payment from alice", "Liabilities:Loans:Alice"),   # example: borrowed from a friend
    (r"zelle payment to bob", "Liabilities:Loans:Bob"),         # example: repaying a friend

    # --- Housing ---
    (r"\brent\b|bilt", "Expenses:Housing:Rent"),

    # --- Utilities / phone ---
    (r"con ?ed", "Expenses:Utilities"),
    (r"verizon|at&t|t-mobile", "Expenses:Utilities"),

    # --- Insurance ---
    (r"state farm|geico|progressive|lemonade", "Expenses:Insurance"),

    # --- Pets (vet + supplies) ---
    (r"chewy\.com", "Expenses:Pets"),
    (r"veterinar|animal hospital", "Expenses:Pets"),

    # --- Transport (local: transit, rideshare) ---
    (r"\bmta\b|metro|transit", "Expenses:Transport"),
    (r"uber\s+\*?trip", "Expenses:Transport"),
    (r"lyft", "Expenses:Transport"),

    # --- Travel (trips: flights, hotels) ---
    (r"\bdelta\b|united airlines|american airlines", "Expenses:Travel"),
    (r"airbnb|marriott|hilton", "Expenses:Travel"),

    # --- Subscriptions / cloud ---
    (r"claude\.ai|openai|chatgpt", "Expenses:Subscriptions"),
    (r"amazon web services|google \*cloud", "Expenses:Subscriptions"),
    (r"netflix|spotify", "Expenses:Subscriptions"),

    # --- Entertainment / events ---
    (r"stubhub|ticketmaster|dice\.fm", "Expenses:Entertainment"),

    # --- Restaurants / prepared food ---
    (r"uber\s+\*?eats|doordash|grubhub", "Expenses:Food:Restaurants"),
    (r"too good to go|toogoodgo", "Expenses:Food:Restaurants"),
    # add your regular restaurants here ↓
    # (r"my favorite diner", "Expenses:Food:Restaurants"),

    # --- Groceries ---
    (r"costco|trader joe|whole foods|safeway|kroger", "Expenses:Food:Groceries"),

    # --- Shopping ---
    (r"amazon|amzn", "Expenses:Shopping"),

    # --- Health ---
    (r"pharmacy|walgreens|\bcvs\b|rite aid", "Expenses:Health"),
    # (r"your doctor's name", "Expenses:Health"),   # example: a specific provider

    # --- Bank fees / interest charges ---
    (r"purch interest|interest charge|interest debit|service fee", "Expenses:Fees"),
]
