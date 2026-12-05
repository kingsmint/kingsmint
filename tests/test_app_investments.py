"""The investment accounts in the overview (app/server/dashboard.py): the money put in less taken out, and the date of
the last price."""
import datetime as dt
import sys
from pathlib import Path

from beancount import loader
from beancount.core import prices

sys.path.insert(0, str(Path(__file__).parent.parent / "app" / "server"))
import dashboard

LEDGER = """
option "operating_currency" "EUR"
2024-01-01 open Assets:Me:Bank:Current
2024-01-01 open Assets:Me:Investments:Broker:Cash
2024-01-01 open Assets:Me:Investments:Broker:Securities "FIFO"
2024-01-01 open Assets:Transit
2024-01-01 open Equity:Opening-Balances
2024-01-01 open Expenses:Investments:Fees
2024-01-01 open Income:Investments:Dividends

2024-01-05 * "opening"
  Assets:Me:Investments:Broker:Cash  500 EUR
  Equity:Opening-Balances

2024-02-01 * "to the broker"
  Assets:Me:Bank:Current  -1000 EUR
  Assets:Transit

2024-02-03 * "from the bank"
  Assets:Transit  -1000 EUR
  Assets:Me:Investments:Broker:Cash

2024-02-10 * "buy"
  Assets:Me:Investments:Broker:Securities  10 ETF {100 EUR}
  Assets:Me:Investments:Broker:Cash  -1002 EUR
  Expenses:Investments:Fees  2 EUR

2024-03-15 * "dividend"
  Assets:Me:Investments:Broker:Cash  30 EUR
  Income:Investments:Dividends

2024-03-20 * "withdrawal, less a fee"
  Assets:Me:Investments:Broker:Cash  -201 EUR
  Expenses:Investments:Fees  1 EUR
  Assets:Me:Bank:Current  200 EUR

2024-03-28 price ETF 150 EUR
2024-03-31 price ETF 160 USD
"""


def test_investments():
    entries, errors, options = loader.load_string(LEDGER)
    assert not errors
    pmap = prices.build_price_map(entries)
    d = dashboard.overview(entries, errors, options, lambda c, day: prices.get_price(pmap, (c, "EUR"), day)[1],
                           period="2024-03", today=dt.date(2024, 4, 15))
    inv = d["investments"]
    assert d["ends"] == ["2024-01", "2024-02", "2024-03"]
    # the opening balance and the deposit count; the fees and the dividend are part of the gain; the withdrawal less
    assert inv["invested"] == [500, 1500, 1300]
    assert inv["priced"] == "2024-03-28"  # the last price in EUR, not the one in USD
    assert inv["unpriced"] == []
    value = sum(a["history"][-1] for a in d["accounts"] if a["kind"] == "investments")
    assert value == 10 * 150 + 500 + 1000 - 1002 + 30 - 201

    no_investments = LEDGER.replace("Investments:Broker", "Bank:Broker")
    entries, errors, options = loader.load_string(no_investments)
    assert "investments" not in dashboard.overview(entries, errors, options, lambda c, day: None,
                                                   today=dt.date(2024, 4, 15))


def test_a_security_without_a_price():
    """A security with no price in the operating currency counts 0: `unpriced` names it, so the gain is not read as a
    loss at current prices."""
    text = LEDGER.replace("2024-03-28 price ETF 150 EUR\n", "").replace("{100 EUR}", "{100 USD}").replace(
        "-1002 EUR", "-1000 USD\n  Assets:Me:Investments:Broker:Cash  -2 EUR")
    entries, errors, options = loader.load_string(text + "2024-02-01 price USD 0.9 EUR\n")
    assert not errors
    pmap = prices.build_price_map(entries)
    d = dashboard.overview(entries, errors, options, lambda c, day: prices.get_price(pmap, (c, "EUR"), day)[1],
                           period="2024-03", today=dt.date(2024, 4, 15))
    assert d["investments"]["unpriced"] == ["ETF"]


def test_meanings():
    """km- metadata wins over the name; an owner is any name; a short name without the owner and the type word."""
    entries, errors, _ = loader.load_string("""
2000-01-01 open Assets:Jana:Bank:VUB:Current
2000-01-01 open Assets:Jana:Auto
2000-01-01 open Assets:Cash:Wallet
2000-01-01 open Assets:Sporenie:Fond
  km-kind: "investments"
  km-owner: "Peter Nový"
  km-name: "Dôchodkový fond"
2000-01-01 open Assets:Me:Property:Byt
  km-kind: "nonsense"
2000-01-01 open Liabilities:Bank:Hypo
""")
    assert not errors
    m = dashboard.meanings(entries)
    assert m["Assets:Jana:Bank:VUB:Current"] == {"kind": "current", "owner": "Jana", "name": "VUB · Current"}
    assert m["Assets:Jana:Auto"] == {"kind": "other", "owner": "Jana", "name": "Auto"}
    assert m["Assets:Cash:Wallet"] == {"kind": "other", "owner": None, "name": "Cash · Wallet"}
    assert m["Assets:Sporenie:Fond"] == {"kind": "investments", "owner": "Peter Nový", "name": "Dôchodkový fond"}
    assert m["Assets:Me:Property:Byt"]["kind"] == "property"
    assert m["Liabilities:Bank:Hypo"] == {"kind": "liabilities", "owner": None, "name": "Hypo"}
    assert dashboard.invested("Assets:Sporenie:Fond", {"km-kind": "investments"})
    closed, _, _ = loader.load_string('2000-01-01 open Assets:Ex:Bank:A\n2000-01-01 open Assets:Me:Bank:B\n'
                                      '2020-01-01 close Assets:Ex:Bank:A\n')
    assert dashboard.owners(closed, dashboard.meanings(closed)) == ["Me"]  # an owner with only closed accounts: none
