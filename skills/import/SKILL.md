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
1. When `.kingsmint/psd2/` has `*.consent` files, run `uv run kingsmint psd2 fetch` first: it puts the banks' new
   days in `inbox/`. A `FAIL` or `WARN` line does not stop the import; tell the user and go on:
   - `the bank's limit of daily access`: that bank waits until tomorrow; the next fetch gets the missed days.
   - `the consent expired or was revoked`: connect that bank again (see "Connect a bank" below).
   - `HTTP 429 too many requests` (no bank status): the kingsmint server's limit; fetch again later.
   - `this device has no key`: run `uv run kingsmint psd2 device`, then as for `allowlist`.
   - `allowlist: <fingerprint>`: this device is not allowed on the kingsmint server; give the user the
     fingerprint for the server's operator, and go on with statements only.
   - `not an account in accounts.beancount`: the consent includes an account the ledger does not track. Ask the
     user whether to add it ("Accounts from statements" below); otherwise leave it.
   Lines `pending …` are card payments not booked yet. Ask the user
   about each one without `(expected.beancount:…)`, one at a time, with its date, amount and text: what it was for.
   When they give a category, a note or tags, add it to `expected.beancount` as its header comment shows (the
   account and amount from the line); when they do not know, skip it. `booked` lines come with tomorrow's day file.
   List `inbox/`. Remove exact duplicates (same checksum, or the same text from `kingsmint.pdf.pdf_text`) before importing.
2. Run `uv run kingsmint import`. `nothing to import`: tell the user where to put statements and stop.
   Otherwise every file ends on one line:
   - `ok`: imported and archived to `documents/<account>/` as `<start>_<end>.<IBAN>`.
   - `FAIL … another statement for the same account and period`: two different files for one period.
     Compare them; delete the worse one (from `inbox/` or `documents/`) and import again.
   - `ok … other statements in documents/ have all its days`: nothing new. Statements of one account may overlap (a
     year and its months, two exports): each day comes from one of them, and edits stay.
   - `FAIL … one of those cannot be read`: an archived statement with the same days fails to parse, and nothing was
     changed. Run `uv run kingsmint scan documents` to find it, fix its parser (`add-bank`), import again.
   - `skip … that file's statement is not in documents/`: `ledger/` has those days from a statement that is gone.
     Ask the user for that statement and import both; `--force` replaces the old file, when the line offers it.
   - `FAIL … is not in documents/, and an import beside an old bookkeeping`: the same, and nothing was imported. Never
     use `--force` here before the user agrees: the payments of the named files leave the ledger.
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
4. Run `uv run kingsmint check`. A failing `balance` usually means a missing statement month; find the gap. Without a
   gap, on the day where one of two overlapping statements takes over, they give a payment different dates: compare them
   around that day, and move the one that the other can replace out of `documents/`, then `uv run kingsmint reimport`.
   On the account's first statement it means the account had money before the oldest statement: add
   `<open date> pad <account> Equity:Opening-Balances` under its `open` (not for an account that
   `documents/Books/` has: `kingsmint reimport` books that difference).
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
- The owner's own bookkeeping (a spreadsheet, a GnuCash book, an export of another program): its old years can join the
  ledger without doubling the statements. Follow `old-bookkeeping.md` beside this file.
- Anything else (an insurance policy, a warranty): tell the user what it is and leave it in `inbox/` until they say.

`<name>` is short, ASCII, without spaces (`lidl`, `purchase-contract`). A file named `<YYYY-MM-DD>.<name>` in
`documents/` is a document, not a statement: `kingsmint reimport` prints `skip … a document` and does not read it, so
never give a statement such a name. `kingsmint check` fails when a
`document…:` value names a file that is not in the folder of one of the entry's accounts.

## Connect a bank (PSD2)

When the user wants the bank's data without downloading statements, and `.kingsmint/psd2/server.json` is missing: ask
for the kingsmint server's address, run `uv run kingsmint psd2 device <address>`, and give the user the fingerprint it
prints for the server's operator to allow. Then `uv run kingsmint psd2 banks <country>` lists
the banks. `uv run kingsmint psd2 connect <bank id>` opens the bank in the user's browser and waits up to 10
minutes (run it with a timeout that long): tell the user to confirm at the bank. It ends with `consent in …` when the
bank's page has handed the answer over. On `has not confirmed`, ask whether the user is done at the bank, and run the
`psd2 complete <consent id>` it prints, which waits again. When the bank's last page says kingsmint did not get the
answer, ask for that page's address and run `uv run kingsmint psd2 complete <consent id> "<address>"`. On `the bank
refused the consent`, connect again. Statements stay the master: a statement imported later replaces the bank's days,
with the same ids.

A consent ends after 90 to 180 days, set by the bank. To renew it, connect the same bank again; after `complete`
says `consent in …`, delete the old `.consent` file and its `.fetched` file.

## Accounts from statements

To rename an account later, or move it to the other owner, run `uv run kingsmint rename <old> <new>`.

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
