"""The owner's old bookkeeping (Excel, GnuCash, ...) beside the statements: documents/Books/<name>.beancount.

The agent converts the old file to Beancount transactions, with the ledger's account names, and `balance` lines of what
the old bookkeeping says. It is a source like the statements, with less priority: on the days that an account's
statements cover, the bank's row stays and takes the owner's category, text and tags (importer.match_books); the rest
goes to ledger/Books/<year>.beancount, written again by each import, so a statement imported later takes over its days.

A transaction between accounts with and without a statement has two sides, each against Assets:Transit, as any transfer
between own accounts (Equity:Conversions when the currencies differ). The categories belong to its first own account.
"""

import hashlib
from dataclasses import dataclass, field

from beancount import loader
from beancount.core import convert, data, interpolate
from beancount.parser import printer

from kingsmint.roles import roles

FOLDER = "Books"  # in documents/ and in ledger/
SIDE = "-side"  # after the id, in ledger/Books/: the part of a transaction whose other accounts have statements


@dataclass(eq=False)
class Book:
    """One transaction of the old bookkeeping."""
    id: str
    entry: data.Transaction
    own: list  # the postings to own accounts; the first one's side has the categories
    rest: list
    taken: set = field(default_factory=set)  # the accounts whose statement has this payment


def is_own(account):
    return account.startswith(("Assets:", "Liabilities:")) and account != "Assets:Transit"


def sources(root):
    return sorted((root / "documents" / FOLDER).glob("*.beancount"))


def load(root, entries):
    """([Book], [error]) of documents/Books/; `entries`: the ledger, for its accounts."""
    opens = [e for e in entries if isinstance(e, (data.Open, data.Close))]
    ibans = {e.account for e in opens if isinstance(e, data.Open) and "iban" in e.meta}
    brokers = {a for e in opens if isinstance(e, data.Open) and "ibkr" in e.meta
               for a in (e.account, e.account.rsplit(":", 1)[0] + ":Securities")}
    found, wrong, seen, periods, opening = [], [], {}, {}, roles(entries)["opening"]
    for f in sources(root):
        name, text = f"documents/{FOLDER}/{f.name}", f.read_text(encoding="utf-8-sig")
        end = text.count("\n") + 1
        # the accounts below the text, so that its lines keep their numbers
        got, errors, _ = loader.load_string(text + "\n" + "\n".join(printer.format_entry(e) for e in opens))
        line = lambda e: (getattr(e, "source", None) or {}).get("lineno", 0)
        wrong += [f"{name}:{line(e)}: {e.message}" for e in errors]
        for e in got:
            if e.meta["lineno"] > end:
                continue
            if not isinstance(e, (data.Transaction, data.Balance)):
                wrong.append(f"{name}:{e.meta['lineno']}: {type(e).__name__}: only transactions and balances")
            if not isinstance(e, data.Transaction):
                continue
            own = joined([p for p in e.postings if is_own(p.account)])
            if not e.postings:
                continue
            rest = [p for p in e.postings if not is_own(p.account)]
            pieces = [(own, rest)]
            if len(own) > 1 and {p.account for p in rest} == {opening}:  # no transfer: each account has its own opening
                pieces = [([p], [data.Posting(opening, -convert.get_weight(p), None, None, None, None)]) for p in own]
            # the text is in it: in a newer version of the file, another payment of this day and amount is another one
            for mine, others in pieces:
                n = seen[key] = seen.get(key := (e.date, str((mine or others)[0].units), e.payee, e.narration), -1) + 1
                tid = "km-" + hashlib.sha256(f"books|{key}|{n}".encode()).hexdigest()[:12]
                found.append(Book(tid, e, mine, others))
            for p in own:
                a, b = periods.get((p.account, name), (e.date, e.date))
                periods[p.account, name] = min(a, e.date), max(b, e.date)
                if p.account in brokers:
                    wrong.append(f"{name}:{e.meta['lineno']}: {p.account} comes from the broker's statements: give the old "
                                 "bookkeeping's broker an account of its own, or leave it out")
    for (account, name), (a, b) in periods.items():
        wrong += [f"{name} and {other} both have {account} on the same days: keep one of them"
                  for (x, other), (c, d) in periods.items() if x == account and name < other and a <= d and c <= b]
    accounts = {p.account for b in found for p in b.own}
    wrong += [f"delete the line `{e.date} pad {e.account} ...` ({e.meta['lineno']} in {e.meta['filename']}): the old "
              "bookkeeping gives the money before the first statement"
              for e in entries if isinstance(e, data.Pad) and e.account in accounts & ibans]
    return found, list(dict.fromkeys(wrong))


def plain(p):
    return not p.cost and not p.price


def joined(postings):
    """One posting per account and currency: the bank has one row for a payment that the owner split in two."""
    out = []
    for p in postings:
        i = next((i for i, x in enumerate(out) if plain(p) and plain(x) and x.account == p.account
                  and x.units.currency == p.units.currency), None)
        if i is None:
            out.append(p)
        else:
            out[i] = out[i]._replace(units=out[i].units._replace(number=out[i].units.number + p.units.number))
    return out


def side(b, accounts):
    """The postings of `b` for its own accounts `accounts`, and the link to the other side where they do not balance.
    The categories are in the side of the first own account."""
    worth = {p.cost.currency if p.cost else p.units.currency for p in b.own}
    link = "Assets:Transit" if len(worth | {convert.get_weight(p).currency for p in b.rest}) == 1 else "Equity:Conversions"
    kept = [p if p.cost else p._replace(price=None) for p in b.own if p.account in accounts]
    if b.own[0].account in accounts:
        kept += b.rest
    return kept + [data.Posting(link, -x.units, None, None, None, None) for x in interpolate.compute_residual(kept)]


def text_lines(postings):
    """The posting lines after the first; the last one without its amount where Beancount finds it, as the importer
    writes a category."""
    simple = all(plain(p) for p in postings) and len({p.units.currency for p in postings}) == 1
    return [f"  {p.account}" if simple and p is postings[-1] else line(p) for p in postings[1:]]


def line(p):
    out = f"  {p.account}  {p.units.number:f} {p.units.currency}"
    if p.cost:
        label = f', "{p.cost.label}"' if p.cost.label else ""
        out += f" {{{p.cost.number:f} {p.cost.currency}, {p.cost.date}{label}}}"
    return out + (f" @ {p.price.number:f} {p.price.currency}" if p.price else "")


def q(s):
    return '"' + " ".join(s.split()).replace("\\", "").replace('"', "'") + '"'


def render(b, accounts):
    """The text of `b` in ledger/Books/ for its own accounts without a statement on its day. A side of it gets another
    id than the whole, so an edit of the whole is never merged into it."""
    e, whole = b.entry, {p.account for p in b.own} <= accounts
    postings = [*b.own, *b.rest] if whole else side(b, accounts)
    out = [" ".join([str(e.date), e.flag, *([q(e.payee)] if e.payee else []), q(e.narration or ""),
                     *(f"#{t}" for t in sorted(e.tags)), *(f"^{x}" for x in sorted(e.links))]),
           f'  id: "{b.id if whole else b.id + SIDE}"', f'  books: "{b.id}"']
    for k, v in e.meta.items():
        if v is not None and k not in ("filename", "lineno", "id", "books") and not k.startswith("__"):
            out.append(f"  {k}: {q(v) if isinstance(v, str) else str(v).upper() if isinstance(v, bool) else v}")
    return "\n".join([*out, line(postings[0]), *text_lines(postings)]) + "\n"


def note(b, bank_text):
    """The owner's text of a payment, without what the bank's row says too."""
    texts = [str(b.entry.meta.get("note") or ""), b.entry.payee or "", b.entry.narration or ""]
    return ", ".join(dict.fromkeys(x for x in texts if x and x.casefold() not in bank_text.casefold()))
