---
name: import
description: Import bank and broker statements from inbox/ into the ledger. Use when the user adds statements, asks to import, or asks which statements are missing.
---

# Import statements

Write every message to the user, also short progress notes, in the language that `CLAUDE.md` names,
or else in the language the user writes in.

0. In the plugin (this file is not in the ledger's `.claude/skills/`), match the ledger's kingsmint to it: read
   `version` in `${CLAUDE_PLUGIN_ROOT}/.claude-plugin/plugin.json`. When `pyproject.toml` takes kingsmint from `git`
   without `tag = "v<version>"`, run `uv add "git+https://github.com/kingsmint/kingsmint" --tag v<version>`; a `path`
   source is a checkout the user develops, leave it. A copy in the ledger comes from the ledger's own kingsmint:
   skip this match. Then, in both cases, run `uv run kingsmint upgrade --apply`: it makes the changes of the newer
   versions that kingsmint can make itself. When it printed `applied the ledger changes of kingsmint …`, commit
   `Upgrade the ledger to kingsmint <version>` with those versions in the body. When it lists changes, they need you:
   propose them to the user in one message, in plain words, with the why. After the user agrees, apply them so that
   the owner's own edits stay, run `uv run kingsmint upgrade --done`, and commit `Upgrade the ledger to kingsmint
   <version>` with the changes and their why in the body. When the user declines, go on without them.
1. List `inbox/`. Remove exact duplicates (same checksum, or the same text from `kingsmint.pdf.pdf_text`) before importing.
2. Run `uv run kingsmint import`. `nothing to import`: tell the user where to put statements and stop.
   Otherwise every file ends on one line:
   - `ok`: imported and archived to `documents/<account>/` as `<start>_<end>.<IBAN>`.
   - `FAIL … another statement for the same account and period`: two different files for one period.
     Compare them; delete the worse one (from `inbox/` or `documents/`) and import again.
   - `skip … exists`: the month is already imported. Compare the two statements; when the new one is
     the better source (full month, newer layout), rerun with `--force`.
   - `skip … unknown bank`: no parser matches. Read the file first: a bank statement goes to the `add-bank` skill;
     anything else (a receipt, a contract, an invoice) is under "Files that are not statements" below.
   - `FAIL … sum`: the parser misread a row. Fix the parser with the `add-bank` skill.
   - A file in `inbox/` that `kingsmint import` did not name (not a PDF or CSV, such as an Excel file): see "Files
     that are not statements" below.
   - `FAIL … no account with iban` (PDF), `FAIL … must start with an IBAN` (CSV), or `no account with
     ibkr` (broker): a new account. Run `uv run kingsmint scan`, propose the account as "Accounts from
     statements" below describes, and add its `open` when the user confirms. Import again.
   Lines about payments in `expected.beancount` come besides: `ok   expected …` matched one to its
   booking; tell the user which payment got its category.
3. Run `uv run kingsmint expected` after every import, also without a WARN line: a cancelled payment has no
   candidate and gives no WARN. Go through the payments it lists with the user, one at a time: the payment (date,
   amount, the user's note), then each candidate (date, amount, the bank's text). Do not choose for the user.
   - They confirm a candidate: write `matched: "<id>"` under the entry.
   - `stale` and they say it was cancelled or paid another way: delete the entry.
   - `waiting` and no candidate fits: leave it; the booking may come with the next statement.
   Then run `uv run kingsmint reimport` once, and `uv run kingsmint expected` again to show what is left.
4. Run `uv run kingsmint check`. A failing `balance` usually means a missing statement month; find the gap.
   On the account's first statement it means the account had money before the oldest statement: add
   `<open date> pad <account> Equity:Opening-Balances` under its `open`.
   `FAIL Assets:Transit`: a transfer between own accounts has one side only, because the other
   account's statement for that period is missing. Find which one with step 5. When an account has
   no more statements to import (closed, or history ends), add `statements_until` to its `open`.
5. Run `uv run kingsmint coverage` and report it: per account, the first and last imported day,
   every `missing` period (between statements, and from the last one to the end of last month), and
   the accounts `never imported`. These are what the user must download next.
6. Run the `categorize` skill on the new transactions.
7. Commit: `Import <banks> <months>`.

## Files that are not statements

A receipt, a contract, an invoice, a payslip, a bank's export, the owner's own spreadsheet. `ledger/` holds only what
the statements show, so such a file never becomes a second transaction for a payment that a statement shows. Read it
(`uv run python -I`), tell the user what it is and what you propose, and change nothing before they agree:

- A receipt or an invoice of a payment that a statement shows (card, transfer): find the transaction by date and
  amount (the `categorize` skill, "Editing one transaction"). Move the file to
  `documents/<the bank account, with / for :>/<date>.<name>.<ext>` and add `document-receipt: "<that file name>"` to
  the transaction in `ledger/`; its `document:` names the statement and stays. When the receipt shows another
  category, change it in the same edit. Split the payment into several categories only when the user asks. The
  statement with the payment is not imported yet: an entry in `expected.beancount`; the file stays in `inbox/` until
  the import books the payment.
- A receipt of a payment in cash: an entry in `cash.beancount`, as its example shows; the file goes to
  `documents/Expenses/Cash/<date>.<name>.<ext>`.
- A payslip: link it to the salary like a receipt. Split gross pay, tax and contributions only when the user asks.
- A purchase or loan contract (a flat, a car, a mortgage): propose the entries in `property.beancount` (the asset at
  its price, a loan from before the first statement) and the category of its payments in the statements: the asset
  or the loan, not an expense (the `categorize` skill, step 4). The file goes to
  `documents/<the asset or loan account, with / for :>/<date signed>.<name>.<ext>`, named by `document:` on the entry
  in `property.beancount`.
- A bank's export (an Excel file or similar): convert it to CSV as the `add-bank` skill expects and import it.
- The owner's own bookkeeping: propose categories and rules from it with the `categorize` skill, write none of its
  transactions into `ledger/` (they would not reconcile and would double the statements), and leave the file in
  `inbox/` until the user says what to do with it.
- Anything else (an insurance policy, a warranty): tell the user what it is and leave it in `inbox/` until they say.

`<name>` is short, ASCII, without spaces (`lidl`, `purchase-contract`). A file named `<YYYY-MM-DD>.<name>` in
`documents/` is a document, not a statement: `kingsmint reimport` prints `skip … a document` and does not read it, so
never give a statement such a name. `kingsmint check` fails when a
`document…:` value names a file that is not in the folder of one of the entry's accounts.

## Accounts from statements

`uv run kingsmint scan` prints one line per file: bank, IBAN (or broker account), currency, period,
`holder`, `type`, and the account it belongs to, or `NEW`. Derive each new account from it:

- Owner: any name, in ASCII without spaces. Use the owners `accounts.beancount` already has; for a new one,
  `Me` for the user, `Co` for the user's company (`s.r.o.`, `a.s.`, `spol.`, `GmbH`, `Ltd`, `Inc`, ...),
  the first name for another person (a child's account: `Assets:Jana`). A joint holder ("A and B") is the user's
  owner; the other person is a partner who shares the assets: propose `Equity:<First name>` for the money they
  send. Income and expenses are not split by owner. A company with its own bookkeeping belongs in its own ledger:
  ask before adding its accounts.
- Name: `Assets:<owner>:Bank:<Bank>:<Kind>`. `<Bank>` is the short name people use, in ASCII (`VUB`,
  `Tatra`, `Fio`). `<Kind>` comes from `type` and the currency: `Current` for a current account,
  `Savings` for a savings account, the currency code (`USD`) for a second currency at the same bank and
  owner. A broker is `Assets:<owner>:Investments:<Broker>:Cash` with `ibkr` metadata, plus
  `:Securities "FIFO"` next to it; `<Broker>` is `IBKR` or the introducing broker such as `Lynx`.
- An account history CSV has no holder. Import the PDFs first, then look for transfers to its IBAN:
  `uv run bean-query -q main.beancount "SELECT date, account, payee, narration, position WHERE entry_meta('iban') = '<IBAN>'"`.
  The user's own name or "Sporenie" from their account shows the owner and the kind.
- A ledger with its own names (the user's own Beancount files, another language, no owner part such as
  `Assets:Checking`): keep them, and never rename an account. Where a name does not show the kind or the owner,
  add metadata to the account's `open`: `km-kind` (`current`, `savings`, `investments`, `property`, `loans`,
  `other`), `km-owner` (any name), and `km-name` for the name the Kingsmint app shows. An account with a role the
  app needs under another name (cash, opening balances: the header of `accounts.beancount` lists the roles) gets
  `km-role`. The accounts the importer writes keep their names: `Assets:Transit`, `Expenses:Bank:Fees`, the
  `Uncategorized` accounts.

Ask the user, in one numbered list, only when the statements cannot show it: no holder and no
transfers, two accounts that would get the same name (ask for a short name), or a type that is neither
current nor savings. Write what they said as a comment next to the `open`.

Done when every inbox file is `ok` or explained to the user, the check prints nothing (or only a
Transit `FAIL` whose missing statement the user was told to download), and the coverage gaps are reported.
