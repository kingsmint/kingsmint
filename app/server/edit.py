"""Changes of transactions from the app, written where `kingsmint reimport` keeps them.

One transaction: its postings after the statement row, payee and note, changed in place in its file. In ledger/, the
reimport's three-way merge (kingsmint.merge) keeps what the user changed, by the transaction's `id`.
All transactions of a counterparty: a rule at the top of rules.beancount, then `kingsmint reimport`. It moves the
transactions that only the rules categorize; one whose postings were edited by hand keeps them, and `reset` gives it
the rules' postings back.
"""

import base64
import binascii
import datetime as dt
import re
import secrets
import unicodedata
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path

from beancount.core.data import Balance, Close, Commodity, Open, Pad, Price, Transaction
from beancount.parser import parser
from fava.beans.funcs import hash_entry

from dashboard import TYPES, find as find_txn, meanings, tickers, valued
from kingsmint import importer, merge
from kingsmint.roles import roles
from kingsmint.banks.common import Txn
from ledger_settings import write

FEES = "Expenses:Bank:Fees"  # the importer's fee posting stays as it is: it belongs to the statement row
RULE = re.compile(r'^\d{4}-\d{2}-\d{2} custom "rule" ')


class EditError(ValueError):
    pass


def plain(text: str, what: str) -> str:
    text = text.strip()
    if any(c in text for c in '"\\\n'):
        raise EditError(f"{what}: no quotes, backslashes or line breaks")
    return text


def fees(accounts) -> bool:
    """Whether the accounts after the statement row hold a fee beside a category, as the importer writes it; a
    transaction that is only a fee has the fee as its category."""
    return FEES in accounts and any(a != FEES for a in accounts)


def imported_fee(root: Path, e) -> bool:
    """Whether the import wrote a bank fee beside the category: then that posting belongs to the statement row. One
    that a split by hand added is a category, so the import's postings (.kingsmint/base/) tell, not their shape."""
    try:
        base = base_of(root, e)
    except ValueError:
        base = None
    return fees([a for a, _ in merge.parts(base)[2][1:]] if base else [p.account for p in e.postings[1:]])


def fixed(e, fee: bool):
    """The postings that an edit keeps: the statement row, and the import's fee when `fee`."""
    return [e.postings[0], *([next(p for p in e.postings[1:] if p.account == FEES)] if fee else [])]


def rest_of(e, fee: bool) -> Decimal:
    """What the categories share: the statement row's amount without the fee, with the sign the categories get."""
    keep = fixed(e, fee)
    if any(p.units.currency != keep[0].units.currency or p.cost or p.price for p in keep):
        raise EditError("The statement row has another currency or a price: edit this transaction in Fava")
    return -sum((p.units.number for p in keep), Decimal(0))


def editable(e, entries) -> str | None:
    """Why the app does not change `e`, or None. It changes transactions of the statements: an `id`, and the statement
    row first, on an account with an IBAN, and of the old bookkeeping (`books`), written in that shape. Others (cash.beancount, property.beancount, IBKR) are written by hand in
    their own order, where the first posting is not the statement row: Fava changes them."""
    banks = {o.account for o in entries if isinstance(o, Open) and "iban" in o.meta}
    if "id" not in e.meta or not e.postings or e.postings[0].account not in banks and "books" not in e.meta:
        return "Not a transaction of a bank statement: change it in Fava"
    return None


def find(text: str, e, name: str):
    """The chunk (merge.chunks) of `e`: the one with its id. Its line number alone could point to another entry when
    the file changed since Fava loaded it."""
    found = [chunk for chunk in merge.chunks(text, name) if chunk[0] == e.meta["id"]]
    near = [c for c in found if c[3] <= e.meta["lineno"] - 1 < c[4]]  # the same id twice: the one on its line
    if not found:
        raise EditError(f"{name}: the transaction {e.meta['id']} is not there; the file changed")
    return (near or found)[0]


def base_of(root: Path, e) -> str | None:
    """The transaction as kingsmint wrote it at the import (.kingsmint/base/), or None."""
    path = Path(e.meta.get("filename", "")).resolve()
    if "id" not in e.meta or not path.is_relative_to(root.resolve()):
        return None
    name = path.relative_to(root.resolve()).as_posix()
    base = root / merge.BASE / name
    if not base.exists():
        return None
    return next((body for tid, _, body, *_ in merge.chunks(base.read_text(encoding="utf-8"), name)
                 if tid == e.meta["id"]), None)


def bank_text(root: Path, e) -> str:
    """The payee as the bank wrote it, which the rules match: from the import, also when the payee was renamed by hand
    (in Fava, without `bank_payee`)."""
    try:
        base = base_of(root, e)
    except ValueError:
        base = None
    return (merge.bank_text(*merge.parts(base)[:2]) or '""')[1:-1] if base else importer.bank_payee(e)


def save_entry(root: Path, e, entries, postings: list[dict] | None, payee: str | None = None,
               note: str | None = None, flagged: bool | None = None) -> str:
    """Writes the transaction `e` with the categories `postings` ([{account, amount}]: the amount money in positive,
    none on the last, which gets the rest; None keeps them), and the payee and note when given ("" removes the note).
    `flagged`: the owner's mark (flag `!`) set or removed; None keeps it. A new category keeps a mark too: only
    Uncategorized gets `!`, as the import flags it, and loses it when it gets a category.
    Returns what changed, for the version: the transaction as it was named before, and the parts changed."""
    path = Path(e.meta["filename"]).resolve()
    if not path.is_relative_to(root.resolve()) or path.is_relative_to((root / ".kingsmint").resolve()):
        raise EditError(f"{path} is not a file of the ledger")
    if cash_entry(root, e, entries):
        return save_cash(root, e, entries, postings, payee, note, flagged)
    if why := editable(e, entries):
        raise EditError(why)
    fee = imported_fee(root, e)
    lines = None if postings is None else categories(e, entries, postings, fee)
    text = path.read_text(encoding="utf-8")
    name = path.relative_to(root.resolve()).as_posix()
    try:
        _, lead, body, start, end = find(text, e, name)
    except ValueError as err:
        raise EditError(str(err)) from None
    head, meta, old, _ = merge.parts(body)
    if flagged is not None:
        head = dict(head, flag="!" if flagged else "*")
    elif lines is not None and (unc := any(a.endswith("Uncategorized") for a, _ in lines)) != uncategorized(e):
        head = dict(head, flag="!" if unc else "*")
    # the app shows the narration when there is no payee: that text unchanged keeps it so; "" removes the payee
    if payee is not None and (payee := plain(payee, "Payee")) not in ({e.payee or ""} | ({e.narration} if not e.payee else set())):
        head = dict(head, payee=f'"{payee}"') if payee else {k: v for k, v in head.items() if k != "payee"}
        if "bank_payee" not in meta and (bank := bank_text(root, e)) and bank != payee:
            meta["bank_payee"] = f'  bank_payee: "{bank}"\n'  # rules match the bank's text, not the name
    if note is not None:
        if note := plain(note, "Note"):
            meta["note"] = f'  note: "{note}"\n'
        else:
            meta.pop("note", None)
    kept = [next(p for p in old[1:] if p[0] == FEES)] if fee else []
    new = merge.assemble(body, head["date"], head, list(meta.items()), old if lines is None else (old[0], *kept, *lines))
    ls = merge.lines(text)
    out = "".join(ls[:start]) + lead + new + "".join(ls[end:])
    if len(parser.parse_string(out)[1]) > len(parser.parse_string(text)[1]):
        raise EditError(f"The change would break {name}; nothing was written")
    write(path, out)
    parts = [*(["category"] if lines is not None else []), *(["payee"] if payee is not None else []),
             *(["note"] if note is not None else []), *(["flag"] if flagged is not None else [])]
    return f"{e.date} {e.payee or e.narration}", parts


def uncategorized(e) -> bool:
    return any(p.account.endswith("Uncategorized") for p in e.postings)


def categories(e, entries, postings: list[dict], fee: bool) -> list[tuple[str, str]]:
    """The checked categories of `e` as (account, posting line). The categories they replace must be in the statement
    row's currency, without a cost or price, and of one sign: else the change would lose them, so Fava changes it."""
    opened = {o.account: o.date for o in entries if isinstance(o, Open)}
    closed = {c.account: c.date for c in entries if isinstance(c, Close)}
    if not postings:
        raise EditError("At least one category")
    rest, total = rest_of(e, fee), Decimal(0)
    if not rest:
        raise EditError("The transaction has no amount to categorize")
    currency, lines = e.postings[0].units.currency, []
    old = [p for p in e.postings[1:] if p not in fixed(e, fee)]
    if any(p.units.currency != currency or p.cost or p.price for p in old):
        raise EditError("A category has another currency, a cost or a price: change this transaction in Fava")
    if len({p.units.number > 0 for p in old}) > 1:
        raise EditError("Its categories have different signs: change this transaction in Fava")
    for i, p in enumerate(postings):
        account = p.get("account", "")
        if account not in opened or opened[account] > e.date or closed.get(account, dt.date.max) <= e.date:
            raise EditError(f"{account!r} is not open on {e.date}")
        last = i == len(postings) - 1
        if last:
            if p.get("amount") is not None:
                raise EditError("The last category gets the rest: no amount")
            lines.append((account, f"  {account}\n"))
            continue
        try:
            amount = Decimal(str(p.get("amount"))).quantize(Decimal("0.01"))
        except InvalidOperation:
            raise EditError(f"Not an amount: {p.get('amount')!r}") from None
        if amount <= 0:
            raise EditError(f"{account}: the amount is more than 0")
        total += amount
        lines.append((account, f"  {account}  {amount.copy_sign(rest)} {currency}\n"))
    if total >= abs(rest):
        raise EditError(f"The amounts are {total}, the transaction {abs(rest)}: the last category gets nothing")
    return lines


def hand_edited(root: Path, e) -> bool:
    """Whether the categories of `e` differ from what kingsmint wrote at the import (.kingsmint/base/): then reimport
    keeps them, whatever the rules say."""
    try:
        old = base_of(root, e)
        if old is None:
            return False
        path = Path(e.meta["filename"]).resolve()
        mine = find(path.read_text(encoding="utf-8"), e, path.relative_to(root.resolve()).as_posix())[2]
    except ValueError:
        return False
    return merge.parts(mine)[2][1:] != merge.parts(old)[2][1:]


def hash_at(entries, filename: str, lineno: int) -> str | None:
    """The hash of the entry on a line: an edit changes the hash, not the line the entry starts on."""
    return next((hash_entry(x) for x in entries
                 if x.meta.get("filename") == filename and x.meta.get("lineno") == lineno), None)


def hash_of(entries, tid) -> str | None:
    """The hash of the transaction with this id: a reimport moves it to another line."""
    return next((hash_entry(x) for x in entries if tid and x.meta.get("id") == tid), None)


def counterparty(root: Path, e) -> tuple[str, str]:
    """(regex, label) of a rule for the transaction's counterparty: its IBAN, else the bank's payee text."""
    if iban := e.meta.get("iban"):
        return re.escape(str(iban)), str(iban)
    if payee := bank_text(root, e):
        return "^" + re.escape(payee) + r" \|", payee
    raise EditError("The transaction names no counterparty (no IBAN, no payee): change it alone")


def statement_txns(entries, named: dict):
    """(entry, Txn as the importer matched it, the other own accounts) of each imported bank transaction; `named`: the
    bank's payee text of transactions renamed by hand, by id."""
    opens = [o for o in entries if isinstance(o, Open) and "iban" in o.meta]
    iban_of = {o.account: o.meta["iban"] for o in opens}
    own = {o.meta["iban"]: (o.meta.get("statements_until", dt.date.max), (o.currencies or [None])[0]) for o in opens}
    for x in entries:
        if not hasattr(x, "postings") or not x.postings or "id" not in x.meta or x.postings[0].account not in iban_of:
            continue
        bank = x.postings[0]
        # shortcut: the fee by the postings' shape, not the import's: a split by hand with Expenses:Bank:Fees in it
        # gets the wrong amount here; read .kingsmint/base/ for each when that matters for the preview
        fee = sum((p.units.number for p in fixed(x, fees([q.account for q in x.postings[1:]]))[1:]), Decimal(0))
        t = Txn(x.date, bank.units.number + fee, named.get(x.meta["id"], importer.bank_payee(x)), x.narration or "",
                str(x.meta.get("iban", "")),
                vs=str(x.meta.get("vs", "")), ref=str(x.meta.get("ref", "")))
        yield x, t, {k: v for k, v in own.items() if k != iban_of[bank.account]}


def hand_edits(root: Path) -> tuple[set, dict]:
    """The ids of transactions whose postings were edited by hand (reimport keeps them, whatever the rules say), and
    the bank's payee text of those renamed by hand, by id (as `kingsmint rules` reads them)."""
    kept, _ = merge.collect(root)
    edited = {tid for tid, (_, base, _, mine) in kept.items()
              if base and mine != base and merge.parts(mine)[2][1:] != merge.parts(base)[2][1:]}
    named = {tid: (merge.bank_text(*merge.parts(base)[:2]) or '""')[1:-1] for tid, (_, base, _, mine) in kept.items()
             if base and mine != base and merge.parts(mine)[0].get("payee") != merge.parts(base)[0].get("payee")}
    return edited, named


def rule_preview(root: Path, e, entries, account: str) -> dict:
    """What a rule for the counterparty of `e` to `account` would do: the transactions it matches, newest first, each
    with its category now and whether it was edited by hand (then it stays)."""
    if account not in {o.account for o in entries if isinstance(o, Open)}:
        raise EditError(f"No open entry for {account!r}")
    if why := editable(e, entries):
        raise EditError(why)
    regex, label = counterparty(root, e)
    rule = (dt.date(2000, 1, 1), re.compile(regex, re.I), account, [], "new rule")
    try:
        edited, named = hand_edits(root)
    except ValueError as err:
        raise EditError(str(err)) from None
    # a transaction an expected payment matched keeps that payment's category, as a hand edit does; only the entries
    # the import takes (a transfer between own accounts never matches this rule: the rule does not apply to it)
    matched = {x.matched for x in importer.expected_payments(entries)[0] if x.matched}
    rows = []
    for x, t, others in statement_txns(entries, named):
        if importer.match(t, others, [rule], x.postings[0].units.currency)[0] != account:
            continue
        shape = fees([q.account for q in x.postings[1:]])
        now = [p.account for p in x.postings[1:] if p not in fixed(x, shape)]
        rows.append({"date": x.date.isoformat(), "payee": x.payee or x.narration, "amount": float(t.amount),
                     "currency": x.postings[0].units.currency, "accounts": now, "hash": hash_entry(x),
                     "id": x.meta["id"], "edited": x.meta["id"] in edited or x.meta["id"] in matched or "books" in x.meta})
    rows.sort(key=lambda r: r["date"], reverse=True)
    return {"counterparty": label, "regex": regex, "rows": rows,
            # not the transaction itself: the change that offers the rule moves it, also while still being saved
            "moves": sum(1 for r in rows if not r["edited"] and r["accounts"] != [account] and r["id"] != e.meta["id"])}


def insert_above_rules(ls: list[str], block: list[str]) -> None:
    """Puts `block` (lines, as a paragraph) in `ls` above the first rule: at the start of the rule's paragraph, so it
    never comes between a comment and what it explains, whatever the comment says. Without a rule, at the end. A blank
    line keeps it a paragraph of its own."""
    at = next((i for i, line in enumerate(ls) if RULE.match(line)), len(ls))
    while 0 < at < len(ls) and ls[at - 1].strip():
        at -= 1
    if ls and not ls[-1].endswith("\n"):
        ls[-1] += "\n"
    ls[at:at] = ([] if at == 0 or not ls[at - 1].strip() else ["\n"]) + block + ["\n"]


def add_rule(root: Path, e, account: str) -> str:
    """Puts the rule for the counterparty of `e` at the top of rules.beancount, so it wins over the rules there."""
    regex, label = counterparty(root, e)
    path = root / "rules.beancount"
    if not path.exists():
        raise EditError("The ledger has no rules.beancount")
    text = path.read_text(encoding="utf-8")
    ls = merge.lines(text)
    quoted = regex.replace("\\", "\\\\").replace('"', '\\"')
    insert_above_rules(ls, [f"; {label}: from the app, {dt.date.today()}\n",
                            f'2000-01-01 custom "rule" "{quoted}" {account}\n'])
    out = "".join(ls)
    if len(parser.parse_string(out)[1]) > len(parser.parse_string(text)[1]):
        raise EditError("The rule would break rules.beancount; nothing was written")
    write(path, out)
    return f"{label} -> {account}"


RECEIPTS = {".pdf", ".jpg", ".jpeg", ".png", ".heic", ".webp"}
RECEIPT_MAX = 10 * 1024 * 1024  # the page makes a photo smaller; a scan from the phone is far below this


def slug(text: str) -> str:
    """A file name's part from a text: "Stavebniny Ďurčo" -> "stavebniny-durco"."""
    ascii_ = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", ascii_.lower()).strip("-") or "receipt"


def add_cash(root: Path, entries, currency: str, date: str, amount, account: str, payee: str,
             receipt: dict | None = None) -> str:
    """Appends a cash payment to cash.beancount, as its example: `account` gets the amount, Expenses:Cash the
    negative amount. A `receipt` ({name, data}: the file's name and its bytes in base64; the page has them from a
    file, a paste or the iPhone's camera) goes to documents/Expenses/Cash/<date>.<payee>.<ext>, linked with
    `document:`. Returns the version's message."""
    path = root / "cash.beancount"
    day, number, payee, cash = cash_fields(entries, date, amount, account, payee)
    data = target = None
    if receipt:
        suffix = Path(str(receipt.get("name", ""))).suffix.lower()
        if suffix not in RECEIPTS:
            raise EditError(f"A receipt is one of {', '.join(sorted(RECEIPTS))}")
        try:
            data = base64.b64decode(str(receipt.get("data", "")), validate=True)
        except binascii.Error:
            raise EditError("The receipt's data are not base64") from None
        if not data or len(data) > RECEIPT_MAX:
            raise EditError(f"A receipt has 1 byte to {RECEIPT_MAX // 1024 // 1024} MB")
        folder, n = root / "documents" / "Expenses" / "Cash", 1
        target = folder / f"{day}.{slug(payee)}{suffix}"
        while target.exists():
            n += 1
            target = folder / f"{day}.{slug(payee)}-{n}{suffix}"
    cid = f"cash-{secrets.token_hex(4)}"  # save_cash and remove_cash find it by this
    out = appended(path, "\n" + cash_block(day, payee, cid, target and target.name, account, number, currency, cash))
    if target:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    write(path, out)
    return f"Cash: {day} {payee} {number} {currency}"


def cash_fields(entries, date: str, amount, account: str, payee: str):
    """A cash payment's checked fields: (day, amount, payee, the cash account)."""
    cash = roles(entries)["cash"]
    day, number = day_of(date), amount_of(amount)
    if number <= 0:
        raise EditError("The amount is more than 0")
    if not (payee := plain(payee or "", "Payee")):
        raise EditError("Name the payee or what was paid")
    for a in (account, cash):
        if not is_open(entries, a, day):
            raise EditError(f"{a!r} is not open on {day}")
    if not account.startswith("Expenses:") or account == cash:
        raise EditError(f"The category is an expense other than {cash}")
    return day, number, payee, cash


def cash_block(day, payee: str, cid: str, document: str | None, account: str, number, currency: str, cash: str,
               note: str | None = None, flag: str = "*", tags=()) -> str:
    return (f'{day} {flag} "{payee}"' + "".join(f" #{t}" for t in tags) + f'\n  id: "{cid}"\n' + (f'  document: "{document}"\n' if document else "")
            + (f'  note: "{note}"\n' if note else "")
            + f"  {account}  {number} {currency}\n  {cash}  {-number} {currency}\n")


def header_tags(line: str) -> list[str]:
    """The tags on a transaction's header line, in their order (tags_save adds a tag after the others)."""
    return re.findall(r"#([^\s#^]+)", line.rsplit('"', 1)[-1])


def cash_entry(root: Path, e, entries) -> bool:
    """A cash payment in the shape add_cash writes, which the app changes like a bank's transaction: in cash.beancount,
    one text (no payee and narration both), no metadata but its id, receipt and note, a category and the cash
    account in one currency. The older ones without an id too; others there, written by hand in their own shape, are
    Fava's."""
    cash = roles(entries)["cash"]
    if len(e.postings) != 2 or Path(e.meta.get("filename", "")).resolve() != (root / "cash.beancount").resolve():
        return False
    cat, out = e.postings
    # links: Fava's link_documents links a payment and its receipt
    if not (e.payee is None and (not e.links or "document" in e.meta)
            and not {k for k in e.meta if not k.startswith("__")} - {"filename", "lineno", "id", "document", "note"}
            and cat.account.startswith("Expenses:") and cat.account != cash and out.account == cash
            and cat.units.currency == out.units.currency and not (cat.cost or cat.price or out.cost or out.price)
            and cat.units.number == -out.units.number and cat.units.number > 0
            and isinstance(e.meta.get("note", ""), str)  # note: 5 is a number
            and not any(c in e.narration + e.meta.get("note", "") for c in '"\\\n')):
        return False
    try:
        ls = merge.lines((root / "cash.beancount").read_text(encoding="utf-8"))
    except OSError:
        return False
    start = e.meta["lineno"] - 1
    tags = header_tags(ls[start]) if start < len(ls) else []
    if set(tags) != set(e.tags):  # a tag a plugin added is not in the text
        return False
    # its text as cash_block writes it, so a rewrite loses nothing (comments, posting metadata or flags, links)
    want = cash_block(e.date, e.narration, e.meta.get("id", ""), e.meta.get("document"), cat.account, cat.units.number,
                      cat.units.currency, cash, e.meta.get("note"), e.flag, tags)
    if "id" not in e.meta:
        want = want.replace('  id: ""\n', "", 1)
    return "".join(ls[start:start + want.count("\n")]) == want and (len(ls) == start + want.count("\n")
                                                                    or not ls[start + want.count("\n")].startswith(" "))


def cash_chunk(root: Path, e):
    """cash.beancount's text, its lines, and the payment's first row (its header; what is above stays) and end row."""
    path = root / "cash.beancount"
    text = path.read_text(encoding="utf-8")
    try:
        found = [c for c in merge.chunks(text, path.name) if c[3] <= e.meta["lineno"] - 1 < c[4]]
    except ValueError as err:
        raise EditError(str(err)) from None
    if not found or (e.meta.get("id") and found[0][0] != e.meta["id"]):
        raise EditError(f"{path.name}: the payment is not there; the file changed")
    return text, merge.lines(text), e.meta["lineno"] - 1, found[0][4]


def checked_write(path: Path, text: str, out: str):
    if len(parser.parse_string(out)[1]) > len(parser.parse_string(text)[1]):
        raise EditError(f"The change would break {path.name}; nothing was written")
    write(path, out)


def save_cash(root: Path, e, entries, postings: list[dict] | None, payee: str | None, note: str | None,
              flagged: bool | None):
    """save_entry for a cash payment (cash_entry): its category (one), text, note and mark, with an id from now on."""
    cat = e.postings[0]
    account = cat.account
    if postings is not None:
        if len(postings) != 1:
            raise EditError("A cash payment has one category: split it in Fava")
        account = postings[0]["account"]
    _, number, text_, cash = cash_fields(entries, e.date.isoformat(), cat.units.number, account,
                                         e.narration if payee is None else payee)
    new_note = e.meta.get("note") if note is None else (plain(note, "Note") or None)
    flag = e.flag if flagged is None else ("!" if flagged else "*")
    text, ls, start, end = cash_chunk(root, e)
    cid = e.meta.get("id") or f"cash-{secrets.token_hex(4)}"
    block = cash_block(e.date, text_, cid, e.meta.get("document"), account, number, cat.units.currency, cash, new_note, flag,
                       header_tags(ls[start]))
    checked_write(root / "cash.beancount", text, "".join(ls[:start]) + block + "".join(ls[end:]))
    parts = [*(["category"] if postings is not None else []), *(["payee"] if payee is not None else []),
             *(["note"] if note is not None else []), *(["flag"] if flagged is not None else [])]
    return f"{e.date} {e.narration}", parts


def remove_cash(root: Path, entries, currency: str, hash: str | None, id: str | None = None) -> str:
    """Removes the cash payment with the `id`, else with the Fava hash `hash` (cash_entry); its receipt stays in
    documents/. The version's message."""
    e = find_txn(entries, hash, id)
    if id and not hash and sum(x.meta.get("id") == id for x in entries if isinstance(x, Transaction)) > 1:
        raise EditError(f"Two payments have the id {id}: change one in Fava")
    if e is None or not cash_entry(root, e, entries):
        raise EditError("Not a cash payment the app changes: change it in Fava")
    text, ls, start, end = cash_chunk(root, e)
    head = ls[:start]
    if head and not head[-1].strip():
        head = head[:-1]  # the blank line before it: the file keeps one between payments, none at its end
    checked_write(root / "cash.beancount", text, "".join(head) + "".join(ls[end:]))
    return f"Cash removed: {e.date} {e.narration}"


def day_of(date: str) -> dt.date:
    try:
        return dt.date.fromisoformat(date)
    except (TypeError, ValueError):
        raise EditError(f"Not a date: {date!r}") from None


def amount_of(amount) -> Decimal:
    """An amount the page sends, with a comma or a dot, to the cent; 0 or more."""
    try:
        number = Decimal(str(amount).replace(",", ".")).quantize(Decimal("0.01"))
    except InvalidOperation:
        raise EditError(f"Not an amount: {amount!r}") from None
    if not number.is_finite() or number < 0:
        raise EditError("The amount is 0 or more")
    return number


def appended(path: Path, block: str, text: str | None = None) -> str:
    """The text of `path` (or `text`, its new one) with `block` at its end; an error when the block would not parse."""
    if not path.exists():
        raise EditError(f"The ledger has no {path.name}")
    text = path.read_text(encoding="utf-8") if text is None else text
    out = text + ("" if not text or text.endswith("\n") else "\n") + block
    if len(parser.parse_string(out)[1]) > len(parser.parse_string(text)[1]):
        raise EditError(f"The change would break {path.name}; nothing was written")
    return out


def is_open(entries, account: str, day: dt.date) -> bool:
    opened = next((o.date for o in entries if isinstance(o, Open) and o.account == account), None)
    closed = next((c.date for c in entries if isinstance(c, Close) and c.account == account), dt.date.max)
    return opened is not None and opened <= day < closed


ASSET_KINDS = {"property": "Property", "investments": "Investments", "loans": "Loans", "other": None,
               "liabilities": None}  # a debt: Liabilities:<Name>


def ticker_of(ticker: str, currency: str) -> str:
    """A ticker as the page sends it, as a commodity: " vwce.de " -> "VWCE.DE"; not a currency."""
    ticker = (ticker or "").strip().upper()
    if not TICKER.fullmatch(ticker) or ticker in CURRENCIES | {currency}:
        raise EditError(f"Not a ticker: {ticker!r}")
    return ticker


def units_of(units) -> Decimal:
    try:
        count = Decimal(str(units).replace(",", "."))
    except InvalidOperation:
        raise EditError(f"Not a number of units: {units!r}") from None
    if not count.is_finite():
        raise EditError(f"Not a number of units: {units!r}")
    return count


def commodity(entries, ticker: str, day: dt.date) -> str:
    """The `commodity` of a new ticker, with `ticker:` (its symbol at Yahoo Finance: kingsmint rates downloads its
    prices); none when the ledger declares it already."""
    if any(isinstance(e, Commodity) and e.currency == ticker for e in entries):
        return ""
    return f'{day} commodity {ticker}\n  ticker: "{ticker}"\n'


def opened(entries, role: str, day: dt.date, name: str) -> str:
    """The block that opens the account of `role` (roles) when the ledger has none: an investment's gains and fees, as
    the broker import books them."""
    account = roles(entries)[role]
    if any(isinstance(e, Open) and e.account == account for e in entries):
        return ""
    return f'\n{min(day, dt.date(2000, 1, 1))} open {account}  ; {name}\n  km-role: "{role}"\n' + (
        '  need: "income-linked"\n' if role == "investment-fees" else "")

def account_part(name: str) -> str:
    """An account's part from a name: "byt Ružinov" -> "Byt-Ružinov" (Beancount takes letters with accents)."""
    return "-".join(w[0].upper() + w[1:] for w in re.findall(r"[^\W_]+", name))


TICKER = re.compile(r"[A-Z](?:[A-Z0-9'._-]{0,22}[A-Z0-9])?")  # a commodity as Beancount takes it: VWCE, VWCE.DE
# the ECB's currencies: not a ticker, as kingsmint rates writes their rates
CURRENCIES = set("EUR USD JPY BGN CZK DKK GBP HUF PLN RON SEK CHF ISK NOK TRY AUD BRL CAD CNY HKD IDR ILS INR KRW MXN "
                 "MYR NZD PHP SGD THB ZAR".split())


def add_asset(root: Path, entries, currency: str, kind: str, owner: str, name: str, date: str, value=None,
              ticker: str | None = None, units=None) -> str:
    """Opens an asset that no statement shows in property.beancount, from `date`: Assets:<owner>:<Property|Investments|
    Loans>:<Name>, or Assets:<owner>:<Name> for `kind` other, with `liquid: "false"` (the runway leaves it out); or,
    for `kind` liabilities, a debt Liabilities:<Name> (liabilities are not split by owner). `owner`: any name, or none. A `value` is what it was
    worth (or what was owed) on `date`, against Equity:Opening-Balances, as property.beancount's purchase price;
    without one, the bank payments categorized to the account give its value. An investment is a platform: its money
    and the units of tickers (trade); given a `ticker`, it starts with `units` of it worth `value` in all, at cost
    (implicit_prices makes that the price of the day), and the ticker's `commodity` gets `ticker:`, which kingsmint
    rates downloads. Returns the version's message."""
    if kind not in ASSET_KINDS:
        raise EditError(f"A kind is one of {', '.join(ASSET_KINDS)}")
    # any owner's name: in the account as its part, and as `km-owner` when the part differs ("Jana Nová" -> Jana-Nová)
    who = plain(owner or "", "Owner")
    if (part := account_part(who)) in TYPES + ("Transit",):
        raise EditError(f"{who!r} is not an owner's name")
    # the name says the owner where the part is the name, and where a type word follows it or the owner is known
    named = part == who and (kind not in ("other", "liabilities") or part in {m["owner"] for m in meanings(entries).values()})
    owned = f'  km-owner: "{who}"\n' if who and not named and kind != "liabilities" else ""
    owner = part
    title = plain(name or "", "Name")
    if not (part := account_part(title)):
        raise EditError("Name the asset with letters or digits")
    day, equity = day_of(date), roles(entries)["opening"]
    debt = kind == "liabilities"
    account = f"Liabilities:{part}" if debt else ":".join(x for x in ("Assets", owner, ASSET_KINDS[kind], part) if x)
    if any(isinstance(e, Open) and e.account == account for e in entries):
        raise EditError(f"{account} is open already")
    # an investment is a platform (XTB, a fund's account): money and the units of tickers bought there, sold first in
    # first out
    opening = f'\n{day} open {account}' + (' "FIFO"' if kind == "investments" else "") + "\n"
    if ticker := (ticker or "").strip().upper():
        if kind != "investments":
            raise EditError("A ticker is for an investment")
        ticker = ticker_of(ticker, currency)
        count = units_of(units)
        if count <= 0:
            raise EditError("The units are more than 0")
        if value in (None, ""):
            raise EditError("What the units were worth then")
        if not is_open(entries, equity, day):
            raise EditError(f"{equity!r} is not open on {day}")
        block = (f'{opening}{owned}  liquid: "false"\n{commodity(entries, ticker, day)}{day} * "{title}" "Value when acquired"\n'
                 f"  {account}  {count.normalize():f} {ticker} {{{{{amount_of(value)} {currency}}}}}\n  {equity}\n")
        path = root / "property.beancount"
        write(path, appended(path, block))
        return f"Asset: {account}"
    block = opening + owned + ("" if debt else '  liquid: "false"\n')
    if value not in (None, ""):
        number = -amount_of(value) if debt else amount_of(value)
        if not is_open(entries, equity, day):
            raise EditError(f"{equity!r} is not open on {day}")
        block += f'{day} * "{title}" "Value when acquired"\n  {account}  {number} {currency}\n  {equity}\n'
    path = root / "property.beancount"
    write(path, appended(path, block))
    return f"{'Debt' if debt else 'Asset'}: {account}"


def valuation(entries, e) -> dict | None:
    """The new value that the pad's transaction `e` (flag P) makes: {account, date, value} from its `pad` and the
    `balance` the day after, when both are in property.beancount, as revalue writes them; else None."""
    if e.flag != "P" or not e.postings:
        return None
    pad, balance = value_entries(entries, e.postings[0].account, e.date)
    if not (pad and balance) or {Path(x.meta["filename"]).name for x in (pad, balance)} != {"property.beancount"}:
        return None
    # a debt's value as entered: what is owed, in positive
    return {"account": pad.account, "date": e.date.isoformat(), "value": abs(float(balance.amount.number))}


def value_entries(entries, account: str, day: dt.date):
    """The `pad` of `account` on `day` and its `balance` the day after, each or None."""
    after = day + dt.timedelta(days=1)
    return (next((x for x in entries if isinstance(x, Pad) and x.account == account and x.date == day), None),
            next((x for x in entries if isinstance(x, Balance) and x.account == account and x.date == after), None))


def without_value(root: Path, entries, account: str, date: str) -> tuple[list, str]:
    """The entries and the text of property.beancount without the value of `account` on `date` (its `pad` and
    `balance` lines, as revalue writes them)."""
    path = root / "property.beancount"
    pad, balance = value_entries(entries, account, day_of(date))
    if not (pad and balance) or any(Path(x.meta["filename"]).resolve() != path.resolve() for x in (pad, balance)):
        raise EditError(f"{account} has no value on {date} in property.beancount: change it in Fava")
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    for x in sorted((pad, balance), key=lambda x: -x.meta["lineno"]):
        line = lines[x.meta["lineno"] - 1]
        # one line each, as revalue writes them: a line of metadata under it would stay without its entry
        nxt = lines[x.meta["lineno"]] if x.meta["lineno"] < len(lines) else ""
        if not line.startswith(f"{x.date} ") or nxt[:1] in (" ", "\t"):
            raise EditError(f"{account}'s value on {date} was changed by hand: change it in Fava")
        del lines[x.meta["lineno"] - 1]
    return [x for x in entries if x is not pad and x is not balance], "".join(lines)


def unvalue(root: Path, entries, currency: str, account: str, date: str) -> str:
    """Removes the value of `account` on `date` that revalue wrote. Returns the version's message."""
    _, text = without_value(root, entries, account, date)
    write(root / "property.beancount", text)
    return f"Value removed: {account} {date}"


def revalue(root: Path, entries, currency: str, account: str, date: str, value, replace: str | None = None,
            ticker: str | None = None) -> str:
    """The value of an asset that no statement shows (dashboard.valued) at the end of `date`, in property.beancount as
    its example: `pad` on the day, `balance` the day after. The difference goes to Equity:Revaluation, not to income,
    so the savings rate stays. A debt's `value` is what is owed, in positive; what it differs by from the payments goes
    to Expenses:Loans:Interest. The ledger gets the account the difference goes to when it has none. `replace`: the
    date of its value that this one replaces. An investment that holds tickers gets the price of one of them,
    `ticker`, instead: its units stay; a price the app wrote on that day is replaced. Returns the version's message."""
    if account not in valued(entries):
        raise EditError(f"{account!r} is not an asset whose value you enter")
    if held := tickers(entries, account, currency):  # its units stay: a new price of a ticker
        if ticker not in held:
            raise EditError(f"A price of one of {', '.join(held)}")
        day, number = day_of(date), amount_of(value)
        if replace:
            raise EditError(f"Change a price of {ticker} in Fava")
        path = root / "property.beancount"
        text, old = None, [e for e in entries if isinstance(e, Price) and e.currency == ticker and e.date == day
                           and Path(e.meta.get("filename", "")).resolve() == path.resolve()]
        if old:  # the price of that day as the app writes it, one line, with the blank line before it; not a buy's
            lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
            drop = []
            for e in old:
                i = e.meta["lineno"] - 1
                if not lines[i].startswith(f"{day} price {ticker} "):
                    continue  # implicit_prices' price of a buy on that day: its transaction's line
                if i + 1 < len(lines) and lines[i + 1][:1] in (" ", "\t"):
                    raise EditError(f"The price of {ticker} on {day} was changed by hand: change it in Fava")
                drop.append(i)
            for i in sorted(drop, reverse=True):
                del lines[i - (i > 0 and lines[i - 1] == "\n"):i + 1]
            text = "".join(lines)
        write(path, appended(path, f"\n{day} price {ticker}  {number} {currency}\n", text))
        return f"Price: {ticker} {day} {number} {currency}"
    o = next(e for e in entries if isinstance(e, Open) and e.account == account)
    if o.currencies and currency not in o.currencies:
        raise EditError(f"{account} holds {', '.join(o.currencies)}: change its value in Fava")
    path, text = root / "property.beancount", None
    if replace:
        entries, text = without_value(root, entries, account, replace)
    day, number = day_of(date), amount_of(value)
    if not is_open(entries, account, day):
        raise EditError(f"{account!r} is not open on {day}")
    after = day + dt.timedelta(days=1)
    if any(isinstance(e, Balance) and e.account == account and e.date == after for e in entries):
        raise EditError(f"{account} has a value on {day} already")
    debt = account.startswith("Liabilities:")
    role = "interest" if debt else "revaluation"
    other, number = roles(entries)[role], -number if debt else number
    # a pad with nothing to pad is an error of the ledger (Unused Pad entry). The balance on `day`: from the last
    # `balance` before it, as the padding amounts were computed with the replaced value in place; no pad lies between
    last = max((e for e in entries if isinstance(e, Balance) and e.account == account and e.date <= day),
               key=lambda e: e.date, default=None)
    now = (last.amount.number if last else Decimal(0)) + sum(
        (p.units.number for e in entries if isinstance(e, Transaction) and e.flag != "P" and e.date <= day
         and (not last or e.date >= last.date) for p in e.postings
         if p.account == account and p.units.currency == currency), Decimal(0))
    if now == number:
        raise EditError(f"{account} is worth {abs(number)} {currency} on {day} already")
    block = "" if any(isinstance(e, Open) and e.account == other for e in entries) else (
        f"\n{min(day, dt.date(2000, 1, 1))} open {other}  ; a debt's interest and fees\n  km-role: \"{role}\"\n"
        '  need: "essential"\n' if debt else
        f"\n{min(day, dt.date(2000, 1, 1))} open {other}  ; an asset's value above or below what it cost\n"
        f'  km-role: "{role}"\n')
    block += f"\n{day} pad {account} {other}\n{after} balance {account}  {number} {currency}\n"
    write(path, appended(path, block, text))
    return f"Value: {account} {day} {number} {currency}"


def trade(root: Path, entries, currency: str, account: str, date: str, ticker: str, units, total=None, fee=None,
          outside: bool = False, now: bool = False) -> str:
    """A buy (`units` more than 0) or a sale (less than 0) of a ticker on an investment that no statement shows, in
    property.beancount, as the broker import books one: a buy holds the units at the cost `total` and pays `total`
    and the `fee` from the account's money, or from outside the tracked accounts (`outside`: Equity:Opening-Balances);
    a sale gives `total` less the fee to the account's money, takes the units first in first out, and its gain goes to
    Income:Investments:Gains. `now`: `units` is what the account holds now; the units more than it held are bought
    for all its money. Returns the version's message."""
    if account not in valued(entries) or meanings(entries)[account]["kind"] != "investments":
        raise EditError(f"{account!r} is not an investment whose trades you enter")
    o = next(e for e in entries if isinstance(e, Open) and e.account == account)
    if o.currencies:  # an investment the app opened for one ticker before
        raise EditError(f"{account} holds only {', '.join(o.currencies)}: change its trades in Fava")
    day, ticker, count = day_of(date), ticker_of(ticker, currency), units_of(units)
    r = roles(entries)
    if not is_open(entries, account, day):
        raise EditError(f"{account!r} is not open on {day}")
    dated = [(e.date, p) for e in entries if isinstance(e, Transaction) for p in e.postings if p.account == account]
    postings = [p for d, p in dated if d <= day]

    def least(commodity: str) -> Decimal:
        """The least the account holds of `commodity` from `day` on: a trade on a day before others (one copies a
        platform's history in any order) may take only what the later ones leave."""
        held = sum((p.units.number for d, p in dated if d <= day and p.units.currency == commodity), Decimal(0))
        low = held
        for d, p in sorted(((d, p) for d, p in dated if d > day and p.units.currency == commodity), key=lambda x: x[0]):
            held += p.units.number
            low = min(low, held)
        return low

    held = sum((p.units.number for p in postings if p.units.currency == ticker), Decimal(0))
    money = least(currency)
    if now:
        if count < held:
            raise EditError(f"{account} held {held:f} {ticker} on {day}: enter a sale")
        if count == held:
            raise EditError(f"{account} holds {held:f} {ticker} on {day} already")
        if money <= 0:
            raise EditError(f"{account} has no money on {day} that later trades leave: enter a buy")
        count, total, fee, outside = count - held, money, None, False
    if count == 0:
        raise EditError("The units are more or less than 0")
    total, fee = amount_of(total), amount_of(fee) if fee not in (None, "") else Decimal(0)
    if total <= 0:
        raise EditError("What the units cost, or what they sold for, in all")
    if count < 0 and -count > (left := least(ticker)):
        raise EditError(f"{account} holds {left:f} {ticker} on {day} and after it, with its later sales")
    lots = defaultdict(Decimal)  # the units of each lot still held on the day
    for p in postings:
        if p.units.currency == ticker and p.cost:
            lots[p.cost.number, p.cost.date] += p.units.number
    if count < 0 and o.booking is None and sum(n != 0 for n in lots.values()) > 1:  # which units are sold?
        raise EditError(f"{account} has no \"FIFO\" in its open: enter the sale in Fava")
    if count > 0 and not outside and money < total + fee:
        raise EditError(f"{account} has {money} {currency} on {day} that later trades leave: categorize the payments "
                        "to it first, or pay from outside the tracked accounts")
    if outside and not is_open(entries, r["opening"], day):
        raise EditError(f"{r["opening"]!r} is not open on {day}")
    platform = account.split(":")[-1].replace("-", " ")
    units_text = f"{count.normalize():f}"
    block = opened(entries, "investment-fees", day, "an investment's fees") if fee else ""
    if count > 0:
        what = f"Units now {(held + count).normalize():f} {ticker}" if now else f"Buy {units_text} {ticker}"
        block += (f"\n{commodity(entries, ticker, day)}{day} * \"{platform}\" \"{what}\"\n"
                  f"  {account}  {units_text} {ticker} {{{{{total} {currency}}}}}\n"
                  + (f"  {r["investment-fees"]}  {fee} {currency}\n" if fee else "")
                  + (f"  {r["opening"]}\n" if outside else f"  {account}  {-(total + fee)} {currency}\n"))
    else:
        block += opened(entries, "gains", day, "an investment's gains")
        block += (f"\n{day} * \"{platform}\" \"Sell {(-count).normalize():f} {ticker}\"\n"
                  f"  {account}  {units_text} {ticker} {{}} @@ {total} {currency}\n"
                  f"  {account}  {total - fee} {currency}\n"
                  + (f"  {r["investment-fees"]}  {fee} {currency}\n" if fee else "") + f"  {r["gains"]}\n")
    path = root / "property.beancount"
    write(path, appended(path, block))
    return f"{'Sale' if count < 0 else 'Buy'}: {account} {units_text} {ticker}"


def tag_slug(tag: str) -> str:
    """A tag as Beancount takes it (A-Z a-z 0-9 - _ / .): "Záloha plot" -> "zaloha-plot". Another character makes the
    whole transaction drop out of the ledger. A tag Beancount takes stays as written (#Croatia)."""
    if re.fullmatch(r"[A-Za-z0-9_/.-]+", tag := tag.strip().lstrip("#")):
        return tag
    text = unicodedata.normalize("NFKD", tag)
    text = "".join(c for c in text if not unicodedata.combining(c)).lower()
    text = re.sub(r"[^a-z0-9_/.-]+", "-", text).strip("-")
    if not text:
        raise EditError(f"Not a tag: {tag!r}")
    return text


def retag(head: dict, add: str | None, remove: str | None) -> dict:
    """The header with `add` among its tags and `remove` not; links and the other tags stay in their order."""
    words = (head.get("tags_links") or "").split()
    words = [w for w in words if w != f"#{remove}"]
    if add and f"#{add}" not in words:
        words.insert(sum(w.startswith("#") for w in words), f"#{add}")  # after the tags, before the links
    return {k: v for k, v in head.items() if k != "tags_links"} | ({"tags_links": " ".join(words)} if words else {})


def in_ledger(root: Path, e) -> bool:
    """Whether the entry is in a file of the ledger, not in kingsmint's own (.kingsmint/)."""
    path = Path(e.meta.get("filename", "")).resolve()
    return path.is_relative_to(root.resolve()) and not path.is_relative_to((root / ".kingsmint").resolve())


def save_tags(root: Path, txns: list, add: str | None = None, remove: str | None = None) -> list[str]:
    """Adds the tag `add` to the transactions `txns`, or removes `remove`, in their files: in ledger/ (the reimport's
    merge keeps tags per `id`) and in files written by hand (cash.beancount), found there by their line. Writes all or
    nothing per file; returns the files changed, relative to the ledger."""
    if not add and not remove:
        raise EditError("A tag to add or to remove")
    files: dict[Path, list] = {}
    for e in txns:
        if not in_ledger(root, e):
            raise EditError(f"{e.meta.get('filename')} is not a file of the ledger")
        files.setdefault(Path(e.meta["filename"]).resolve(), []).append(e)
    texts = {}
    for path, es in files.items():
        text = path.read_text(encoding="utf-8")
        name = path.relative_to(root.resolve()).as_posix()
        try:
            found = [find(text, e, name) if "id" in e.meta else at_line(text, e, name) for e in es]
        except ValueError as err:
            raise EditError(str(err)) from None
        ls = merge.lines(text)
        for _, lead, body, start, end in sorted(set(found), key=lambda c: -c[3]):  # from the end: rows stay right
            head, meta, postings, _ = merge.parts(body)
            new = merge.assemble(body, head["date"], retag(head, add, remove), list(meta.items()), postings)
            ls[start:end] = [lead + new]
        out = "".join(ls)
        if len(parser.parse_string(out)[1]) > len(parser.parse_string(text)[1]):
            raise EditError(f"The change would break {name}; nothing was written")
        texts[path] = (name, text, out)
    if remove and all(out == text for _, text, out in texts.values()):
        raise EditError(f"#{remove} is not in the transactions' first line (set by a pushtag block?); nothing was written")
    for path, (_, text, out) in texts.items():
        if out != text:
            write(path, out)
    return [name for name, text, out in texts.values() if out != text]


def at_line(text: str, e, name: str):
    """The chunk (merge.chunks) of a transaction without an `id` (written by hand): the one on its line, with its date."""
    row = e.meta["lineno"] - 1
    for chunk in merge.chunks(text, name):
        if chunk[3] <= row < chunk[4] and chunk[2].startswith(e.date.isoformat()):
            return chunk
    raise EditError(f"{name}:{row + 1}: the transaction {e.date} {e.payee or e.narration} is not there; the file changed")


def set_recurring(root: Path, changes: list) -> str:
    """Writes what the overview's recurring payments do with payees, above the rules in rules.beancount (as add_rule
    does: the order does not matter to these lines, but a file with the app's lines on top reads alike), each in place
    of what a line said before. `changes`: [payee, state, period]: `include` with `period` (monthly, quarterly,
    yearly: confirmed), `ignore` (not recurring), or None (the line goes: a suggestion again, if found)."""
    path = root / "rules.beancount"
    if not path.exists():
        raise EditError("The ledger has no rules.beancount")
    if not changes:
        raise EditError("No payee to change")
    text = path.read_text(encoding="utf-8")
    ls = merge.lines(text)
    done = []
    for payee, state, period in changes:
        # the payee as the ledger names it, spaces and quotes too: marks() compares it as it is
        if not isinstance(payee, str) or not payee or "\n" in payee:
            raise EditError(f"Not a payee: {payee!r}")
        quoted = payee.replace("\\", "\\\\").replace('"', '\\"')
        if not ((state in (None, "ignore") and period is None)
                or (state == "include" and period in ("monthly", "quarterly", "yearly"))):
            raise EditError(f"Not a recurring state: {state!r} {period!r}")
        line = re.compile(rf'^\d{{4}}-\d{{2}}-\d{{2}} custom "recurring" "{re.escape(quoted)}" ')
        # the payee's lines, and the blank line the app wrote after each
        ls = [x for i, x in enumerate(ls) if not line.match(x) and not (x == "\n" and i and line.match(ls[i - 1]))]
        while len(ls) > 1 and ls[-1] == "\n" and ls[-2].endswith("\n"):  # the blank line written before one at the end
            ls.pop()
        if state:
            words = " ".join(f'"{w}"' for w in (quoted, state, period) if w)
            insert_above_rules(ls, [f"{dt.date.today()} custom \"recurring\" {words}\n"])
        done.append(f"{payee}: {state or 'undecided'}{f' {period}' if period else ''}")
    out = "".join(ls)
    what = "; ".join(done)
    if out == text:
        return what
    if len(parser.parse_string(out)[1]) > len(parser.parse_string(text)[1]):
        raise EditError("The change would break rules.beancount; nothing was written")
    write(path, out)
    return what
