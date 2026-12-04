"""Write prices.beancount in a ledger: the prices of the currencies and tickers it holds, in its operating currency.

Currencies: month-end ECB reference rates since 2013, through EUR for another operating currency (CZK per USD is CZK
per EUR / USD per EUR). Tickers: the commodity of an account whose `open` has `ticker: "VWCE.DE"` (as the app opens an
investment with a ticker), the symbol Yahoo Finance knows it by: month-end closes since the account opened, and the
last price, at the ECB rate of their day. A ticker Yahoo does not answer for keeps its prices from before. Fava and the overview take a price only to the
operating currency, not through a second one, so every price is written in it. The app runs it once a day."""

import csv
import datetime as dt
import io
import json
import os
import subprocess
import zipfile
from bisect import bisect_right
from pathlib import Path

from beancount import loader
from beancount.core.data import Open, Transaction

URL = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist.zip"
YAHOO = "https://query1.finance.yahoo.com/v8/finance/chart/{}?period1={}&period2={}&interval=1mo"
SINCE = "2013"
AGAIN = "kept its prices from before, tries again in an hour"  # the app's server tries again
SUBUNITS = {"GBp": ("GBP", 100), "GBX": ("GBP", 100), "ZAc": ("ZAR", 100), "ILA": ("ILS", 100)}  # quoted in cents


def get(url: str) -> tuple[int, bytes]:
    """The HTTP status and the body; status 0 when there was no answer (no network)."""
    # curl: uses the system certificates (Python may not find them); Yahoo refuses a request without a browser's agent
    r = subprocess.run(["curl", "-sL", "-A", "Mozilla/5.0", "-w", "%{stderr}%{http_code}", url], capture_output=True)
    status = r.stderr.decode(errors="replace").strip()[-3:]
    return (int(status) if r.returncode == 0 and status.isdigit() else 0), r.stdout


def fetch(url: str) -> bytes | None:
    status, data = get(url)
    return data if status == 200 and data else None


class NoAnswer(Exception):
    """Yahoo did not answer, or refused (HTTP 429, 5xx): to try again, not a ticker it does not know."""


def ecb() -> dict[str, dict[str, float]]:
    """The ECB's rates of the last day of each month since SINCE, and of the last day: date -> currency -> units per
    EUR (EUR itself 1)."""
    data = fetch(URL)
    if data is None:
        raise RuntimeError(f"cannot download {URL}")
    rows = csv.DictReader(io.TextIOWrapper(zipfile.ZipFile(io.BytesIO(data)).open("eurofxref-hist.csv"), "utf-8"))
    last = {}  # rows are newest first: the first of each month is its last day
    for r in rows:
        if r["Date"] >= SINCE and r["Date"][:7] not in last:
            last[r["Date"][:7]] = (r["Date"], {c: float(v) for c, v in r.items() if c and c != "Date" and v not in ("", "N/A")}
                                   | {"EUR": 1.0})
    return dict(last.values())


def yahoo(symbol: str, since: dt.date, today: dt.date) -> tuple[str, list[tuple[dt.date, float]]] | None:
    """A ticker's currency and its closes: the last day of each month from `since`, and the last price; None when
    Yahoo does not know it (HTTP 404, or no chart). Raises NoAnswer when it did not answer."""
    start = int(dt.datetime(since.year, since.month, 1, tzinfo=dt.UTC).timestamp())
    status, data = get(YAHOO.format(symbol, start, int(dt.datetime.now(dt.UTC).timestamp())))
    if status not in (200, 404):
        raise NoAnswer(f"HTTP {status}" if status else "no answer")
    try:
        r = json.loads(data)["chart"]["result"][0]
        meta, closes = r["meta"], r["indicators"]["quote"][0]["close"]
    except (TypeError, ValueError, KeyError, IndexError):
        return None
    local = lambda t: dt.datetime.fromtimestamp(t + meta.get("gmtoffset", 0), dt.UTC).date()
    out = []
    for t, close in zip(r.get("timestamp") or [], closes):
        # a month's bar starts at the exchange's midnight of its first day, in summer or winter time: noon is that day
        month = dt.datetime.fromtimestamp(t + 12 * 3600, dt.UTC).date()
        end = dt.date(month.year + month.month // 12, month.month % 12 + 1, 1) - dt.timedelta(days=1)
        if close is not None and end < today:
            out.append((end, close))
    if meta.get("regularMarketPrice") is not None:
        out.append((min(local(meta["regularMarketTime"]), today), meta["regularMarketPrice"]))
    return meta.get("currency", ""), out


def held(entries, operating: str, known: set[str]) -> tuple[set[str], dict[str, tuple[str, dt.date]]]:
    """The currencies (of `known`, the ECB's) other than `operating` that postings or accounts use; and the tickers:
    the commodity of each account opened with `ticker:` (not a currency), with its Yahoo symbol and the day its first
    account opened. Another commodity (BTC, a pension fund's units) is not asked for: Yahoo may know another thing by
    that name."""
    opens = [e for e in entries if isinstance(e, Open)]
    used = {c for e in opens for c in e.currencies or ()}
    used |= {p.units.currency for e in entries if isinstance(e, Transaction) for p in e.postings}
    tickers = {}
    for e in sorted(opens, key=lambda e: e.date):
        if "ticker" in e.meta and e.currencies and len(e.currencies) == 1 and e.currencies[0] not in known:
            tickers.setdefault(e.currencies[0], (str(e.meta["ticker"]), e.date))
    return (used & known) - {operating}, tickers


def num(x: float) -> str:
    return f"{x:.10f}".rstrip("0").rstrip(".")


def text(operating: str, rates: dict[str, dict[str, float]], currencies: set[str],
         quotes: dict[str, tuple[str, list[tuple[dt.date, float]]]]) -> tuple[str, list[str]]:
    """prices.beancount's text, and what has no price. `rates`: ecb(); `quotes`: ticker -> yahoo()."""
    days = sorted(rates)

    def rate(currency: str, day: str) -> float | None:
        """The operating currency per unit of `currency` on `day`, at the ECB's last rate before."""
        i = bisect_right(days, day)
        r = i and rates[days[i - 1]]
        if not r or currency not in r or operating not in r:
            return None
        return r[operating] / r[currency]

    lines, missing = [], []
    for c in sorted(currencies):
        priced = [f"{d} price {c}  {num(rate(c, d))} {operating}" for d in days if rate(c, d) is not None]
        lines += priced
        if not priced:
            missing.append(f"{c}: no ECB rate to {operating}")
    for ticker, (currency, closes) in sorted(quotes.items()):
        currency, cents = SUBUNITS.get(currency, (currency, 1))
        priced = [(d, close / cents * (1.0 if currency == operating else rate(currency, d.isoformat()) or 0)) for d, close in closes]
        if not any(p for _, p in priced):
            missing.append(f"{ticker}: no price in {operating} ({currency or 'unknown'} has no ECB rate)")
        lines += [f"{d} price {ticker}  {num(round(p, 6))} {operating}" for d, p in priced if p]
    return "; generated by kingsmint rates: ECB rates and Yahoo Finance prices; written again each day\n" + "".join(f"{line}\n" for line in lines), missing


def write(root: Path, today: dt.date | None = None) -> list[str]:
    """Writes `root`/prices.beancount; returns what has no price. A failed download raises RuntimeError and leaves the
    file as it was."""
    today = today or dt.date.today()
    entries, _, options = loader.load_file(str(root / "main.beancount"))
    operating = (options["operating_currency"] or ["EUR"])[0]
    rates = ecb()
    currencies, tickers = held(entries, operating, set().union(*rates.values()))
    path = root / "prices.beancount"
    before = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    quotes, missing, kept = {}, [], []
    for commodity, (symbol, since) in tickers.items():
        try:
            q = yahoo(symbol, since, today)
        except NoAnswer as e:  # it refuses many requests: the net worth keeps the prices it had
            kept += [line for line in before if line.split()[1:3] == ["price", commodity]]
            missing.append(f"{symbol}: Yahoo Finance did not answer ({e}); {AGAIN}")
            continue
        if q:
            quotes[commodity] = q
        else:
            missing.append(f"{symbol}: Yahoo Finance does not know it (a ticker as Yahoo writes it: VWCE.DE, AAPL)")
    out, unpriced = text(operating, rates, currencies, quotes)
    out += "".join(f"{line}\n" for line in kept)
    tmp = path.with_name(".prices.beancount.tmp")  # at once: Fava, which reads the ledger meanwhile, never sees a part
    tmp.write_text(out, encoding="utf-8")
    os.replace(tmp, path)
    return missing + unpriced


def main():
    for line in write(Path.cwd()):
        print(line)
    print((Path.cwd() / "prices.beancount").read_text(encoding="utf-8").count("\n") - 1, "prices")
