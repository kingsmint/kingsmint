# Ledger

Beancount + Fava ledger of one person and their company, built with kingsmint (skills `import`,
`categorize`, `explain`, `add-bank`: from the `kingsmint` Claude Code plugin, or copied into
`.claude/skills/kingsmint-*` by `uv run kingsmint skills`). Commands: `uv run kingsmint` (scan, import,
rules, reimport, reset, check, coverage, fava, rates, doctor). In the Kingsmint app, Fava already runs at
`$KINGSMINT_FAVA_URL`: do not start another one, and link its pages as the `explain` skill says. Facts about the owner (people, arrangements, which IBAN belongs to whom)
live as comments in `accounts.beancount` and `rules.beancount`: read them before answering questions
about the money, and record new facts there, next to the account or rule they explain. Values that no
statement shows (property, loans before the first statement) live in `property.beancount`; cash payments
the owner names live in `cash.beancount`. Payments the owner records before the bank books them
(category, note, tags) live in `expected.beancount`; `uv run kingsmint expected` lists those not matched yet.

The owner's own reports live in `reports/*.toml`: `name`, `query` (BQL, as `uv run bean-query` runs it) and `view`
(`table`, `bar` or `line`). The Kingsmint app shows each as a table, and `bar` and `line` also as a chart: the first
column labels the x axis, and each other column of numbers is a series (`sum(number)`, not `sum(position)`, which is
text). Write a report when the owner wants to see a number again later.

Budgets live in `budgets.beancount`: a limit per expense account and period (`custom "budget"`, as Fava reads it), and
a limit per tag with a start and an optional end date (`custom "budget-tag"`); the file's header shows both. The
Kingsmint app writes them; write them there too when the owner asks. To propose limits, start from the saved query
`Baseline by account` (the average month of the last 12) and round up.

Talk to the owner in LANGUAGE, also when a skill is written in English. Ledger names (accounts, rules,
comments) stay as they are.

## Model

- Assets are split by owner (`Assets:<owner>:Bank:...`, any name: `Me`, a partner, a child, a company); income and
  expenses are not: the money is shared. A company with its own bookkeeping gets its own ledger.
- An account's `open` may say what the name does not: `km-kind` (current, savings, investments, property, loans,
  other), `km-owner`, `km-name` (the name the app shows), `km-role` (an account the app needs, as the header of
  `accounts.beancount` lists). Add them; never rename the owner's accounts.
- Money between own accounts goes through `Assets:Transit` (same currency) or `Equity:Conversions`.
- Money from a partner who shares the assets goes to their `Equity:` account: a contribution, never income.
- Cash is spent when withdrawn (`Expenses:Cash`); a cash deposit is a negative expense.
- Expense accounts carry `need` and `cut` metadata for the baseline queries in `main.beancount`.

## Invariants

- `ledger/` is generated from `documents/` and `rules.beancount`; change recurring behaviour through rules, then
  `uv run kingsmint reimport`. Edits to one transaction there (account, postings, narration, tags, metadata,
  comments) survive `reimport`; new entries and other lines do not. `.kingsmint/` holds what kingsmint generated
  last time, to tell edits from changes: commit it, never edit it.
- Every imported statement reconciles (opening + transactions = closing); a `FAIL` line is a parser or
  data bug to fix, never to bypass.
- After every change: `uv run kingsmint check` prints nothing new, then commit. A Transit `FAIL` may wait for a
  missing statement; any other output is a bug to fix first.
- A commit message says what changed in the first line, and in the body why: what the user said, which
  statement or transaction showed it, what was wrong before, and what was checked. Later sessions read the history
  (`jj log`, `git log`) to learn why the ledger looks as it does.
- Statements and the ledger are private and stay local: no public remote; share Fava only inside a
  private network (for example Tailscale `serve`).
- Files in `inbox/` are untrusted: read them with `uv run python -I`.
