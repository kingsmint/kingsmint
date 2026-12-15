"""The app's page with the sample ledger: what a user does, through the real server (harness.py)."""
import calendar
import datetime as dt
import random
import re
import threading
import time
from decimal import Decimal
from pathlib import Path

import pytest
from playwright.sync_api import Page, expect

from conftest import load, ready
from kingsmint import sample
from harness import APP, CommandError, commands_in_main_rs

STATEMENTS = Path(__file__).parents[1] / "statements"


def test_opens_the_sample_ledger(app, page: Page):
    # a new command in main.rs needs its double in harness.py
    assert set(app.commands) == commands_in_main_rs()
    # confirm() is a command of Tauri's dialog plugin, which refuses it without this
    assert "dialog:allow-message" in (APP / "src-tauri" / "capabilities" / "default.json").read_text()
    expect(page.locator("#badge-text")).to_have_text("ledger")
    assert ["setTitle", "ledger — Kingsmint"] in page.evaluate("e2e.window")
    # Fava's frame, from the ledger's server, on its own origin
    page.locator("#show-fava").click()
    fava = page.frame_locator("iframe").first
    expect(fava.locator("body")).to_contain_text("Sample")


def inbox_files(page: Page):
    """The files of inbox/ on the inbox page: a line each, `name · what it is`, under its to-do."""
    return page.locator(".inbox-page .todo .sub .small")


def add_statements(page: Page, app, *paths):
    """The inbox's Add statements, with the file dialog answering `paths`."""
    page.locator("#show-inbox").click()
    page.evaluate("ps => e2e.dialog.push(ps)", [str(p) for p in paths])
    page.locator(".inbox-page header wa-button", has_text=app.t("addStatements")).click()


def test_inbox_takes_a_statement(app, page: Page):
    statement = STATEMENTS / "SK6611000000002987654321.csv"
    add_statements(page, app, statement)
    expect(inbox_files(page)).to_have_count(1)
    expect(inbox_files(page)).to_contain_text(statement.name)
    assert (app.dir / "inbox" / statement.name).exists()
    # the watcher's ledger-changed: the rail counts the statement
    expect(page.locator("#inbox-badge")).to_have_text("1")
    page.get_by_label(app.t("removeFile")).click()
    expect(inbox_files(page)).to_have_count(0)
    assert (app.trash / statement.name).exists()


def test_settings_save_to_the_ledger(app, page: Page):
    page.locator("#show-settings").click()
    owner = page.locator("wa-input[name=title] input")
    owner.fill("Jane Example")
    page.locator("form wa-button", has_text=app.t("save")).click()
    expect(page.locator("#settings-ledger form .note")).to_contain_text("Jane Example")
    assert 'option "title" "Jane Example"' in (app.dir / "main.beancount").read_text()


def booked(ledger: Path, account: str) -> int:
    """How many postings of the ledger's imported files name `account`."""
    return sum(f.read_text().count(f" {account} ") + f.read_text().count(f" {account}\n")
               for f in (ledger / "ledger").rglob("*.beancount"))


def test_transaction_category_changes_and_goes_back(app, page: Page):
    page.locator("#show-txns").click()
    # an expense of the month, opened by its amount (its payee and category are buttons of their own)
    # accounts read as Food › Groceries (accounts.js)
    row = page.locator(".txlist li.item", has=page.locator("button.pick", has_text="Food › ")).first
    row.locator(".trail").click()
    category = page.locator(".txn .cat-row .cat").first
    old = category.inner_text().strip()
    # the picker offers the payee's and the other categories; Enter takes the first
    page.locator(".txn .cat-row").first.click()
    page.locator(".picker input").press("Enter")
    expect(category).not_to_have_text(old)
    new = category.inner_text().strip()
    # written into the transaction's file, where a reimport keeps it
    expect(page.locator(".txn .tag", has_text=app.t("editedByHand"))).to_be_visible()
    assert booked(app.dir, new) >= 1
    # back to the rules: kingsmint reset and reimport
    page.locator(".txn button", has_text=app.t("byRules")).click()
    expect(category).to_have_text(old)
    expect(page.locator(".txn .tag", has_text=app.t("editedByHand"))).to_have_count(0)


def test_history_undoes_a_change(app, page: Page):
    page.locator("#show-history").click()
    page.locator("#history wa-button", has_text=app.t("turnOnVersions")).click()
    expect(page.locator("#history .note")).to_have_text(app.t("versionsOn"))
    assert (app.dir / ".jj").is_dir()
    page.keyboard.press("Escape")
    # a change: the owner, saved as a version
    page.locator("#show-settings").click()
    page.locator("wa-input[name=title] input").fill("Jane Example")
    page.locator("form wa-button", has_text=app.t("save")).click()
    expect(page.locator("#settings-ledger form .note")).to_contain_text("Jane Example")
    page.locator("#show-history").click()
    expect(page.locator("#history .version b").first).to_contain_text("Settings: title")
    page.locator("#history wa-button", has_text=app.t("undo")).click()
    expect(page.locator("#history .note")).to_contain_text("Start versions")  # the version it went back to
    assert 'option "title" "Sample"' in (app.dir / "main.beancount").read_text()


def amounts(text: str) -> list[str]:
    """The money in a text, in the sample's number format (sk_SK): 1 234 €."""
    return re.findall(r"\d[\d\u00a0\u202f]*(?:,\d+)?\s€", text)


def money(v: int, sign: str = "") -> re.Pattern:
    """An amount as the sample's number format (sk_SK) shows it: +20 000 €, alone or in a text."""
    return re.compile(re.escape(sign) + r"\s".join(f"{v:,}".split(",")) + r"\s€")


def extra_payments(*payments):
    """A mark: the ledger with these payments (to, amount, from) in this month and in the last one, and a cottage."""
    def change(ledger: Path):
        first = dt.date.today().replace(day=1)
        with open(ledger / "accounts.beancount", "a") as f:
            f.write("\n2000-01-01 open Assets:Me:Property:Cottage EUR\n2000-01-01 open Expenses:Refunded EUR\n")
        with open(ledger / "cash.beancount", "a") as f:
            for day in (first, first - dt.timedelta(days=1)):
                f.writelines(f'\n{day} * "Builder {i}"\n  {to}  {amount}.00 EUR\n  {source}\n'
                             for i, (to, amount, source) in enumerate(payments))
    return pytest.mark.ledger.with_args(change)


COTTAGE = "Assets:Me:Property:Cottage"
OUTSIDE = "Equity:Opening-Balances"  # not a bank: its statements' balances would not agree


@pytest.mark.parametrize("label", [
    "expenses",
    # a refund, and cash withdrawn before that went into a property: neither is income
    pytest.param("expenses", marks=extra_payments(("Expenses:Food:Groceries", -30, OUTSIDE), (COTTAGE, 70, "Expenses:Cash"))),
    # refunds that outweigh the spending, less what the category paid in cash
    pytest.param("refunds", marks=extra_payments(("Expenses:Food:Groceries", -50000, OUTSIDE),
                                                 ("Expenses:Food:Groceries", 100, "Expenses:Cash"))),
    pytest.param("expenses", marks=extra_payments((COTTAGE, 50000, "Expenses:Cash"))),  # more than the spending
    # the same with a small refund: no "Spent −49,000"
    pytest.param("expenses", marks=extra_payments((COTTAGE, 50000, "Expenses:Cash"), ("Expenses:Refunded", -5, OUTSIDE))),
])
def test_overview_and_transactions_agree(app, page: Page, label):
    # the sample follows today's date, so its numbers change; the two views of one month must not differ
    sub = page.locator(".tile", has_text=app.t("cashFlow")).locator(".sub").inner_text().strip()
    assert app.t(label) in sub
    top = page.locator(".tile", has_text=app.t("topCategory")).locator(".sub").inner_text()
    assert not re.search(r"[-−]\s?\d", top)  # no share of expenses below zero
    page.locator("#show-txns").click()
    expect(page.locator(".headline .flows")).to_have_text(sub)


@extra_payments((COTTAGE, 70, "Expenses:Cash"))
def test_cash_into_a_property_is_not_money_received(app, page: Page):
    page.locator("#show-txns").click()
    row = page.locator(".txlist li.item", has_text="Builder 0")
    expect(row.locator(".amount")).to_contain_text(app.t("cashProperty"))
    # in a tag: income, expenses and the property apart, as its categories
    row.locator(".trail").click()
    page.get_by_label(app.t("addTag")).fill("fence")
    page.locator(".txn .tags wa-button", has_text=app.t("add")).click()
    page.locator(".txn .tags button.name", has_text="#fence").click()
    expect(page.locator(".headline .flows")).to_have_text(
        re.compile(rf"{app.t('income')} 0\s€ · {app.t('expenses')} 0\s€ · {app.t('kind_property')} 70\s€"))
    expect(row.locator(".amount")).not_to_contain_text(app.t("cashProperty"))


def test_runway_edit_saves_and_undoes(app, page: Page):
    accounts = app.dir / "accounts.beancount"
    before = accounts.read_text()
    page.locator("#show-runway").click()
    page.locator("wa-button", has_text=app.t("runwayEdit")).click()
    # the savings account no longer counts as liquid money: a preview first, nothing written
    page.locator("label", has_text="Bank › VUB › Savings").locator("input").uncheck()
    save = page.locator(".edit-bar wa-button", has_text=f"{app.t('save')} (1)")
    expect(save).to_be_visible()
    assert accounts.read_text() == before
    save.click()
    expect(page.locator(".edit-bar[role=status]")).to_contain_text(app.t("runwaySaved"))
    assert 'liquid: "false"' in accounts.read_text()
    page.locator(".edit-bar[role=status] wa-button", has_text=app.t("runwayUndo")).click()
    expect(page.locator(".edit-bar[role=status]")).to_have_count(0)  # Undo saves the values from before, no offer
    assert 'liquid: "false"' not in accounts.read_text()


def test_rule_moves_the_payees_other_transactions(app, page: Page):
    page.locator("#show-txns").click()
    row = page.locator(".txlist li.item", has=page.locator("button.pick", has_text="Food › Groceries")).first
    payee = row.locator(".title").inner_text().strip()
    row.locator(".trail").click()
    page.locator(".txn .cat-row").first.click()
    page.locator(".picker input").fill("Restaurants")
    page.locator(".picker input").press("Enter")
    # the offer: the payee's other transactions to the same category, as a rule; Yes writes it and reimports
    offer = page.locator(".rule-offer")
    expect(offer).to_contain_text(payee)
    before = booked(app.dir, "Expenses:Food:Restaurants")
    offer.locator("wa-button", has_text=app.t("yes")).click()
    expect(offer).to_have_count(0)
    rules = (app.dir / "rules.beancount").read_text()
    # the new rule is the first one, so it wins over the sample's
    first = re.search(r'^\d{4}-\d\d-\d\d custom "rule" .*', rules, re.M)[0]
    assert first.endswith(" Expenses:Food:Restaurants") and "from the app" in rules
    assert booked(app.dir, "Expenses:Food:Restaurants") > before + 1


def until(page: Page, check, timeout=10_000, what=lambda: None):
    """Waits for `check()` of the harness's state, as `expect` waits for the page's; `what()` explains a failure."""
    for _ in range(timeout // 100):
        if check():
            return
        page.wait_for_timeout(100)
    assert check(), what()


def test_statement_goes_to_the_agent(app, page: Page):
    # Add statements, then Import at once: each action of the inbox waits 3 s for its own second click only.
    # A statement of an account the ledger does not have: the agent's
    add_statements(page, app, STATEMENTS / "SK6611000000002987654321.csv")
    expect(inbox_files(page)).to_contain_text(["SK6611000000002987654321.csv"])
    page.locator("wa-button", has_text=app.t("importWith").format(agent="claude")).click()
    # the whole task in the agent's terminal, then its Enter
    until(page, lambda: app.written().endswith(app.task("import") + app.task("save") + "\r"), what=app.written)


def test_two_tasks_reach_the_agent_as_two_messages(app, page: Page):
    # Import, then Close the month at once, before the new agent tab started: each its own message and Enter
    add_statements(page, app, STATEMENTS / "SK6611000000002987654321.csv")
    expect(inbox_files(page)).to_contain_text(["SK6611000000002987654321.csv"])
    page.locator("wa-button", has_text=app.t("importWith").format(agent="claude")).click()
    page.locator("wa-button", has_text=app.t("closeMonth").split("{")[0].strip()).click()
    writes = lambda: [args["data"] for name, args in app.calls if name == "pty_write"]  # noqa: E731
    until(page, lambda: len(writes()) >= 4, what=writes)
    page.wait_for_timeout(300)  # no write more after the second Enter
    import_task, close_task = app.task("import") + app.task("save"), app.task("close").split("{month}")[0]
    w = writes()
    assert len(w) == 4 and w[0] == import_task and w[1] == "\r" and w[2].startswith(close_task) and w[3] == "\r", w


def test_dropped_statement_lands_in_the_inbox(app, page: Page):
    page.evaluate("p => e2e.drop([p])", str(STATEMENTS / "SK6611000000002987654321.csv"))
    expect(inbox_files(page)).to_contain_text(["SK6611000000002987654321.csv"])


def test_problems_offer_the_fix(app, page: Page):
    main = app.dir / "main.beancount"
    before = main.read_text()
    main.write_text(before + "\n2025-01-01 * \"Broken\"\n  Assets:Nowhere  10 EUR\n  Expenses:Nowhere\n")
    # the watcher's ledger-changed: kingsmint check finds the accounts that were never opened. The banner waits until
    # the agent, which just started, is quiet
    expect(page.locator("#check")).to_contain_text(app.t("problems"), timeout=15_000)
    page.locator("#check button").click()
    until(page, lambda: app.written().endswith(app.task("fix") + app.task("save") + "\r"), what=app.written)
    main.write_text(before)
    expect(page.locator("#check")).to_have_count(0)


def test_server_failure_shows_why_and_tries_again(harness, page: Page):
    server_url = harness.commands["server_url"]

    def failed():
        raise CommandError("The server exited (exit status: 1); run `uv run fava main.beancount` to see why")
    harness.commands["server_url"] = failed
    load(page, harness)
    # plain words, and the error itself under Details
    expect(page.locator("#status.failed #message")).to_have_text(harness.t("startFailed"))
    expect(page.locator("#setup-log")).to_contain_text("The server exited")
    # fixed meanwhile: Try again opens the ledger
    harness.commands["server_url"] = server_url
    page.locator("#status wa-button", has_text=harness.t("tryAgain")).click()
    page.locator("#cover").wait_for(state="detached")


def test_offline_start_says_so(harness, page: Page):
    def failed():
        raise CommandError("error: Failed to fetch: `https://pypi.org/simple/fava/`\n  Caused by: dns error")
    harness.commands["server_url"] = failed
    load(page, harness)
    expect(page.locator("#status.failed #message")).to_have_text(harness.t("startOffline"))


def test_cash_payment_goes_to_cash_beancount(app, page: Page):
    page.locator("#show-txns").click()
    page.locator("wa-button", has_text=app.t("cashAdd")).click()
    form = page.locator("wa-dialog .cash-entry")
    settled(page)
    form.locator(".amount input").fill("12.50")
    form.locator("input.cat").click()
    form.locator(".picker input").fill("Groceries")
    form.locator(".picker input").press("Enter")
    form.locator(".payee input").fill("Market stall")
    form.locator("wa-button", has_text=app.t("save")).click()
    expect(form).to_have_count(0)
    cash = (app.dir / "cash.beancount").read_text()
    assert '"Market stall"' in cash and "12.50 EUR" in cash and "Expenses:Food:Groceries" in cash
    expect(page.locator(".txlist li.item", has_text="Market stall")).to_have_count(1)


def test_tag_groups_transactions(app, page: Page):
    page.locator("#show-txns").click()
    page.locator(".txlist li.item .trail").first.click()
    page.get_by_label(app.t("addTag")).fill("Trip 2026")
    page.locator(".txn .tags wa-button", has_text=app.t("add")).click()
    # Beancount's tag: no spaces, no capitals
    expect(page.locator(".txn .tags button.name", has_text="#trip-2026")).to_be_visible()
    assert any("#trip-2026" in f.read_text() for f in (app.dir / "ledger").rglob("*.beancount"))
    # the overview's Tags: the tag opens its transactions
    page.locator("#show-dashboard").click()
    page.locator("#dashboard button.more", has_text=app.t("tags")).click()
    page.locator("#dashboard tr", has_text="#trip-2026").click()
    expect(page.locator(".txlist li.item")).to_have_count(1)


@pytest.mark.ledger(lambda d: (d / "accounts.beancount").open("a").write(
    "\n2000-01-01 open Assets:Me:Property:Cottage EUR\n"))
def test_tag_total_stays_when_a_payment_goes_into_property(app, page: Page):
    page.locator("#show-txns").click()
    page.locator(".txlist li.item", has=page.locator("button.pick", has_text="Food › Groceries")).first.locator(".trail").click()
    page.get_by_label(app.t("addTag")).fill("fence")
    page.locator(".txn .tags wa-button", has_text=app.t("add")).click()
    page.locator(".txn .tags button.name", has_text="#fence").click()
    paid = page.locator(".headline strong").first
    expect(page.locator(".txlist li.item")).to_have_count(1)
    amount = paid.inner_text()
    cents = amounts(page.locator(".txlist li.item .amount").inner_text())
    # the same payment, now into the cottage: it stays in the tag with its amount
    page.locator(".txlist li.item .trail").click()
    page.locator(".txn .cat-row").first.click()
    page.locator(".picker input").fill("Cottage")
    page.locator(".picker input").press("Enter")
    until(page, lambda: booked(app.dir, "Assets:Me:Property:Cottage") == 1)
    page.locator("#dashboard nav").get_by_role("button", name=app.t("transactions"), exact=True).click()
    expect(page.locator(".txlist li.item button.pick", has_text="Cottage")).to_be_visible()
    expect(paid).to_have_text(amount)
    # the tag's payments into the cottage only: what was paid, not the cottage's balance
    page.locator("label.chip", has_text=app.t("account")).locator("select").select_option("Assets:Me:Property:Cottage")
    expect(paid).to_have_text(amounts(amount)[0])
    expect(page.locator(".txlist li.item .run")).to_contain_text(app.t("running"))
    page.locator("#show-dashboard").click()
    page.locator("#dashboard button.more", has_text=app.t("tags")).click()
    row = page.locator("#dashboard tr", has_text="#fence")
    assert amounts(row.locator("td").nth(1).inner_text()) == cents


def test_recurring_payment_confirmed_and_hidden(app, page: Page):
    rules = app.dir / "rules.beancount"
    page.locator("#dashboard button", has_text=app.t("recurringWaiting").format(n="")).click()
    row = page.get_by_role("button", name=re.compile("^Netflix "))
    row.get_by_role("button", name=app.t("recurringConfirm"), exact=True).click()
    until(page, lambda: 'custom "recurring" "Netflix" "include" "monthly"' in rules.read_text(), what=rules.read_text)
    # confirmed: no Confirm of its own any more
    expect(row.get_by_role("button", name=app.t("recurringConfirm"), exact=True)).to_have_count(0)
    # Not recurring: the payee's line says ignore
    row.get_by_role("button", name=app.t("recurringMenu")).click()
    row.get_by_role("menuitem", name=app.t("recurringHide")).click()
    until(page, lambda: 'custom "recurring" "Netflix" "ignore"' in rules.read_text(), what=rules.read_text)
    # Hidden (1): Bring back removes the payee's line, as before the Confirm
    page.locator("#dashboard button.pick", has_text=app.t("recurringHiddenList")).click()
    page.get_by_role("button", name=re.compile("^Netflix ")).get_by_role(
        "button", name=app.t("recurringRestore")).click()
    until(page, lambda: '"recurring" "Netflix"' not in rules.read_text(), what=rules.read_text)


def test_budget_for_a_category(app, page: Page):
    page.locator("#dashboard li button", has_text="Food").click()
    page.locator("wa-button", has_text=app.t("budgetSet")).click()
    settled(page)
    page.locator(".budget-form wa-input input").first.fill("500")
    page.locator(".budget-form wa-button", has_text=app.t("save")).click()
    budgets = app.dir / "budgets.beancount"
    line = re.compile(r'^\d{4}-\d\d-\d\d custom "budget" Expenses:Food "monthly" 500', re.M)
    until(page, lambda: line.search(budgets.read_text()), what=budgets.read_text)
    page.locator("#show-dashboard").click()
    expect(page.locator("#dashboard button", has_text=app.t("budgets"))).not_to_contain_text(app.t("budgetsNone"))


def test_trends_against_a_year_before(app, page: Page):
    page.locator("#dashboard li button", has_text="Food").click()
    page.get_by_role("radio", name=app.t("trends")).click()
    expect(page.locator("table.trends")).to_contain_text("Groceries")
    expect(page.locator("table.trends")).to_contain_text("Restaurants")
    assert app.settings["trends"]["on"]  # the app's setting, for the next account


def test_trends_amount_opens_its_transactions(app, page: Page):
    page.locator("#dashboard li button", has_text="Food").click()
    page.get_by_role("radio", name=app.t("trends")).click()
    # an amount of Groceries in a month shorter than 31 days (#45: its "-31" was no date in WebKit, and the table
    # stayed): that account's transactions of that month, the table gone
    page.locator("table.trends").wait_for()
    heads = page.locator("table.trends thead th").all_inner_texts()[1:]  # "Nov 2026", the sample's language
    months = [dt.datetime.strptime(h, "%b %Y") for h in heads]
    short = next(j for j, m in enumerate(months) if calendar.monthrange(m.year, m.month)[1] < 31)
    page.locator("table.trends tr", has_text="Groceries").locator("td").nth(short + 1).locator("button.more").click()
    expect(page.locator("table.trends")).to_have_count(0)
    items = page.locator(".txlist li.item")
    expect(items.first).to_be_visible()
    for label in items.locator("button.pick", has_text="›").all_inner_texts():
        assert label.endswith("Groceries"), label
    expect(page.locator("#dashboard nav")).to_contain_text(app.t("transactions"))


def test_dark_mode_and_theme(app, page: Page):
    page.locator("#show-settings").click()
    page.get_by_role("radio", name=app.t("mode-dark")).click()
    expect(page.locator("html")).to_have_class(re.compile(r"\bwa-dark\b"))
    page.locator("label.theme", has_text="Nord").click()
    expect(page.locator("html")).to_have_class(re.compile(r"\bkm-nord\b"))
    assert app.settings["mode"] == "dark" and app.settings["theme"] == "nord"


def settled(page: Page):
    """Waits until the form's dialog stops moving: as it opens, and as it shakes on a click beside it. WebKit's dialog
    takes the focus when it has opened, and a field filled before loses its text."""
    page.wait_for_function("""() => {
      const d = document.querySelector('wa-dialog')?.shadowRoot?.querySelector('dialog');
      return d?.open && !d.getAnimations().length;
    }""")


def shows_month(page: Page, month):
    """Waits for the month of what was saved: a form opened before its numbers come is emptied when they do."""
    expect(page.locator("#dashboard select").first).to_have_value(month)


def add_asset(page: Page, app, kind, name, value, ticker=None, units=None):
    """+ Asset or debt in the net worth, on 2020-01-01: before the sample, so that month holds only these. value: of all
    the units, with a ticker."""
    page.locator("#show-dashboard").click()
    page.locator(".tile", has_text=app.t("netWorth")).click()
    page.locator("wa-button", has_text=app.t(f"assetAdd_{kind}")).first.click()
    form = page.locator("wa-dialog .asset-entry")
    settled(page)
    form.locator("label.payee input").fill(name)
    if ticker:
        form.locator("label.ticker input").fill(ticker)
        form.locator("label.amount:not(.value) input").fill(units)
    form.locator("label.date input").fill("2020-01-01")
    form.locator("label.value input").fill(value)
    form.locator("wa-button", has_text=app.t("save")).click()
    expect(form).to_have_count(0)
    shows_month(page, "2020-01")


def worth_row(page: Page, app, name):
    """The account's row in a card of the net worth."""
    page.locator("#show-dashboard").click()
    page.locator(".tile", has_text=app.t("netWorth")).click()
    return page.locator(".worth-card button.row", has_text=name)


def new_value(page: Page, app, name, action, value, mode=None):
    """The account's transactions, from the net worth: + New value (or balance; an investment's Enter and its mode)
    today."""
    worth_row(page, app, name).click()
    page.locator("wa-button", has_text=app.t(action)).click()
    form = page.locator("wa-dialog .asset-entry")
    settled(page)
    if mode:
        form.get_by_role("radio", name=app.t(f"tradeMode_{mode}")).click()
    form.locator("label.value input").fill(value)
    form.locator("wa-button", has_text=app.t("save")).click()
    expect(form).to_have_count(0)
    shows_month(page, f"{dt.date.today():%Y-%m}")
    page.locator("#show-dashboard").click()


def test_assets_and_debts_without_statements(app, page: Page):
    add_asset(page, app, "property", "Flat Example", "100000")
    add_asset(page, app, "liabilities", "Loan from parents", "5000")
    add_asset(page, app, "investments", "World fund", "500", ticker="TEST.DE", units="10")
    # the overview shows the asset's month, 2020-01: the three of them only, the fund at cost
    page.locator("#show-dashboard").click()
    worth = page.locator(".tile", has_text=app.t("netWorth"))
    expect(worth.locator("strong")).to_have_text(money(100000 - 5000 + 500))
    prop = (app.dir / "property.beancount").read_text()
    assert "open Assets:Me:Property:Flat-Example" in prop and "open Liabilities:Loan-From-Parents" in prop
    assert "10 TEST.DE {{500.00 EUR}}" in prop


def test_new_value_moves_the_net_worth_not_the_income(app, page: Page):
    add_asset(page, app, "property", "Flat Example", "100000")
    # today: the value went up by 20,000; the month's net worth says so, its income does not
    new_value(page, app, "Flat Example", "assetValueAction", "120000")
    expect(page.locator(".tile", has_text=app.t("netWorth"))).to_contain_text(money(20000, "+"))
    income = page.locator(".tile", has_text=app.t("cashFlow")).locator(".sub")
    expect(income).to_contain_text(re.compile(rf"{app.t('income')} 0\s€"))
    assert "Equity:Revaluation" in (app.dir / "property.beancount").read_text()


def test_new_balance_of_a_debt_and_new_price(app, page: Page):
    add_asset(page, app, "liabilities", "Loan from parents", "5000")
    add_asset(page, app, "investments", "World fund", "500", ticker="TEST.DE", units="10")
    # owed 200 more than the payments (none) leave: interest
    new_value(page, app, "Loan from parents", "debtRevalued", "5200")
    new_value(page, app, "World fund", "tradeAction", "60", mode="price")
    prop = (app.dir / "property.beancount").read_text()
    assert "pad Liabilities:Loan-From-Parents Expenses:Loans:Interest" in prop
    assert re.search(r"price TEST\.DE +60\.00 EUR", prop)
    # the units stay; the net worth counts them at the last price
    expect(worth_row(page, app, "World fund").locator(".num")).to_have_text(money(600))


def test_worth_row_stays_its_account_as_numbers_come(app, page: Page):
    # a click on a row while another period's accounts come must not open the account that takes its place
    add_asset(page, app, "liabilities", "Loan from parents", "5000")
    row = worth_row(page, app, "Loan from parents").element_handle()
    rows = page.locator(".worth-card button.row")
    expect(rows).to_have_count(1)  # 2020-01: before the sample's accounts
    page.locator("#dashboard select").first.select_option(index=0)
    expect(rows).not_to_have_count(1)
    assert "Loan From Parents" in row.text_content()


def test_inbox_takes_any_file(app, page: Page, tmp_path):
    # synthetic files: an export of the owner's bookkeeping, and a statement of a bank kingsmint does not know
    sheet = tmp_path / "bookkeeping.xlsx"
    sheet.write_bytes(b"PK\x03\x04 not really a spreadsheet")
    csv = tmp_path / "unknown-bank.csv"
    csv.write_text("Datum;Suma;Popis\n01.10.2026;-12,50;Example shop\n")
    page.evaluate("ps => e2e.drop(ps)", [str(sheet), str(csv)])
    expect(inbox_files(page).filter(has_text=sheet.name)).to_contain_text(app.t("forAgentNote"))
    # a bank to learn, or another document: the agent's to-do, a warning, not an error
    expect(inbox_files(page).filter(has_text=csv.name)).to_contain_text(app.t("newBankNote"))
    # the button that removes a file is in its row, also beside a long note: not cut off at the card's edge, not below
    card = page.locator(".inbox-page .todo").bounding_box()
    for name in (sheet.name, csv.name):
        row = page.locator(".inbox-page .todo .sub", has_text=name)
        text, x = row.locator("span").first.bounding_box(), row.get_by_label(app.t("removeFile")).bounding_box()
        assert x["x"] + x["width"] <= card["x"] + card["width"] and x["y"] < text["y"] + text["height"], (name, x, text, card)
    expect(page.locator(".inbox-page .todo .item", has_text=app.t("importWith").format(agent="claude"))
           .locator(".dot")).to_have_class(re.compile(r"\bwarn\b"))
    page.locator("wa-button", has_text=app.t("importWith").format(agent="claude")).click()
    until(page, lambda: app.written().endswith(app.task("import") + app.task("save") + "\r"), what=app.written)


def test_overview_error_says_why_and_tries_again(app, page: Page):
    real = app.methods["dashboard"]

    def broken(**params):
        raise RuntimeError("the ledger has an error")
    app.methods["dashboard"] = broken
    page.get_by_role("button", name=re.compile(re.escape(app.t("previous")))).click()
    error = page.locator(".load-error[role=alert]")
    expect(error).to_contain_text(app.t("overviewFailed"))
    expect(error).to_contain_text("the ledger has an error")  # the server's own words
    app.methods["dashboard"] = real
    error.locator("wa-button", has_text=app.t("tryAgain")).click()
    expect(error).to_have_count(0)
    expect(page.locator(".tile", has_text=app.t("cashFlow"))).to_contain_text("€")


def test_saved_year_with_a_month_opens_a_year(harness, page: Page):
    # a layout saved while the overview loaded: Year on, and a month (before #44: cash flow 0 €, stuck)
    leaf = {"type": "leaf", "data": {"views": ["dashboard"], "activeView": "dashboard", "id": "1"}, "size": 800}
    dashboard = {"id": "dashboard", "contentComponent": "dashboard", "tabComponent": "tab", "title": "Overview",
                 "params": {"view": {"name": "overview"}, "unit": "year", "period": "2025-10"}}
    harness.tabs[str(harness.dir)] = {"layout": {
        "grid": {"root": {"type": "branch", "data": [leaf], "size": 720}, "width": 800, "height": 720,
                 "orientation": "HORIZONTAL"},
        "panels": {"dashboard": dashboard}, "activeGroup": "1"}}
    load(page, harness)
    expect(page.get_by_role("radio", name=harness.t("year"))).to_be_checked()
    expect(page.locator("#dashboard select").first).to_have_value(re.compile(r"^\d{4}$"))
    # 0 in either format: the app's language first, the ledger's once its state came
    zero = re.compile(r"^[+−-]?(€0|0\s€)$")
    expect(page.locator(".tile", has_text=harness.t("cashFlow")).locator("strong")).not_to_have_text(zero)


def flagged(ledger: Path) -> int:
    """The transactions of the imported files with the flag !, Uncategorized's own included."""
    head = re.compile(r"^\d{4}-\d\d-\d\d ! ", re.M)
    return sum(len(head.findall(f.read_text())) for f in (ledger / "ledger").rglob("*.beancount"))


def test_flag_stays_through_a_category_and_a_reimport(app, page: Page):
    before = flagged(app.dir)
    page.locator("#show-txns").click()
    row = page.locator(".txlist li.item", has=page.locator("button.pick", has_text="Food › Groceries")).first
    payee = row.locator(".title").inner_text().strip()
    row.locator(".flag-toggle").click()  # shows when the mouse is on the row
    until(page, lambda: flagged(app.dir) == before + 1)
    # Flagged (1): only that one
    page.locator("button.pick-tag", has_text=app.t("flaggedFilter")).click()
    items = page.locator(".txlist li.item")
    expect(items).to_have_count(1)
    expect(items.first).to_contain_text(payee)
    # a new category keeps the flag, and so does the way back to the rules (kingsmint reset, reimport)
    items.first.locator(".trail").click()
    expect(page.locator(".txn .tag", has_text=app.t("flagged"))).to_be_visible()
    page.locator(".txn .cat-row").first.click()
    page.locator(".picker input").press("Enter")
    expect(page.locator(".txn .tag", has_text=app.t("editedByHand"))).to_be_visible()
    page.locator(".txn button", has_text=app.t("byRules")).click()
    expect(page.locator(".txn .tag", has_text=app.t("editedByHand"))).to_have_count(0)
    expect(page.locator(".txn .tag", has_text=app.t("flagged"))).to_be_visible()
    assert flagged(app.dir) == before + 1


def test_transaction_detail_in_one_column_when_narrow(app, page: Page):
    page.locator("#show-txns").click()
    page.locator(".txlist li.item .trail").first.click()
    expect(page.locator(".txn .panels > *").nth(1)).to_be_attached()
    # the panel's width and its parts' boxes: [width, [x, y, width, height], ...]
    measure = """() => { const p = document.querySelector('.txn .panels');
      return [p.getBoundingClientRect().width,
              ...[...p.children].map((c) => {
                const r = c.getBoundingClientRect();
                return [r.x, r.y, r.width, r.height];
              })]; }"""

    def layout():
        """One or two columns, and whether each part fits in the detail's width."""
        panel, first, second = page.evaluate(measure)
        columns = "one" if second[1] >= first[1] + first[3] - 1 else "two"
        return columns, first[2] <= panel + 1 and second[2] <= panel + 1

    # the postings beside the payee's payments only when both have room; the layout follows a resize a moment later
    page.set_viewport_size({"width": 2600, "height": 900})
    until(page, lambda: layout() == ("two", True), what=layout)
    page.set_viewport_size({"width": 900, "height": 900})
    until(page, lambda: layout() == ("one", True), what=layout)


def test_first_start_adds_statements(harness, page: Page):
    harness.opened = False
    load(page, harness)
    # the start screen: one button, which makes the ledger and asks for the files while it is prepared
    page.evaluate("p => e2e.dialog.push([p])", str(STATEMENTS / "SK6611000000002987654321.csv"))
    page.locator("#welcome wa-button", has_text=harness.t("addStatements")).click()
    page.locator("#cover").wait_for(state="detached")
    expect(inbox_files(page)).to_contain_text(["SK6611000000002987654321.csv"])
    assert (harness.dir / "inbox" / "SK6611000000002987654321.csv").exists()


def test_budget_for_a_tag(app, page: Page):
    page.locator("#dashboard button", has_text=app.t("budgets")).first.click()
    page.locator("wa-button", has_text=app.t("budgetForTag")).click()
    settled(page)
    form = page.locator("form", has=page.locator("wa-input", has_text=app.t("budgetTag")))
    form.locator("wa-input").nth(0).locator("input").fill("fence")
    form.locator("wa-input").nth(1).locator("input").fill("New fence")
    form.locator("wa-input").nth(2).locator("input").fill("8000")
    form.locator("wa-button", has_text=app.t("save")).click()
    budgets = app.dir / "budgets.beancount"
    line = re.compile(r'^\d{4}-\d\d-\d\d custom "budget-tag" "fence" 8000', re.M)
    until(page, lambda: line.search(budgets.read_text()), what=budgets.read_text)
    # no payment has the tag yet: the budget says so
    expect(page.locator("#dashboard")).to_contain_text(app.t("budgetNoPayments").format(tag="fence"))


def test_account_filter_grouped_by_root(app, page: Page):
    page.locator("#show-txns").click()
    select = page.locator("label.chip", has_text=app.t("account")).locator("select")
    groups = select.locator("optgroup").evaluate_all("gs => gs.map((g) => g.label)")
    assert app.t("expenses") in groups and app.t("income") in groups
    # within a root, the name without it; the colon name on hover
    option = select.locator("option[value='Expenses:Food:Groceries']")
    expect(option).to_have_text("Food › Groceries")
    expect(option).to_have_attribute("title", "Expenses:Food:Groceries")
    select.select_option("Expenses:Food:Groceries")
    expect(page.locator(".txlist li.item").first).to_be_visible()
    for label in page.locator(".txlist li.item button.pick", has_text="›").all_inner_texts():
        assert label.endswith("Groceries"), label


def test_cash_shortcut_over_a_category(app, page: Page):
    # Food's transactions: ⌘N opens the cash payment over them, Food's own categories one click away
    page.locator("#show-txns").click()
    page.locator("label.chip", has_text=app.t("account")).locator("select").select_option("Expenses:Food")
    page.keyboard.press("Meta+n")
    form = page.locator("wa-dialog .cash-entry")
    expect(form.locator("button.tag", has_text="Groceries")).to_be_visible()
    settled(page)
    form.locator(".amount input").fill("7.20")
    form.locator("button.tag", has_text="Restaurants").click()
    form.locator(".payee input").fill("Street food")
    # a click beside the dialog keeps the filled form
    page.mouse.click(5, 5)
    settled(page)  # it shakes for a moment: a click then may miss Save; a closed dialog fails here
    expect(form).to_be_visible()
    form.locator("wa-button", has_text=app.t("save")).click()
    expect(form).to_have_count(0, timeout=15_000)  # a save makes a version (jj), slow on a busy machine
    cash = (app.dir / "cash.beancount").read_text()
    assert '"Street food"' in cash and "Expenses:Food:Restaurants" in cash and "7.20 EUR" in cash


def trade(page: Page, app, name, mode, units=None, total=None):
    """The investment's Enter, from the net worth: a buy, a sale or the units now, today."""
    worth_row(page, app, name).click()
    page.locator("wa-button", has_text=app.t("tradeAction")).click()
    form = page.locator("wa-dialog .asset-entry")
    settled(page)
    form.get_by_role("radio", name=app.t(f"tradeMode_{mode}")).click()
    if units:
        form.locator("label.amount:not(.value) input").first.fill(units)
    if total:
        form.locator("label.value input").fill(total)
    form.locator("wa-button", has_text=app.t("save")).click()
    return form


def test_investment_sale_books_the_gain(app, page: Page):
    add_asset(page, app, "investments", "World fund", "500", ticker="TEST.DE", units="10")
    # 4 of the units bought at 50 sold for 260: a gain of 60
    expect(trade(page, app, "World fund", "sell", "4", "260")).to_have_count(0)
    prop = (app.dir / "property.beancount").read_text()
    assert "Income:Investments:Gains" in prop
    # more units than it holds: the ledger could not book it, the form says why and nothing is saved
    form = trade(page, app, "World fund", "sell", "100", "1000")
    expect(form.locator(".error")).to_be_visible()
    assert (app.dir / "property.beancount").read_text() == prop


def test_another_owner(app, page: Page):
    page.locator("#show-dashboard").click()
    page.locator(".tile", has_text=app.t("netWorth")).click()
    page.locator("wa-button", has_text=app.t("assetAdd_property")).first.click()
    form = page.locator("wa-dialog .asset-entry")
    settled(page)
    form.locator("label.payee input").fill("Cottage")
    form.locator("wa-button", has_text=app.t("assetOwnerNew")).click()
    form.locator("label.owner input").fill("Jana")
    form.locator("label.value input").fill("30000")
    form.locator("wa-button", has_text=app.t("save")).click()
    expect(form).to_have_count(0)
    assert "open Assets:Jana:Property:Cottage" in (app.dir / "property.beancount").read_text()
    # two owners: the net worth names them, and a new asset asks whose
    expect(worth_row(page, app, "Cottage").locator("wa-badge")).to_have_text("Jana")
    page.locator("wa-button", has_text=app.t("assetAdd_property")).first.click()
    expect(form.get_by_role("radio", name="Jana")).to_be_visible()
    expect(form.get_by_role("radio", name="Me")).to_be_visible()
    # beside them Other, which asks for the new owner's name
    form.get_by_role("radio", name=app.t("assetOwnerOther")).click()
    expect(form.locator("label.owner input")).to_be_visible()


def own_cash_name(ledger: Path):
    """A ledger whose cash account has its own name, marked by km-role."""
    for f in ledger.rglob("*.beancount"):
        f.write_text(f.read_text().replace("Expenses:Cash", "Expenses:Hotovost"))


@pytest.mark.ledger.with_args(own_cash_name)  # with_args: a mark of one function alone would decorate it
def test_cash_account_of_another_name(app, page: Page):
    # the overview's cash line takes it for the cash account
    expect(page.locator("#dashboard")).to_contain_text("Hotovost")
    page.locator("#show-txns").click()
    page.locator("wa-button", has_text=app.t("cashAdd")).click()
    form = page.locator("wa-dialog .cash-entry")
    settled(page)
    form.locator(".amount input").fill("3.40")
    form.locator("input.cat").click()
    form.locator(".picker input").fill("Groceries")
    form.locator(".picker input").press("Enter")
    form.locator(".payee input").fill("Bakery")
    form.locator("wa-button", has_text=app.t("save")).click()
    expect(form).to_have_count(0, timeout=15_000)
    cash = (app.dir / "cash.beancount").read_text()
    assert re.search(r"Expenses:Hotovost +-3\.40 EUR", cash) and "Expenses:Cash" not in cash


def test_known_statement_imported_by_the_app(app, page: Page, tmp_path):
    # this month's statement of the sample's current account: its running balance goes on from the sample's last one
    today = dt.date.today()
    if today.month == 1:
        pytest.skip("the sample ends in December: this year has no statements yet, which is not the case tested")
    start, end = dt.date(today.year - 3, 1, 1), today.replace(day=1) - dt.timedelta(days=1)
    _, balance = sample.csv(*sample.movements(start, end, random.Random(7))[sample.CURRENT])
    statement = tmp_path / f"{sample.CURRENT}.csv"
    statement.write_text(sample.csv(balance, [(today, Decimal("-12.34"), "", "Example Shop", "Platba kartou")])[0])
    add_statements(page, app, statement)
    todo = page.locator(".inbox-page .todo .item", has_text=app.t("import"))
    expect(todo.first).to_contain_text("VUB")
    todo.first.locator("wa-button", has_text=app.t("import")).click()
    # the app imported it, not the agent: its new transaction, and a click shows it
    # the import's answer first, then its count: a wrong count fails at once, not after the wait
    new = page.locator(".inbox-page .todo .item", has_text=re.compile(app.t("bankNew").replace("{n}", r"\d+")))
    expect(new).to_be_visible()
    assert app.t("bankNew").format(n=1) in new.inner_text()
    assert app.task("import") not in app.written()
    new.locator("wa-button", has_text=app.t("bankShowNew")).click()
    expect(page.locator(".txlist li.item")).to_have_count(1)
    expect(page.locator(".txlist li.item")).to_contain_text("Example Shop")


def pick_category(page: Page, scope, text):
    """The detail's category: the picker, a search for `text`, its first account."""
    scope.locator(".cat-row").first.click()
    page.locator(".picker input").fill(text)
    page.locator(".picker input").press("Enter")


def test_uncategorized_one_by_one(app, page: Page):
    page.set_viewport_size({"width": 2000, "height": 900})  # the panel wide enough for the detail beside the list
    page.locator("#show-txns").click()
    page.get_by_role("radio", name=app.t("allTime")).click()
    page.locator("button.chip", has_text=app.t("uncategorizedFilter")).click()
    items = page.locator(".txlist li.item")
    expect(items.first).to_be_visible()
    n = items.count()
    assert n > 1
    items.first.locator(".trail").click()
    pager = page.locator(".txn .pager")
    expect(pager).to_contain_text(app.t("txnOf").format(n=1, m=n))
    # no picker offers Uncategorized; a category picked opens the next one, which is first now
    page.locator(".txn .cat-row").first.click()
    expect(page.locator(".picker li[role=option]").first).to_be_visible()
    for option in page.locator(".picker li[role=option]").all():
        assert "Uncategorized" not in (option.get_attribute("title") or "")
    page.locator(".picker input").fill("Sport")
    page.locator(".picker input").press("Enter")
    expect(pager).to_contain_text(app.t("txnOf").format(n=1, m=n - 1))
    # the picked one first in the next picker, kept in the app's settings for after a restart
    assert app.settings["pickedCategories"][0] == "Expenses:Sport"
    page.locator(".txn .cat-row").first.click()
    expect(page.locator(".picker li[role=option]").first).to_have_attribute("title", "Expenses:Sport")
    page.locator(".picker input").press("Escape")


def after_save(app) -> list:
    """Notes "saved" when entry_save answered, then "loaded" when the page asked for the rows again: it has the
    transaction the change gave back (its new hash) once it loads again (Dashboard.svelte changed())."""
    calls = []
    save, rows = app.methods["entry_save"], app.methods["dashboard"]

    def saved(**kw):
        r = save(**kw)
        calls.append("saved")
        return r

    def loaded(**kw):
        if "saved" in calls:
            calls.append("loaded")
        return rows(**kw)
    app.methods["entry_save"], app.methods["dashboard"] = saved, loaded
    return calls


def test_cash_payment_changed_and_removed(app, page: Page):
    page.locator("#show-txns").click()
    page.locator("wa-button", has_text=app.t("cashAdd")).click()
    form = page.locator("wa-dialog .cash-entry")
    settled(page)
    form.locator(".amount input").fill("9.90")
    form.locator("input.cat").click()
    form.locator(".picker input").fill("Groceries")
    form.locator(".picker input").press("Enter")
    form.locator(".payee input").fill("Corner shop")
    form.locator("wa-button", has_text=app.t("save")).click()
    expect(form).to_have_count(0, timeout=15_000)
    cash = app.dir / "cash.beancount"
    # in its detail, as a bank's transaction: another category
    page.locator(".txlist li.item", has_text="Corner shop").locator(".trail").click()
    calls = after_save(app)
    pick_category(page, page.locator(".txn"), "Restaurants")
    until(page, lambda: "loaded" in calls, what=lambda: calls)
    assert "Expenses:Food:Restaurants" in cash.read_text()
    assert "Expenses:Food:Groceries" not in cash.read_text().split('"Corner shop"')[1]
    # Remove the payment asks first; Undo would take it back
    page.once("dialog", lambda d: d.accept())
    page.locator(".txn button.action", has_text=app.t("cashRemove")).click()
    until(page, lambda: "Corner shop" not in cash.read_text(), what=cash.read_text)
    expect(page.locator(".txlist li.item", has_text="Corner shop")).to_have_count(0)


def cash_payments(ledger: Path):
    """Two cash payments of the app, the second one as an older version wrote it, without an id; and one between them."""
    day = dt.date.today().replace(day=1)
    with open(ledger / "cash.beancount", "a") as f:
        f.write(f'\n{day} * "Corner shop"\n  id: "cash-00000001"\n  Expenses:Food:Groceries  9.90 EUR\n  Expenses:Cash  -9.90 EUR\n'
                f'\n{day} * "Bakery"\n  id: "cash-00000002"\n  Expenses:Food:Groceries  2.00 EUR\n  Expenses:Cash  -2.00 EUR\n'
                f'\n{day} * "Old kiosk"\n  Expenses:Food:Groceries  3.00 EUR\n  Expenses:Cash  -3.00 EUR\n')


def open_payment(page: Page, app, payee):
    page.locator("#show-txns").click()
    page.get_by_role("radio", name=app.t("allTime")).click()
    page.locator(".txlist li.item", has_text=payee).locator(".trail").click()
    expect(page.locator(".txn h2").first).to_contain_text(payee)


def change(page: Page, what):
    """A change in the detail that shows, not waiting for its save."""
    txn = page.locator(".txn")
    if what == "category":
        pick_category(page, txn, "Restaurants")
    elif what == "payee":
        txn.locator("h2 button.editable").click()
        txn.locator("input.title").fill("Čerstvé & spol.")
        txn.locator("input.title").press("Enter")
    else:
        txn.locator("button.note").click()
        txn.locator("input.inline").fill("for two")
        txn.locator("input.inline").press("Enter")


def hold(app, method) -> threading.Event:
    """The server answers `method` only once the event is set: a slow disk."""
    go, run = threading.Event(), app.methods[method]

    def held(**kw):
        assert go.wait(20)
        return run(**kw)
    app.methods[method] = held
    return go


def remove_payment(page: Page, app) -> str:
    """Clicks Remove the payment and confirms; what the question said."""
    asked = []
    page.once("dialog", lambda d: (asked.append(d.message), d.accept()))
    page.locator(".txn button.action", has_text=app.t("cashRemove")).click()
    until(page, lambda: asked)
    return asked[0]


def block(text: str, payee: str) -> str:
    """A payment's text in cash.beancount, with the blank line above it."""
    return next("\n" + b.strip("\n") + "\n" for b in text.split("\n\n") if f'"{payee}"' in b)


@pytest.mark.ledger.with_args(cash_payments)
@pytest.mark.parametrize("payee", ["Corner shop", "Old kiosk"])
def test_cash_payment_removed_right_after_changes(app, page: Page, payee):
    cash = app.dir / "cash.beancount"
    before = cash.read_text()
    open_payment(page, app, payee)
    go = hold(app, "entry_save")
    for what in ("category", "note", "payee"):
        change(page, what)
    # before the changes are saved; the question names the payment as it shows now
    assert "Čerstvé & spol." in remove_payment(page, app)
    go.set()
    # three saves and the removal come first: slow on a busy machine
    expect(page.locator("wa-toast-item")).to_contain_text([app.t("cashRemoved")], timeout=20_000)
    expect(page.locator(".txlist li.item", has_text="Bakery")).to_have_count(1)
    assert cash.read_text() == before.replace(block(before, payee), "")  # this one, and the others as they were
    expect(page.locator(".txlist li.item", has_text=payee)).to_have_count(0)
    expect(page.locator("wa-toast-item[variant=danger]")).to_have_count(0)


@pytest.mark.ledger.with_args(cash_payments)
def test_cash_payment_comes_back_with_its_changes(app, page: Page):
    assert not app.methods["versions_init"]().get("error")
    cash = app.dir / "cash.beancount"
    open_payment(page, app, "Corner shop")
    calls = after_save(app)
    change(page, "note")
    change(page, "category")
    page.locator(".txn button.action", has_text=re.compile(f"^\\s*{re.escape(app.t('flag'))}\\s*$")).click()  # no version of its own
    until(page, lambda: calls.count("saved") == 3, what=lambda: calls)
    changed = cash.read_text()
    assert "for two" in changed and "Restaurants" in changed and '! "Corner shop"' in changed
    remove_payment(page, app)
    expect(page.locator("wa-toast-item")).to_contain_text([app.t("cashRemoved")])
    assert "Corner shop" not in cash.read_text()
    page.locator("wa-toast-item", has_text=app.t("cashRemoved")).locator("wa-button").click()
    until(page, lambda: cash.read_text() == changed, what=cash.read_text)
    expect(page.locator(".txlist li.item", has_text="Corner shop")).to_have_count(1)


@pytest.mark.ledger.with_args(cash_payments)
def test_cash_payment_stays_when_its_removal_fails(app, page: Page):
    before = (app.dir / "cash.beancount").read_text()
    open_payment(page, app, "Corner shop")
    run = app.methods["cash_remove"]
    app.methods["cash_remove"] = lambda **kw: {"error": "the disk is full"}
    remove_payment(page, app)
    expect(page.locator("wa-toast-item[variant=danger]")).to_contain_text(["the disk is full"])
    assert (app.dir / "cash.beancount").read_text() == before
    # the detail still shows it, and a second try removes it
    app.methods["cash_remove"] = run
    remove_payment(page, app)
    until(page, lambda: "Corner shop" not in (app.dir / "cash.beancount").read_text())


def two_coffees(ledger: Path):
    """Two equal cash payments of an older version, without an id, under another one."""
    day = dt.date.today().replace(day=1)
    lines = "  Expenses:Food:Groceries  2.00 EUR\n  Expenses:Cash  -2.00 EUR\n"
    with open(ledger / "cash.beancount", "a") as f:
        f.write(f'\n{day} * "Bakery"\n  id: "cash-00000002"\n{lines}' + f'\n{day} * "Coffee"\n{lines}' * 2)


@pytest.mark.ledger.with_args(two_coffees)
def test_no_other_cash_payment_removed(app, page: Page):
    # the first coffee gets another category and the bakery above goes: the second coffee now stands on the line where
    # the first one stood, so it has the hash that the first one had
    cash = app.dir / "cash.beancount"
    rows = page.locator(".txlist li.item", has_text="Coffee")
    page.locator("#show-txns").click()
    page.get_by_role("radio", name=app.t("allTime")).click()
    rows.last.locator(".trail").click()  # the first in the file
    expect(page.locator(".txn h2").first).to_contain_text("Coffee")
    change(page, "category")
    until(page, lambda: "Restaurants" in cash.read_text())
    assert cash.read_text().index("Restaurants") < cash.read_text().rindex("Groceries")
    open_payment(page, app, "Bakery")
    remove_payment(page, app)
    expect(rows).to_have_count(2)  # the list shows, then its rows load again, with the new hashes
    expect(page.locator(".txlist li.item", has_text="Bakery")).to_have_count(0)
    rows.filter(has_text="Groceries").locator(".trail").click()
    expect(page.locator(".txn h2").first).to_contain_text("Coffee")
    expect(page.locator(".txn .cat-row").first).to_contain_text("Groceries")
    remove_payment(page, app)
    until(page, lambda: cash.read_text().count("Coffee") == 1, what=cash.read_text)
    assert "Restaurants" in cash.read_text()  # the changed one stays


def test_phone_removed_only_after_a_yes(app, page: Page):
    phone = {"fingerprint": "ph1", "name": "Phone", "source": "paired", "added_at": 1, "this": False}
    removed = []
    app.methods["sync_status"] = lambda: {"available": True, "devices": [] if removed else [phone]}
    app.methods["sync_remove"] = lambda fingerprint: (removed.append(fingerprint), app.methods["sync_status"]())[1]
    app.methods["billing_status"] = lambda: {"available": True, "features": ["sync"]}
    page.reload()  # the settings ask for the phones as the page loads
    page.locator("#cover").wait_for(state="detached")
    expect(page.locator(".tile strong").first).to_have_text(re.compile(r"\d\s€$"))  # as the app fixture: the layout is there
    page.locator("#show-settings").click()
    button = page.locator("wa-button", has_text=app.t("phoneRemove"))
    asked = []
    page.once("dialog", lambda d: (asked.append(d.message), d.dismiss()))
    button.click()
    until(page, lambda: asked)
    page.wait_for_timeout(300)
    assert not removed
    page.once("dialog", lambda d: d.accept())
    button.click()
    until(page, lambda: removed == ["ph1"])


def test_settings_without_a_subscription(app, page: Page):
    answer = "GET /v1/billing/plans: HTTP 404"  # a server without Stripe
    def plans():
        raise ValueError(answer)
    app.methods["billing_status"] = lambda: {"available": True, "plan": None, "features": []}
    app.methods["billing_plans"] = plans
    rows = app.methods["settings"]
    note = "A long note of the account, " * 3
    app.methods["settings"] = lambda **k: (d := rows(**k), d["accounts"][0].update(note=note))[0]
    page.reload()
    page.locator("#cover").wait_for(state="detached")
    expect(page.locator(".tile strong").first).to_have_text(re.compile(r"\d\s€$"))
    page.locator("#show-settings").click()
    expect(page.locator("#settings-ledger")).to_contain_text(app.t("phonesNeedPlan"))
    numbers = page.locator(".inbox-page .rows .mono")
    expect(numbers.nth(1)).to_be_visible()
    assert len({round(n.bounding_box()["x"]) for n in numbers.all()}) == 1  # in line, also beside a note
    page.locator("wa-button", has_text=app.t("billingSubscribe")).click()
    dialog = page.locator("wa-dialog[open]")
    expect(dialog).to_contain_text(app.t("billingOff"))
    expect(dialog.locator(".error")).to_have_count(0)
    # opened again without a network: only that error, not what the server said before
    dialog.locator("wa-button", has_text=app.t("understood")).click()
    expect(dialog).to_have_count(0)
    answer = "the server is not reachable"
    page.locator("wa-button", has_text=app.t("billingSubscribe")).click()
    expect(dialog.locator(".error")).to_contain_text(answer)
    expect(dialog).not_to_contain_text(app.t("billingOff"))


def test_long_list_shows_more(app, page: Page):
    # all of the sample's transactions: 500 rows, then more on a click
    page.locator("#show-txns").click()
    page.get_by_role("radio", name=app.t("allTime")).click()
    items = page.locator(".txlist li.item")
    expect(items).to_have_count(500)
    page.locator("button.more", has_text=re.compile(re.escape(app.t("showMoreRows").split("(")[0]))).click()
    expect(items).not_to_have_count(500)
    assert items.count() > 500


def test_search_marks_its_matches(app, page: Page):
    page.locator("#show-txns").click()
    page.locator("input[type=search]").fill("lidl")
    items = page.locator(".txlist li.item")
    expect(items.first).to_be_visible()
    expect(items.first.locator("b.hit")).to_have_text(re.compile("^lidl$", re.I))


def test_back_to_the_last_full_month(app, page: Page):
    period = page.locator("#dashboard .period select")
    home = period.input_value()
    back = page.get_by_role("button", name=app.t("backToHome"))
    expect(back).to_have_count(0)
    page.get_by_role("button", name=re.compile(re.escape(app.t("previous")))).click()
    page.get_by_role("button", name=re.compile(re.escape(app.t("previous")))).click()
    expect(period).not_to_have_value(home)
    back.click()
    expect(period).to_have_value(home)
    expect(back).to_have_count(0)


def test_account_renamed_from_its_panel(app, page: Page):
    page.locator("#show-inbox").click()
    page.locator("#inbox button.account", has_text="Savings").click()
    # what the drawer shows, not the drawer itself: its host counts as hidden while it opens
    panel = page.locator("wa-drawer[open]")
    expect(panel.locator("button.link", has_text=app.t("editAccount"))).to_be_visible()
    panel.locator("button.link", has_text=app.t("editAccount")).click()
    panel.get_by_label(app.t("accountName")).fill("Assets:Me:Bank:VUB:Reserve")
    panel.locator("wa-button", has_text=app.t("rename")).click()
    expect(panel).to_contain_text(app.t("renameConfirm").format(**{"from": "Assets:Me:Bank:VUB:Savings",
                                                                    "to": "Assets:Me:Bank:VUB:Reserve"}))
    panel.locator("wa-button", has_text=app.t("renameYes")).click()
    # everywhere: the accounts, the imported files' folder; the inbox shows it by its new name
    # kingsmint rename writes the files first, then moves the folders
    until(page, lambda: (app.dir / "ledger" / "Assets-Me-Bank-VUB-Reserve").is_dir())
    accounts = (app.dir / "accounts.beancount").read_text()
    assert "Assets:Me:Bank:VUB:Reserve" in accounts and "Assets:Me:Bank:VUB:Savings" not in accounts
    expect(page.locator("#inbox button.account", has_text="Reserve")).to_be_visible()


def test_first_import_shows_the_overview(harness, page: Page):
    # a new ledger: no transaction yet, then the import brings them while the overview shows
    main = harness.dir / "main.beancount"
    full = main.read_text()
    main.write_text("\n".join(line for line in full.splitlines() if not line.startswith("include ")) + "\n")
    load(page, harness)
    page.locator("#cover").wait_for(state="detached")
    expect(page.locator("#dashboard")).to_contain_text(harness.t("noData"))
    # the first check is done: the page shows the ledger without them, not the wait for it
    expect(page.locator("#switch")).to_have_attribute(
        "title", re.compile("|".join(re.escape(harness.t(k)) for k in ("ledgerOk", "problems"))), timeout=20_000)
    page.wait_for_timeout(1000)
    main.write_text(full)
    expect(page.locator("#dashboard .tile", has_text=harness.t("cashFlow"))).to_contain_text("€", timeout=20_000)
    expect(page.locator(".load-error")).to_have_count(0)
    # and back to none, as a switch to a new ledger
    main.write_text("\n".join(line for line in full.splitlines() if not line.startswith("include ")) + "\n")
    expect(page.locator("#dashboard")).to_contain_text(harness.t("noData"), timeout=20_000)
    expect(page.locator(".load-error")).to_have_count(0)


def test_new_ledger_form_starts_empty(app, page: Page):
    name = page.locator("#menu form input")

    def fill():
        page.evaluate("e2e.dialog.push('/home/e2e/new')")
        page.locator("#menu form button[type=submit]").click()
    page.locator("#switch").click()
    page.locator("#menu button", has_text=app.t("newLedger")).click()
    name.fill("T1")
    fill()
    # refused: what was typed stays, with the error
    expect(page.locator("#menu .error")).to_contain_text("new_ledger")
    expect(name).to_have_value("T1")
    app.commands["new_ledger"] = lambda **args: str(app.dir)
    fill()
    expect(page.locator("#menu")).to_have_count(0)
    page.locator("#cover").wait_for(state="detached")
    # made: the next one starts empty
    page.locator("#switch").click()
    expect(name).to_have_count(0)
    page.locator("#menu button", has_text=app.t("newLedger")).click()
    expect(name).to_have_value("")


class Asking:
    """The page with a Claude Code that asks whether to trust the folder, and the task Import clicked."""

    def __init__(self, harness, page: Page):
        self.harness, self.page = harness, page
        harness.agents = ["claude", "codex"]
        self.agents = {}  # session -> agent
        self.times = []  # when each text was written
        say, start, write = harness.say, harness.pty_start, harness.commands["pty_write"]

        def started(agent, **args):
            session = start(agent=agent, **args)
            self.agents[session] = agent
            return session

        def wrote(**args):
            self.times.append((time.monotonic(), args))
            return write(**args)
        harness.say = lambda s: self.draw(b"Yes, I trust this folder\r\n") if self.agents.get(s) == "claude" else say(s)
        harness.commands |= {"pty_start": started, "pty_write": wrote}
        load(page, harness)
        ready(page, harness)
        add_statements(page, harness, STATEMENTS / "SK6611000000002987654321.csv")
        self.button = page.locator("wa-button", has_text=harness.t("importWith").split("{")[0].strip()).first
        self.button.click()
        expect(page.locator("#agent-note")).to_be_visible()
        page.wait_for_timeout(4000)  # longer than a task waits for a quiet agent, and than the button rests after a click
        assert harness.written() == ""  # an Enter would answer the question
        self.task = harness.task("import") + harness.task("save")

    def draw(self, data: bytes):
        for session in [s for s, agent in self.agents.items() if agent == "claude"]:
            self.harness.emit("pty-data", {"session": session, "data": list(data)})

    def trust(self):
        # the question goes, and the agent asks the terminal what it is: xterm.js's answer is no text of the user
        self.draw(b"\x1b[2J\x1b[Hready\r\n\x1b[c")

    def written(self, agent="claude") -> list:
        """(time, text) written to the agent, without the terminal's own answers."""
        return [(at, a["data"]) for at, a in self.times
                if self.agents[a["session"]] == agent and not a["data"].startswith("\x1b")]

    def texts(self, agent="claude") -> list[str]:
        return [text for _, text in self.written(agent)]


@pytest.mark.parametrize("answer", ["yes", "no", "another agent"])
def test_task_waits_for_the_trust_question(harness, page: Page, answer):
    ask = Asking(harness, page)
    if answer == "another agent":  # the question stays open; the task goes to the agent in view
        page.locator("#side-dock button.add").first.click()
        page.get_by_text("Codex", exact=True).first.click()
    ask.button.click()  # again: the task still goes once
    if answer == "another agent":
        until(page, lambda: ask.texts("codex") == [ask.task, "\r"], what=harness.written)
    page.wait_for_timeout(2000)
    if answer == "no":
        for session in [s for s, agent in ask.agents.items() if agent == "claude"]:
            harness.emit("pty-exit", session)
    else:
        ask.trust()
    if answer == "yes":
        until(page, lambda: ask.texts()[-1:] == ["\r"], what=harness.written)
    page.wait_for_timeout(3500)
    assert ask.texts() == ([ask.task, "\r"] if answer == "yes" else [])


def test_tasks_wait_for_a_trust_question_drawn_again(harness, page: Page):
    ask = Asking(harness, page)
    page.locator("wa-button", has_text=harness.t("closeMonth").split("{")[0].strip()).click()
    page.wait_for_timeout(2000)
    # the agent clears its screen, and draws the question again a moment later, wrapped in a narrow panel
    ask.draw(b"\x1b[2J\x1b[H")
    page.wait_for_timeout(700)
    ask.draw(b"Yes, I trust this\r\n  folder\r\n")
    page.wait_for_timeout(4000)
    assert ask.texts() == []
    expect(page.locator("#agent-note")).to_be_visible()
    # answered: both tasks, each its own message
    ask.trust()
    until(page, lambda: len(ask.texts()) >= 4, what=harness.written)
    texts = ask.texts()
    assert texts[:2] == [ask.task, "\r"] and texts[2].startswith(harness.task("close").split("{month}")[0])
    assert texts[3:] == ["\r"]
    assert ask.written()[2][0] - ask.written()[1][0] > 0.5


def test_held_task_does_not_join_what_the_user_types(harness, page: Page):
    ask = Asking(harness, page)
    ask.trust()
    page.wait_for_timeout(600)  # the page saw the answer
    page.locator(".xterm-helper-textarea:visible").first.focus()
    page.keyboard.type("my draft")
    expect(page.locator("wa-toast-item")).to_contain_text(harness.t("taskNotSent"))
    page.wait_for_timeout(1000)
    assert "".join(ask.texts()) == "my draft"


def test_problems_wait_until_the_agent_is_done(app, page: Page):
    done = threading.Event()

    def work():
        while not done.wait(0.1):  # as an agent's spinner
            for session in range(1, 5):
                app.emit("pty-data", {"session": session, "data": list(b".")})
    threading.Thread(target=work, daemon=True).start()
    check = page.locator("#check")
    page.locator("#side-dock .tab-btn", has_text="Claude Code").click()

    def type_for(seconds, banner):
        page.locator(".xterm-helper-textarea:visible").first.focus()
        for _ in range(seconds * 5):
            page.keyboard.type("a")
            page.wait_for_timeout(200)
            assert check.count() == banner
    try:
        main = app.dir / "main.beancount"
        main.write_text(main.read_text() + "\n2025-01-01 * \"Half\"\n  Assets:Nowhere  10 EUR\n  Expenses:Nowhere\n")
        expect(page.locator("#switch")).to_have_attribute("title", re.compile(app.t("problems")), timeout=15_000)
        type_for(6, banner=0)  # the next message, while the agent works
    finally:
        done.set()
    expect(check).to_contain_text(app.t("problems"), timeout=10_000)
    # the agent draws what the user types: that is no work, the banner stays
    write = app.commands["pty_write"]
    app.commands["pty_write"] = lambda session, data: (
        write(session=session, data=data), app.emit("pty-data", {"session": session, "data": list(data.encode())}))
    type_for(3, banner=1)
    # into the agent's terminal, not the shell's
    agents = [args["agent"] for name, args in app.calls if name == "pty_start"]
    assert {agents[args["session"] - 1] for name, args in app.calls if name == "pty_write"} == {"claude"}
