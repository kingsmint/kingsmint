"""kingsmint rates (src/kingsmint/rates.py) without the network: which currencies and tickers a ledger holds, and the
prices it writes, all in the operating currency."""
import datetime as dt

from beancount import loader

from kingsmint import rates

RATES = {"2024-01-31": {"EUR": 1.0, "USD": 1.08, "CZK": 24.0, "GBP": 0.86},
         "2024-02-29": {"EUR": 1.0, "USD": 1.10, "CZK": 25.0, "GBP": 0.85}}


def test_held():
    entries, errors, _ = loader.load_string('''
2020-01-01 open Assets:Bank:Current CZK
2020-01-01 open Assets:Bank:Usd
2021-05-01 open Assets:Fund VWCE.DE
2022-01-01 open Assets:Other:Fund VWCE.DE
2020-01-01 open Assets:Broker:Cash
  ibkr: "U0"
2020-01-01 open Assets:Broker:Securities AAPL
2020-01-01 open Equity:Opening
2020-01-02 * "x"
  Assets:Bank:Usd  10.00 USD
  Equity:Opening
''')
    assert not errors
    assert rates.held(entries, "EUR", {"EUR", "USD", "CZK"}) == ({"USD", "CZK"}, {"VWCE.DE": dt.date(2021, 5, 1)})
    assert rates.held(entries, "CZK", {"EUR", "USD", "CZK"})[0] == {"USD"}


def test_text_in_another_operating_currency():
    """CZK per USD through EUR; a ticker in USD and one in pence, at the rate of their day; what has no price."""
    quotes = {"AAPL": ("USD", [(dt.date(2024, 1, 31), 100.0), (dt.date(2024, 2, 15), 110.0)]),
              "VOD.L": ("GBp", [(dt.date(2024, 2, 29), 85.0)]),
              "X.T": ("JPY", [(dt.date(2024, 2, 29), 1.0)])}
    out, missing = rates.text("CZK", RATES, {"USD", "JPY"}, quotes)
    assert out.splitlines()[1:] == [
        "2024-01-31 price USD  22.2222222222 CZK", "2024-02-29 price USD  22.7272727273 CZK",
        "2024-01-31 price AAPL  2222.222222 CZK", "2024-02-15 price AAPL  2444.444444 CZK",  # at January's rate
        "2024-02-29 price VOD.L  25 CZK"]  # 0.85 GBP at 25 / 0.85 CZK
    assert missing == ["JPY: no ECB rate to CZK", "X.T: no price in CZK (JPY has no ECB rate)"]
    _, errors, _ = loader.load_string("2024-01-01 commodity CZK\n" + out)
    assert not errors


def test_text_in_euros():
    out, missing = rates.text("EUR", RATES, {"USD"}, {"VWCE.DE": ("EUR", [(dt.date(2024, 2, 29), 105.2)])})
    assert out.splitlines()[1:] == ["2024-01-31 price USD  0.9259259259 EUR", "2024-02-29 price USD  0.9090909091 EUR",
                                    "2024-02-29 price VWCE.DE  105.2 EUR"]
    assert not missing
