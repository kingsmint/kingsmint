"""The overview's numbers (ui/js/Dashboard.svelte) for one month or year and the 12 before it: the income and
expenses of every account and its parents in each, the balances of the asset and liability accounts, the runway, and the
payees behind an account. Amounts are in the operating currency: income and expenses at the rate of their day,
balances at the rate of the month's last day. Positive income and expenses; balances as booked (a liability is
negative)."""

import datetime as dt
import functools
import math
import re
import string
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from decimal import Decimal
from statistics import median

import beanquery
import beanquery.parser
from beancount.core import account as acc
from beancount.core.convert import get_weight
from beancount.core.data import Close, Custom, Open, Price, Query, Transaction
from fava.beans.funcs import hash_entry

from kingsmint.roles import roles

GOAL = 6  # months of the baseline that the liquid money should cover


@functools.lru_cache(maxsize=64)
def parsed(bql: str):
    """A query, parsed once: beanquery's parser takes ~0.2 s for a saved query, about as long as running it on 20k
    entries. The app runs the same few queries again after each change."""
    return beanquery.parser.parse(bql)


def key(d: dt.date) -> int:
    return d.year * 12 + d.month - 1


def label(k: int) -> str:
    return f"{k // 12}-{k % 12 + 1:02}"


def month_end(k: int) -> dt.date:
    return dt.date((k + 1) // 12, (k + 1) % 12 + 1, 1) - dt.timedelta(days=1)


def invested(account: str, meta=None) -> bool:
    """An investment account: an asset account that kind() counts as investments."""
    return account.startswith("Assets:") and kind(account, meta) == "investments"


TYPES = ("Bank", "Investments", "Property", "Loans")  # the type words of accounts.beancount's names
KINDS = ("current", "savings", "investments", "property", "loans", "other")  # the values of `km-kind`


def kind(account: str, meta=None) -> str:
    """The group of an asset or liability account in the net worth: the `km-kind` metadata of its `open` (`meta`),
    else by the names accounts.beancount defines."""
    parts = account.split(":")
    if parts[0] == "Liabilities":
        return "liabilities"
    if meta and meta.get("km-kind") in KINDS:
        return meta["km-kind"]
    for name in ("Investments", "Property", "Loans"):
        if name in parts:
            return name.lower()
    if "Bank" in parts:
        return "current" if parts[-1] == "Current" else "savings"
    return "other"


def named_owner(account: str) -> str | None:
    """The owner an asset's name gives: the parts between Assets and its type word (Assets:Jana:Bank:VUB -> Jana)."""
    parts = account.split(":")
    i = next((i for i, p in enumerate(parts) if p in TYPES), 0)
    return ":".join(parts[1:i]) or None if parts[0] == "Assets" else None


def meanings(entries) -> dict[str, dict]:
    """The asset and liability accounts that are open, each with its `kind`, `owner` and `name` (the short name the
    app shows): the `km-kind`, `km-owner` and `km-name` metadata of its `open`, else read from its name. An asset
    without a type word takes its second part as the owner when another account has that owner (Assets:Co:Auto)."""
    opens = {e.account: e.meta for e in entries if isinstance(e, Open) and e.account.startswith(("Assets:", "Liabilities:"))}
    known = {named_owner(a) for a in opens} - {None}
    return {a: meaning(a, m, known) for a, m in opens.items()}


def meaning(account: str, meta, known: set) -> dict:
    parts = account.split(":")
    said = str(meta.get("km-owner") or "")
    owner = named_owner(account) or (parts[1] if parts[0] == "Assets" and len(parts) > 2 and (
        parts[1] in known or parts[1].replace("-", " ").lower() == said.lower()) else None)
    rest = parts[1 + (owner.count(":") + 1 if owner else 0):]
    short = " · ".join(p.replace("-", " ") for p in rest if p not in TYPES) or account
    return {"kind": kind(account, meta), "owner": said or owner,
            "name": str(meta.get("km-name") or short)}


def owners(entries, info: dict) -> list[str]:
    """The owners of the assets that are open (`info`: meanings()), sorted."""
    shut = {e.account for e in entries if isinstance(e, Close)}
    return sorted({m["owner"] for a, m in info.items() if a.startswith("Assets:") and a not in shut and m["owner"]})


def valued(entries) -> set[str]:
    """The asset and liability accounts no statement shows, whose value the owner enters (edit.revalue): not a bank's
    asset (`Bank` in its name, or `km-kind` current or savings), not Assets:Transit, and neither it nor a sibling has an `iban` or `ibkr` (a broker's :Securities is the
    sibling of its :Cash). A bank's mortgage is one: the payments to it come from the current account's statements."""
    opens = [e for e in entries if isinstance(e, Open) and e.account.startswith(("Assets:", "Liabilities:"))]
    fed = {acc.parent(e.account) for e in opens if {"iban", "ibkr"} & e.meta.keys()}
    return {e.account for e in opens if e.account != "Assets:Transit"
            and not (e.account.startswith("Assets:") and ("Bank" in e.account.split(":")
                                                          or e.meta.get("km-kind") in ("current", "savings")))
            and acc.parent(e.account) not in fed and not {"iban", "ibkr"} & e.meta.keys()}


def tickers(entries, account: str | None, currency: str) -> list[str]:
    """The commodities an investment holds at cost, other than the operating currency (the tickers edit.trade or
    edit.add_asset bought on it), sorted; [] for another account."""
    return sorted({p.units.currency for e in entries if isinstance(e, Transaction) for p in e.postings
                   if p.account == account and p.cost is not None and p.units.currency != currency})


def money(n) -> float | None:
    return None if n is None else float(round(n, 2))


class Ledger:
    """The transactions, and amounts in the operating currency. `rate(currency, date)`: the price of a unit in the
    operating currency, or None."""

    def __init__(self, entries, options, rate):
        self.currency = (options["operating_currency"] or ["EUR"])[0]
        self.txns = [e for e in entries if isinstance(e, Transaction)]
        self.rate = rate
        self.cash = roles(entries)["cash"]  # spent when withdrawn: cash.beancount moves it to the categories
        self.property = {a for a, m in meanings(entries).items() if m["kind"] == "property"}

    def value(self, number, currency, day):
        if currency == self.currency:
            return number
        r = self.rate(currency, day)
        return None if r is None else number * r  # shortcut: no price drops the amount, as Trends does


def overview(entries, errors, options, rate, period: str | None = None, unit: str = "month",
             today: dt.date | None = None, span: int = 12) -> dict:
    """`period` (a month YYYY-MM or a year YYYY, by `unit`; else the last full month, or its year) and the `span`
    periods before it (Trends asks 24 months: each of 13 against the same month a year before), from the first with transactions. `window`: their labels; `ends`: the last month of each (YYYY-MM);
    `flows`: the Income and Expenses accounts and their parents, an amount per period; `accounts`: the balances at
    each period's end (a year's December, the year that is not over its last full month; `ends` may stop earlier), with their `kind`, `owner` and `name` (meanings()), `valued` when the owner enters the value (valued()); `owners`: of the assets not closed (owners()); `cash`: in the chosen period, the cash withdrawn and the cash payments entered (cash.beancount): the
    difference is the cash nobody categorized; `split`: the chosen period's expenses as `spent` and `refunds`, by the
    accounts above and below zero (each with its own postings; Expenses:Cash by its net, in spent); `home`: the last full month (the period without one); `last`: the
    date of the last transaction, where the statements end; `months`: how many months of each year count. A year that is not over
    counts its months up to the last full one, and so do the years before it, as Fava's Trends report compares them; a year before it whose statements
    start after January is left out. An investment account's `invested`: the money put into it by the end, less taken
    out. `investments`, when there are investment accounts: `invested` at each end, the
    money moved in less taken out, at the rate of its day; `priced`: the oldest last price of what they hold;
    `unpriced`: what they hold with no price by the end, which counts 0 in their value."""
    led = Ledger(entries, options, rate)
    info = meanings(entries)
    inv = lambda a: a.startswith("Assets:") and (info[a]["kind"] if a in info else kind(a)) == "investments"
    r = runway(entries, errors, options, led.currency)
    result = {"currency": led.currency, "goal": GOAL, "runway": r and asdict(r), "roles": roles(entries),
              "unit": unit}
    if not led.txns:
        return result | {"period": None, "periods": []}
    first = key(min(e.date for e in led.txns))
    last = key(max(e.date for e in led.txns))
    default = min(key(today or dt.date.today()) - 1, last)  # the last full month, not after the statements
    if unit == "year":
        sel = int(period[:4]) if period else default // 12  # a month's year: a page that changed only its unit
        months = default % 12 + 1 if sel == default // 12 else 12
        # the years before it from their January only: a year that starts later would compare less than its months
        window = [y for y in range(sel - span, sel) if y * 12 >= first] + [sel]
        ends = [y * 12 + months - 1 for y in window]
        # a balance at the year's end, the year that is not over at its last full month: its net worth is the same in
        # every window (the flows count the same months to compare, a balance needs none)
        points = [min(y * 12 + 11, default) for y in window]
        bucket = {y * 12 + m: y for y in window for m in range(months)}  # month -> its year, the months that count
        names = [str(y) for y in window]
        periods = [str(y) for y in range(max(last, default) // 12, first // 12 - 1, -1)]
    else:
        # a year: its December, or the last full month in the year that is not over
        sel = (key(dt.date.fromisoformat(period + "-01")) if len(period) > 4 else min(int(period) * 12 + 11, default)
               ) if period else default
        months = 1
        window = ends = points = [k for k in range(sel - span, sel + 1) if k >= first]
        bucket = {k: k for k in window}
        names = [label(k) for k in window]
        periods = [label(k) for k in range(last, first - 1, -1)]
    result |= {"period": str(sel) if unit == "year" else label(sel), "periods": periods, "months": months,
               "home": label(default), "last": max(e.date for e in led.txns).isoformat()}
    if not window:
        return result | {"window": [], "ends": [], "flows": {}, "accounts": []}
    lo, hi = ends[0], ends[-1]
    flows = defaultdict(lambda: defaultdict(Decimal))  # an Income or Expenses account or its parent -> period -> amount
    units = defaultdict(lambda: defaultdict(lambda: defaultdict(Decimal)))  # account -> month (lo: before) -> currency -> units
    cash = [Decimal(0), Decimal(0)]  # in the chosen period: withdrawn (to Expenses:Cash), entered (out of it)
    own = defaultdict(Decimal)  # in the chosen period: an expense account -> its own postings, without its subaccounts'
    deposits = defaultdict(Decimal)  # month (lo: before) -> money moved into the investment accounts, less taken out
    put = defaultdict(Decimal)  # an investment account -> the money moved into it by the end, less taken out
    for e in led.txns:
        k = key(e.date)
        if k > hi:
            continue
        if any(inv(p.account) for p in e.postings):
            # a deposit or withdrawal: its other asset, liability or equity postings (a bank, Transit, the opening
            # balance); an income or expense (a dividend, a fee, a gain) is part of the gain
            into = next(p.account for p in e.postings if inv(p.account))  # its first investment account
            for p in e.postings:
                if p.account.split(":")[0] in ("Assets", "Liabilities", "Equity") and not inv(p.account):
                    n = led.value(p.units.number, p.units.currency, e.date) or Decimal(0)
                    deposits[max(k, lo)] -= n
                    put[into] -= n
        for p in e.postings:
            root = p.account.split(":")[0]
            if root in ("Assets", "Liabilities"):
                units[p.account][max(k, lo)][p.units.currency] += p.units.number
            elif root in ("Income", "Expenses") and k in bucket:
                n = led.value(p.units.number, p.units.currency, e.date)
                if n is None:
                    continue
                if p.account == led.cash and bucket[k] == sel:
                    cash[n < 0] += abs(n)
                elif root == "Expenses" and bucket[k] == sel:  # the cash moved to categories is no refund
                    own[p.account] += n
                for a in acc.parents(p.account):
                    flows[a][bucket[k]] += -n if root == "Income" else n

    def balances(k):
        out = {}
        for a, by_month in units.items():
            total = defaultdict(Decimal)
            for m, curs in by_month.items():
                if m <= k:
                    for c, n in curs.items():
                        total[c] += n
            out[a] = sum((led.value(n, c, month_end(k)) or Decimal(0) for c, n in total.items() if n), Decimal(0))
        return out

    history = [balances(k) for k in points]
    totals = defaultdict(Decimal)  # the units in the investment accounts at the end, by currency
    for a, by_month in units.items():
        if inv(a):
            for curs in by_month.values():
                for c, n in curs.items():
                    totals[c] += n
    held = {c for c, n in totals.items() if n and c != led.currency}
    priced = {}  # a held security or currency -> its last price in the operating currency, by the end
    for e in entries:
        if isinstance(e, Price) and e.currency in held and e.amount.currency == led.currency and e.date <= month_end(hi):
            priced[e.currency] = max(priced.get(e.currency, e.date), e.date)
    if any(inv(a) for a in units):
        result["investments"] = {
            "invested": [money(sum((n for m, n in deposits.items() if m <= k), Decimal(0))) for k in points],
            "priced": min(priced.values()).isoformat() if priced else None,  # the oldest
            "unpriced": sorted(c for c in held if led.rate(c, month_end(hi)) is None),
        }
    manual = valued(entries)
    # an asset or debt whose value the owner enters shows at 0 too, from its opening on: its new value is entered there
    closed = {e.account for e in entries if isinstance(e, Close) and key(e.date) <= hi}
    empty = {e.account for e in entries if isinstance(e, Open) and e.account in manual and key(e.date) <= hi} - closed
    # the chosen period's expenses by account: spent above zero, refunds below (a VAT refund booked as a negative
    # expense); the app shows them when the refunds outweigh the spending, where the net reads wrong.
    # shortcut: by account, not by posting: a refund inside an account still above zero counts as spent less.
    # Expenses:Cash counts in spent as its net (withdrawn less entered): cash moved to categories is spent once, at the
    # ATM, so spent less refunds is the Expenses total
    now = own.values()
    return result | {
        "window": names,
        "split": {"spent": money(sum(n for n in now if n > 0) + cash[0] - cash[1]), "refunds": money(-sum(n for n in now if n < 0))},
        "cash": {"withdrawn": money(cash[0]), "entered": money(cash[1])},
        "ends": [label(k) for k in ends],
        "flows": {a: [money(f.get(w, Decimal(0))) for w in window] for a, f in sorted(flows.items())
                  if any(f.get(w) for w in window)},
        "owners": owners(entries, info),
        "accounts": [{"account": a, **(info.get(a) or meaning(a, {}, set())), "valued": a in manual,
                      "history": [money(h.get(a, Decimal(0))) for h in history]}
                     | ({"invested": money(put[a])} if inv(a) else {})
                     for a in sorted(set(units) | empty) if a in empty or any(h[a] for h in history)],
    }


_last_generic = (None, frozenset())  # the entries and their generic payees


def generic_payees(entries) -> frozenset[str]:
    """The payees that name the kind of a payment, not who was paid: a bank's "Card payment" with the shop in the
    narration. Told by their many different narrations (10+) that go to many categories (4+): a landlord's or an
    employer's narrations differ too, but all go to one. Again only for other entries (a ledger loaded again)."""
    global _last_generic
    last = _last_generic  # read once: RPC methods run in threads (rpc.py)
    if last[0] is entries:
        return last[1]
    seen, cats = defaultdict(set), defaultdict(set)
    for e in entries:
        if isinstance(e, Transaction) and e.payee and e.narration and e.narration != e.payee:
            seen[e.payee].add(e.narration)
            cats[e.payee].update(p.account for p in e.postings if p.account.split(":")[0] in ("Expenses", "Income"))
    r = frozenset(p for p, n in seen.items() if len(n) >= 10 and len(cats[p]) >= 4)
    _last_generic = (entries, r)
    return r


def suggestions(entries) -> dict:
    """The categories a category picker offers first: `payees`, by a payment's title (`named`), the categories its
    payments went to, the most used first (5); `used`, the most used in the 90 days up to the last transaction (8),
    which fill the picker after the payee's and the ones picked last. Uncategorized is never offered."""
    generic = generic_payees(entries)
    txns = [e for e in entries if isinstance(e, Transaction)]
    last = max((e.date for e in txns), default=dt.date.today())
    by, used = defaultdict(Counter), Counter()
    for e in txns:
        cats = [p.account for p in e.postings[1:]
                if p.account.split(":")[0] in ("Expenses", "Income") and not p.account.endswith(":Uncategorized")]
        by[named(e, generic)["title"]].update(cats)
        if e.date > last - dt.timedelta(days=90):
            used.update(cats)
    return {"payees": {t: [a for a, _ in c.most_common(5)] for t, c in by.items()},
            "used": [a for a, _ in used.most_common(8)]}


def named(e, generic: frozenset[str]) -> dict:
    """A transaction's `title`, who was paid as a person reads it, and its `kind`: for a generic payee the shop from
    the narration (without a bank's "Purchase:", the address after it and the card's time), the payee as the kind;
    else the payee (or the narration) and no kind."""
    if not e.payee or e.payee not in generic or not e.narration:
        return {"title": e.payee or e.narration or "", "kind": None}
    t = re.sub(r"^\s*(Nákup|Platba|Výběr|Purchase):\s*", "", e.narration)
    if t != e.narration:
        t = t.split(",")[0]  # the address and the amount follow the shop
    t = re.sub(r"\s+", " ", re.sub(r"\d{1,2}:\d{2}\s*$", "", t)).strip()
    return {"title": (string.capwords(t) if t.isupper() else t) or e.narration, "kind": e.payee}  # "Mcdonald's", not str.title()'s "Mcdonald'S"


def transactions(entries, options, rate, start: str, end: str, account: str | None = None, tag: str | None = None) -> dict:
    """The postings from month `start` to month `end` (YYYY-MM) under `account` (else all income and expenses), money
    in positive: income and expenses with the sign turned, assets and liabilities as booked, with the account's
    `balance` after each. Each with its entry's `others` accounts, `hash` (Fava's, for its statement and context
    pages), and whether it names a statement (`document`); `revalued` when it is a new value of an asset (a `pad`); a cash payment's category `cash`: its amount, which counts 0
    (it was spent when withdrawn); `cash_property` when all of the row's cash went into a property: it lowers the expenses, as it is in the property's value. Each row's `title` and `kind` (named). `merchants`: their titles, `recurring` when the payee's payments are confirmed as
    recurring (`marks`). An asset's or liability's `opening`: its balance before `start`, for a period without its rows.
    `tag`: the list is filtered by it: a transaction with the tag has the rows the tag's total counts (`paid`), also those
    of a property, and a cash payment its amount; the others stay as without it."""
    led = Ledger(entries, options, rate)
    generic = generic_payees(entries)
    lo, hi = (key(dt.date.fromisoformat(m + "-01")) for m in (start, end))
    booked = (bool(account) and account.split(":")[0] in ("Assets", "Liabilities")
              and not (tag and account in led.property))  # in a tag a property is what was paid into it, not its balance
    rows, balance, opening = [], Decimal(0), Decimal(0)  # opening: an asset's or liability's balance before `start`
    for e in led.txns:
        m = key(e.date)
        if m > hi or (m < lo and not booked):
            continue
        tagged = not booked and tag in (e.tags or ())
        shown = [p for p in (paid(led, e) if tagged else e.postings)
                 if (p.account == account or p.account.startswith(account + ":") if account
                     else tagged or p.account.split(":")[0] in ("Income", "Expenses"))]
        # a cash payment (cash.beancount) moves an amount from Expenses:Cash to its category: it was spent when
        # withdrawn, so its category's row shows the amount as `cash` and counts 0, and Expenses:Cash has no row, or one
        # with the part that went into a property
        spent = [] if booked else [p for p in shown if p.account == led.cash]
        weigh = lambda ps: sum((w.number for w in map(get_weight, ps) if w.currency == get_weight(spent[0]).currency), Decimal(0))
        taken = -weigh(spent) if spent else Decimal(0)
        into = max(weigh(p for p in e.postings if p.account in led.property), Decimal(0)) if taken > 0 else Decimal(0)
        near = lambda a, b: abs(a - b) < Decimal("0.005")  # a price may leave a rounding
        rest = -weigh(shown) if spent else None  # of the cash, what no category here took
        cash = (bool(spent) and len(shown) > 1 and len({p.units.currency for p in shown}) == 1
                and (near(rest, 0) or bool(into) and near(rest, into)))
        for p in shown:
            part = cash and p.account == led.cash
            if part and (near(rest, 0) or p is not spent[0]):
                continue
            moved = cash and not part
            # shortcut: a balance in another currency is summed at the rate of each day, not of the last one
            n = led.value(sum(x.units.number for x in spent) * into / taken if part else p.units.number, p.units.currency, e.date)
            if n is None:
                continue
            balance += n
            if m < lo:
                opening += n
            if m >= lo:
                rows.append({"date": e.date.isoformat(), "payee": e.payee or e.narration, **named(e, generic),
                             "narration": e.narration,
                             "account": p.account, "amount": money(0 if moved else n if booked else -n),
                             **({"cash": money(-n)} if moved else {}),
                             **({"cash_property": True} if into and p.account == led.cash and n < 0 and (part or taken < into or near(taken, into)) else {}),
                             "hash": hash_entry(e), "id": e.meta.get("id"),
                             "others": [o.account for o in e.postings if o.account != p.account],
                             "document": "document" in e.meta, "tags": sorted(e.tags or ()), "flag": e.flag,
                             **({"revalued": True} if e.flag == "P" else {})}  # a new value: a pad's transaction
                            | ({"balance": money(balance)} if booked else {}))
    payees = defaultdict(lambda: [Decimal(0), 0])
    for r in rows:
        payees[r["title"]][0] += Decimal(str(r["amount"]))  # by who was paid, not by "Card payment"
        payees[r["title"]][1] += 1
    regular = {p for p, (state, _) in marks(entries).items() if state == "include"}
    merchants = sorted(({"payee": p, "amount": money(s), "count": c, "recurring": p in regular}
                        for p, (s, c) in payees.items()), key=lambda m: m["amount"])
    return {"rows": rows, "merchants": merchants} | ({"opening": money(opening)} if booked else {})


# the periods a payee's payments can repeat in: months, and the gaps (days) between payments that fit it
PERIODS = {1: (20, 41), 3: (70, 110), 12: (330, 400)}


def add_months(d: dt.date, n: int) -> dt.date:
    k = key(d) + n
    return min(dt.date(k // 12, k % 12 + 1, 1) + dt.timedelta(days=d.day - 1), month_end(k))


# the words of a period in `custom "recurring" "<payee>" "include" "<period>"`
PERIOD_WORDS = {"monthly": 1, "quarterly": 3, "yearly": 12}


def marks(entries) -> dict[str, tuple[str, int | None]]:
    """What rules.beancount says of a payee's recurring payments, the last line of a payee winning: (`ignore`, None)
    from `custom "recurring" "<payee>" "ignore"`: not recurring; (`include`, months) from
    `custom "recurring" "<payee>" "include" "monthly"` (or "quarterly", "yearly"): recurring, also when not found."""
    out = {}
    for e in entries:
        if isinstance(e, Custom) and e.type == "recurring" and len(e.values) >= 2:
            words = [v.value for v in e.values]
            if words[1] == "ignore":
                out[words[0]] = ("ignore", None)
            elif words[1] == "include" and len(words) > 2 and words[2] in PERIOD_WORDS:
                out[words[0]] = ("include", PERIOD_WORDS[words[2]])
    return out


def guess(gaps: list[int]) -> int | None:
    """The period nearest to the median gap between payments, or None without a gap."""
    if not gaps:
        return None
    g = median(gaps)
    return min(PERIOD_WORDS.values(), key=lambda m: abs(math.log(max(g, 1) / (30.4 * m))))


def recurring(entries, options, rate, today: dt.date | None = None) -> dict:
    """The recurring payments of the 24 months up to the last transaction (or `today`, if earlier), from each expense
    payment of a payee (the transaction's expenses in the operating currency). `payees` (the largest per month first),
    each with its `state` from rules.beancount (`marks`): "confirmed" (include), "ignored" (ignore), or "suggested":
    found, not decided yet. Found: each gap between payments fits one `period` (1, 3 or 12 months), and the amounts
    stay near their median (`typical`); `manual`: confirmed, not found. Each has its payments (`amounts`, oldest
    first), the `last` payment and the `next` expected, and the flags `higher` (the last above the typical), `new` (the
    first in the last 3 months, in a ledger that starts before them), `ended` (the next did not come by the last
    transaction of the accounts that paid it: another bank's statements may be imported later). `monthly`: what the confirmed ones not ended cost a
    month. `others`: the payees neither found nor marked, to confirm by hand, each with the period its gaps suggest
    (`period`, None after one payment)."""
    led = Ledger(entries, options, rate)
    if not led.txns:
        return {"currency": led.currency, "monthly": 0.0, "payees": [], "others": []}
    now = min(today or dt.date.max, max(e.date for e in led.txns))
    since = add_months(now, -24)
    recent = add_months(now, -3)
    old = min(e.date for e in led.txns) <= recent  # a ledger younger than 3 months has nothing new
    paid = defaultdict(list)  # payee -> [(date, amount)]
    payers = defaultdict(set)  # payee -> the accounts that paid it
    known = defaultdict(lambda: dt.date.min)  # an account -> the date of its last transaction
    for e in led.txns:
        if e.date > now:
            continue
        own = {p.account for p in e.postings if p.account.split(":")[0] in ("Assets", "Liabilities")}
        if len(own) == 1:  # not a transfer: a card paid off from the current account says nothing of the card's statements
            known[next(iter(own))] = max(known[next(iter(own))], e.date)
        if e.date <= since:
            continue
        values = [led.value(p.units.number, p.units.currency, e.date) for p in e.postings
                  if p.account.startswith("Expenses:")]
        if values and None not in values and (n := sum(values)) > 0:  # money back is not a payment
            paid[e.payee or e.narration].append((e.date, n))
            payers[e.payee or e.narration] |= own
    marked = marks(entries)
    found, others = [], []
    for payee, pays in sorted(paid.items()):
        pays.sort()
        gaps = [(b[0] - a[0]).days for a, b in zip(pays, pays[1:])]
        amounts = [n for _, n in pays]
        typical = median(amounts)
        state, period = marked.get(payee, (None, None))
        regular = next((m for m, (lo, hi) in PERIODS.items() if gaps and all(lo <= g <= hi for g in gaps)), None)
        # shortcut: amounts within a third of the median; a payee with two plans of very different prices is not
        # found: confirm it by hand
        if (regular is None or len(pays) < (2 if regular == 12 else 3)
                or sum(abs(n - typical) > typical / 3 for n in amounts) > len(amounts) // 4):
            regular = None
        if not state and not regular:
            others.append({"payee": payee, "period": guess(gaps), "count": len(pays)})
            continue
        period = period or regular or guess(gaps) or 1
        last = pays[-1][0]
        nxt = add_months(last, period)
        found.append({
            "payee": payee, "period": period, "typical": money(typical), "amounts": [money(n) for n in amounts],
            "first": pays[0][0].isoformat(), "last": last.isoformat(), "next": nxt.isoformat(),
            "higher": len(amounts) > 1 and amounts[-1] > typical * Decimal("1.01"),
            "new": old and pays[0][0] > recent,
            "ended": (max((known[a] for a in payers[payee]), default=now) - nxt).days > PERIODS[period][1] - 30 * period,
            "state": {"include": "confirmed", "ignore": "ignored"}.get(state, "suggested"),
            "manual": state == "include" and not regular})
    found.sort(key=lambda r: -r["typical"] / r["period"])
    return {"currency": led.currency, "payees": found, "others": others,
            "monthly": money(sum(Decimal(str(r["typical"])) / r["period"] for r in found
                                 if r["state"] == "confirmed" and not r["ended"]))}


@dataclass
class LiquidAccount:
    account: str
    amount: float
    investment: bool  # an investment account is it or under it (invested()): the runway without investments leaves it out


@dataclass
class Runway:
    liquid: float  # the liquid money now
    liquid_by_account: list[LiquidAccount]  # the rows of the query, largest first
    baseline: dict[str, float | None]  # the monthly baseline in each column of the query: today, reduced, minimum
    query: str | None  # the saved query `Baseline by account`: what the baseline is made of


@dataclass
class Rows:
    columns: list[str]
    rows: list[tuple]


@dataclass
class Asset:
    account: str
    amount: float
    counted: bool  # in the saved query `Liquid money` by itself


@dataclass
class RunwayEdit(Runway):
    by_account: Rows  # the rows of `Baseline by account`, as the query method gives them
    assets: list[Asset]  # the asset accounts with a balance, largest first
    meta: dict[str, dict[str, str]]  # the liquid, need and cut of each account


_last_runway = (None, None, None, None)  # the entries, the currency, the day and their runway


def runway(entries, errors, options, currency) -> Runway | None:
    """compute_runway(), again only for other entries or on another day (the Baseline query counts from today()): a
    ledger loaded again has new entries. The queries take most of the overview's time (~0.3 s on 20k entries), and a
    switch of the period would run them with the same entries."""
    global _last_runway
    key = (entries, currency, dt.date.today())
    last = _last_runway  # read once: RPC methods run in threads (rpc.py)
    if last[0] is key[0] and last[1:3] == key[1:]:
        return last[3]
    r = compute_runway(entries, errors, options, currency)
    _last_runway = (*key, r)
    return r


def compute_runway(entries, errors, options, currency) -> Runway | None:
    """The saved queries `Liquid money` and `Baseline` (as `kingsmint runway`): the liquid money now and its accounts
    (the query's rows, largest first), the monthly baseline in each of the query's columns (today, reduced,
    minimum), and the query `Baseline by account`, which shows what the baseline is made of. None in a ledger older
    than the queries."""
    queries = {e.name: e.query_string for e in entries if isinstance(e, Query)}
    if "Liquid money" not in queries or "Baseline" not in queries:
        return None
    conn = beanquery.connect("beancount:", entries=entries, errors=errors, options=options)
    rows = [(a, inv.get_currency_units(currency).number) for a, inv in conn.execute(parsed(queries["Liquid money"])).fetchall()]
    liquid = sum((n for _, n in rows), Decimal(0))
    cursor = conn.execute(parsed(queries["Baseline"]))
    row = cursor.fetchone() or [None] * len(cursor.description)
    opens = [(e.account, e.meta) for e in entries if isinstance(e, Open) and invested(e.account, e.meta)]
    held = lambda a: invested(a) or any(o == a or o.startswith(a + ":") for o, _ in opens)
    return Runway(money(liquid), [LiquidAccount(a, money(n), held(a)) for a, n in sorted(rows, key=lambda r: -r[1]) if n],
                  {c.name: money(v) for c, v in zip(cursor.description, row)}, queries.get("Baseline by account"))


NEEDS = ("essential", "flexible", "optional", "unknown", "income-linked")
CUT_NEEDS = ("flexible", "unknown")  # the needs whose spending a `cut` reduces


def checked(entries, changes: dict) -> dict:
    """The runway's edits {account: {key: value}}, checked (ValueError) and in the form of the ledger's metadata: `liquid`
    "false" on an asset account, `need` and `cut` (0 to 1, flexible and unknown only) on an expense or liability
    account; None removes the key. A need without a cut drops the account's `cut`."""
    opens = {e.account: e for e in entries if isinstance(e, Open)}
    out = {}
    for account, edit in changes.items():
        if account not in opens:
            raise ValueError(f"No open entry for {account}")
        if not edit or set(edit) - {"liquid", "need", "cut"}:
            raise ValueError(f"Not an edit of liquid, need or cut: {edit!r}")
        assets = account.startswith("Assets:")
        if "liquid" in edit and (not assets or edit["liquid"] not in ("false", None)):
            raise ValueError(f"liquid is \"false\" or none, on an asset account: {account}")
        if assets and {"need", "cut"} & set(edit):
            raise ValueError(f"need and cut are on expense and liability accounts: {account}")
        if "need" in edit and edit["need"] not in (*NEEDS, None):
            raise ValueError(f"Not a need: {edit['need']!r}")
        edit = dict(edit)
        if edit.get("cut") is not None:
            edit["cut"] = Decimal(str(edit["cut"]))
            if not 0 <= edit["cut"] <= 1:
                raise ValueError(f"cut is from 0 to 1: {edit['cut']}")
        need = edit["need"] if "need" in edit else opens[account].meta.get("need")
        if need not in CUT_NEEDS and ("cut" in opens[account].meta or edit.get("cut") is not None):
            if edit.get("cut") is not None:
                raise ValueError(f"cut is for flexible and unknown spending: {account}")
            edit["cut"] = None
        out[account] = edit
    return out


def with_meta(entries, changes: dict) -> list:
    """The entries with the checked edits in the metadata of their `open` entries, for a preview."""
    def edited(e):
        if not isinstance(e, Open) or e.account not in changes:
            return e
        meta = {**e.meta, **changes[e.account]}
        return e._replace(meta={k: v for k, v in meta.items() if v is not None})
    return [edited(e) for e in entries]


def runway_edit(entries, errors, options, currency, changes: dict) -> RunwayEdit | None:
    """The runway with the edits `changes` (as `checked` takes them), for the runway's edit view. None in a ledger
    older than the queries."""
    entries = with_meta(entries, checked(entries, changes))
    r = compute_runway(entries, errors, options, currency)  # new entries on each call: no cache
    if r is None:
        return None
    conn = beanquery.connect("beancount:", entries=entries, errors=errors, options=options)
    queries = {e.name: e.query_string for e in entries if isinstance(e, Query)}
    # shortcut: the query by account, not by its root; a query edited without root(account, 3) counts each account as
    # not liquid, so the edit view offers no switch: then add the account's liquid: "false" by hand
    by_account = parsed(queries["Liquid money"].replace("root(account, 3)", "account"))
    counted = {a for a, _ in conn.execute(by_account).fetchall()}
    assets = conn.execute(parsed(f"SELECT account, convert(value(sum(position)), '{currency}') "
                                 "WHERE account ~ '^Assets:' GROUP BY account")).fetchall()
    rows = Rows([], [])
    if r.query:
        cursor = conn.execute(parsed(r.query))
        rows = Rows([c.name for c in cursor.description], cursor.fetchall())
    return RunwayEdit(
        **vars(r), by_account=rows,
        assets=sorted((Asset(a, money(inv.get_currency_units(currency).number), a in counted) for a, inv in assets
                       if inv.get_currency_units(currency).number), key=lambda a: -a.amount),
        meta={e.account: {k: str(e.meta[k]) for k in ("liquid", "need", "cut") if k in e.meta}
              for e in entries if isinstance(e, Open) and e.account.startswith(("Assets:", "Expenses:", "Liabilities:"))})


def find(entries, hash: str | None, id: str | None):
    """The transaction with the `id`, which a change keeps, else with Fava's `hash`, which each change makes new. Several
    with one id (a payment copied by hand): the one with the hash, so a change never goes to the other copy."""
    txns = [x for x in entries if isinstance(x, Transaction)]
    if id:
        txns = [x for x in txns if x.meta.get("id") == id]
        if len(txns) < 2 or not hash:
            return txns[0] if txns else None
    return next((x for x in txns if hash_entry(x) == hash), None)


def entry(e, entries, options, rate, statement: bool) -> dict:
    """One transaction: its postings (units, and their value in the operating currency at its date), its metadata, its
    `amount` (money in positive: what it `paid`, or what moved between own accounts), whether Fava finds
    its `statement`; `payee`: the payee, else the narration; its `title` and `kind` (named); and the transactions of
    its title in the 12 months up to it, the newest first (`history`)."""
    led = Ledger(entries, options, rate)

    def amount(t):
        value = lambda p: led.value(p.units.number, p.units.currency, t.date) or Decimal(0)
        return money(-sum(map(value, paid(led, t))) or sum(v for v in map(value, t.postings) if v > 0))

    generic = generic_payees(entries)
    name = named(e, generic)
    since = e.date - dt.timedelta(days=365)
    same = [t for t in led.txns if since < t.date <= e.date and named(t, generic)["title"] == name["title"]]
    return {
        "hash": hash_entry(e), "date": e.date.isoformat(), "flag": e.flag, "payee": e.payee or e.narration, **name,
        "narration": e.narration,
        "tags": sorted(e.tags or ()),
        "amount": amount(e), "transfer": not any(p.account.split(":")[0] in ("Income", "Expenses") for p in e.postings),
        "postings": [{"account": p.account, "number": float(p.units.number), "currency": p.units.currency,
                      "value": money(led.value(p.units.number, p.units.currency, e.date))} for p in e.postings],
        "meta": {k: str(v) for k, v in e.meta.items() if k not in ("filename", "lineno") and not k.startswith("__")},
        "statement": statement,
        "history": [{"date": t.date.isoformat(), "hash": hash_entry(t), "id": t.meta.get("id"), "amount": amount(t)}
                    for t in reversed(same)],
    }


def paid(led: Ledger, e) -> list:
    """The postings of a transaction that say what its tag paid for: expenses and income, and a property (kind()), so a
    building project costs the same whether its payments are booked as expenses or into the house. Not an investment, a
    loan or money between accounts: that only moved; nor a property's opening balance or new value (against Equity). A
    cash payment (cash.beancount) moves money from `Expenses:Cash` to its category, a refund in cash back: the category
    counts, not the cash, which was spent when withdrawn and is in the tag only if the withdrawal is. The list of tags, a
    tag's transactions and its budget all count these."""
    roots = {p.account.split(":")[0] for p in e.postings}
    counted = [p for p in e.postings if p.account.split(":")[0] in ("Income", "Expenses")
               or p.account in led.property and "Equity" not in roots]
    in_cash = len(counted) == len(e.postings)  # no bank account: only Expenses:Cash gives or takes the money
    return [p for p in counted if p.account != led.cash or p.units.number > 0 and not in_cash]


def tags(entries, options, rate) -> dict:
    """Each tag of the transactions: what was paid (`paid`, less income, in the operating currency), how many, the
    first and the last date; the largest first (by size: a refund makes a total negative). A tag's transactions are the transactions view's tag filter."""
    led = Ledger(entries, options, rate)
    found = defaultdict(list)
    for e in led.txns:
        for t in e.tags or ():
            found[t].append(e)
    return {"currency": led.currency, "tags": sorted(
        ({"tag": t, "total": money(sum((led.value(p.units.number, p.units.currency, e.date) or Decimal(0)
                                         for e in es for p in paid(led, e)), Decimal(0))), "count": len(es),
          "first": min(e.date for e in es).isoformat(), "last": max(e.date for e in es).isoformat()}
         for t, es in found.items()), key=lambda x: (-abs(x["total"]), x["tag"]))}
