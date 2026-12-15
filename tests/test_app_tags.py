"""What a tag's payments come to (app/server/dashboard.py, budgets.py): the same in the list of tags, in the tag's
transactions and in its budget, on a small synthetic ledger."""
import datetime as dt
import sys
from pathlib import Path

import pytest
from beancount import loader

sys.path.insert(0, str(Path(__file__).parent.parent / "app" / "server"))
import budgets
import dashboard

OPENS = """option "operating_currency" "EUR"
2020-01-01 open Assets:Me:Bank:Current EUR
2020-01-01 open Assets:Me:Property:Cottage EUR
2020-01-01 open Assets:Me:Boat EUR
  km-kind: "property"
2020-01-01 open Assets:Me:Flat USD
  km-kind: "property"
2020-01-01 open Assets:Me:Investments:Fund EUR
2020-01-01 open Liabilities:Me:Loan EUR
2020-01-01 open Equity:Opening-Balances
2020-01-01 open Income:Other
2020-01-01 open Expenses:Cash
2020-01-01 open Expenses:Home
2026-02-01 custom "budget-tag" "fence" 8000.00 EUR
"""


def payment(to, amount, source="Assets:Me:Bank:Current", tag="fence", day="2026-03-01"):
    return f'{day} * "Builder" "work" #{tag}\n  {to}  {amount} EUR\n  {source}\n'


def numbers(text, tag="fence"):
    """The tag's total in the list, the sum of its rows (money in is positive), and what its budget says."""
    entries, errors, options = loader.load_string(OPENS + text)
    assert not errors
    rate = lambda c, d: None
    total = {t["tag"]: t["total"] for t in dashboard.tags(entries, options, rate)["tags"]}[tag]
    rows = [r for r in dashboard.transactions(entries, options, rate, "2026-01", "2026-12", tag=tag)["rows"]
            if tag in r["tags"]]
    budget = budgets.overview(entries, options, rate, today=dt.date(2026, 12, 1))["tags"][0]
    return total, -sum(r["amount"] for r in rows), budget["spent"]


@pytest.mark.parametrize("text, paid", [
    (payment("Expenses:Home", 700), 700),
    (payment("Assets:Me:Property:Cottage", 700), 700),  # the same payment after its category changed
    (payment("Assets:Me:Boat", 700), 700),  # property by its km-kind
    (payment("Expenses:Home", 700, "Expenses:Cash"), 700),
    (payment("Assets:Me:Property:Cottage", 700, "Expenses:Cash"), 700),
    (payment("Assets:Me:Property:Cottage", 700) + payment("Expenses:Home", -50) + payment("Income:Other", -20), 630),
    (payment("Expenses:Home", 700) + payment("Expenses:Home", -50, "Expenses:Cash"), 650),  # a refund in cash
    (payment("Expenses:Cash", 200), 200),  # a withdrawal with the tag
    # money that only moved: an investment, a loan's principal; what nobody paid: an opening balance
    (payment("Expenses:Home", 5) + payment("Assets:Me:Investments:Fund", 700) + payment("Liabilities:Me:Loan", 300)
     + payment("Assets:Me:Property:Cottage", 9000, "Equity:Opening-Balances"), 5),
])
def test_a_tag_comes_to_the_same_everywhere(text, paid):
    assert numbers(text) == (paid, paid, paid)


def test_a_property_in_the_tag_is_what_was_paid_into_it():
    """The tag's list filtered by the property too: its rows as in the tag; without the tag, the account's balance."""
    entries, _, options = loader.load_string(OPENS + payment("Assets:Me:Property:Cottage", 9000, "Equity:Opening-Balances", "old")
                                             + payment("Assets:Me:Property:Cottage", 700))
    ask = lambda **kw: dashboard.transactions(entries, options, lambda c, d: None, "2026-01", "2026-12",
                                              "Assets:Me:Property:Cottage", **kw)
    r = ask(tag="fence")
    assert [x["amount"] for x in r["rows"] if "fence" in x["tags"]] == [-700] and "opening" not in r
    assert ask()["rows"][-1]["balance"] == 9700


def test_property_rows_only_in_the_tag():
    """Without the tag's filter the list stays income and expenses, and a cash payment counts 0 (spent when withdrawn)."""
    entries, _, options = loader.load_string(OPENS + payment("Assets:Me:Property:Cottage", 700)
                                             + payment("Expenses:Home", 30, "Expenses:Cash"))
    ask = lambda **kw: dashboard.transactions(entries, options, lambda c, d: None, "2026-01", "2026-12", **kw)["rows"]
    assert [(r["account"], r["amount"], r.get("cash")) for r in ask()] == [("Expenses:Home", 0, -30)]
    assert [(r["account"], r["amount"], r.get("cash")) for r in ask(tag="fence")] == [
        ("Assets:Me:Property:Cottage", -700, None), ("Expenses:Home", -30, None)]


@pytest.mark.parametrize("to, source, marked", [
    ("Assets:Me:Property:Cottage", "Expenses:Cash", True),
    ("Expenses:Cash", "Assets:Me:Property:Cottage", False),  # a refund in cash
    ("Assets:Me:Bank:Current", "Expenses:Cash", False),  # cash put back into the bank
    ("Expenses:Home", "Expenses:Cash", False),
    ("Expenses:Cash", "Assets:Me:Bank:Current", False),  # a withdrawal
])
def test_cash_into_a_property_is_marked(to, source, marked):
    """Its row lowers the expenses (the cash counted as spent when withdrawn), so it reads as money in: it says why."""
    entries, _, options = loader.load_string(OPENS + payment(to, 700, source))
    ask = lambda **kw: dashboard.transactions(entries, options, lambda c, d: None, "2026-01", "2026-12", **kw)["rows"]
    assert [r.get("cash_property", False) for r in ask()] == [marked]
    assert not any("cash_property" in r for r in ask(tag="fence"))  # there the property's own row


@pytest.mark.parametrize("text, rows", [
    # 100 of cash: 70 into the cottage, 30 spent: the 30 as each cash payment, the rest is what went into the cottage
    (payment("Assets:Me:Property:Cottage", 70, "Expenses:Home 30 EUR\n  Expenses:Cash"),
     [("Expenses:Home", 0, -30, False), ("Expenses:Cash", 70, None, True)]),
    (payment("Assets:Me:Property:Cottage", 150, "Assets:Me:Bank:Current -50 EUR\n  Expenses:Cash"),  # cash and a bank
     [("Expenses:Cash", 100, None, True)]),
    # a sold cottage and cash, put into the bank together
    (payment("Assets:Me:Bank:Current", 600, "Assets:Me:Property:Cottage -500 EUR\n  Expenses:Cash"),
     [("Expenses:Cash", 100, None, False)]),
    # a property in another currency, whole and split
    (payment("Assets:Me:Flat", "100 USD @ 1.10", "Expenses:Cash"), [("Expenses:Cash", 110, None, True)]),
    (payment("Assets:Me:Flat", "100 USD @ 1.10", "Expenses:Home 30 EUR\n  Expenses:Cash"),
     [("Expenses:Home", 0, -30, False), ("Expenses:Cash", 110, None, True)]),
    # two lines of cash: spent, and split with the cottage
    (payment("Expenses:Home", 50, "Expenses:Cash -20 EUR\n  Expenses:Cash"), [("Expenses:Home", 0, -50, False)]),
    (payment("Assets:Me:Property:Cottage", 70, "Expenses:Home 30 EUR\n  Expenses:Cash -60 EUR\n  Expenses:Cash"),
     [("Expenses:Home", 0, -30, False), ("Expenses:Cash", 70, None, True)]),
    # the cottage from the bank, the rest from cash
    (payment("Assets:Me:Property:Cottage", 70, "Assets:Me:Bank:Current -70 EUR\n  Expenses:Home 30 EUR\n  Expenses:Cash"),
     [("Expenses:Home", 0, -30, False)]),
])
def test_cash_row_says_only_what_went_into_the_property(text, rows):
    entries, errors, options = loader.load_string(OPENS + text)
    assert not errors
    rate = lambda c, d: None
    got = dashboard.transactions(entries, options, rate, "2026-03", "2026-03")["rows"]
    assert sorted((r["account"], r["amount"], r.get("cash"), "cash_property" in r) for r in got) == sorted(rows, key=lambda r: r[0])
    flows = dashboard.overview(entries, errors, options, rate, "2026-03", "month")["flows"]
    assert -sum(r["amount"] for r in got) == flows.get("Expenses", [0])[-1]  # the list comes to the overview's expenses


def test_cash_into_a_property_is_marked_in_another_operating_currency():
    entries, _, options = loader.load_string(OPENS.replace('"EUR"', '"CZK"', 1) + payment("Assets:Me:Property:Cottage", 70, "Expenses:Cash"))
    rows = dashboard.transactions(entries, options, lambda c, d: 25, "2026-03", "2026-03")["rows"]
    assert [(r["amount"], "cash_property" in r) for r in rows] == [(1750, True)]


@pytest.mark.parametrize("to, source, amount", [
    ("Assets:Me:Property:Cottage", "Expenses:Cash", -700),
    ("Assets:Me:Property:Cottage", "Assets:Me:Bank:Current", -700),
    ("Assets:Me:Property:Cottage", "Equity:Opening-Balances", 700),
    ("Assets:Me:Investments:Fund", "Assets:Me:Bank:Current", 700),  # only moved
    ("Expenses:Home", "Expenses:Cash", -700),
    ("Expenses:Cash", "Expenses:Home", 700),  # a refund in cash
    ("Expenses:Cash", "Assets:Me:Bank:Current", -700),
])
def test_amount_in_the_detail(to, source, amount):
    """Money out is negative in a payment's detail and in its payee's history, as in the tag's rows."""
    entries, _, options = loader.load_string(OPENS + payment(to, 700, source))
    e = next(e for e in entries if getattr(e, "payee", None))
    assert dashboard.entry(e, entries, options, lambda c, d: None, statement=False)["amount"] == amount
