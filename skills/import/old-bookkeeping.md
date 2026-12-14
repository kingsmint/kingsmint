# The owner's old bookkeeping

An Excel file, a GnuCash book, an export of another program. It becomes a source beside the statements:
`documents/Books/<name>.beancount`, which you write from it. `kingsmint reimport` puts its transactions in
`ledger/Books/`, for each account up to its first statement and in the gaps between statements. On the days of a
statement the bank's row stays, and takes the old category, text and tags. A statement imported later takes over its
days by itself.

## 1. Read it

Read every sheet and every account before you propose anything: `uv run python -I` for GnuCash (a book is XML,
usually in gzip, or an SQLite database) and CSV, `uv run --with openpyxl python -I` for Excel (`data_only=True` for
the values of formulas).

- **GnuCash**: leave out the scheduled templates (`gnc:template-transactions`) and TRADING accounts. Amounts are
  fractions; `value` is in the transaction's currency, `quantity` in the account's. The signs are Beancount's. It has no
  balances: an account's balance is the sum of its splits.
- **Excel**: find what a row means: its account, the sign, whether a balance is the one after the row, whether a
  transfer has one row or two, whether one payment is split into several rows. Totals and subtotals are no transactions. A sheet with monthly sums or yearly balances
  only has no transactions: take the categories from it, and tell the user.

Done when you can say for each account: its first and last day, its currency, its number of transactions and its last
balance, and the last balance is the one the file itself shows.

## 2. Agree on the accounts

Propose in one message, as a table: each old account and the ledger's account for it, then the same for the
categories. Ask only what the file does not show.

- An account with statements: the ledger's account. Match it by its IBAN, name or the same payments.
- An account without statements (a closed bank, cash, a fund): an account of its own, named as "Accounts from
  statements" in `SKILL.md` says, without `iban`. A cash wallet is `Assets:<owner>:Cash` with `km-kind: "other"`.
- A broker whose statements Kingsmint imports (`ibkr`): its old transactions stay out, or go to an account of their own.
- A category: the ledger's category when it means the same, else a new one. Two old categories become one only when the
  table says so to the user. New expense accounts get `need`.
- What the ledger has in `property.beancount` or `cash.beancount` already (a flat, a loan): leave it out of one of the
  two. Ask which one the user trusts.
- Cash after the last day of the old bookkeeping: Kingsmint counts a withdrawal as spent (`Expenses:Cash`). Propose to
  end the wallet the day after its last one, with one transaction to `Expenses:Cash`.

Done when the user agreed to the table.

## 3. Write the source

Commit the ledger first. Add the `open` of each new account to `accounts.beancount`, dated before its first transaction
(move the `open` of an older one that starts too late), and delete the `pad` of each bank account that the old
bookkeeping has: it now gives the money before the first statement.

Then write `documents/Books/<name>.beancount` with a script, from all rows at once. It holds only transactions and
`balance` lines, with the accounts' names in the ledger:

```beancount
2018-12-31 * "Opening balance"
  Assets:Me:Bank:Example:Current  1000.00 EUR
  Equity:Opening-Balances
2019-03-04 * "Grocer" "Cake for a party" #family
  note: "what the old bookkeeping says besides"
  Assets:Me:Bank:Example:Current  -12.50 EUR
  Expenses:Food:Groceries
2019-03-09 * "Cash from the machine"
  Assets:Me:Bank:Example:Current  -50.00 EUR
  Assets:Me:Cash
2020-01-01 balance Assets:Me:Cash  20.00 EUR
```

- The payment as the owner dated it, also on the days that statements cover: the import decides what to take.
- A `balance` counts the money at the **start** of its day: a balance after the last row of 31 December goes to 1 January.
  Write one per account and year where the file shows the balance, and one after its last day. They prove that no row
  is lost; correct the script, never the number, when one fails.
- A row without a category: flag `!` and `Expenses:Uncategorized` or `Income:Uncategorized`.
- A transfer is one transaction, also when the file has it as two rows. A payment split into several rows is one
  transaction with several categories: the bank has one row for it.
- Another currency: `Assets:Me:Cash  55.00 USD @@ 50.00 EUR`. A purchase of shares: `10 ACME {20.00 EUR}`; a sale:
  `-5 ACME {} @ 25.00 EUR` with `Income:Investments:Gains` without an amount, and the account's `open` with `"FIFO"`.
- A list of expenses in cash without a wallet: `Expenses:Cash` with the negative amount, as in `cash.beancount`.

Move the old file from `inbox/` to `documents/Books/<today, YYYY-MM-DD>.<name>.<ext>`.

## 4. Import and compare

Run `uv run kingsmint reimport`. Its first lines `ledger error: …` are the ledger before it, without the `pad`; the rest:

- `FAIL …`: nothing was changed. Correct the source, or what the line names, and run it again.
- `WARN … the difference … is booked`: the old balance is not the bank's. Look for the cause first (a missing month
  between the two, a forgotten payment); what stays is one entry, the day before the statement. Tell the user the amount.
- `WARN … payments of the old bookkeeping are not in its statements`: the bank does not have them on this account from 3 days
  before to 7 days after their date, or several fit. Show them to the user: a wrong amount or account in the old file is corrected in the source.
- `… gave only the category`: several payments of one amount fit, so their old text stays only in the source.
- `WARN … check that nothing is booked twice`: compare the two files by date and amount.

Then `uv run kingsmint check`. A `FAIL Assets:Transit` since a day of the old bookkeeping: a transfer whose row in the
statement was not recognized. Give that row in `ledger/` the category `Assets:Transit`.

Done when the check prints nothing, and the user saw: the years added, each account's balance in the old bookkeeping
and in the ledger, the differences, and the payments left out. Commit `Import the old bookkeeping <years>`.

## Later

- A newer version of the old file: write the same `documents/Books/<name>.beancount` again and `reimport`. Edits in
  `ledger/Books/` stay; those of a transaction whose date or amount the new file changed go to
  `.kingsmint/orphans.beancount`, and the check says so.
- Take it all back: undo the version, or delete the source, give the accounts their `pad` again and `reimport`.
