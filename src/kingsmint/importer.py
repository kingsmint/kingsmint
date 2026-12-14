"""Import bank statements into the ledger in the current directory.

usage: kingsmint import [--force] [PATH ...]     (default PATH: inbox)

For each bank PDF: detect the bank, parse transactions, check that they sum to the
statement's closing - opening balance, categorize them with rules.beancount,
write ledger/<account>/<YYYY-MM>.beancount and move the PDF to documents/<account>/<start>_<end>.<IBAN>.pdf
(the IBKR account number instead of an IBAN for its CSVs).
IBKR year-to-date activity statement CSVs always replace ledger/<broker account>/<year>.beancount; the cash
account is the one whose `ibkr` metadata is the IBKR account number, securities are its sibling `:Securities`.
Account history CSVs (VUB "export pohybov na účte", Tatra download; the file name must start with the
account IBAN) are split by year into ledger/<account>/csv-<year>.beancount, including years without
movements.
Statements of one account may overlap (share_days): each day comes from one of them, a PDF before a CSV, and the others
fill the days it lacks. Of two parts that end in one month (a CSV: year), the earlier one's file has the whole date.
PSD2 day files (JSON, docs/psd2.schema.json) go to documents/<account>/<day>_<day>.<IBAN>.json, a newer file of
the same day replaces the older one; ledger/<account>/psd2-<YYYY-MM>.beancount is written again from all of them,
without the days that a PDF or CSV statement in documents/<account>/ covers (the statement has priority).
Files already in documents/ get the same name (used by `kingsmint import --force documents`).
A payment in expected.beancount (`custom "expected"`) gives its category, note and tags to the transaction it is
matched to: `matched:` under the entry, which the import writes when the match is unambiguous.
The owner's old bookkeeping in documents/Books/*.beancount (books.py) gives its category, text and tags to the payments
that a statement shows, and the rest of its transactions to ledger/Books/<year>.beancount.
"""

import contextlib
import csv
import datetime as dt
import filecmp
import functools
import hashlib
import io
import itertools
import json
import re
import shutil
import sys
import unicodedata
from dataclasses import dataclass, field, replace
from decimal import Decimal
from pathlib import Path

from beancount import loader
from beancount.core import data, interpolate

from kingsmint import books, merge
from kingsmint.banks import CSV_PARSERS, PARSERS
from kingsmint.banks.common import Statement, Txn
from kingsmint.banks.intl.ibkr import parse_csv as parse_ibkr, sections as ibkr_sections
from kingsmint.banks.intl.psd2 import FORMAT as PSD2, parse_json as parse_psd2
from kingsmint.pdf import pdf_text
from kingsmint.roles import roles

ROOT = Path.cwd()
KEPT, OTHER = {}, {}  # merge.collect() of the ledger before this import
USED, WRITTEN = set(), set()  # ids merged, files written or deleted
TOUCHED = set()  # accounts that got a document in this import: their PSD2 files are written again
NAMES = []  # the payee rules of this import: (since, regex, name, "file:line"), the first match wins
PSD2_FEES = []  # the psd2-fee rules: (since, IBAN regex, fee regex, into regex)
PSD2_DAYS = {}  # IBAN -> (first, last) day of its PSD2 files: a transfer to it in between has its other side
# imported (the server writes a day file only for a day with bookings, so a day without one has none of its own)
LEDGER = ROOT / "main.beancount"
EXPECTED = []  # the expected payments (`custom "expected"`), by date; `matched` is set when this import matches one
MATCHES = {}  # (file, line) of an expected entry -> the id this import matched it to; written to the file at the end
NEAR = {}  # expected entry -> ids of the transactions in its window that this import rendered: a WARN when unmatched
SAME = set()  # expected entries that had a candidate of their amount and stayed unmatched: the owner decides
LATEST = {}  # (account, currency) -> the last booking day this import rendered: an entry's window is over before it
WINDOW, STALE = 7, 14  # days: a booking comes 0..WINDOW days after the payment; an entry older than STALE is stale
BOOKS = []  # the transactions of the owner's old bookkeeping (documents/Books/), by date
BOOKED = {}  # the id of a statement's transaction -> the Book that is the same payment
VAGUE = set()  # ids in BOOKED where several payments of one category fit: the category is sure, the text is not
LATER = False  # this import only archives the statements; a reimport writes them with the old bookkeeping
PENDING = []  # [(file, [(Statement, account, own, rules, source)])] of this import: written when all are read
DAY = dt.timedelta(days=1)
CANDIDATES = 10  # `kingsmint expected` shows this many candidates of an entry


@dataclass(eq=False)
class Expected:
    """A payment recorded before the bank booked it: the booked transaction gets its category, note and tags."""
    date: dt.date
    account: str
    amount: Decimal
    currency: str
    category: str
    text: str = ""  # the merchant as the owner or the bank's pending item named it: a tie-breaker only
    note: str = ""
    tags: list = field(default_factory=list)
    matched: str | None = None
    filename: str = ""
    lineno: int = 0

    def __str__(self):
        return f"{self.date} {self.amount:.2f} {self.currency} {self.account}"

    def where(self):
        return f"{Path(self.filename).name}:{self.lineno}"


def read_csv(path):
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1250")
    lines = text.splitlines()
    return list(csv.DictReader(lines, delimiter=";" if lines[0].count(";") > lines[0].count(",") else ","))


@dataclass
class Source:
    """A statement read from a PDF or an account history CSV."""
    path: Path
    account: str
    st: Statement
    csv: bool = False
    balanced: bool = True  # False: the CSV has no balance column, so its opening balance is a guess (0)

    def name(self):
        """Its name in documents/."""
        return archive_name(self.path, self.st.iban, self.st.start, self.st.end)


def read_account_csv(path, accounts):
    rows = read_csv(path)
    iban = re.match(r"(?:\d{4}-\d\d-\d\d[._])*([A-Z]{2}\d{2}[A-Z0-9]{11,30})", path.name)
    account = accounts.get(iban[1]) if iban else None
    if not account:
        return print(f"FAIL {path.name}: the name must start with an IBAN that is in accounts.beancount")
    parse = next((p for column, p in CSV_PARSERS if column in rows[0]), None)
    if not parse:
        return print(f"skip {path.name}: unknown bank")
    parsed = parse(rows)
    first = parsed[0]
    opening = balance = first[1] - first[0].amount if first[1] is not None else Decimal(0)  # no balance column: opened at 0
    for year, items in itertools.groupby(parsed, key=lambda x: x[0].date.year):
        items = list(items)
        balance += sum(t.amount for t, _ in items)
        if items[-1][1] is not None and items[-1][1] != balance:
            return print(f"FAIL {path.name}: {year} sums to {balance}, the bank's balance is {items[-1][1]}")
    txns = [t for t, _ in parsed]
    return Source(path, account, Statement(iban[1], opening, balance, txns[0].date, txns[-1].date, txns), True, first[1] is not None)


# ---------------------------------------------------------------- import


def load():
    entries, errors, _ = loader.load_file(str(LEDGER))
    for e in errors:
        print("ledger error:", e.message, file=sys.stderr)
    opens = [e for e in entries if isinstance(e, data.Open) and "iban" in e.meta]
    accounts = {e.meta["iban"]: e.account for e in opens}
    # transfers to an own account are matched through Assets:Transit only while both sides are imported
    own = {e.meta["iban"]: (e.meta.get("statements_until", dt.date.max), (e.currencies or [None])[0]) for e in opens}
    rules = [(e.date, re.compile(e.values[0].value, re.I), e.values[1].value,
              [(e.values[i].value, e.values[i + 1].value) for i in range(2, len(e.values), 2)],
              f"{Path(e.meta['filename']).name}:{e.meta['lineno']}")
             # file order, not date order (the loader sorts entries by date): the first matching rule wins
             for e in sorted((e for e in entries if isinstance(e, data.Custom) and e.type == "rule"),
                             key=lambda e: (e.meta["filename"], e.meta["lineno"]))]
    ibkr = {e.meta["ibkr"]: e.account for e in entries if isinstance(e, data.Open) and "ibkr" in e.meta}
    NAMES[:] = [(e.date, re.compile(e.values[0].value, re.I), e.values[1].value,
                 f"{Path(e.meta['filename']).name}:{e.meta['lineno']}")
                for e in sorted((e for e in entries if isinstance(e, data.Custom) and e.type == "payee"),
                                key=lambda e: (e.meta["filename"], e.meta["lineno"]))]
    EXPECTED.clear()
    MATCHES.clear()
    NEAR.clear()
    SAME.clear()
    LATEST.clear()
    found, wrong = expected_payments(entries)
    for line in wrong:
        print("ledger error:", line, file=sys.stderr)
    EXPECTED.extend(found)
    PSD2_DAYS.clear()
    for e in opens:
        docs = ROOT / "documents" / e.account.replace(":", "/")
        for f in docs.glob("*.json") if docs.is_dir() else ():
            psd2_day(e.meta["iban"], dt.date.fromisoformat(f.name[:10]))
    PSD2_FEES[:] = [(e.date, *(re.compile(v.value, re.I) for v in e.values[:3]))
                    for e in entries if isinstance(e, data.Custom) and e.type == "psd2-fee"]
    return accounts, own, rules, ibkr


def expected_payments(entries):
    """([Expected], [error]): the `custom "expected"` entries in date order; one that is malformed or names an
    account that is not opened is an error instead (the import, and the app's rule preview, leave it out)."""
    opened = {e.account for e in entries if isinstance(e, data.Open)}
    found, wrong = [], []
    for e in sorted((e for e in entries if isinstance(e, data.Custom) and e.type == "expected"),
                    key=lambda e: (e.date, e.meta["filename"], e.meta["lineno"])):
        v, where = [x.value for x in e.values], f"{Path(e.meta['filename']).name}:{e.meta['lineno']}"
        if len(v) != 3 or not isinstance(v[1], data.Amount) or not all(isinstance(x, str) for x in (v[0], v[2])):
            wrong.append(f"{where}: an expected payment is DATE custom \"expected\" Account Amount Category")
        elif missing := [a for a in (v[0], v[2]) if a not in opened]:
            wrong.append(f"{where}: an expected payment names {missing[0]}, which is not opened in accounts.beancount")
        else:
            m = e.meta
            found.append(Expected(e.date, v[0], v[1].number, v[1].currency, v[2], str(m.get("text") or ""),
                                  str(m.get("note") or ""), tag_names(str(m.get("tags") or "")), m.get("matched"),
                                  m["filename"], m["lineno"]))
    return found, wrong


def tag_names(text):
    """Space separated tags as Beancount takes them (A-Z a-z 0-9 - _ / .): "#Záloha" -> "zaloha"."""
    out = []
    for word in text.split():
        if not re.fullmatch(r"[A-Za-z0-9_/.-]+", word := word.lstrip("#")):
            word = fold(word).lower()
            word = re.sub(r"[^a-z0-9_/.-]+", "-", word).strip("-")
        if word:
            out.append(word)
    return out


def expect(account, currency, txns):
    """Match the unmatched expected payments of `account` to the transactions [(Txn, id)] being rendered, in date
    order. A candidate has the same balance change and is booked 0..WINDOW days after the payment. Matched: a payment
    with one candidate that no other payment wants (several: the one whose text names the merchant), or payments
    with the same category, note and tags, which take their candidates in date order (the result is the same either
    way). Anything else waits for `kingsmint expected`."""
    claimed = {e.matched for e in EXPECTED if e.matched}
    free = [(t, tid) for t, tid in txns if tid not in claimed]
    waiting = [e for e in EXPECTED if not e.matched and e.account == account and e.currency == currency]
    near = lambda e, t: 0 <= (t.date - e.date).days <= WINDOW
    if txns:
        LATEST[(account, currency)] = max(LATEST.get((account, currency), dt.date.min), *(t.date for t, _ in txns))
    for e in waiting:
        if ids := {tid for t, tid in free if near(e, t) and (t.amount + t.fee) * e.amount > 0}:  # a payment, not income
            NEAR.setdefault(e, set()).update(ids)
        if any(near(e, t) and t.amount + t.fee == e.amount for t, _ in free):
            SAME.add(e)  # dropped below when it is matched
    for e, tid in pairs(waiting, free, near):
        e.matched = MATCHES[(e.filename, e.lineno)] = tid
        print(f"ok   expected {e}: {tid}")


def pairs(waiting, free, near):
    """[(payment, id)]: the payments of `waiting` matched to the transactions `free`, as `expect` says."""
    groups, out = [], []  # ([payments], {ids}): the payments that share a candidate
    for e in waiting:
        if not (ids := {tid for t, tid in free if near(e, t) and t.amount + t.fee == e.amount}):
            continue
        joined = [g for g in groups if g[1] & ids]
        groups = [g for g in groups if not g[1] & ids]
        groups.append(([*(x for g in joined for x in g[0]), e], ids.union(*(g[1] for g in joined))))
    for es, ids in groups:
        pool = [(t, tid) for t, tid in free if tid in ids]
        if len(es) == 1 and len(pool) > 1 and es[0].text:
            pool = [(t, tid) for t, tid in pool if es[0].text.lower() in f"{t.payee} {t.narration}".lower()]
        if len(es) == 1 and len(pool) == 1:
            out.append((es[0], pool[0][1]))
        elif len(es) > 1 and len(pool) <= len(es) and len({(e.category, e.note, tuple(e.tags)) for e in es}) == 1:
            for e in sorted(es, key=lambda e: (e.date, e.filename, e.lineno)):
                if c := next((c for c in pool if near(e, c[0])), None):
                    pool.remove(c)
                    out.append((e, c[1]))
    return out


def match_books():
    """Fills BOOKED: the statements' transactions that the old bookkeeping has too, the same amount on the account. Over
    all statements at once, the same day first, then up to 7 days before the bank booked it or 3 days after: else a
    payment near the end of a statement takes what belongs to one in the next."""
    BOOKED.clear()
    VAGUE.clear()
    rows, old = {}, {}  # by account, currency and amount
    for _, args in PENDING:
        for st, account, *_ in args:
            for t, tid in numbered(st):
                rows.setdefault((account, st.currency, t.amount + t.fee), []).append((t, tid))
    for i, b in enumerate(BOOKS):
        for p in b.own:
            if p.units.number and (key := (p.account, p.units.currency, p.units.number)) in rows:
                means = tuple(books.text_lines(books.side(b, {p.account})))
                e = Expected(b.entry.date, p.account, p.units.number, p.units.currency, means,
                             b.entry.payee or b.entry.narration or "", tags=sorted(b.entry.tags), lineno=i)
                old.setdefault(key, {})[e] = b
    for key, of in old.items():
        doubt = []  # the days of those matched by category only: what is left beside them is no surer
        for days, sure in itertools.product((0, 1, 3, WINDOW), (True, False)):  # the nearest first
            near = lambda e, t: -min(days, 3) <= (t.date - e.date).days <= days
            free = [x for x in rows[key] if x[1] not in BOOKED]
            waiting = [e for e in of if key[0] not in of[e].taken]
            for e in waiting:
                e.note = books.note(of[e], "") if sure else ""
            for e, tid in pairs(waiting, free, near):
                BOOKED[tid] = of[e]
                of[e].taken.add(key[0])
                if not sure or any(abs((e.date - d).days) <= WINDOW for d in doubt):
                    VAGUE.add(tid)
                    doubt.append(e.date)


def load_books():
    """Reads documents/Books/ before anything is written; the errors."""
    BOOKS.clear()
    if not books.sources(ROOT):
        return []
    BOOKS[:], wrong = books.load(ROOT, loader.load_file(str(LEDGER))[0])
    # a newer version of the old file corrected the text of a payment, which is in its id: the edit of it stays
    ids = {b.id for b in BOOKS}
    for tid, (f, base, _, _) in list(KEPT.items()):
        if f.parent.name == books.FOLDER and base and tid.removesuffix(books.SIDE) not in ids and merge.edited(KEPT[tid]):
            row = merge.parts(base)[2][0][1].split()
            same = [b for b in BOOKS if base.startswith(str(b.entry.date)) and any(books.line(p).split() == row for p in b.own)
                    and not {b.id, b.id + books.SIDE} & KEPT.keys()]
            if len(same) == 1:
                KEPT[same[0].id + (books.SIDE if tid.endswith(books.SIDE) else "")] = KEPT.pop(tid)
    return wrong


def keep_edit(b, new, account=None):
    """What the owner changed in `b` in ledger/Books/ goes to the transaction that has its place now, `new`: the
    statement's row of `account`, or a side of `b`. Changed postings go only with the whole payment: a side of it has
    others (report_orphans keeps the edit)."""
    for old in (b.id, b.id + books.SIDE):
        if old == new or old not in KEPT or not merge.edited(KEPT[old]) or new in KEPT and merge.edited(KEPT[new]):
            continue
        _, base, _, mine = KEPT[old]
        if not base or account and merge.parts(base)[2][0][1].split()[0] != account:
            continue
        if len(b.own) == 1 or merge.parts(base)[2][1:] == merge.parts(mine)[2][1:]:
            KEPT[new] = KEPT.pop(old)


def write_books():
    """ledger/Books/<year>.beancount: the old bookkeeping without what the statements show, and where an account's
    statements begin, the difference between the two balances as an entry of its own."""
    from kingsmint.cli import coverage

    if not BOOKS:
        return
    # its check of the files it knows does not see a file this import added
    (LEDGER.parent / loader.get_cache_filename(loader.PICKLE_CACHE_FILENAME, LEDGER.name)).unlink(missing_ok=True)
    folder, generated = ROOT / "ledger" / books.FOLDER, (ROOT / "ledger").resolve()
    entries = [e for e in loader.load_file(str(LEDGER))[0] if Path(e.meta.get("filename", "")).parent.name != books.FOLDER]
    spans, opening_account = coverage(entries, quiet=False), roles(entries)["opening"]
    covered = lambda b, a: a in b.taken or any(x <= b.entry.date <= y for x, y in spans.get(a, ()))
    years, rows, lost = {}, {}, {}  # year -> texts; account -> [(date, amount)]; account -> payments no statement has
    for b in BOOKS:
        left = {p.account for p in b.own if not covered(b, p.account)}
        if left and len(left) < len({p.account for p in b.own}):
            keep_edit(b, b.id + books.SIDE)
        if left or not b.own:
            years.setdefault(b.entry.date.year, []).append((b.entry.date, books.render(b, left)))
        for p in b.own:
            if p.account in left:
                rows.setdefault(p.account, []).append((b.entry.date, p.units))
            elif p.account not in b.taken and p.units.number and not (
                    len(b.own) == 1 and all(x.account.startswith("Equity:") for x in b.rest)):  # an opening balance
                lost.setdefault(p.account, []).append(f"{b.entry.date}  {p.units}  {b.entry.payee or ''} | {b.entry.narration or ''}")
    own = {p.account for b in BOOKS for p in b.own}
    by_hand = {}
    for e in entries:
        if isinstance(e, data.Transaction) and e.flag != "P":
            for p in e.postings:
                if p.account in own:
                    rows.setdefault(p.account, []).append((e.date, p.units))
                    f = Path(e.meta["filename"]).resolve()
                    if not f.is_relative_to(generated):
                        by_hand.setdefault((p.account, f.name), []).append(e.date)
    for (account, name), dates in sorted(by_hand.items()):
        print(f"WARN {account} is in the old bookkeeping and has {len(dates)} transactions in {name} ({min(dates)} .. "
              f"{max(dates)}): check that nothing is booked twice")
    for account in sorted(own & spans.keys()):
        before = None  # the end of the statements before this span
        for start, end in spans[account]:
            bank = next(e.amount for e in entries if isinstance(e, data.Balance) and e.account == account and e.date == start)
            filled = before is None or any(before < b.entry.date < start and not covered(b, account)
                                           for b in BOOKS if any(p.account == account for p in b.own))
            old = sum((u.number for d, u in rows.get(account, []) if d < start and u.currency == bank.currency), Decimal(0))
            # a gap that the old bookkeeping does not fill misses a statement
            if filled and old != bank.number:
                day, diff = start - dt.timedelta(days=1), bank.number - old
                tid = "km-" + hashlib.sha256(f"books|difference|{account_key(entries, account)}|{start}".encode()).hexdigest()[:12]
                years.setdefault(day.year, []).append((day, (
                    f'{day} * "Difference between the old bookkeeping and the statement"\n  id: "{tid}"\n  books: "difference"\n'
                    f"  {account}  {diff:f} {bank.currency}\n  {opening_account}\n")))
                rows.setdefault(account, []).append((day, data.Amount(diff, bank.currency)))
                print(f"WARN {account} on {start}: the statement begins with {bank}, the old bookkeeping has {old} "
                      f"{bank.currency}; the difference {diff} {bank.currency} is booked to {opening_account}")
            before = end
    for account, payments in sorted(lost.items()):
        print(f"WARN {account}: {len(payments)} payments of the old bookkeeping are not in its statements of those days, and "
              "stay out of the ledger:")
        print("".join(f"    {x}\n" for x in payments[:CANDIDATES]) + (f"    and {len(payments) - CANDIDATES} more\n"
                                                                       if len(payments) > CANDIDATES else ""), end="")
    for out in folder.glob("*.beancount"):
        if not out.stem.isdigit() or int(out.stem) not in years:  # statements now have the whole year
            WRITTEN.add(out)
            out.unlink()
            (ROOT / merge.BASE / out.relative_to(ROOT)).unlink(missing_ok=True)
    folder.mkdir(parents=True, exist_ok=True)
    for year, texts in sorted(years.items()):
        head = (f"; generated by kingsmint from documents/{books.FOLDER}/ -- `kingsmint reimport` keeps edits to transactions, "
                "not to other lines\n\n")
        write(folder / f"{year}.beancount", head + "\n".join(text for _, text in sorted(texts, key=lambda x: x[0])))
    print(f"ok   the old bookkeeping: {len(BOOKS)} transactions, {sum(1 for b in BOOKS if b.taken)} of them also in statements"
          + (f"; {len(VAGUE)} of these gave only the category: their text fits several payments of one amount" if VAGUE else ""))


def account_key(entries, account):
    """What stays the same when the account is renamed."""
    return next((e.meta.get("iban", account) for e in entries if isinstance(e, data.Open) and e.account == account), account)


def record_matches():
    """Write `matched: "id"` under each expected entry this import matched, keeping the rest of its file as it is;
    then a WARN for each payment with transactions in its window that stayed unmatched."""
    files = {}
    for (name, lineno), tid in MATCHES.items():
        files.setdefault(name, []).append((lineno, tid))
    for name, items in files.items():
        p = Path(name)
        ls = merge.lines(p.read_bytes().decode("utf-8"))  # bytes: the file's line ends stay as they are (CRLF too)
        for lineno, tid in sorted(items, reverse=True):  # from the bottom: the lines above keep their numbers
            # right under the directive (lineno counts from 1): metadata has no order, and a multi-line string
            # further down cannot be split
            end = "\r\n" if ls[lineno - 1].endswith("\r\n") or "\r\n" in ls[0] else "\n"  # the file's own line end
            if not ls[lineno - 1].endswith("\n"):
                ls[lineno - 1] += end
            ls.insert(lineno, f'  matched: "{tid}"{end}')
        p.write_bytes("".join(ls).encode("utf-8"))
    for e, ids in NEAR.items():
        # a WARN only when the owner must decide: a booking of its amount that was not clear, or its window is over
        # (a later statement may still bring the booking: no WARN while the imported days end inside the window)
        over = LATEST.get((e.account, e.currency), dt.date.min) > e.date + dt.timedelta(WINDOW)
        if not e.matched and (e in SAME or over):
            print(f"WARN expected {e} ({e.where()}): not matched; see `uv run kingsmint expected`")


def psd2_fees(st):
    """The ledger's psd2-fee rules on a PSD2 day: a fee the bank's PSD2 data gives as a transaction of its own joins
    the transaction it belongs to, as the bank's statement shows it, so that both get the statement's id."""
    for since, iban_rx, fee_rx, into_rx in PSD2_FEES:
        if not iban_rx.search(st.iban):
            continue
        for fee in [t for t in st.txns if t.date >= since and t.amount < 0 and fee_rx.search(text_of(t))]:
            into = next((t for t in st.txns if t is not fee and t.date == fee.date and not t.fee and into_rx.search(text_of(t))), None)
            if into:
                into.fee += fee.amount
                st.txns.remove(fee)
    return st


def categorize(t, own, rules, currency="EUR"):
    return match(t, own, rules, currency)[:2]


def match(t, own, rules, currency="EUR"):
    """(account, splits, why): why is the rule's "file:line", "own account", or "no rule"."""
    until, other_currency = own.get(t.iban, (dt.date.min, None))
    # between own accounts while the other side is imported too (its statements, or a PSD2 day of it): a transfer,
    # or an exchange when the currencies differ
    first, last = PSD2_DAYS.get(t.iban, (dt.date.max, dt.date.min))
    if t.date <= until or first <= t.date <= last:
        return ("Equity:Conversions" if other_currency not in (None, currency) else "Assets:Transit"), [], "own account"
    text = text_of(t)
    for since, rx, account, splits, *where in rules:
        if since <= t.date and (hits(rx, text) or t.vs and rx.search(f"VS{t.vs}") or t.ref and rx.search(t.ref)):
            return account, splits, where[0] if where else "rule"
    return "Income:Uncategorized" if t.amount > 0 else "Expenses:Uncategorized", [], "no rule"


def text_of(t):
    """What a rule matches: the bank's payee, narration, counterparty IBAN and amount, and the card merchant's category."""
    return f"{t.payee} | {t.narration} | {t.iban} | {t.amount}" + (f" | mcc:{t.mcc}" if t.mcc else "")


def fold(s):
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


@functools.cache
def folded(rx):
    return re.compile(fold(rx.pattern), rx.flags)


def hits(rx, text):
    """A rule written without diacritics ("Clovek v ohrozeni") also matches a bank that sends them ("Človek v ohrození");
    the rule is folded too, so its exceptions ("(?!ŠKD)") still hold."""
    return rx.search(text) or folded(rx).search(fold(text))


def rename(t, names):
    """(name, "file:line") of the first payee rule that matches the bank's text, or (None, None)."""
    for since, rx, name, where in names:
        if since <= t.date and hits(rx, text_of(t)):
            return name, where
    return None, None


def preview():
    """What `reimport` would change: imported bank transactions that the current rules categorize differently."""
    accounts, own, rules, _ = load()
    iban_of = {a: i for i, a in accounts.items()}
    try:
        kept, _ = merge.collect(ROOT)
    except ValueError as e:
        return print(f"FAIL {e}")
    # postings changed by hand: reimport keeps them, whatever the rules say
    pinned = {tid: merge.parts(base)[2][-1][0] for tid, (_, base, _, mine) in kept.items()
              if base and mine != base and merge.parts(mine)[2][1:] != merge.parts(base)[2][1:]}
    # payees changed by hand: reimport keeps them, whatever the payee rules say; the rules match the bank's text
    named = {tid: (merge.bank_text(*merge.parts(base)[:2]) or '""')[1:-1] for tid, (_, base, _, mine) in kept.items()
             if base and mine != base and merge.parts(mine)[0].get("payee") != merge.parts(base)[0].get("payee")}
    expected = {e.matched: e for e in EXPECTED if e.matched}
    changes, edits, names, changed = {}, [], {}, set()
    for e in loader.load_file(str(LEDGER))[0]:
        bank = e.postings[0] if isinstance(e, data.Transaction) and e.postings and "books" not in e.meta else None
        if bank and e.meta.get("id") in pinned and bank.account in iban_of:
            t = Txn(e.date, bank.units.number, named.get(e.meta.get("id"), bank_payee(e)), e.narration or "", e.meta.get("iban", ""),
                    vs=e.meta.get("vs", ""), ref=e.meta.get("ref", ""), mcc=e.meta.get("mcc", ""))
            rule, _, why = match(t, {k: v for k, v in own.items() if k != iban_of[bank.account]}, rules, bank.units.currency)
            if e.meta["id"] in expected and why != "own account":  # as render(): never on a transfer
                rule = expected[e.meta["id"]].category
            if rule != pinned[e.meta["id"]]:  # the rules changed since the user's edit
                edits.append(f"{e.date}  {t.payee} | {t.narration} | {t.amount}  id {e.meta['id']}: the rule now says {rule}")
            continue
        # render() writes: bank account, fee, splits, then the category without an amount (the loader fills it in)
        auto = [p for p in e.postings[1:] if (p.meta or {}).get(interpolate.AUTOMATIC_META)] if bank else []
        if not auto or bank.account not in iban_of:
            continue  # IBKR, hand-written, and zero-amount entries are not categorized by rules
        fee = e.postings[1].units.number if e.postings[1] is not auto[0] and e.postings[1].account == "Expenses:Bank:Fees" else 0
        t = Txn(e.date, bank.units.number + fee, named.get(e.meta.get("id"), bank_payee(e)), e.narration or "", e.meta.get("iban", ""),
                vs=e.meta.get("vs", ""), ref=e.meta.get("ref", ""), mcc=e.meta.get("mcc", ""))
        name, where = rename(t, NAMES)
        if (name or t.payee) != (e.payee or "") and e.meta.get("id") not in named:
            names.setdefault((where or "no payee rule", e.payee or "", name or t.payee), []).append(
                f"{t.date}  {t.payee} | {t.narration} | {t.amount}")
            changed.add(e.meta.get("id") or id(e))
        others = {k: v for k, v in own.items() if k != iban_of[bank.account]}
        new, _, why = match(t, others, rules, bank.units.currency)
        if (x := expected.get(e.meta.get("id"))) and why != "own account":  # as render(): never on a transfer
            new, why = x.category, x.where()
        old = auto[0].account
        if new != old:
            changes.setdefault((why, old, new), []).append(f"{t.date}  {t.payee} | {t.narration} | {t.iban} | {t.amount}")
            changed.add(e.meta.get("id") or id(e))
    for (why, old, new), txns in sorted(changes.items(), key=lambda kv: -len(kv[1])):
        print(f"{why}  {old} -> {new}  {len(txns)}")
        for line in txns[:3]:
            print(f"    {line}")
    for (why, old, new), txns in sorted(names.items(), key=lambda kv: -len(kv[1])):
        print(f"{why}  payee {old!r} -> {new!r}  {len(txns)}")
        for line in txns[:3]:
            print(f"    {line}")
    n = len(changed)  # a transaction both renamed and moved counts once
    print(f"{n} transactions would change; `uv run kingsmint reimport` applies the rules" if n else "no changes")
    if pinned:
        print(f"{len(pinned)} transactions keep postings edited by hand; reimport does not apply rules to them")
    for line in edits:
        print(f"    {line}")
    if edits:
        print("    to take the rule: `uv run kingsmint reset <id>`, then `uv run kingsmint reimport`")


def show_expected(today=None):
    """`kingsmint expected`: the expected payments not matched yet, each with its state and the transactions of its
    account booked in its window, and the matches whose transaction is not in the ledger. Changes nothing."""
    today = today or dt.date.today()
    load()
    ids, booked = set(), {}  # account -> imported transactions
    for e in loader.load_file(str(LEDGER))[0]:
        if isinstance(e, data.Transaction) and "id" in e.meta and e.postings:
            ids.add(e.meta["id"])
            booked.setdefault(e.postings[0].account, []).append(e)
    claimed = {e.matched for e in EXPECTED if e.matched}
    transfers = {e.meta["id"] for es in booked.values() for e in es
                 if any(p.account in ("Assets:Transit", "Equity:Conversions") for p in e.postings[1:])}
    for tid in sorted(claimed):
        if len(twice := [x for x in EXPECTED if x.matched == tid]) > 1:
            print(f"{tid} is matched by {len(twice)} entries ({', '.join(x.where() for x in twice)}); only one applies: "
                  "delete the `matched:` line of the others")
        if tid in transfers:
            print(f"{tid} is a transfer between own accounts; an expected payment does not apply to it: delete its "
                  "`matched:` line")
    for x in EXPECTED:
        if x.matched and x.matched not in ids:
            print(f"{x} ({x.where()}): matched {x.matched}, but no transaction in ledger/ has this id; correct "
                  "the id, or delete the line `matched:` so that the next import matches it again")
    todo = [x for x in EXPECTED if not x.matched]
    if not todo:
        return print("no expected payments waiting")
    for x in todo:
        age = (today - x.date).days
        state = "waiting" if age <= STALE else (f"stale ({age} days): maybe a cancelled payment; delete the entry, "
                                                 "or match it")
        print(f"{x} -> {x.category} ({x.where()})  {state}")
        detail = [f"text: {x.text}" if x.text else "", f"note: {x.note}" if x.note else "",
                  " ".join(f"#{t}" for t in x.tags)]
        if any(detail):
            print("    " + "  ".join(d for d in detail if d))
        # any amount of the payment's sign (a fuel pre-authorisation of 100 may be booked as 43.20), nearest amount
        # first; not a transfer between own accounts
        near = sorted((e for e in booked.get(x.account, []) if e.meta["id"] not in claimed | transfers
                       and 0 <= (e.date - x.date).days <= WINDOW and e.postings[0].units.number * x.amount > 0),
                      key=lambda e: (abs(e.postings[0].units.number - x.amount), e.date))
        for e in near[:CANDIDATES]:
            print(f"    candidate {e.meta['id']}  {e.date}  {e.postings[0].units}  {e.payee or ''} | {e.narration}")
        if len(near) > CANDIDATES:
            print(f"    and {len(near) - CANDIDATES} more, further from its amount")
        if not near:
            print(f"    no payment of the account booked in {x.date} .. {x.date + dt.timedelta(days=WINDOW)}")
    print('To match an entry by hand, write `matched: "<id>"` under it, then run `uv run kingsmint reimport`.')


def bank_payee(e):
    """The payee as the bank wrote it: a payee rule keeps it in `bank_payee:`."""
    return e.meta.get("bank_payee", e.payee or "")


def clear_generated():
    """Delete the files `import` wrote to ledger/ and their base, so a reimport leaves none of an account that
    was renamed."""
    for f in [*(ROOT / "ledger").rglob("*.beancount"), *(ROOT / merge.BASE).rglob("*.beancount")]:
        if f.read_text(encoding="utf-8").startswith("; generated by kingsmint"):
            WRITTEN.add(f)
            f.unlink()
    for d in [*(ROOT / "ledger").iterdir(), *((ROOT / merge.BASE / "ledger").glob("*"))]:
        if d.is_dir() and not any(d.iterdir()):
            d.rmdir()


def sources_of(f):
    """The names of the statements that a file in ledger/ was generated from."""
    return re.findall(r"(?m)^; generated by kingsmint from (.+?)(?: -- .*)?$", f.read_text(encoding="utf-8"))


def without_source(files, accounts):
    """[(file in ledger/, statement)]: the generated files that a reimport cannot write, because their statement is not in
    documents/ any more, nor in `files`, which are imported now."""
    docs = {f.name for f in (ROOT / "documents").rglob("*")}
    gone = [(f, name) for f in sorted((ROOT / "ledger").glob("*/*.beancount")) if f.parent.name != books.FOLDER
            for name in sources_of(f) if name not in docs]
    if gone:
        with contextlib.redirect_stdout(io.StringIO()):  # what cannot be read is said when it is imported
            docs = {s.name() for f in files if f.suffix.lower() in (".pdf", ".csv") and (s := read_statement(f, accounts))}
    return [(f, name) for f, name in gone if name not in docs]


def write(out, text):
    """Write a generated file: the plain text to .kingsmint/base/, to ledger/ with the user's edits kept."""
    base = ROOT / merge.BASE / out.relative_to(ROOT)
    base.parent.mkdir(parents=True, exist_ok=True)
    base.write_text(text, encoding="utf-8")
    text, messages = merge.merge_file(text, KEPT, USED)
    for m in messages:
        print(f"WARN {out.relative_to(ROOT).as_posix()}: {m}")
    WRITTEN.add(out)
    out.write_text(text, encoding="utf-8")


def txn_id(iban, t, n):
    """The n-th movement of the account with this date and balance change: the same from a CSV export or a PDF
    statement, and after a parser starts reading more fields (payee, VS, reference, counterparty)."""
    key = f"{iban}|{t.date}|{t.amount + t.fee}|{n}"
    return "km-" + hashlib.sha256(key.encode()).hexdigest()[:12]


def q(s):
    return '"' + s.replace("\\", "").replace('"', "'") + '"'


def numbered(st):
    """[(Txn, id)] of a statement, by date."""
    seen, txns = {}, []
    for t in sorted(st.txns, key=lambda t: t.date):
        n = seen[key] = seen.get(key := (t.date, t.amount + t.fee), -1) + 1
        txns.append((t, txn_id(st.iban, t, n)))
    return txns


def put(out, args):
    """Writes the statements `args` (render's arguments) to `out`; with an old bookkeeping, when all are read."""
    if LATER:
        return
    out.parent.mkdir(parents=True, exist_ok=True)
    if BOOKS:
        PENDING.append((out, args))
    else:
        write(out, "\n".join(render(*x) for x in args))


def render(st, account, own, rules, source):
    out = [f"; generated by kingsmint from {source} -- `kingsmint reimport` keeps edits to transactions, not to other lines", "",
           f"{st.start} balance {account} {st.opening:.2f} {st.currency}", ""]
    txns = [(t, tid, match(t, {k: v for k, v in own.items() if k != st.iban}, rules, st.currency)) for t, tid in numbered(st)]
    expect(account, st.currency, [(t, tid) for t, tid, (*_, why) in txns if why != "own account"])
    expected = {e.matched: e for e in EXPECTED if e.matched}
    for t, tid, (other, splits, why) in txns:
        # the owner's category, note and tags from the payment they recorded; never on a transfer between own accounts
        if (e := expected.get(tid) if why != "own account" else None):
            other, splits = e.category, []
        mine, tags, text = None, e.tags if e else [], e.note if e else ""
        if b := BOOKED.get(tid):  # the owner's category, text and tags from the old bookkeeping
            if tid not in VAGUE:  # else it could be another payment: report_orphans keeps the edit
                keep_edit(b, tid, account)
            if not e:
                tags, text = sorted(b.entry.tags), "" if tid in VAGUE else books.note(b, f"{t.payee} {t.narration}")
                side = [p.account for p in books.side(b, {account})[1:]]
                unsure = any(a.endswith("Uncategorized") for a in side)
                # a link to the other side stays also beside Uncategorized; without one the rules decide
                if why != "own account" and (not unsure or {"Assets:Transit", "Equity:Conversions"} & set(side)):
                    mine = books.text_lines(books.side(b, {account}))
                    other, splits = next((a for a in side if a.endswith("Uncategorized")), side[0]), []
        flag = "!" if other.endswith("Uncategorized") else "*"
        name = rename(t, NAMES)[0]  # one name for a merchant whose bank text changes from store to store
        out.append(f"{t.date} {flag} {q(name or t.payee)} {q(t.narration)}" + "".join(f" #{x}" for x in tags))
        out.append(f"  id: {q(tid)}")  # `kingsmint reimport` keeps edits by it
        out.append(f"  document: {q(source)}")  # Fava opens the statement from the transaction
        if name is not None and name != t.payee:
            out.append(f"  bank_payee: {q(t.payee)}")  # rules match it, not the name
        if t.iban:
            out.append(f"  iban: {q(t.iban)}")  # counterparty; rules and transfer detection match on it
        if t.vs:
            out.append(f"  vs: {q(t.vs)}")
        if t.ref:
            out.append(f"  ref: {q(t.ref)}")
        if t.mcc:
            out.append(f"  mcc: {q(t.mcc)}")
        if text:
            out.append(f"  note: {q(text)}")
        if mine:
            out.append(f"  books: {q(b.id)}")  # its category is the old bookkeeping's: no rule moves it
        out.append(f"  {account}  {t.amount + t.fee:.2f} {st.currency}")
        if mine and (len(mine) > 1 or not t.fee):  # several: they have the fee where the owner put it
            out += [*mine, ""]
            continue
        if t.fee:
            out.append(f"  Expenses:Bank:Fees  {-t.fee:.2f} {st.currency}")
        for split_account, share in splits:
            out.append(f"  {split_account}  {-t.amount * share:.2f} {st.currency}")
        if t.amount:
            out.append(f"  {other}")
        out.append("")
    out.append(f"{st.end + dt.timedelta(days=1)} balance {account} {st.closing:.2f} {st.currency}")
    return "\n".join(out) + "\n"


def archive_name(src, key, start, end):
    return f"{start}_{end}.{key}{src.suffix.lower()}"


def archive(src, account, key, start, end):
    """Move a statement to documents/<account>/<start>_<end>.<IBAN or broker account>.<ext>: a name that is
    unique whatever the bank called the file; Beancount finds a document by the date at the start of its name.
    None, after a FAIL line, when another file already has that name."""
    doc = ROOT / "documents" / account.replace(":", "/") / archive_name(src, key, start, end)
    TOUCHED.add(account)
    if src.resolve() == doc.resolve():
        return doc
    if doc.exists() and doc.suffix == ".json":  # a PSD2 day fetched again: the newer file has its later bookings
        doc.unlink()
    if doc.exists():
        if not filecmp.cmp(src, doc, shallow=False):
            return print(f"FAIL {src.name}: {doc.relative_to(ROOT).as_posix()} is another statement for the same account and "
                         "period; compare the two, keep one, and delete the other")
        src.unlink()  # the same statement downloaded twice
        return doc
    doc.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(src, doc)
    return doc


def archived(docs):
    """{file: (first, last) day} of the PDF and CSV statements in the folder `docs`, from their names."""
    return {f: (dt.date.fromisoformat(m[1]), dt.date.fromisoformat(m[2])) for f in sorted(docs.glob("*"))
            if f.suffix.lower() in (".pdf", ".csv") and (m := re.match(r"(\d{4}-\d\d-\d\d)_(\d{4}-\d\d-\d\d)\.", f.name))}


def days_of(f):
    """(first, last) day of the statement in a file of ledger/, from its balances; None without them."""
    days = re.findall(r"(?m)^(\d{4}-\d\d-\d\d) balance ", f.read_text(encoding="utf-8"))
    return (dt.date.fromisoformat(days[0]), dt.date.fromisoformat(days[-1]) - DAY) if days else None


def with_document(text, account, name):
    """Add `document: name` to each transaction that posts to `account`, where Fava finds the statement."""
    return "\n\n".join(re.sub(r"^\d{4}-\d\d-\d\d \* .*$", lambda m: f"{m[0]}\n  document: {q(name)}", b, count=1, flags=re.M)
                       if f"\n  {account}  " in b else b for b in text.split("\n\n"))


def psd2_day(iban, day):
    first, last = PSD2_DAYS.get(iban, (day, day))
    PSD2_DAYS[iban] = (min(first, day), max(last, day))


def import_psd2(path, accounts, own):
    obj = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(obj, dict) or obj.get("format") != PSD2:
        return print(f"skip {path.name}: unknown file")
    st = parse_psd2(obj)
    account = accounts.get(st.iban)
    if not account:
        return print(f"FAIL {path.name}: no account with iban {st.iban!r} in accounts.beancount")
    # a multi-currency IBAN gives one day file per currency: only the account's own currency belongs to it
    if own[st.iban][1] and st.currency != own[st.iban][1]:
        return print(f"FAIL {path.name}: {st.currency} day of {account}, which is in {own[st.iban][1]}")
    if archive(path, account, st.iban, st.start, st.end):
        psd2_day(st.iban, st.start)
        print(f"ok   {path.name} ({len(st.txns)} txns)")


def write_psd2(account, own, rules):
    """ledger/<account>/psd2-<YYYY-MM>.beancount from the account's PSD2 day files, without the days of its
    statements: a statement imported later takes over the transactions, with the same ids and the edits kept."""
    docs = ROOT / "documents" / account.replace(":", "/")
    folder = ROOT / "ledger" / account.replace(":", "-")
    # the days as written, not the names in documents/: a kingsmint before share_days left out parts of a statement
    spans = [(st.start, st.end) for out, args in PENDING if out.parent == folder for st, *_ in args]
    for f in folder.glob("*.beancount"):
        if not f.name.startswith("psd2-") and (days := days_of(f)):
            spans.append(days)
    months = {}
    for f in sorted(docs.glob("*.json")):
        st = psd2_fees(parse_psd2(json.loads(f.read_text(encoding="utf-8"))))
        if not any(a <= st.start <= b for a, b in spans):
            months.setdefault(f"{st.start:%Y-%m}", []).append((st, account, own, rules, f.name))
    for out in folder.glob("psd2-*.beancount"):
        if out.stem.removeprefix("psd2-") not in months:  # statements now cover the whole month
            WRITTEN.add(out)
            out.unlink()
            (ROOT / merge.BASE / out.relative_to(ROOT)).unlink(missing_ok=True)
    for month, days in sorted(months.items()):
        out = folder / f"psd2-{month}.beancount"
        put(out, days)
        print(f"ok   {out.relative_to(ROOT).as_posix()} ({len(days)} days from PSD2)")


def check_psd2():
    """For each account with statements and PSD2 days of the same dates: how many PSD2 transactions get a statement's
    id, and why the others do not, so that a psd2-fee rule (or a parser) can make them equal. The statement is master."""
    load()
    for docs in sorted(p for p in (ROOT / "documents").rglob("*") if p.is_dir() and any(p.glob("*.json"))):
        account = docs.relative_to(ROOT / "documents").as_posix().replace("/", ":")
        spans = archived(docs).values()
        text = "\n".join(f.read_text(encoding="utf-8") for f in (ROOT / "ledger" / account.replace(":", "-")).glob("*.beancount")
                         if not f.name.startswith("psd2-"))
        ids = {}  # the statements' ids by day
        for day, i in re.findall(r'^(\d{4}-\d\d-\d\d) [*!].*\n(?:  .*\n)*?  id: "(km-[0-9a-f]+)"', text, re.M):
            ids.setdefault(dt.date.fromisoformat(day), set()).add(i)
        balances = {dt.date.fromisoformat(d): Decimal(a) for d, a in re.findall(rf"^(\d{{4}}-\d\d-\d\d) balance {re.escape(account)}\s+(-?[\d.]+)", text, re.M)}
        same = total = 0
        for f in sorted(docs.glob("*.json")):
            st = psd2_fees(parse_psd2(json.loads(f.read_text(encoding="utf-8"))))
            if not any(a <= st.start <= b for a, b in spans):
                continue
            # the statement's balance at the start of the next day is the PSD2 day's end balance
            if (b := balances.get(st.end + dt.timedelta(1))) is not None and b != st.closing:
                print(f"WARN {account} {st.end}: the PSD2 day ends at {st.closing}, the statement at {b} ({st.closing - b:+}): "
                      "the provider's balance is off, so every PSD2 balance assertion of the account is")
            mine, seen, left = ids.get(st.start, set()), {}, []
            for t in st.txns:
                n = seen[k] = seen.get(k := (t.date, t.amount + t.fee), -1) + 1
                total += 1
                if txn_id(st.iban, t, n) in mine:
                    same += 1
                else:
                    left.append(t)
            for t in left:
                near = [d for d in range(-3, 4) if d and txn_id(st.iban, Txn(t.date + dt.timedelta(d), t.amount, fee=t.fee), 0) in ids.get(t.date + dt.timedelta(d), set())]
                pair = next((u for u in left if u is not t and txn_id(st.iban, Txn(t.date, t.amount + t.fee + u.amount + u.fee), 0) in mine), None)
                why = (f"the statement has it {near[0]:+d} days off" if near else
                       f"the statement joins it with {pair.amount + pair.fee} \"{pair.narration or pair.payee}\" (a fee?)" if pair else "no transaction of this amount in the statement")
                print(f"WARN {account} {t.date} {t.amount + t.fee} \"{t.narration or t.payee}\": {why}")
        if total:
            print(f"{'ok  ' if same == total else 'WARN'} {account}: {same} of {total} PSD2 transactions on statement days have the statement's id")


def import_ibkr(path, ibkr):
    cash_acc, start, end, opening, year = parse_ibkr(path, ibkr)
    doc = archive(path, cash_acc, next(n for n, a in ibkr.items() if a == cash_acc), start, end)
    if not doc:
        return
    opening, year = (with_document(x, cash_acc, doc.name) for x in (opening, year))
    folder = ROOT / "ledger" / cash_acc.rsplit(":", 1)[0].replace(":", "-")
    folder.mkdir(parents=True, exist_ok=True)
    # opening positions come from the earliest statement only, later years continue from it
    first = folder / "opening.beancount"
    since = re.search(r"^(\d{4}-\d\d-\d\d) \*", first.read_text(encoding="utf-8"), re.M) if first.exists() else None
    if not since or start <= dt.date.fromisoformat(since[1]):
        first.write_text(f"; generated by kingsmint from {doc.name}\n\n" + opening, encoding="utf-8")
    out = folder / f"{start.year}.beancount"
    out.write_text(f"; generated by kingsmint from {doc.name} -- edits are lost on `kingsmint reimport`\n\n" + year, encoding="utf-8")
    print(f"ok   {path.name} -> {out.relative_to(ROOT).as_posix()}")


def read_pdf(pdf, accounts):
    text = pdf_text(pdf)
    parse = next((p for marker, p in PARSERS if marker in text), None)
    if not parse:
        return print(f"skip {pdf.name}: unknown bank")
    st = parse(text)
    for t in st.txns:  # e.g. a reversal listed in April but dated 31 March: keep it inside the period
        t.date = min(max(t.date, st.start), st.end)
    total = sum(t.amount + t.fee for t in st.txns)
    if total != st.closing - st.opening:
        return print(f"FAIL {pdf.name}: transactions sum to {total}, statement says {st.closing - st.opening}")
    account = accounts.get(st.iban)
    if not account:
        return print(f"FAIL {pdf.name}: no account with iban {st.iban!r} in accounts.beancount")
    return Source(pdf, account, st)


def read_statement(f, accounts):
    """The Source, or None after a line that says why."""
    try:
        return (read_pdf if f.suffix.lower() == ".pdf" else read_account_csv)(f, accounts)
    except Exception as e:  # one file that cannot be read must not stop a reimport, which has already deleted ledger/
        print(f"FAIL {f.name}: {type(e).__name__}: {e}")


def part(st, start, end):
    """The days `start`..`end` of a statement."""
    total = lambda txns: sum((t.amount + t.fee for t in txns), Decimal(0))
    txns = [t for t in st.txns if start <= t.date <= end]
    opening = st.opening + total(t for t in st.txns if t.date < start)
    return replace(st, start=start, end=end, opening=opening, closing=opening + total(txns), txns=txns)


def share_days(sources, reserved=()):
    """{name of the file in ledger/: (Source, Statement)}: each day from one statement only, and the others fill the
    days it lacks. A name in `reserved` belongs to another file. A PDF comes before a CSV and the longest PDF first: few
    seams, at which two statements could date a payment differently (the balances then fail). Of CSVs the one that ends
    last, then the one with more payments on that day: the last day of an export may lack payments that came after it."""
    sources = sorted(sources, key=lambda s: (s.st.start, s.name()))  # the same result in whatever order they come
    sure, guessed = [s.st for s in sources if s.balanced], [i for i, s in enumerate(sources) if not s.balanced]
    while guessed:  # a CSV without balances takes the balance of a statement that has one of its days; else it opens at 0
        i, other = next(((i, x) for i in guessed for x in sure if x.start <= sources[i].st.end and sources[i].st.start <= x.end),
                        (guessed[0], None))
        st = sources[i].st
        if other:
            day = max(other.start, st.start)
            diff = part(other, day, day).opening - part(st, day, day).opening
            sources[i] = replace(sources[i], st=replace(st, opening=st.opening + diff, closing=st.closing + diff))
        guessed.remove(i)
        sure.append(sources[i].st)
    taken, parts = [], []
    for s in sorted(sources, key=lambda s: (1, -s.st.end.toordinal(), -sum(t.date == s.st.end for t in s.st.txns)) if s.csv
                    else (0, (s.st.start - s.st.end).days)):
        days = [(s.st.start, s.st.end)]
        for x, y in taken:
            days = [d for a, b in days for d in ((a, min(b, x - DAY)), (max(a, y + DAY), b)) if d[0] <= d[1]]
        if s.csv:  # a file per year
            days = [(max(a, dt.date(y, 1, 1)), min(b, dt.date(y, 12, 31))) for a, b in days for y in range(a.year, b.year + 1)]
        taken.append((s.st.start, s.st.end))
        parts += [(s, part(s.st, a, b)) for a, b in days]
    out = {}
    for s, st in sorted(parts, key=lambda x: x[1].end, reverse=True):
        kind, name = ("csv-", f"{st.end:%Y}") if s.csv else ("", f"{st.end:%Y-%m}")
        out[f"{kind}{name}" if f"{kind}{name}" not in {*out, *reserved} else f"{kind}{st.end}"] = (s, st)
    return dict(reversed(out.items()))


def import_statements(account, new, accounts, own, rules, force, clear):
    """Archives the statements `new` of one account and writes their days to ledger/. When one shares days or a file
    with a statement imported before, all files of the account are written again from documents/, with the edits kept."""
    folder, docs = ROOT / "ledger" / account.replace(":", "-"), ROOT / "documents" / account.replace(":", "/")
    mine = {s.path.resolve() for s in new}
    old = {} if clear else {f: days for f, days in archived(docs).items() if f.resolve() not in mine}
    names = {*(f.name for f in old), *(s.name() for s in new)}
    files = [] if clear else [f for f in folder.glob("*.beancount") if not f.name.startswith("psd2-")]
    known = [f for f in files if (x := sources_of(f)) and {*x} <= names]
    # generated, but the statement is not in documents/, so it cannot be written again; or written by hand (None: no days)
    strange = {f: days_of(f) if sources_of(f) else None for f in files if f not in known}
    clash = {s.path: [f for f, days in strange.items() if (days[0] <= s.st.end and s.st.start <= days[1] if days
                                                            else f.stem in share_days([s]))] for s in new}
    for s in list(new):
        for f in clash[s.path]:
            whole = not (days := strange[f]) or s.st.start <= days[0] and days[1] <= s.st.end
            if not (force and whole):
                print(f"skip {s.path.name}: {f.relative_to(ROOT).as_posix()} has some of its days, and that file's statement is not "
                      "in documents/ (" + ("use --force to replace it" if whole else "import that statement too: it has other days") + ")")
                new.remove(s)
                break
    if not new:
        return
    again = any(a <= s.st.end and s.st.start <= b for s in new for a, b in old.values()) or any(
        f.stem in share_days(new) or {*sources_of(f)} & {s.name() for s in new} for f in known)
    before = [read_statement(f, accounts) for f in old] if again else []
    if None in before:  # before anything is moved: without that file its days would leave the ledger
        for s in new:
            print(f"FAIL {s.path.name}: it shares days or a month with statements in documents/, and one of those cannot be read")
        return
    sources = {s.path.resolve(): s for s in before}
    said, replaced = [], set()  # (its name as given, the archived file); files in ledger/ that --force replaces
    for s in new:
        try:
            if doc := archive(s.path, account, s.st.iban, s.st.start, s.st.end):
                said.append((s.path.name, doc.resolve()))
                replaced.update(clash[s.path])
                sources[doc.resolve()] = replace(s, path=doc)
        except Exception as e:  # the others are imported
            print(f"FAIL {s.path.name}: {type(e).__name__}: {e}")
    if not said:
        return
    parts = share_days(sources.values(), {f.stem for f in strange if f not in replaced})
    gone = [f for f in [*(known if again else ()), *replaced] if f.stem not in parts]
    written = {}  # archived file -> [(file in ledger/, transactions)]
    for name, (s, st) in parts.items():
        out = folder / f"{name}.beancount"
        try:
            put(out, [(st, account, own, rules, s.path.name)])
            written.setdefault(s.path.resolve(), []).append((out, len(st.txns)))
        except Exception as e:
            gone = []  # the old files stay: the one that failed may take over their days
            print(f"FAIL {out.relative_to(ROOT).as_posix()}: {type(e).__name__}: {e}")
    for name, doc in said:
        for out, n in written.get(doc, ()):
            print(f"ok   {name} -> {out.relative_to(ROOT).as_posix()} ({n} txns)")
        if not any(s.path.resolve() == doc for s, _ in parts.values()):
            print(f"ok   {name}: other statements in documents/ have all its days")
    if not LATER:
        for f in gone:
            WRITTEN.add(f)
            f.unlink(missing_ok=True)
            (ROOT / merge.BASE / f.relative_to(ROOT)).unlink(missing_ok=True)


# ---------------------------------------------------------------- scan


def scan_file(f, accounts, ibkr):
    """One line about a statement without importing it: bank, account id, currency, period, holder, type."""
    if f.suffix.lower() == ".pdf":
        text = pdf_text(f)
        parse = next((p for marker, p in PARSERS if marker in text), None)
        if not parse:
            return "unknown bank"
        st = parse(text)
        bank, key, known, currency, start, end = parse.__module__.split(".")[-1], st.iban, accounts.get(st.iban), st.currency, st.start, st.end
        holder, kind = st.holder, st.type
    elif f.read_bytes()[:20].lstrip(b"\xef\xbb\xbf").startswith(b"Statement,"):
        _, acct, key, start, end = ibkr_sections(f)
        bank, known, currency = "ibkr", ibkr.get(key), acct.get("Base Currency", "")
        holder, kind = acct.get("Name", ""), acct.get("Customer Type", "")
    else:
        rows = read_csv(f)
        parse = next((p for column, p in CSV_PARSERS if column in rows[0]), None)
        iban = re.match(r"(?:\d{4}-\d\d-\d\d[._])*([A-Z]{2}\d{2}[A-Z0-9]{11,30})", f.name)
        if not parse or not iban:
            return "unknown bank" if not parse else "the name must start with the account IBAN"
        dates = [t.date for t, _ in parse(rows)]
        bank, key, known, currency, start, end = parse.__module__.split(".")[-1] + " csv", iban[1], accounts.get(iban[1]), "", min(dates), max(dates)
        holder = kind = ""  # an account history export has no header
    fields = [bank, key, currency, f"{start}..{end}", f"holder: {holder}" if holder else "", f"type: {kind}" if kind else ""]
    return "  ".join(x for x in fields if x) + f"  -> {known or 'NEW'}"


def scan(paths):
    files = sorted(f for p in paths for f in ([p] if p.is_file() else p.rglob("*")) if f.suffix.lower() in (".pdf", ".csv"))
    if not files:
        return print(f"nothing to scan in {', '.join(map(str, paths))}")
    accounts, _, _, ibkr = load()
    for f in files:
        try:
            print(f"{f.name}  {scan_file(f, accounts, ibkr)}")
        except Exception as e:  # one unreadable file must not hide the others
            print(f"{f.name}  FAIL {type(e).__name__}: {e}")


def document(f):
    """A receipt or a contract in documents/<account>/<YYYY-MM-DD>.<name>, linked by `document…:` metadata: not a statement,
    whose name is <start>_<end>.<IBAN>."""
    return re.match(r"\d{4}-\d\d-\d\d\.", f.name) and f.resolve().is_relative_to((ROOT / "documents").resolve())


def main(args, clear=False):
    """Import statements; `clear`: delete the generated files first (reimport)."""
    force = "--force" in args
    paths = [Path(a) for a in args if a != "--force"] or [ROOT / "inbox"]
    order = {".pdf": 0, ".csv": 1, ".json": 2}
    found = [f for p in paths for f in ([p] if p.is_file() else p.rglob("*")) if f.suffix.lower() in order]
    for f in filter(document, found):  # said: a statement named so by hand would be missing from the ledger
        print(f"skip {f.name}: a document (<date>.<name> in documents/), not a statement")
    files = sorted((f for f in found if not document(f)), key=lambda f: (order[f.suffix.lower()], f.name))
    if not files and not (clear and (books.sources(ROOT) or (ROOT / "ledger" / books.FOLDER).is_dir())):
        return print(f"nothing to import in {', '.join(map(str, paths))}")
    accounts, own, rules, ibkr = load()  # before `clear`: without the generated files, the ledger shows false errors
    global KEPT, OTHER
    try:
        KEPT, OTHER = merge.collect(ROOT)
    except ValueError as e:
        return print(f"FAIL {e}")  # before anything is deleted
    if wrong := load_books():
        return print("\n".join(f"FAIL {x}" for x in wrong) + "\nnothing was imported")
    global LATER  # new statements take over days of the old bookkeeping (or its source is gone)
    LATER = not clear and (bool(BOOKS) or (ROOT / "ledger" / books.FOLDER).is_dir())
    if LATER and not force and (gone := without_source(files, accounts)):  # the reimport below would delete what it cannot write again
        for f, name in gone:
            print(f"FAIL {f.relative_to(ROOT).as_posix()}: its statement {name} is not in documents/, and an import beside an old "
                  "bookkeeping writes all files again; import that statement too, or use --force to lose these payments")
        return print("nothing was imported")
    PENDING.clear()
    BOOKED.clear()
    USED.clear()
    WRITTEN.clear()
    TOUCHED.clear()
    if clear:
        clear_generated()
    for f in files:  # the PSD2 days of this run, before the statements: a transfer to such an account is matched
        if f.suffix.lower() == ".json":
            try:
                day = json.loads(f.read_text(encoding="utf-8"))
                psd2_day(day["iban"], dt.date.fromisoformat(day["date"]))
            except Exception:
                pass  # import_psd2 reports it
    statements = {}  # account -> [Source]
    for f in files:
        try:  # one file that cannot be read must not stop a reimport, which has already deleted ledger/
            if f.suffix.lower() == ".json":
                import_psd2(f, accounts, own)
            elif f.read_bytes()[:20].lstrip(b"\xef\xbb\xbf").startswith(b"Statement,"):
                import_ibkr(f, ibkr)
            elif s := read_statement(f, accounts):
                statements.setdefault(s.account, []).append(s)
        except Exception as e:
            print(f"FAIL {f.name}: {type(e).__name__}: {e}")
    for account, new in statements.items():
        try:
            import_statements(account, new, accounts, own, rules, force, clear)
        except Exception as e:
            print(f"FAIL {account}: {type(e).__name__}: {e}")
    if LATER:
        if TOUCHED:
            with contextlib.redirect_stdout(io.StringIO()) as said:
                main(["--force", str(ROOT / "documents")], clear=True)
            # the files are named above already; what the old bookkeeping and the edits need is new
            print("\n".join(x for x in said.getvalue().splitlines()
                            if not x.startswith(("ok   ", "skip ")) or x.startswith(("ok   the old", "ok   expected"))))
        return
    for account in sorted(TOUCHED):
        try:
            write_psd2(account, own, rules)
        except Exception as e:
            print(f"FAIL PSD2 files of {account}: {type(e).__name__}: {e}")
    if PENDING:
        match_books()
    for out, args in PENDING:
        try:
            write(out, "\n".join(render(*x) for x in args))
        except Exception as e:
            print(f"FAIL {out.relative_to(ROOT).as_posix()}: {type(e).__name__}: {e}")
    record_matches()
    write_books()
    merge.report_orphans(ROOT, KEPT, OTHER, USED, WRITTEN)
