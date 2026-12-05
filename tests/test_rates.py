"""kingsmint rates (src/kingsmint/rates.py) without the network: which currencies and tickers a ledger holds, and the
prices it writes, all in the operating currency."""
import datetime as dt
import io
import json
import zipfile

import pytest
from beancount import loader

from kingsmint import rates

RATES = {"2024-01-31": {"EUR": 1.0, "USD": 1.08, "CZK": 24.0, "GBP": 0.86},
         "2024-02-29": {"EUR": 1.0, "USD": 1.10, "CZK": 25.0, "GBP": 0.85}}


def test_held():
    entries, errors, _ = loader.load_string('''
2020-01-01 open Assets:Bank:Current CZK
2020-01-01 open Assets:Bank:Usd
2021-05-01 commodity VWCE.DE
  ticker: "VWCE.DE"
2020-01-01 commodity CSPX
  ticker: "CSPX.L"
2020-01-01 commodity BTC
2020-01-01 open Assets:Crypto BTC
2020-01-01 open Assets:Broker:Securities AAPL
2020-01-01 open Equity:Opening
2020-01-02 * "x"
  Assets:Bank:Usd  10.00 USD
  Equity:Opening
''')
    assert not errors
    # BTC and AAPL have no ticker: Yahoo's BTC is a fund, not the coin; a broker's statement prices its own
    assert rates.held(entries, "EUR", {"EUR", "USD", "CZK"}) == (
        {"USD", "CZK"}, {"VWCE.DE": ("VWCE.DE", dt.date(2021, 5, 1)), "CSPX": ("CSPX.L", dt.date(2020, 1, 1))})
    assert rates.held(entries, "CZK", {"EUR", "USD", "CZK"})[0] == {"USD"}


def test_ecb(monkeypatch):
    """The last day of each month, and the last day; a currency with no rate that day (N/A, empty) is left out."""
    csv = ("Date,USD,CZK,CYP,\n2024-03-04,1.09,25.3,N/A,\n2024-02-29,1.08,25.1,,\n2024-02-28,1.07,25.0,,\n"
           "2024-01-31,1.10,24.8,0.58,\n2012-12-31,1.3,25.1,0.58,\n")
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        z.writestr("eurofxref-hist.csv", csv)
    monkeypatch.setattr(rates, "fetch", lambda url: data.getvalue())
    assert rates.ecb() == {"2024-03-04": {"USD": 1.09, "CZK": 25.3, "EUR": 1.0},
                           "2024-02-29": {"USD": 1.08, "CZK": 25.1, "EUR": 1.0},
                           "2024-01-31": {"USD": 1.10, "CZK": 24.8, "CYP": 0.58, "EUR": 1.0}}


def test_yahoo(monkeypatch):
    """A month's bar starts at the exchange's midnight (in UTC the day before, in summer time): its close is the
    month's last day. The month not over gives the last price instead; a bad answer is None."""
    def at(*day, hour=0):
        return int(dt.datetime(*day, hour, tzinfo=dt.UTC).timestamp())
    chart = {"chart": {"result": [{
        "meta": {"currency": "EUR", "gmtoffset": 3600, "regularMarketPrice": 131.5,
                 "regularMarketTime": at(2024, 10, 15, hour=15)},
        "timestamp": [at(2024, 8, 31, hour=22), at(2024, 9, 30, hour=22), at(2024, 10, 1, hour=7)],
        "indicators": {"quote": [{"close": [120.0, None, 131.0]}]}}]}}
    monkeypatch.setattr(rates, "get", lambda url: (200, json.dumps(chart).encode()))
    assert rates.yahoo("VWCE.DE", dt.date(2024, 9, 2), dt.date(2024, 10, 16)) == (
        "EUR", [(dt.date(2024, 9, 30), 120.0), (dt.date(2024, 10, 15), 131.5)])
    unknown = json.dumps({"chart": {"result": None, "error": {"code": "Not Found"}}}).encode()
    for answer in ((404, unknown), (200, b"{}"), (200, b"not json"), (200, json.dumps({"chart": {"result": []}}).encode())):
        monkeypatch.setattr(rates, "get", lambda url: answer)
        assert rates.yahoo("X", dt.date(2024, 9, 2), dt.date(2024, 10, 16)) is None
    for answer in ((0, b""), (429, b"Too Many Requests"), (502, b"")):  # to try again, not an unknown ticker
        monkeypatch.setattr(rates, "get", lambda url: answer)
        with pytest.raises(rates.NoAnswer):
            rates.yahoo("X", dt.date(2024, 9, 2), dt.date(2024, 10, 16))


def test_write_keeps_a_tickers_prices_when_yahoo_does_not_answer(tmp_path, monkeypatch):
    (tmp_path / "main.beancount").write_text('''option "operating_currency" "EUR"
include "prices.beancount"
2021-05-01 commodity VWCE.DE
  ticker: "VWCE.DE"
2021-05-01 commodity XYZ.DE
  ticker: "XYZ.DE"
2024-02-01 commodity NEW.DE
  ticker: "NEW.DE"
''')
    old = "; old\n2024-01-31 price VWCE.DE  100 EUR\n2024-01-31 price USD  0.9 EUR\n"
    (tmp_path / "prices.beancount").write_text(old)
    monkeypatch.setattr(rates, "ecb", lambda: RATES)

    def yahoo(symbol, since, today):
        if symbol == "XYZ.DE":
            return None
        raise rates.NoAnswer("HTTP 429")
    monkeypatch.setattr(rates, "yahoo", yahoo)
    assert rates.write(tmp_path, dt.date(2024, 3, 1)) == [  # a new ticker without prices yet is tried again too
        f"VWCE.DE: Yahoo Finance did not answer (HTTP 429); {rates.AGAIN}",
        "XYZ.DE: Yahoo Finance does not know it (a ticker as Yahoo writes it: VWCE.DE, AAPL)",
        f"NEW.DE: Yahoo Finance did not answer (HTTP 429); {rates.AGAIN}"]
    assert (tmp_path / "prices.beancount").read_text().splitlines()[1:] == ["2024-01-31 price VWCE.DE  100 EUR"]
    monkeypatch.setattr(rates, "ecb", lambda: (_ for _ in ()).throw(RuntimeError("cannot download")))
    with pytest.raises(RuntimeError):
        rates.write(tmp_path)
    assert (tmp_path / "prices.beancount").read_text().splitlines()[1:] == ["2024-01-31 price VWCE.DE  100 EUR"]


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
