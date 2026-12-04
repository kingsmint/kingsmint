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
movements; years that already have PDF statements are skipped.
Files already in documents/ get the same name (used by `kingsmint import --force documents`).
A payment in expected.beancount (`custom "expected"`) gives its category, note and tags to the transaction it is
matched to: `matched:` under the entry, which the import writes when the match is unambiguous.
"""

import csv
import datetime as dt
import filecmp
import hashlib
import re
import shutil
import sys
import unicodedata
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from beancount import loader
from beancount.core import data, interpolate

from kingsmint import merge
from kingsmint.banks import CSV_PARSERS, PARSERS
from kingsmint.banks.common import Statement, Txn
from kingsmint.banks.intl.ibkr import parse_csv as parse_ibkr, sections as ibkr_sections
from kingsmint.pdf import pdf_text

ROOT = Path.cwd()
KEPT, OTHER = {}, {}  # merge.collect() of the ledger before this import
USED, WRITTEN = set(), set()  # ids merged, files written or deleted
NAMES = []  # the payee rules of this import: (since, regex, name, "file:line"), the first match wins
LEDGER = ROOT / "main.beancount"
EXPECTED = []  # the expected payments (`custom "expected"`), by date; `matched` is set when this import matches one
MATCHES = {}  # (file, line) of an expected entry -> the id this import matched it to; written to the file at the end
NEAR = {}  # expected entry -> ids of the transactions in its window that this import rendered: a WARN when unmatched
SAME = set()  # expected entries that had a candidate of their amount and stayed unmatched: the owner decides
LATEST = {}  # (account, currency) -> the last booking day this import rendered: an entry's window is over before it
WINDOW, STALE = 7, 14  # days: a booking comes 0..WINDOW days after the payment; an entry older than STALE is stale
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


def import_account_csv(path, rows, accounts, own, rules, force):
    iban = re.match(r"(?:\d{4}-\d\d-\d\d[._])*([A-Z]{2}\d{2}[A-Z0-9]{11,30})", path.name)
    account = accounts.get(iban[1]) if iban else None
    if not account:
        return print(f"FAIL {path.name}: the name must start with an IBAN that is in accounts.beancount")
    parse = next((p for column, p in CSV_PARSERS if column in rows[0]), None)
    if not parse:
        return print(f"skip {path.name}: unknown bank")
    parsed = parse(rows)
    first = parsed[0]
    balance = first[1] - first[0].amount if first[1] is not None else Decimal(0)  # no balance column: opened at 0
    folder = ROOT / "ledger" / account.replace(":", "-")
    # every year of the export, also those without movements: the export shows the balance did not change
    years = list(range(min(t.date.year for t, _ in parsed), max(t.date.year for t, _ in parsed) + 1))
    doc = None
    for year in years:
        items = [x for x in parsed if x[0].date.year == year]
        opening, closing = balance, balance + sum(t.amount for t, _ in items)
        balance = closing
        if items and items[-1][1] is not None and items[-1][1] != closing:
            return print(f"FAIL {path.name}: {year} sums to {closing}, the bank's balance is {items[-1][1]}")
        if any(folder.glob(f"{year}-[0-9][0-9].beancount")):
            continue  # this year comes from PDF statements
        out = folder / f"csv-{year}.beancount"
        if out.exists() and not force:
            print(f"skip {path.name} {year}: {out.relative_to(ROOT).as_posix()} exists (use --force)")
            continue
        start = items[0][0].date if year == years[0] else dt.date(year, 1, 1)
        end = items[-1][0].date if year == years[-1] else dt.date(year, 12, 31)
        st = Statement(iban[1], opening, closing, start, end, [t for t, _ in items])
        folder.mkdir(parents=True, exist_ok=True)
        doc = doc or archive(path, account, iban[1], parsed[0][0].date, parsed[-1][0].date)
        if not doc:
            return
        write(out, render(st, account, own, rules, doc.name))
        print(f"ok   {path.name} {year} -> {out.relative_to(ROOT).as_posix()} ({len(items)} txns)")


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
            word = "".join(c for c in unicodedata.normalize("NFKD", word) if not unicodedata.combining(c)).lower()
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
    groups = []  # ([payments], {ids}): the payments that share a candidate
    for e in waiting:
        if ids := {tid for t, tid in free if near(e, t) and (t.amount + t.fee) * e.amount > 0}:  # a payment, not income
            NEAR.setdefault(e, set()).update(ids)
        if not (ids := {tid for t, tid in free if near(e, t) and t.amount + t.fee == e.amount}):
            continue
        SAME.add(e)  # dropped below when it is matched
        joined = [g for g in groups if g[1] & ids]
        groups = [g for g in groups if not g[1] & ids]
        groups.append(([*(x for g in joined for x in g[0]), e], ids.union(*(g[1] for g in joined))))
    for es, ids in groups:
        pool = [(t, tid) for t, tid in free if tid in ids]
        if len(es) == 1 and len(pool) > 1 and es[0].text:
            pool = [(t, tid) for t, tid in pool if es[0].text.lower() in f"{t.payee} {t.narration}".lower()]
        pairs = []
        if len(es) == 1 and len(pool) == 1:
            pairs = [(es[0], pool[0][1])]
        elif len(es) > 1 and len(pool) <= len(es) and len({(e.category, e.note, tuple(e.tags)) for e in es}) == 1:
            for e in sorted(es, key=lambda e: (e.date, e.filename, e.lineno)):
                if c := next((c for c in pool if near(e, c[0])), None):
                    pool.remove(c)
                    pairs.append((e, c[1]))
        for e, tid in pairs:
            e.matched = MATCHES[(e.filename, e.lineno)] = tid
            print(f"ok   expected {e}: {tid}")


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


def categorize(t, own, rules, currency="EUR"):
    return match(t, own, rules, currency)[:2]


def match(t, own, rules, currency="EUR"):
    """(account, splits, why): why is the rule's "file:line", "own account", or "no rule"."""
    until, other_currency = own.get(t.iban, (dt.date.min, None))
    if t.date <= until:  # between own accounts: a transfer, or an exchange when the currencies differ
        return ("Equity:Conversions" if other_currency not in (None, currency) else "Assets:Transit"), [], "own account"
    text = text_of(t)
    for since, rx, account, splits, *where in rules:
        if since <= t.date and (rx.search(text) or t.vs and rx.search(f"VS{t.vs}") or t.ref and rx.search(t.ref)):
            return account, splits, where[0] if where else "rule"
    return "Income:Uncategorized" if t.amount > 0 else "Expenses:Uncategorized", [], "no rule"


def text_of(t):
    """What a rule matches: the bank's payee, narration, counterparty IBAN and amount."""
    return f"{t.payee} | {t.narration} | {t.iban} | {t.amount}"


def rename(t, names):
    """(name, "file:line") of the first payee rule that matches the bank's text, or (None, None)."""
    for since, rx, name, where in names:
        if since <= t.date and rx.search(text_of(t)):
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
        bank = e.postings[0] if isinstance(e, data.Transaction) and e.postings else None
        if bank and e.meta.get("id") in pinned and bank.account in iban_of:
            t = Txn(e.date, bank.units.number, named.get(e.meta.get("id"), bank_payee(e)), e.narration or "", e.meta.get("iban", ""),
                    vs=e.meta.get("vs", ""), ref=e.meta.get("ref", ""))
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
                vs=e.meta.get("vs", ""), ref=e.meta.get("ref", ""))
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


def render(st, account, own, rules, source):
    out = [f"; generated by kingsmint from {source} -- `kingsmint reimport` keeps edits to transactions, not to other lines", "",
           f"{st.start} balance {account} {st.opening:.2f} {st.currency}", ""]
    seen, txns = {}, []
    for t in sorted(st.txns, key=lambda t: t.date):
        n = seen[key] = seen.get(key := (t.date, t.amount + t.fee), -1) + 1
        txns.append((t, txn_id(st.iban, t, n), match(t, {k: v for k, v in own.items() if k != st.iban}, rules, st.currency)))
    expect(account, st.currency, [(t, tid) for t, tid, (*_, why) in txns if why != "own account"])
    expected = {e.matched: e for e in EXPECTED if e.matched}
    for t, tid, (other, splits, why) in txns:
        # the owner's category, note and tags from the payment they recorded; never on a transfer between own accounts
        if (e := expected.get(tid) if why != "own account" else None):
            other, splits = e.category, []
        flag = "!" if other.endswith("Uncategorized") else "*"
        name = rename(t, NAMES)[0]  # one name for a merchant whose bank text changes from store to store
        out.append(f"{t.date} {flag} {q(name or t.payee)} {q(t.narration)}" + "".join(f" #{x}" for x in (e.tags if e else [])))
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
        if e and e.note:
            out.append(f"  note: {q(e.note)}")
        out.append(f"  {account}  {t.amount + t.fee:.2f} {st.currency}")
        if t.fee:
            out.append(f"  Expenses:Bank:Fees  {-t.fee:.2f} {st.currency}")
        for split_account, share in splits:
            out.append(f"  {split_account}  {-t.amount * share:.2f} {st.currency}")
        if t.amount:
            out.append(f"  {other}")
        out.append("")
    out.append(f"{st.end + dt.timedelta(days=1)} balance {account} {st.closing:.2f} {st.currency}")
    return "\n".join(out) + "\n"


def archive(src, account, key, start, end):
    """Move a statement to documents/<account>/<start>_<end>.<IBAN or broker account>.<ext>: a name that is
    unique whatever the bank called the file; Beancount finds a document by the date at the start of its name.
    None, after a FAIL line, when another file already has that name."""
    doc = ROOT / "documents" / account.replace(":", "/") / f"{start}_{end}.{key}{src.suffix.lower()}"
    if src.resolve() == doc.resolve():
        return doc
    if doc.exists():
        if not filecmp.cmp(src, doc, shallow=False):
            return print(f"FAIL {src.name}: {doc.relative_to(ROOT).as_posix()} is another statement for the same account and "
                         "period; compare the two, keep one, and delete the other")
        src.unlink()  # the same statement downloaded twice
        return doc
    doc.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(src, doc)
    return doc


def with_document(text, account, name):
    """Add `document: name` to each transaction that posts to `account`, where Fava finds the statement."""
    return "\n\n".join(re.sub(r"^\d{4}-\d\d-\d\d \* .*$", lambda m: f"{m[0]}\n  document: {q(name)}", b, count=1, flags=re.M)
                       if f"\n  {account}  " in b else b for b in text.split("\n\n"))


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


def import_pdf(pdf, accounts, own, rules, force):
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

    out = ROOT / "ledger" / account.replace(":", "-") / f"{st.end:%Y-%m}.beancount"
    if out.exists() and not force:
        return print(f"skip {pdf.name}: {out.relative_to(ROOT).as_posix()} exists (use --force)")
    doc = archive(pdf, account, st.iban, st.start, st.end)
    if not doc:
        return
    out.parent.mkdir(parents=True, exist_ok=True)
    write(out, render(st, account, own, rules, doc.name))
    print(f"ok   {pdf.name} -> {out.relative_to(ROOT).as_posix()} ({len(st.txns)} txns)")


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
    # PDFs first: an account history CSV skips the years that PDF statements already cover
    found = [f for p in paths for f in ([p] if p.is_file() else p.rglob("*")) if f.suffix.lower() in (".pdf", ".csv")]
    for f in filter(document, found):  # said: a statement named so by hand would be missing from the ledger
        print(f"skip {f.name}: a document (<date>.<name> in documents/), not a statement")
    files = sorted((f for f in found if not document(f)), key=lambda f: (f.suffix.lower() == ".csv", f.name))
    if not files:
        return print(f"nothing to import in {', '.join(map(str, paths))}")
    accounts, own, rules, ibkr = load()  # before `clear`: without the generated files, the ledger shows false errors
    global KEPT, OTHER
    try:
        KEPT, OTHER = merge.collect(ROOT)
    except ValueError as e:
        return print(f"FAIL {e}")  # before anything is deleted
    USED.clear()
    WRITTEN.clear()
    if clear:
        clear_generated()
    for f in files:
        try:  # one file that cannot be read must not stop a reimport, which has already deleted ledger/
            if f.suffix.lower() == ".pdf":
                import_pdf(f, accounts, own, rules, force)
            elif f.read_bytes()[:20].lstrip(b"\xef\xbb\xbf").startswith(b"Statement,"):
                import_ibkr(f, ibkr)
            else:
                import_account_csv(f, read_csv(f), accounts, own, rules, force)
        except Exception as e:
            print(f"FAIL {f.name}: {type(e).__name__}: {e}")
    record_matches()
    merge.report_orphans(ROOT, KEPT, OTHER, USED, WRITTEN)


