# Changelog

Changes a user notices, newest first. A release takes its notes from the section of its version. Under
`### Ledger`, a version lists what to change in a ledger made with an older version, and why; `kingsmint
upgrade` shows these to the agent, which applies them with the owner. Ships in the package: the newest version
here is the installed version.

## Unreleased

- One subscription covers up to three ledgers. In the settings of a ledger that has it, Add a ledger makes a code for ten
  minutes; in the other ledger, Use another ledger's subscription takes it. The limits for the banks and the AI assistant
  count for all of them together. A ledger can be removed again: its data stays on the computer, and only the phone app,
  the banks and the AI assistant of the subscription stop for it. The server then knows that the ledgers share a
  subscription; it still cannot read them, and they do not see each other's data.
- The subscription dialog promises the free days only to a new ledger. One whose subscription ended, or that left one,
  pays from the first day.

## 0.2.10

- Transactions: the line above the list shows the income and the expenses, the same numbers as the overview's cash flow.
  It showed what came in and went out by the sign, so a refund, or cash withdrawn before and paid into a property, read
  as money received. In a tag, its payments into a property are a third number.
- A payment from cash into a property says so in the list ("cash to property"), and why it lowers the expenses.
- Activating a subscription sends the kingsmint server the kind of computer (Mac, Windows), not its name, which often
  has a person's name in it. The note at the banks in the settings says what the server keeps; it said: nothing.
- Bookkeeping that you kept before, in Excel, GnuCash or another program, joins the ledger: put the file in the inbox,
  and the agent proposes which account and category is which. The old years stay beside the statements and nothing is
  booked twice: on the days of a statement the bank's row stays and takes your category, text and tags. Cash and closed
  accounts keep their whole history. A statement imported later takes over its days. Where the old balance is not the
  bank's, the difference is an entry of its own and the import says it. Before, the agent took only categories and
  rules from such a file.
- Statements of one account may overlap: a yearly and monthly ones, two exports, halves of a month. Each payment is in
  the ledger once, in whatever order the statements come, and your changes stay. Before, a year imported before its
  months booked payments twice, and an export of a year with one monthly statement was left out whole, without a word
  about the missing months.
- A new export of a year that the ledger already has adds its new payments, also in the Kingsmint app. Before, it stayed
  in the inbox.
- The Kingsmint app's privacy text says when the kingsmint server is used (a subscription, a phone, a connected
  bank) and what it keeps; it said that Kingsmint has no server.
- The button that removes a file from the inbox shows in the Kingsmint app; it was cut off at the edge of the list, or
  under a long note.

## 0.2.9

- The Kingsmint app removes a cash payment also right after a change of its category, text or note, before the change is
  saved; it said that the payment is not one it changes. Undo gives the payment back with its changes and its mark.
- A cash payment without an id (written by an older version): a second quick change and Undo in the message after the
  first one work; they said that the ledger no longer has the transaction.
- The Kingsmint app asks before it removes a cash payment or a phone; it removed them without the question.
- Net worth: a click on an account while new numbers load opens that account, not the one that takes its place.
- The Kingsmint app's settings show the accounts of the statements and the phones in columns that line up, an account's
  note under its name. In the recurring payments, the periods and the small charts line up too, and a
  narrow panel leaves out the charts, which covered the names.
- The Kingsmint app's settings say that adding a phone needs a subscription; before, the phones were missing without
  a word. Subscribe says when the subscription is not on sale yet; it showed an HTTP 404.
- Tags: a payment into a property (a fence, a renovation) counts in its tag: in the list of tags, whose column is now
  **Paid**, in the tag's transactions, which did not show it when it was paid from a bank, and in the tag's budget.
  The total stays when a payment's category changes to the property. An income with the tag lowers its budget's spending
  too, as it lowers the tag's total. The expenses in the overview are as before.
- A payment into a property shows as money out in its detail and in the payee's history; it showed as money in.
- A transaction copied by hand with its id opens, changes and is removed itself, not the one it was copied from.

## 0.2.8

- The Kingsmint app is built for Windows again, and so its release has the Mac and Windows downloads and the update
  for the installed apps; 0.2.7 had none, since the Windows build found no `unzip`.
- Overview: in the year view, a chosen older year says under its charts that the bars count January to the last full
  month of each year (as the year that is not over), while its numbers are the whole year.
- Phones: Undo and a restored version take back the owner's change also while a phone is paired (they undid only the
  sync's own state before), and the phone's applied edits stay applied.
- Phones: a change from a phone is no longer lost when this computer fails while it writes it (a full disk, kingsmint
  to update): it waits on the server for the next minute. A change the ledger refuses is kept in
  `.kingsmint/psd2/sync-refused`. A cash payment that the app was writing when it closed is reported, not booked twice.
- Phones: a computer without the ledger's key (a second one, a new keychain) no longer makes a new key, which made the
  phones' changes unreadable and deleted them; it says to pair from the computer that has the key. An upload never
  replaces another computer's snapshot, and none is made while an import writes the ledger.
- In the Kingsmint app's form of a new asset, the owners have a choice **Other** beside them, which opens a field
  for the new owner's name. Before, the way to another owner was a button at the foot of the form, easy to miss.
- The Kingsmint app's Fix button above the panels, shown when the ledger has problems, gives the agent its task
  again; since 0.2.5 a click did nothing.
- In the Kingsmint app's Inbox, Import right after Add statements works; a click on another action within 3 s
  did nothing.
- The Kingsmint app sends two tasks clicked one right after the other (Import, then Close the month) to the agent as
  two messages; it got them as one.

## 0.2.7

- The Kingsmint app renews a bank's consent at the provider that serves the bank now: when the server moved the bank to
  another provider, **Renew** opens the list of banks filtered to its name instead of renewing at the old provider.
- `kingsmint psd2 fetch` says why an account gave no days: the bank's balance of today is not final yet (status 425);
  today's payments still come, and the days with a fetch the next morning.
- App: Transactions shows 500 rows and "Show more" below them, so "All" on a large ledger no longer freezes the
  app; sums, the chart and categories still count every row. Removing a tag's filter goes back to the period chosen
  before the tag, removing a payee's ends "All", and a saved "All" without a filter opens at the period.
- The Kingsmint app changes a cash payment in the shape it writes (from the desktop or the phone, also one written
  before this version) in its detail, as a bank's transaction: its category, text, note and mark, and **Remove the
  payment** removes it (Undo takes it back; its receipt stays). Cash payments of another shape (a payee and a text,
  other metadata) stay Fava's. The detail of a bank's transaction names its text "bank text": the rules and the
  reimport match it, so the app changes the payee and the note, not that text.
- App: the subscription (Settings → Subscription): the plans, Stripe's payment page in the browser, activation, also
  with a code from a purchase on the web, and Stripe's portal to manage it. The banks need a plan with them, the
  phones a plan with sync; with an older kingsmint in the ledger, or no answer from the server, nothing is hidden and
  no Subscribe is offered.
- App: the accounts page keeps the last update from the banks for the day, also each bank's error, and shows its new
  transactions (a chip in Transactions removes the filter); a pending payment shows its amount in the ledger's
  format, and a text when the bank gives none.
- `kingsmint sync pair` gives a one-time link that pairs a phone with the ledger, and `kingsmint sync push`
  uploads the ledger's files for it, end to end encrypted with the ledger's own key (in the system keychain); the
  kingsmint server keeps only ciphertext. In the app: Settings → Phones → Add a phone shows the link as a QR code,
  lists the ledger's phones and removes one; the app writes the phones' changes every minute (`sync_apply`), each as
  a version, and uploads a new snapshot when the files changed.
- A rule written without diacritics also matches a bank text that has them: `"Clovek v ohrozeni"` matches
  "Človek v ohrození", as PSD2 data and some statements send it.
- PSD2 data: a card payment keeps the merchant's category code, as `mcc:` on the transaction, and a rule can match it
  (`"mcc:5411"`) to categorize merchants that have no rule yet. The narration has every text the bank sends, once:
  the payer's message and the owner's own note (Fio), the merchant (VÚB); Tatra banka comes through GoCardless, which
  gives the merchant of a card payment that Enable Banking leaves out.
- `kingsmint rename OLD NEW` renames an account and its sub-accounts everywhere: the ledger's files, kingsmint's
  base copies (edits stay), its folders in `ledger/` and `documents/`. A change of owner is one
  (`Assets:Me:…` to `Assets:Co:…`); the app does it from the account's panel. Not into the account's own
  sub-account or parent.
- `kingsmint coverage` no longer shows a gap between two statements, or a bank's days, whose balances meet: a bank
  gives no day file for a day without bookings, which read as missing days.
- The Kingsmint app's charts over periods (cash flow, net worth, savings rate, a category's bars) keep their window
  when a bar or another period is picked: they show the periods up to the latest one (an older period: a page back
  from it) and mark the chosen one, instead of ending at it, so the bars after it disappeared and the chart moved and
  shrank with each click.
- The Kingsmint app's cash flow tile says "Income 0 € · Spent 70 € · Refunds +300 €" when a period's refunds (a VAT
  refund booked as a negative expense) outweigh its spending, not "Expenses −230 €"; the top category's share is then
  of what was spent, not "−79 % of expenses". Other periods show as before.
- The Kingsmint app's net worth by year is the balance at each year's end, whichever year is chosen: with the year
  that is not over chosen, the years before showed their balance at the same month (Nov 2021, not Dec 2021).
- The Kingsmint app shows a change of ten times and more as a multiple ("×66"), not ">+999 %", which did not
  fit its column.
- The Kingsmint app's net worth chart shows its move in each month (or year) as bars under the line, green up and
  red down: the line shows where it is, the bars how it got there.
- The Kingsmint app's transactions show what the search found in bold, in the payee and the text.
- The Kingsmint app's period says "data through Dec 10" when the statements end inside it, so a month that is
  not complete yet does not read as a whole one; away from the last full month, ↺ beside the arrows goes back to it.
- The Kingsmint app's category picker offers first the payee's categories, then the ones picked last, which it now
  keeps after a restart, then the ones most used in the last 3 months, not the categories in alphabetical order. The
  picker in a row of the transactions list offers the payee's categories too, and none offers Uncategorized.
- The Kingsmint app helps to categorize the import's Uncategorized payments one by one: the overview's "where the
  money went" says how much is not categorized and opens them; the transactions get an "Uncategorized (n)" filter. In
  a transaction open beside the list, a category picked for an Uncategorized payment opens the next one, ↑ ↓ go to
  the transaction above and below, and "3 of 24" shows where it is in the list.
- The Kingsmint app's transactions chart without an account filter shows the spending only: its bars and the
  running total against the month before by the same day. With income mixed in, one salary hid the rest.
- The Kingsmint app shows no change in % between two periods of different signs: a month with a loss against a
  month with a surplus showed "−177 %" in the transactions' headline; it now shows "–", as the phone app does.
- The Kingsmint app shows money and numbers in the ledger's number format (Settings, Number format; Fava's `locale`
  option), as Fava and the phone app do: with sk_SK, 1 234,50 € also when the app is in English. A ledger without one
  shows them in the app's language. Dates written in digits only follow the number format too (10. 12. 2026 or
  12/10/2026); texts and dates with a month's name stay in the app's language. A changed number format shows at once.
- The Kingsmint app names a card payment by its shop, not by the bank's "Card payment": a payee with many different
  narrations (10 or more) in many categories (4 or more) is the kind of a payment, and the shop comes from the
  narration, without the card's time and the address after it. The transactions, a transaction's detail and its
  history, an account's largest payees and the categories offered for a payee use the shop; the bank's text shows
  quietly beside the category. A click on the shop shows its payments.
- The Kingsmint app finds the accounts it needs by `km-role` on their `open`, else by their usual name: cash,
  opening, revaluation, interest, gains and investment-fees (the header of `accounts.beancount` lists them).
  A ledger with its own names (`Expenses:Hotovost` for cash) shows the cash payments, the net worth and the
  forms of assets and trades right. `kingsmint check` fails when two accounts have the same role. The importer
  and the rules keep the usual names, and so do the accounts only they write: `Assets:Transit`,
  `Expenses:Bank:Fees`, the `Uncategorized` accounts. The app's split of an imported transaction again keeps the bank's fee
  beside the category; it took an investment's fee for it.
- The Kingsmint app's forms of a budget (a category's or a tag's), of a new recurring payment and of a cash payment
  open in a dialog in the middle of the window, as the forms of assets do, so the page under them does not move.
  ⌘N opens the cash payment over the view that shows, without going to the transactions first; its button above the
  transactions shows ⌘N. The form starts with the category of the page it opens over (Food: its categories, Groceries and Restaurants, one click away under the field). A click beside the
  cash payment's dialog keeps it open, so a filled form and its receipt are not lost.
- An owner of assets can have any name, not only `Me` and `Co`: a partner, a child, several companies
  (`Assets:Jana:Bank:VUB:Current`). The runway counts the money of every owner. The Kingsmint app's asset form
  offers the ledger's owners when it has several, and **Another owner** takes a new name; the net worth shows an
  owner's badge with its name when the ledger has more than one owner. A ledger with its own account names (an
  existing Beancount ledger, another language) says what an account is in metadata on its `open`: `km-kind`
  (current, savings, investments, property, loans, other), `km-owner`, and `km-name`, the name the app shows. The
  metadata wins over the name; the agent adds it and never renames the owner's accounts.
- The Kingsmint app's net worth reads at a glance: its total and change on top, a bar of what it is made of, and the
  chart on a click; then a card per group (money, the current and savings accounts together; investments; property;
  money lent; other; debts) with its total and its accounts by their short names (`Byt Kosice`, `VUB · Current`),
  a change only where there is one, an investment's money put in and gain under it, and at most the five largest accounts until **Show all**, so many flats or shares keep a card short.
  A card's name opens the transactions of all its accounts. A card's **+ Property**, **+ Investment** or **+ Debt**, and the card **Add** for the groups without an account
  yet, open the form of that kind. The forms of assets, debts and investments open in a dialog in the middle of the
  window, so the page under them does not move.
- The Kingsmint app says in plain words why a ledger could not be prepared: without internet, that it could not
  download Python and the ledger's libraries and to check the connection; otherwise, to read the details or send them
  with Feedback. **Try again** starts it again, and **Details** shows the whole error of uv, not its last lines. A new
  ledger whose first start failed (offline, say) and that is opened again now gets its kingsmint version and its
  history, as a new ledger does; before, it was taken for a ledger from before kingsmint 0.1.1.
- A receipt, a contract or an invoice dropped into the Inbox is no longer taken for a statement. The agent links a
  receipt of a card payment to the transaction (`document-receipt:`) and may correct its category, books a cash
  receipt in `cash.beancount`, and turns a purchase or loan contract into entries in `property.beancount`; the file
  moves to `documents/<account>/<date>.<name>`. `kingsmint reimport` leaves such files alone, so a link survives it.
  The Inbox says that a PDF kingsmint cannot read may be another document, not only a new bank's statement.
- The Kingsmint app's first start has one button: the start screen says what Kingsmint does, that an agent with your
  own subscription reads the statements, and that they stay on this computer; **Add statements** makes the ledger in
  ~/Kingsmint and opens the file dialog while the ledger is prepared, then shows the files in the Inbox. Python and
  the ledger's libraries download in the background as soon as the app first starts, so the wait is shorter; uv's
  lines are under **Details**. Once a ledger was opened, the start screen is as before.
- The Kingsmint app's Inbox takes any file: the file dialog offers every file, and a file that is not a PDF or CSV
  statement, such as an Excel export, shows as **for the agent**. The agent reads it and asks what to do with it; a
  spreadsheet of the owner's own bookkeeping gives categories and rules, not transactions. A statement of a bank
  kingsmint does not know yet shows **new bank** in yellow, not the red **needs a parser**: the agent learns the bank
  during the import. Red is left for a statement kingsmint failed to read.
- The Kingsmint app speaks plainly: the runway says how necessary a spending is and what stays after cutting back,
  not `need` and `cut`, and no text names the ledger's files. The Inbox and the ledger's settings show an account
  as Me › Bank › Fio › Current, its full name on hover. In Slovak, the ledger is "pokladnica" everywhere.
- The Kingsmint app shows an account's balance also in a month without its transactions: a property or a savings
  account showed – and a balance line at 0.
- `kingsmint rates` writes the prices of every currency the ledger uses, not only USD, and in its operating currency
  (CZK per USD through the ECB's EUR rates), so a ledger in another currency than EUR gets its rates too. It also
  writes the month-end closes and the last price of each ticker (a commodity with `ticker: "VWCE.DE"` in its
  `commodity` entry, as the app writes it; the symbol at Yahoo may differ from the commodity) from Yahoo Finance, converted at the ECB rate of the day: Fava and the overview take only a
  price in the operating currency. It says which tickers Yahoo does not know; one Yahoo does not answer for keeps its
  prices. The Kingsmint app runs it once a day, and at once after a new ticker, and saves the prices as their own
  version "Prices", which **Undo** passes over.
- An investment in the Kingsmint app is a platform (`Assets:Me:Investments:XTB`): money and the units of any tickers,
  as at a broker. It may start with units of a ticker (`VWCE.DE`) and what they were worth then. Pay money to it from
  the bank and categorize the payments to it (a rule does it each month); then **+ Enter** in its transactions,
  one form with a row of buttons (Buy, Sale, Units I hold now, New price; New value while it holds no ticker), enters a buy (the units and what they cost in all, in your currency, an optional fee; from the money on the account
  or from outside the tracked accounts) or a sale (the units sold first in first out, the gain to
  `Income:Investments:Gains`, the fee to `Expenses:Investments:Fees`, as the IBKR import books them). **Units I hold
  now** buys the units more than before for all the money on the account, for who does not enter each buy. Trades
  may come in any order: one on a day before others takes only the units and money the later ones leave, and a change
  the ledger could not book is not saved.
  **+ New price** of a ticker writes `price VWCE.DE …` to `property.beancount`, in place of the app's price of that day:
  the units stay, and the net worth counts them at the last price.
- The Kingsmint app enters a debt that no statement shows, in the same form: **+ Debt**, opens
  `Liabilities:<Name>` with what you owed on a day. **+ New balance** in its transactions, also in a bank's mortgage, enters what you owe now: what it differs by from your payments goes to `Expenses:Loans:Interest`
  (the app opens it as an essential expense).
- The Kingsmint app enters assets that no statement shows, without the agent: **+ Property**, **+ Investment** and the
  like in the net worth open a property, an investment, money lent or another thing you own (whose, Me or the
  company, only in a ledger with a company's accounts), as `Assets:<Me|Co>:<Property|Investments|Loans>:<Name>` (`Byt-Košice`), with
  what it was worth on a day (against `Equity:Opening-Balances`). Leave the value empty when you paid it from an account,
  and categorize those payments to it. **+ New value** in the asset's transactions, in place of a cash payment, enters an
  appraisal or a market price on a day: a `pad` and `balance` in `property.beancount`, where the difference goes to
  `Equity:Revaluation` (the app opens it), so the net worth changes and the income does not. Its row reads "New value" and opens
  the value, what it changed, **Change the value** and **Remove**.
- The Kingsmint app shows a transaction's detail in one column in a narrow panel: its postings, then the payee's
  payments. Before, the two columns were too narrow, and the period at the top covered the transaction's date.
- The Kingsmint app's overview has a way back after an error: a view that breaks shows what broke and **Back to the
  overview**; another view, also by going back, shows again. Numbers the server cannot give show its error with
  **Try again**, not the old numbers alone. Both go to the app's output. A saved layout whose period does not fit its month or year opens the last full month.
- The Kingsmint app's overview no longer gets stuck with **Year** on and a month's numbers (cash flow 0 €): a year asked
  with a month, as a layout saved while the overview loaded could keep, shows that month's year.
- The Kingsmint app opens the transactions of an amount clicked in the trends again. Before, a click on a month
  shorter than 31 days, or on the year that is not over, changed only the path at the top and left the table. The same
  for a bar of such a month picked in the chart of the transactions.
- The Kingsmint app flags a transaction to come back to it, for any reason, as a mail app does: a click on the flag at
  the end of its row in the list (it shows when the mouse is on the row), or **Flag** in its detail; the reason goes in
  its note. **Flagged (N)** above the list keeps only the flagged ones. The sums do not change. A flag is no version of
  its own: the history shows it under **Changes since the last version** until the next version takes it along. A new
  category, a reimport and `kingsmint reset` keep the flag; Uncategorized transactions keep their own `!` and show as
  uncategorized, not as flagged. The categorize skill flags a transaction whose category the owner was not sure of.
- The Kingsmint app makes the sample again when its first start failed, for example in `uv sync`. Before, it opened the
  broken sample again with the same error.
- The Kingsmint app shows what the investments earned: under Investments in the net worth, **Invested** is the money
  put into the investment accounts less the money taken out, at the rate of its day, and **Investment gain** is their
  value over it, with the date of the last price it uses. The net worth tile shows the gain too.
- The Kingsmint app switches the overview's month or year faster: it runs the runway's queries once after the ledger
  changes, not on every switch.
- The Kingsmint app reacts faster in the runway's edit view (about 0.3 s instead of 0.6 s on a ledger of 20k entries)
  and in a repeated query: it parses a query once.
- Expected payments: record a payment before the bank books it (typed in, or from a pending card payment) in
  `expected.beancount`, with its category, a note and tags:
  `2026-11-30 custom "expected" Assets:Me:Bank:Current -12.30 EUR Expenses:Gifts`, with optional `text:`, `note:`
  and `tags:` lines. When its statement is imported, the transaction of that account with the same amount, booked
  0 to 7 days later, gets the category, the note and the tags, and the import writes `matched: "<id>"` under the
  entry, so `reimport` gives the same result (`ok   expected …`). Two payments that could take the same transaction
  and differ in category, note or tags wait, with a `WARN`. `uv run kingsmint expected` lists the payments not
  matched yet, as waiting or, after 14 days, stale (maybe cancelled), with up to 10 payments booked in their window,
  the nearest amount first (a fuel pre-authorisation of 100 booked as 43.20 is among them); write `matched:` by
  hand to confirm one.
- `kingsmint import` reads PSD2 day files: the booked transactions of one account on one day, as JSON in the format of
  `docs/psd2.schema.json`, from any aggregator. They go to the account's `documents/` folder and to
  `ledger/<account>/psd2-<YYYY-MM>.beancount`, with the same transaction ids as a PDF statement gives. A day that a
  PDF or CSV statement covers comes from the statement: its PSD2 transactions go away, and edits to them stay.
  An account history CSV covers only the years it wrote. A transfer to an own account between its first and last
  PSD2 day is a transfer (`Assets:Transit`), also when that account had no booking that day, and also in a gap
  without PSD2 days (a consent that lapsed): then `kingsmint check` reports its other side as missing.
- A PSD2 day in another currency than its account (one IBAN with several currencies) is refused with a FAIL line,
  not posted to the account.
- `kingsmint psd2-check` compares PSD2 days with the statements of the same days: how many transactions get the
  statement's id, and why the others do not (a day off, or a fee the bank gives as a transaction of its own).
- `kingsmint psd2` connects a bank through the kingsmint server: `psd2 banks` lists the banks, and `psd2 connect` opens
  the bank in the system browser, waits until the bank confirms, and keeps the consent in `.kingsmint/psd2/`, sealed
  by the server, so any device of the ledger can fetch with it; nothing to copy. `psd2 complete` waits again, or takes
  the bank's last page's address when its hand-over failed. `psd2 fetch` puts the new days in `inbox/` for `import`, and lists today's and pending payments,
  which are never imported; the import skill asks about the pending ones and records them in `expected.beancount`.
  `psd2 device SERVER` keeps the server's address in `.kingsmint/psd2/server.json`, with a random id of the ledger,
  and makes this device's key for them in the system keychain, never in the ledger: each ledger on a computer has its
  own key, since the server binds a key to one ledger. It prints the fingerprint the server allows.
  When an account of a consent fails (the bank's daily limit, an expired consent), `fetch` says which and why, and the
  next fetch starts from the last one that got every account, so no days are missed. Days of an account that is not
  in `accounts.beancount` are not written to `inbox/`.
- `custom "psd2-fee"` rules in `rules.beancount` join such a fee to its transaction, as the statement shows it, so
  that both get the statement's id.

### Ledger

- In `accounts.beancount`, add `km-role: "cash"` and `km-role: "opening"` under the `open` of `Expenses:Cash` and
  `Equity:Opening-Balances`, and the role under `Equity:Revaluation`, `Expenses:Loans:Interest`, `Income:Investments:Gains` and `Expenses:Investments:Fees` where they are open. Why:
  the role shows which accounts the Kingsmint app needs, and it stays when the owner renames the account. Where the
  owner renamed one of the first two, add its role to the renamed account.
- In `main.beancount`, in the query `Liquid money`, take the `WHERE` from the template: every `Assets` account but
  `Assets:Transit`, property and loans (by `km-kind`, else by name) and `liquid: "false"`. Before, only `Assets:Me`
  and `Assets:Co` counted, so the money of another owner (`Assets:Jana`) was left out of the runway. Also take the
  comments above the query, the header of `accounts.beancount` and the line about owners in `CLAUDE.md` from the
  template: owners are any names, and `km-` metadata says what an account's name does not.
- Create `expected.beancount` as in the kingsmint template (its header comment), add `include "expected.beancount"`
  after `include "budgets.beancount"` in `main.beancount`, and add the template's sentence about
  `expected.beancount` to `CLAUDE.md`, after the one about `cash.beancount`. Why: payments recorded before the bank
  books them live there, and the agent needs to know where.
- Optional: copy the "PSD2 fee rules" comment from the end of kingsmint's `template/rules.beancount` to the end of
  the ledger's `rules.beancount`, so that the agent finds the rule's form there.

## 0.2.6

- The Kingsmint app shows the trends without Fava: **Categories | Trends** in an expense account's view (Expenses, ⌘4,
  or any category) shows the account and its subaccounts in the last 13 months, each against the same month a year
  before, or by year against the year before. A slider keeps the accounts with a change of at least 15 % to 500 % in
  the highlighted period. The app remembers the switch, the slider and the level of accounts; an amount opens its
  transactions.
- The Kingsmint app writes account and category names the same way everywhere: `Food › Groceries`, not
  `Expenses:Food:Groceries`. The transactions' account filter groups its accounts under Expenses, Income, Accounts and Debts.
  The colon name, as the ledger writes it, shows when the mouse rests on a name.
- The Kingsmint app enters a cash payment without the agent: **+ Cash payment** above the list of transactions, or ⌘N. Date,
  amount, category, payee and a receipt go to `cash.beancount`, where the payment moves from `Expenses:Cash` to its
  category; the receipt goes to `documents/Expenses/Cash/`. On a Mac, a right click in the receipt's field offers
  **Import from iPhone**: take a photo or scan the receipt with the phone. A photo is made smaller (about 2000 px), so
  the ledger's versions do not grow by megabytes. The overview shows the cash withdrawn in the month, the cash
  entered, and the rest that no one categorized.
- Tags in the Kingsmint app: add or remove a tag in a transaction's detail, or choose rows in the transactions with
  ⌘ or Shift click and tag them together. **Tags** in the overview shows each tag's total, count and dates; a tag
  opens the transactions filtered by it, over all its months. The transactions have a tag filter, a new period
  **All** (every month of the ledger), and what they moved by category under the chart; both fold away. A name such as "Záloha plot" becomes `#zaloha-plot`: Beancount takes no other
  characters in a tag. Tags in `ledger/` stay after `kingsmint reimport`; tags also work on `cash.beancount`.
- The agent tags the transactions you name ("tag the holiday from 1 to 14 July as #croatia-2026") after you
  confirm the list (the categorize skill).
- **Recurring payments** in the Kingsmint app's overview: what you pay every month, quarter or year. The app finds
  the payees paid regularly in the last 2 years and offers them as **Suggestions**; **Confirm** (or **Confirm all**)
  puts them among the confirmed ones, whose monthly total the overview shows, each with its next payment expected,
  and whether it is new, more expensive than usual, or ended. **Not recurring** (in a row's menu) moves a payee to
  **Hidden**, where **Bring back** returns it. **Add**, or **Recurring payment** in a transaction's detail, confirms
  a payee that was not found. The decisions are lines in `rules.beancount`. The month close of the explain skill
  names new and more expensive subscriptions.
- The Kingsmint app has budgets: a limit per expense category for a month, a quarter or a year (**Set budget** in a
  category's view, beside the category's average month of the last 12), and a limit for a tag with a start and an
  optional end date, such as the advances for a fence (paid 5 500 of 8 000, 2 500 left), with its payments. A tile
  in the overview counts the budgets within their limits and shows the three nearest to them; its detail shows each
  budget's spending, what is left, per day, and the periods before. Yellow from 75 % or when the spending runs ahead
  of the days, red over the limit. Fava shows the category budgets too. The month close names the budgets over or
  near their limit.
- A rule the Kingsmint app adds to `rules.beancount` goes in a paragraph of its own above the first rule: before, it
  could come between a comment and the rule the comment explains, or join the template's last comment.
- The Kingsmint app's settings have a theme, picked from cards that show it: Web Awesome's, Catppuccin, Rosé Pine,
  Gruvbox, Solarized, Everforest or Nord, each light and dark; and dark mode: as the system, light or dark. The
  theme also colors Fava and the terminals.
- The Kingsmint app finds pi (the coding agent) and opens it in a tab, like Claude Code, Codex and Cursor.
- A Codex or pi tab in the Kingsmint app continues its conversation after the app restarts, as a Claude Code tab
  does. Codex keeps the conversation from its first message; a Cursor tab still starts a new one. After /clear in
  Claude Code or /new in Codex and pi, a tab continues the new conversation, not the one before; a conversation
  chosen with /resume inside the agent is not followed.
- Agent profiles in the Kingsmint app settings: another program of an agent, or its own folder with another login,
  such as a private Claude Code beside the one for work. A ledger can have its own agent on this computer, and the
  buttons that ask the agent use it, as new tabs do.
- The Kingsmint app offers only an agent whose program runs (`--version`), so a broken install no longer opens a
  tab with an error. Settings show each agent's program and version, and install Cursor and pi too.

### Ledger

- Optional: in `rules.beancount`, under the payee rules, add the comment
  `; DATE custom "recurring" "Payee" "include" "monthly" (or "quarterly", "yearly"; or "ignore"): the owner confirmed`
  `; the payee's payments as recurring in the app (or not).`, so the agent knows what the lines the app writes mean.
- Create `budgets.beancount` as in the kingsmint template (its header comment), add `include "budgets.beancount"`
  after `include "cash.beancount"` in `main.beancount`, and add the template's paragraph "Budgets live in" to
  `CLAUDE.md`, before "Talk to the owner". Why: the app writes the budgets there, and the agent needs to know where
  they are.

## 0.2.5

- The Kingsmint app no longer flashes "Loading" when you go from one transaction to another: the detail keeps
  the transaction before until the next one comes.
- In the Claude app, Claude tells the version of the kingsmint extension when you ask which one runs, and answers
  with the extension's tools, not with the ledger's own kingsmint, which may be another version.
- The Kingsmint app offers to add Kingsmint to the Claude app, and to update it there when it is older: a button
  above the panels and in the settings. The Claude app then asks you to install it; no download from GitHub.
- The Kingsmint app upgrades a ledger itself when it opens it: `kingsmint upgrade --apply` makes the changes of the
  newer versions and the app saves them as a version, which you can undo in History. Only a change the program cannot
  make, for example in a text you rewrote, goes to the agent, with the banner above the panels. The changes of 0.1.9
  and 0.2.0 are made this way; optional suggestions, such as payee rules, stay with you.
- After the Kingsmint app updates itself, a ledger it made takes kingsmint of the app's new version when it opens;
  before, it stayed at the version it was made with. When the new version brings changes for the ledger, a banner
  above the panels offers to go through them with the agent, who applies only what you agree to.
- `kingsmint upgrade` names the template its changes refer to: the package has it now, so the agent no longer
  looks for it on GitHub.
- The Kingsmint app's charts are sharp and use the app's font, and a month on their axis shows the full year
  ("Oct 2025", not "Oct 25", which read as a day).
- The Kingsmint app's settings have **Check for updates**: it offers a newer version, or says that you have the newest.
- The Kingsmint app changes a transaction without Fava, in place: click its category (in its detail or in the
  list of transactions) and type a few letters of another; click its payee or note to change them. **Split over
  several categories** gives each part an amount. `kingsmint reimport` keeps these changes. After a new category,
  the app offers to move the counterparty's other transactions there too, with a rule in `rules.beancount`.
  A transaction changed by hand is marked so in its detail, with **Back to the rules**.
- A statement or a Fava page that the Kingsmint app's overview opened has **Back to the overview** above it.
- The Kingsmint app no longer shows Problems while `kingsmint import`, `reimport` or `reset` writes the ledger:
  they mark it with `.kingsmint/writing`, and the app checks the ledger when they finish.

## 0.2.4

- The Kingsmint app's rail has **Feedback**, above Settings: it opens an email to feedback@kingsmint.org in your mail app.

## 0.2.3

- The Kingsmint app updates itself: at start it asks whether to install a newer release, then restarts. The app of
  0.2.2 and older does not have this yet: install this version once from kingsmint.org.

## 0.2.2

- The Kingsmint app for Windows, x64 and ARM, is in each release: an installer not signed yet, so Windows
  SmartScreen asks before the first start.

## 0.2.1

- The Kingsmint app installs an agent: without one, a bar offers **Install Claude Code** and **Install Codex**, for a
  Claude or a ChatGPT subscription; the sidebar's "+" offers the one not installed yet. A terminal runs the agent's
  official installer, then the agent, which asks you to sign in. The app also finds agents in `~/.local/bin`, where
  both installers put them, when the shell's PATH does not have it.

## 0.2.0

- In the Kingsmint app, the agent and the shell are tabs of a sidebar on the right: pinned beside the panels,
  or floating over them until a click elsewhere; it widens over the panels, its edge drags its width, and ⌘J
  shows or hides it. The buttons that give the agent a task open it. The terminals of a saved layout move into it.
- The app's rail shows Reports once the ledger has a report.
- The app's rail opens the overview's Transactions, Where the money went and Runway, in the overview used last
  (⌘-click: in a new one beside). ⌘1-6 follow the rail: Inbox, Overview, Transactions, Where the money went,
  Runway, Fava; ⌘J shows or hides the agent. ⌘6 shows the Fava view used last again.
- The overview's ★ pins a view (an account, a report) on the app's rail, per ledger: a click opens it in the
  overview used last, ⌘7-9 the first three, right-click renames or unpins it; more than three go in a "…" menu.
  A pin of transactions is named by their payee or account, and each pin has the icon of its kind of view.
- The app's rail items move when dragged, and right-click hides one; "+" at the end of the rail shows them again or
  restores the default rail. The order is the app's, the same for every ledger.
- The Kingsmint app's icons come from one set, Lucide, in the same style everywhere; a button that gives a task
  to the agent has sparkles.
- The Kingsmint app has an **Overview**: five tiles for a month (cash flow, the top spending category, net worth,
  savings rate and runway), each compared with the month before, the 12-month average or the goal. A tile opens
  its detail (a trend, categories, accounts), and a category, a payee or a bank account its transactions in the
  app: filtered by account, payee and text, as a list by day or a table, with a running total or the balance,
  under a chart of the days against the month before, where a drag picks days. A transaction opens its detail:
  its postings and details, its statement, and the payee's payments in 12 months; Fava edits it. The runway shows
  what the baseline is made of, by need and account, the liquid money by account, and the runway without
  investments; its **Edit** changes which accounts are liquid
  money, and the need and cut of the spending, shows the runway with the new values before you save, writes them
  into `accounts.beancount` as a version, and undoes the save; **Discuss with the agent** asks the agent to propose
  these values, with your changes not saved yet, and to change the file only after you agree. An agent's link to an account opens its detail here, not
  in Fava. A group's split opens one more overview beside it, on the same view, with its own period; in a wide
  panel a transaction's detail opens beside the transactions. After a restart, the overview goes on where it was. It is the first
  page of a ledger, and shows after the first import. Its tables and charts, and those of Reports, take Fava's
  look and colors.
- The Kingsmint app has **Reports**: your own reports in `reports/*.toml` (a name, a BQL query and a view), each as
  a table, and a bar or line chart too. Ask the agent for one ("my monthly expenses by category"); it writes the
  file, and the report shows at once, also after the next import.
- The Claude app extension only reads the ledger: ask about your money from any chat (`kingsmint_query`,
  `check`, `coverage`, `history`, `fava`, which opens Fava read-only). Importing, categorizing and undoing
  changes move to the Kingsmint app, so the two never write the same ledger at once. The extension finds the
  ledger the Kingsmint app opened last; the plugin keeps only the `explain` skill.
- While the Kingsmint app prepares a ledger, it shows what uv downloads (Python and the ledger's libraries, tens of
  MB on the first start), and the output of uv when the preparation fails.
- A new ledger in the Kingsmint app takes kingsmint from the release's wheel, not with git, so it works on a Mac
  without the Command Line Tools; `kingsmint upgrade --done` pins such a ledger to the wheel of the kingsmint it
  runs, as it pins a git source to its tag. Each release has the wheel among its files.
- The Kingsmint app shows Fava, the inbox, the settings and each terminal in **panels**: drag a tab to put the
  agent beside Fava, below it or in its own group; a double click on a tab maximizes its group and back. A group's header splits it, as in Herdr: Fava opens a second view of the same page beside it, a
  terminal one more terminal with the same agent; "+" also opens another view of Fava. The
  app keeps the layout and Fava's page for each ledger. Fava runs in the app's own local server, which also
  loads the ledger again after a reimport, without touching `main.beancount`.
- In the Kingsmint app, links in a terminal work: a link to the ledger's Fava opens in the app's Fava, any other
  link in the browser. The agent links its tables to the Fava pages with the same numbers (skill `explain`).
- In the Kingsmint app, ⌘-click on a link in Fava opens the page beside it, in a split, and the same split again
  next time; a middle click still opens a new tab behind.
- The Kingsmint app and its Fava share one look: Web Awesome's design tokens give the colors and fonts of the app,
  its panels, terminals and Fava, light or dark as the system.
- The Kingsmint app in Slovak calls a ledger "pokladnica" (treasury), which a new user understands better than
  "ledger"; the start screen is more compact.
- The inbox in the Kingsmint app has × beside each file: it moves the file to the Trash.
- The sample ledger in the Kingsmint app is made again when its first start failed (for example in `uv sync`),
  instead of opening empty.
- On Windows and Linux, the Kingsmint app keeps no empty room for the macOS window buttons above the rail: the
  system draws the title bar there.
- In the Kingsmint app, a terminal of an agent ends when the agent exits; it no longer becomes a shell. A task
  button then starts the agent again, and never types the task into a shell, which would run parts of it.
- An undo in the Kingsmint app puts every statement it takes out of `documents/` back into `inbox/`: one whose name
  is taken there by another file gets a number (`statement-2.pdf`).
- The runway no longer counts property and loans given as liquid money when their accounts lack
  `liquid: "false"`: the saved query `Liquid money` leaves out `Assets:<Me|Co>:Property` and `Assets:<Me|Co>:Loans` by
  their name. The `categorize` skill marks an asset that is not money at hand with `liquid: "false"`.
- A payee rule gives one name to a merchant whose bank text changes from store to store
  (`2000-01-01 custom "payee" "^LIDL\\b" "Lidl"` in `rules.beancount`). Fava and queries then group
  its payments under one payee. The bank's text stays in the transaction's `bank_payee:`, and the category rules
  still match it. `kingsmint rules` shows the payees a rule would rename.

### Ledger

- In `CLAUDE.md`, after the list of commands, add the two sentences about `$KINGSMINT_FAVA_URL` from the template:
  in the Kingsmint app the agent then links to the app's Fava and does not start a second Fava.
- In `CLAUDE.md`, before "Talk to the owner", add the paragraph about `reports/*.toml` from the template: the agent
  then knows how to write a report that the Kingsmint app shows.
- In `main.beancount`, in the query `Liquid money`, add `AND account !~ '^Assets:(Me|Co):(Property|Loans)(:|$)'` after
  `WHERE account ~ '^Assets:(Me|Co):'`. Without it, property and loans given whose `open` lacks
  `liquid: "false"` count as liquid money, and the runway is too long. A `Loans` account deeper down, such as P2P
  lending at a broker, still counts. Also add `liquid: "false"` to the `open`
  of any other asset that is not money at hand.
- Optional: add payee rules to `rules.beancount` (ask the agent: "give my merchants one name"; the header of the
  section is in the template's `rules.beancount`), then run `uv run kingsmint reimport`. Without payee rules nothing
  changes. A payee you renamed by hand stays.

## 0.1.9

- Fava has a **Trends** report: expenses per account and year with the change against the year before, red
  for a rise and green for a fall, so a jump shows at a glance. The last year, when its statements end before
  December, is compared with the same days of the year before. A click on an amount opens the account's
  transactions of that period. Switches above the table show months instead of years (each against the same
  month a year before) or fewer account levels, and a slider hides the rows without a
  marked change of at least the chosen size in the newest period, or in the one whose heading you click.
- The `explain` skill does the **month close**: it checks that each account has its statement for the last
  month, imports and categorizes it, and sums up the month against the 12 months before it.
- `kingsmint runway` prints the liquid money, the monthly baseline and how many months the money covers, from
  the saved queries; the month close reports it.
- `kingsmint sample` fills a new ledger with three years of made-up statements, to try kingsmint before
  adding your own.
- `kingsmint skills` copies the skills (`import`, `categorize`, `explain`, `add-bank`) into the ledger's
  `.claude/skills/kingsmint-*`, from the kingsmint the ledger runs. Claude Code without the plugin, Codex and
  Cursor (through `AGENTS.md`) then follow the same steps.
- Claude app: the install steps follow the new layout: upload the plugin in **Plugins** in the sidebar,
  then **Add > Upload plugin**.

### Ledger

- In `main.beancount`, add the line `2000-01-01 custom "fava-extension" "kingsmint.fava"` with its comment
  from the template, below the other `fava-option` lines: it turns on the Trends report in Fava.
- Add `AGENTS.md` from the template: agents other than Claude Code read it, and it sends them to `CLAUDE.md`
  and the skills.
- Add to `.gitignore` the two lines below `# copies of kingsmint's skills` from the template: the copies come from
  kingsmint and the agent settings belong to one computer, so neither belongs in the ledger's versions.
- In `CLAUDE.md`, say where the skills come from as the template's first paragraph does.

## 0.1.8

- With one transaction in two overlapping statements, `reimport` keeps your edit of it whichever file it
  reads first, and an unedited transaction no longer goes to `.kingsmint/orphans.beancount`.
- `kingsmint upgrade --done` sets the ledger's kingsmint tag in `pyproject.toml` to the upgraded version, also
  in the Claude app, whose own kingsmint did not change the ledger's. When the ledger takes kingsmint from a
  local checkout (`path`) of another version, it warns.

### Ledger

- When `pyproject.toml` takes kingsmint from a `path` that you do not develop in (an older setup wrote one),
  take the release instead: `uv add "git+https://github.com/kingsmint/kingsmint" --tag v<version>`. A checkout
  does not update itself, so `uv run kingsmint` ran an older kingsmint than the plugin.

## 0.1.7

- `reimport` keeps what you change in a transaction in `ledger/`: its account or a split, narration, tags,
  metadata such as `note:`, and comments. Each transaction gets an `id` (its account, date, amount and order
  that day), and `.kingsmint/base/` keeps what kingsmint wrote last time, to tell your edits from new rules.
  When both changed the same part, your edit stays and `reimport` says so. An edited transaction that a new
  import no longer writes goes to `.kingsmint/orphans.beancount`, and `check` fails until it is resolved.
- One transaction is categorized by editing it, not by a rule; the categorize skill does this.
  `Expenses:Uncategorized:Unidentified` and `Income:Uncategorized:Unidentified` hold what you could not
  explain, so Claude does not ask about it again.
- `check` fails when two statements hold the same movements (overlapping periods), naming both files.
- `kingsmint rules` lists transactions whose postings you edited and where a rule now says another account;
  `kingsmint reset ID` gives one back the postings and flag kingsmint wrote, so the rules apply again.
- A ledger runs the kingsmint release that matches the plugin: the import and categorize skills pin it with
  `uv add … --tag v<version>` when the plugin is newer.
- `reimport` stops before it deletes anything when it cannot read a file in `ledger/`, and `check` fails on
  it, naming the line; a comment after a metadata value (`key: "x" ; text`) is such a line: move the comment
  to its own line.

### Ledger

- Add after `2000-01-01 open Income:Uncategorized` in `accounts.beancount`:
  `2000-01-01 open Income:Uncategorized:Unidentified`, and after `Expenses:Uncategorized` (with its `need`):
  `2000-01-01 open Expenses:Uncategorized:Unidentified` with `need: "unknown"`. Then turn each comment under
  the "Unknown" heading at the end of `rules.beancount` into a rule for that counterparty to
  `Expenses:Uncategorized:Unidentified` (or `Income:…`), keeping the comment above it, and delete the heading.
  Why: the categorize skill no longer reads that heading; the account keeps these out of its list.
- In `CLAUDE.md`, replace the invariant that starts with "`ledger/` is generated" by the one in the kingsmint
  template (`template/CLAUDE.md`). Why: edits to transactions in `ledger/` now survive `reimport`.
- `uv run kingsmint upgrade --done` reimports the statements: every transaction gets an `id` line and the first
  line of each generated file changes. Check that nothing else changed in `ledger/` beyond the rules of the steps
  above, then commit, including the new `.kingsmint/` folder. Why: the ids and `.kingsmint/base/` make later edits
  survive; `check` fails until then.
- Optional, after `upgrade --done`: move rules for one transaction into the transaction. A rule is one when it is
  dated on the day of its only transaction and matches an exact amount. Delete these rules, run
  `uv run kingsmint reimport` once, then set each rule's account in its transaction and move the rule's own comment
  into its `note:` (see "Editing one transaction" in the categorize skill). Leave other rules. Why: fewer rules, and the
  explanation shows in Fava next to the transaction.

## 0.1.6

- Cash payments: `cash.beancount` holds the cash payments you name, each moved from `Expenses:Cash` to its
  category. `reimport` does not touch it, and the categorize skill writes there. A receipt in
  `documents/Expenses/Cash/` links to the entry.
- `reimport` skips a file it cannot read (a damaged PDF, a receipt) with `FAIL`; before, it stopped and left
  `ledger/` half rebuilt. It no longer prints false `ledger error` lines.
- The categorize skill writes a rule for one transaction and a split by amounts; `property.beancount` names
  tax accruals and accounts without statements.

### Ledger

- Create `cash.beancount` as in the kingsmint template (`template/cash.beancount`: the header comment and the
  commented example), add `include "cash.beancount"` after `include "property.beancount"` in `main.beancount`,
  and in `CLAUDE.md` after "live in `property.beancount`" add "; cash payments the owner names live in
  `cash.beancount`". Why: hand-written cash entries need a file that `reimport` keeps and that Claude knows.

## 0.1.5

- Claude app: the install steps follow the new settings. Upload the plugin in **Settings > Customize > Plugins >
  Add > Upload plugin**, and install the extension by double-clicking `kingsmint.mcpb`; Settings has no
  Extensions page now.

## 0.1.4

- Transactions get the variable symbol (`vs`) and the payment reference (`ref`) from VÚB and Fio statements and
  from the Tatra reference, and rules match the reference. The add-bank skill fills both in a new parser.

### Ledger

- Run `uv run kingsmint reimport`, so that imported transactions get the `vs` and `ref` metadata. Then check
  `uv run kingsmint rules`: a rule that matches a VS can now match VÚB and Fio payments too. Why: rules can
  split one counterparty by its variable symbol or reference.

## 0.1.3

- Commit messages and saved versions say why a change was made, not only what changed; in the Claude app,
  `kingsmint_history` shows it, and `kingsmint_reimport` takes a message.
- Releases have notes from this file.
- `kingsmint upgrade` lists what to change in a ledger made with an older kingsmint; `kingsmint doctor` warns
  about it, and the import skill applies it with you. The ledger records its version in `.kingsmint-version`.

### Ledger

- `CLAUDE.md`, under Invariants, after the line about `check` and commit: add "A commit message says what
  changed in the first line, and in the body why: what the user said, which statement or transaction showed
  it, what was wrong before, and what was checked. Later sessions read the history (`jj log`, `git log`) to
  learn why the ledger looks as it does." Why: the history then explains the ledger.

## 0.1.2

- Claude app: after the setup, Claude tells you to create a project with the ledger folder and to start a new
  chat in it for each task.
- README: how to continue a ledger made with Claude Code in the Claude app.

## 0.1.1

- Claude app: the plugin is `kingsmint.plugin`; Safari unpacked `kingsmint.zip` after the download.
- README: install the Claude Code plugin with `claude plugin marketplace add kingsmint/kingsmint`.
- Tests pass on Windows: LF line endings in the checkout, `/` in import messages.

## 0.1.0

- First release: the Claude Code plugin, and for the Claude app the plugin with the skills and the
  `kingsmint.mcpb` extension, which runs kingsmint on your computer.
- Guided setup in the Claude app, versions with undo, and parsers for new banks in the ledger's `banks/`.
- Banks: VÚB, Tatra banka, Fio banka, Interactive Brokers.
