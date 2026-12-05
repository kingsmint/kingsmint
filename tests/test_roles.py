"""The accounts the app needs, by their km-role (kingsmint.roles), else by name."""
import sys
from pathlib import Path

from beancount import loader

from kingsmint import roles

sys.path.insert(0, str(Path(__file__).parent.parent / "app" / "server"))
import dashboard  # noqa: E402

LEDGER = """
option "operating_currency" "EUR"
2000-01-01 open Assets:Ucet
2000-01-01 open Equity:Zaciatok
  km-role: "opening"
2000-01-01 open Expenses:Hotovost
  km-role: "cash"
2000-01-01 open Expenses:Food
2024-01-02 * "ATM"
  Assets:Ucet  -100 EUR
  Expenses:Hotovost
2024-01-03 * "Pekáreň"
  Expenses:Food  10 EUR
  Expenses:Hotovost
"""


def test_roles_from_metadata_else_names():
    entries, errors, options = loader.load_string(LEDGER)
    assert not errors
    r = roles.roles(entries)
    assert r["opening"] == "Equity:Zaciatok" and r["cash"] == "Expenses:Hotovost"
    assert r["gains"] == "Income:Investments:Gains"  # no km-role: the name
    assert roles.problems(entries) == []
    # a cash payment from the cash account of the role counts 0 in its category: spent when withdrawn
    rows = dashboard.transactions(entries, options, lambda c, d: None, "2024-01", "2024-01")["rows"]
    assert [(x["account"], x["amount"], x.get("cash")) for x in rows] == [
        ("Expenses:Hotovost", -100.0, None), ("Expenses:Food", 0, -10.0)]


def test_problems():
    entries, _, _ = loader.load_string(LEDGER + '2000-01-01 open Equity:Opening-Balances\n  km-role: "opening"\n'
                                       '2000-01-01 open Assets:X\n  km-role: "wallet"\n')
    assert roles.problems(entries) == [
        'Equity:Zaciatok and Equity:Opening-Balances both have km-role: "opening": keep it on one',
        'Assets:X has km-role: "wallet", which is none of ' + ", ".join(roles.ROLES)]


def test_a_closed_account_gives_up_its_role():
    entries, _, _ = loader.load_string(LEDGER.replace('option "operating_currency" "EUR"\n', "")
                                       + "2020-01-01 close Expenses:Hotovost\n")
    assert roles.roles(entries)["cash"] == "Expenses:Cash"
