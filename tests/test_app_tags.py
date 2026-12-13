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
