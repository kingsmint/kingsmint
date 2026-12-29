# Kingsmint

> **This is the first Kingsmint, and it has ended.** It gets no more changes or fixes. The new app is at
> [kingsmint.org](https://kingsmint.org); the website's source is in [its own repository](https://github.com/kingsmint/kingsmint.org).
> Books kept with this one stay on your computer and an installed app goes on working;
> [version 0.2.11](https://github.com/kingsmint/kingsmint/releases/latest) is the last one.

*The king's mint*: where the crown's money was made and counted, for centuries.

Personal accounting with [Beancount](https://github.com/beancount/beancount) and
[Fava](https://github.com/beancount/fava), run by a coding agent: [Claude Code](https://claude.com/claude-code),
Codex or Cursor. For anyone who wants one view of their personal money and their one-person company: you talk to the agent as in a
chat, signed in with your own subscription.
Website: [kingsmint.org](https://kingsmint.org).

- Download bank statements into `inbox/`; `kingsmint import` parses them, checks that each one
  reconciles (opening balance + transactions = closing balance), categorizes the transactions, and
  archives the files.
- Categorization rules are Beancount `custom "rule"` directives, so the whole setup stays in Beancount.
- Claude Code skills import statements, ask you about unknown transactions and write rules,
  explain changes in net profit, and add parsers for new banks.
- Your old bookkeeping (Excel, GnuCash) joins the ledger: statements have priority, nothing is booked twice.
- No fixed chart of accounts: income and expense accounts are created from your own transactions.
- A transfer between your own accounts is neither income nor an expense: the importer recognizes it by the IBAN once both
  accounts are imported, and `kingsmint check` reports a missing side.
- Local first: your statements and ledger stay in a private repository on your computer.

## Statements

Any bank: give your agent a sample statement and it writes the parser (`add-bank` skill). A parser is done
when the statements reconcile. These are included, also as examples:

| Bank | Format |
|---|---|
| VÚB (Slovakia) | monthly or yearly PDF, account history CSV |
| Tatra banka (Slovakia) | monthly PDF (old and 2025 layouts), account history CSV |
| Fio banka (Slovakia) | monthly PDF |
| Interactive Brokers, also through Lynx | activity statement CSV |

## Kingsmint app

The app for macOS and Windows: download the `.dmg` or the Windows installer (`_x64-setup.exe`, `_arm64-setup.exe`)
from the [latest release](https://github.com/kingsmint/kingsmint/releases/latest).
It creates a ledger, imports the statements you drop into its inbox, and runs your agent (Claude Code, Codex,
Cursor or pi) beside an overview of your money, your reports and Fava. Every change is a version you can undo. It
ships with uv and installs Python and the packages itself, and Claude Code or Codex when no agent is found. The Windows installer is
not signed yet: Windows SmartScreen asks before the first start (More info, then Run anyway). See
[`app/README.md`](app/README.md) to build it.

## Claude app

To ask about your money from any chat in the Claude app (chat or Cowork), download two files from the
[latest release](https://github.com/kingsmint/kingsmint/releases/latest):

1. [`kingsmint.plugin`](https://github.com/kingsmint/kingsmint/releases/latest/download/kingsmint.plugin), the
   skill that explains your money: upload it in **Plugins** in the sidebar, then **Add > Upload plugin**. It syncs
   to your other computers.
2. [`kingsmint.mcpb`](https://github.com/kingsmint/kingsmint/releases/latest/download/kingsmint.mcpb), the
   server, which runs on your computer (Claude installs its Python and dependencies): double-click it
   on each computer, and Claude asks to install it. The Kingsmint app ships it too, and offers to install it and to
   update it.

The extension only reads the ledger, the one the Kingsmint app opened last. Importing and categorizing happen in
the Kingsmint app. See [`desktop/README.md`](desktop/README.md). To build both files from a checkout:
`uv run python desktop/build.py`; a tag `v<version>` makes a release with them, with the notes from the
`## <version>` section of [`CHANGELOG.md`](src/kingsmint/CHANGELOG.md).

## Setup in Claude Code

Requires [uv](https://docs.astral.sh/uv/) and [Claude Code](https://claude.com/claude-code). uv installs Python
and all packages into `.venv/` of the ledger; `/kingsmint:setup` installs uv when it is missing.
Works on macOS, Linux, and Windows.

```
claude plugin marketplace add kingsmint/kingsmint
claude plugin install kingsmint@kingsmint
```

Then, in an empty folder, start Claude Code and run `/kingsmint:setup`. It creates your ledger
repository from `template/` and asks you to put your statements into `inbox/`. It reads the accounts,
their owners, and currencies from the statements, and asks you to confirm them in one table; it asks
a question only about what the statements cannot show.

To work in another language, write it after the command, in that language; the ledger remembers it:

```
/kingsmint:setup po slovensky
```

Updates: in Claude Code, `/plugin` > Marketplaces > kingsmint > Enable auto-update, or run
`claude plugin marketplace update kingsmint` and `claude plugin update kingsmint`. The next import in a ledger
moves it to the package of the new plugin version.

## Commands (in the ledger repository)

| Command | Does |
|---|---|
| `uv run kingsmint scan` | show what the files in `inbox/` are (bank, account, holder, period), without importing |
| `uv run kingsmint import` | import new files from `inbox/` |
| `uv run kingsmint reimport` | rebuild `ledger/` from `documents/` after changing rules |
| `uv run kingsmint expected` | the payments recorded in `expected.beancount` before the bank booked them, not matched yet, with their candidates |
| `uv run kingsmint rename OLD NEW` | renames an account (and its sub-accounts) in every file, `ledger/` and `documents/`; also a change of owner |
| `uv run kingsmint psd2 connect BANK_ID` | a consent at the bank, through the kingsmint server (`psd2 device SERVER` sets it); `psd2 banks COUNTRY` lists the ids; it opens the bank in the browser and keeps the consent once the bank confirms |
| `uv run kingsmint psd2 fetch` | the banks' new days to `inbox/` for `import`, and the payments not booked yet; the device key is in the system keychain (`psd2 device`) |
| `uv run kingsmint check` | validate the ledger, and that each transfer between own accounts has both sides |
| `uv run kingsmint coverage` | the periods each account's statements cover, and the missing ones |
| `uv run kingsmint fava` | open Fava on http://localhost:5050 |
| `uv run kingsmint rates` | refresh month-end USD/EUR rates from the ECB |
| `uv run kingsmint doctor` | check the tools and the ledger files |

## Conventions

Accounts in your ledger tell the importer what they are:

```
2000-01-01 open Assets:Me:Bank:Current EUR
  iban: "SK..."                 ; statements with this IBAN belong here; transfers to it are internal
  statements_until: 2025-12-31  ; optional: after this date, transfers to it go through rules
2000-01-01 open Assets:Me:Broker:Cash
  ibkr: "U1234567"              ; IBKR account number; securities go to Assets:Me:Broker:Securities
```

Rules (`rules.beancount`):

```
2000-01-01 custom "rule" "REGEX" Account [Account share ...]
```

The regex is matched against `payee | narration | counterparty IBAN | amount`, with ` | mcc:5411` after it for a card
payment whose PSD2 data gives the merchant's category code (ISO 18245). The first matching
rule in file order wins; the date is the first day the rule applies. A rule also matches
`VS<variable symbol>` (`VS1234567890`) when the statement shows one.

## Privacy

- Your statements and ledger stay on your computer, in a repository that `/kingsmint:setup` creates
  without a remote. Keep it private: its history contains every statement.
- Without a subscription or a connected bank, none of your statements or ledger goes to the kingsmint server. With a
  paired phone, the server keeps the ledger only end-to-end encrypted. A connected bank's data passes through the server,
  which does not store it.
- Other network access: `uv` downloads packages, the app its updates, and `kingsmint rates` exchange rates from the ECB
  and, for a commodity with `ticker:`, its prices from Yahoo Finance.
- Claude Code sends what Claude reads (statements, ledger files, query results) to Anthropic as part
  of the conversation, under the terms of your Claude account.
- Fava listens on localhost only. To open it from your phone, use a private network (for example
  `tailscale serve`), never a public URL.

## License

MIT
