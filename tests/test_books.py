"""The owner's old bookkeeping (documents/Books/*.beancount) beside the statements. Synthetic data."""
import datetime as dt
import json
import shutil
import sys
from decimal import Decimal
from pathlib import Path

import pytest
from beancount import loader
from beancount.core import data

from kingsmint import cli, importer, merge
from kingsmint.banks.common import Statement, Txn

sys.path.insert(0, str(Path(__file__).parent.parent / "app" / "server"))

IBAN, SAVINGS = "SK0011112222333344445555", "SK0011112222333344446666"
BANK, CASH, SAVE = "Assets:Me:Bank:Current", "Assets:Me:Cash", "Assets:Me:Bank:Savings"
HEAD = "Dátum zaúčtovania;Suma;Účet partnera;Názov partnera;Doplňujúce informácie;Referencia partnera;Účtovný zostatok\n"

OLD = """2019-12-01 * "Opening balance"
  Assets:Me:Bank:Current  990.00 EUR
  Equity:Opening-Balances
2019-12-05 * "Grocer" "Christmas baking" #family
  Assets:Me:Bank:Current  -40.00 EUR
  Expenses:Food
2019-12-20 * "Cash from the machine"
  Assets:Me:Cash  100.00 EUR
  Assets:Me:Bank:Current
2019-12-28 * "Market"
  Assets:Me:Cash  -30.00 EUR
  Expenses:Food
2020-01-01 balance Assets:Me:Bank:Current  850.00 EUR
2020-01-03 * "Toy shop" "Birthday of a friend" #gift
  Assets:Me:Bank:Current  -25.00 EUR
  Expenses:Gifts
2020-01-10 * "Cash from the machine"
  Assets:Me:Cash  50.00 EUR
  Assets:Me:Bank:Current
2020-01-15 * "Market"
  Assets:Me:Cash  -20.00 EUR
  Expenses:Food
2020-02-01 balance Assets:Me:Cash  100.00 EUR
"""


def csv(opening, rows):
    """A VUB account history: (YYYYMMDD, amount, payee), with the running balance."""
    out, balance = HEAD, Decimal(opening)
    for day, amount, payee in rows:
        balance += Decimal(amount)
        out += f"{day};{amount.replace('.', ',')};;{payee};;NOTPROVIDED;{str(balance).replace('.', ',')}\n"
    return out


# the statement: the same payments as OLD from January, as the bank booked them, and one the old bookkeeping lacks
JANUARY = csv("860.00", [("20200102", "-5.00", "BAKERY"), ("20200105", "-25.00", "TOYS 12 TOWN"), ("20200110", "-50.00", "ATM 7"),
                         ("20200131", "-1.00", "FEE")])
DECEMBER = csv("1000.00", [("20191201", "0.00", "START"), ("20191206", "-40.00", "GROCER 5"), ("20191220", "-100.00", "ATM 7")])


@pytest.fixture
def root(tmp_path, monkeypatch):
    shutil.copytree(Path(__file__).parent.parent / "template", tmp_path, dirs_exist_ok=True)
    main = tmp_path / "main.beancount"
    main.write_text(main.read_text(encoding="utf-8").replace("CURRENCY", "EUR").replace("LOCALE", "sk_SK")
                    .replace("LANGUAGE_CODE", "sk"), encoding="utf-8")
    with (tmp_path / "accounts.beancount").open("a", encoding="utf-8") as f:
        f.write(f'2000-01-01 open {BANK} EUR\n  iban: "{IBAN}"\n2000-01-01 open {SAVE}\n  iban: "{SAVINGS}"\n'
                f"2000-01-01 open {CASH}\n2000-01-01 open Assets:Me:Broker\n"
                "2000-01-01 open Expenses:Food\n2000-01-01 open Expenses:Gifts\n")
    (tmp_path / "documents" / "Books").mkdir()
    monkeypatch.setattr(importer, "ROOT", tmp_path)
    monkeypatch.setattr(importer, "LEDGER", main)
    monkeypatch.chdir(tmp_path)
    return tmp_path


def books(root, text, name="old"):
    (root / "documents" / "Books" / f"{name}.beancount").write_text(text, encoding="utf-8")


def run(root, capsys, statement=None, iban=IBAN):
    """An import of a statement, or a reimport."""
    if statement:
        (root / "inbox" / f"{iban}.csv").write_text(statement, encoding="utf-8")
    with merge.writing(root):
        importer.main([] if statement else ["--force", "documents"], clear=not statement)
    return capsys.readouterr().out


def load(root):
    entries, errors, _ = loader.load_file(str(root / "main.beancount"))
    return [e for e in entries if isinstance(e, data.Transaction)], [e.message for e in errors]


def total(txns, account, before="9999"):
    out = {}
    for e in txns:
        for p in e.postings:
            if p.account == account and str(e.date) < before:
                out[p.units.currency] = out.get(p.units.currency, 0) + p.units.number
    return {c: n for c, n in out.items() if n}


def one(txns, text):
    found = [e for e in txns if text in f"{e.payee} {e.narration}"]
    assert len(found) == 1, (text, found)
    return found[0]


def files(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for d in ("ledger", ".kingsmint/base") for p in (root / d).rglob("*.beancount")}


def test_old_years_and_statements_once(root, capsys):
    books(root, OLD)
    run(root, capsys, JANUARY)
    out = run(root, capsys)
    txns, errors = load(root)
    assert errors == []
    # before the statement: the old bookkeeping; the difference at the cut is booked and said
    assert total(txns, BANK, "2020-01-01") == {"EUR": Decimal(850)} and total(txns, BANK, "2020-01-02") == {"EUR": Decimal(860)}
    assert f"{BANK} on 2020-01-02" in out and "10.00 EUR" in out and "850.00" in out and "860.00" in out
    # from the statement on, each payment once: the bank's row with the owner's category, text and tags
    toys = one(txns, "TOYS 12")
    assert str(toys.date) == "2020-01-05" and toys.postings[1].account == "Expenses:Gifts" and "gift" in toys.tags
    assert "Birthday of a friend" in toys.meta["note"] and not [e for e in txns if e.payee == "Toy shop"]
    # cash has no statement: its whole history, and the transfer from the bank has both sides once
    assert total(txns, CASH) == {"EUR": Decimal(100)} and total(txns, "Assets:Transit") == {}
    assert total(txns, BANK) == {"EUR": Decimal(779)} and total(txns, "Expenses:Food") == {"EUR": Decimal(90)}
    first = files(root)
    run(root, capsys)
    assert files(root) == first
    importer.preview()
    assert "no changes" in capsys.readouterr().out  # no rule takes the old bookkeeping's categories
    with pytest.raises(SystemExit) as ok:
        cli.check()
    assert ok.value.code == 0, capsys.readouterr().out


def test_older_statement_later_takes_over(root, capsys):
    books(root, OLD)
    run(root, capsys, JANUARY)
    run(root, capsys)
    f = root / "ledger/Books/2019.beancount"
    f.write_text(f.read_text(encoding="utf-8").replace('  Expenses:Food', '  note: "mine"\n  Expenses:Gifts', 1)
                 .replace('  note: "mine"\n  Expenses:Gifts', "  Expenses:Gifts", 1), encoding="utf-8")  # the owner's category
    run(root, capsys, DECEMBER)
    for _ in range(2):
        txns, errors = load(root)
        grocer = one(txns, "GROCER 5")
        assert errors == [] and grocer.postings[1].account == "Expenses:Gifts" and "family" in grocer.tags
        assert total(txns, BANK) == {"EUR": Decimal(779)} and total(txns, CASH) == {"EUR": Decimal(100)}
        assert total(txns, "Assets:Transit") == {} and not [e for e in txns if e.payee == "Grocer"]
        run(root, capsys)
    assert not (root / merge.ORPHANS).exists()


def test_booked_after_the_cut(root, capsys):
    """Paid the day before the statement starts, booked by the bank in it: once."""
    books(root, OLD.replace("2020-01-03 *", "2020-01-01 *"))
    out = run(root, capsys, JANUARY)
    txns, errors = load(root)
    assert errors == [] and one(txns, "TOYS").postings[1].account == "Expenses:Gifts"
    assert not [e for e in txns if e.payee == "Toy shop"] and "10.00 EUR" in out


def test_payment_only_the_old_bookkeeping_has_is_said(root, capsys):
    books(root, OLD.replace("2020-01-15 *", '2020-01-12 * "Lost"\n  Assets:Me:Bank:Current  -7.77 EUR\n  Expenses:Food\n2020-01-15 *'))
    out = run(root, capsys, JANUARY)
    assert "WARN" in out and "2020-01-12" in out and "-7.77" in out
    assert not [e for e in load(root)[0] if e.payee == "Lost"]


def test_two_statements_split_and_currencies(root, capsys):
    """A payment from two accounts with statements, and an exchange: each category once, the links empty."""
    books(root, """2020-01-05 * "Feast"
  Assets:Me:Bank:Current  -25.00 EUR
  Assets:Me:Bank:Savings  -30.00 EUR
  Expenses:Food  55.00 EUR
2020-01-10 * "Dollars"
  Assets:Me:Bank:Current  -50.00 EUR
  Assets:Me:Cash  55.00 USD @@ 50.00 EUR
2020-01-12 * "Shares"
  Assets:Me:Broker  2 ACME {20.00 EUR}
  Assets:Me:Bank:Savings  -40.00 EUR
""")
    run(root, capsys, JANUARY)
    run(root, capsys, csv("70.00", [("20200105", "-30.00", "FEAST HALL"), ("20200113", "-40.00", "BROKER")]), SAVINGS)
    run(root, capsys)
    txns, errors = load(root)
    assert errors == [] and total(txns, "Expenses:Food") == {"EUR": Decimal(55)}
    assert total(txns, "Assets:Transit") == {} and total(txns, CASH) == {"USD": Decimal(55)}
    assert total(txns, "Assets:Me:Broker") == {"ACME": Decimal(2)} and total(txns, SAVE) == {}
    assert total(txns, "Equity:Conversions") == {"EUR": Decimal(50), "USD": Decimal(-55)}


@pytest.mark.parametrize("text, why", [
    (OLD.replace("850.00", "851.00"), "Balance failed"),
    (OLD.replace("Expenses:Gifts", "Expenses:Toys"), "Expenses:Toys"),
    (OLD + "2020-01-01 pad Assets:Me:Cash Equity:Opening-Balances\n", "only transactions and balances"),
])
def test_wrong_file_changes_nothing(root, capsys, text, why):
    books(root, OLD)
    run(root, capsys, JANUARY)
    before = files(root)
    books(root, text)
    assert why in (out := run(root, capsys)) and "FAIL documents/Books/old.beancount:" in out and files(root) == before


def test_same_book_twice_and_pad(root, capsys):
    books(root, OLD)
    books(root, OLD, "old-2")
    assert "FAIL" in (out := run(root, capsys)) and "old-2.beancount and documents/Books/old.beancount both" in out and not (root / "ledger/Books").exists()
    (root / "documents/Books/old-2.beancount").unlink()
    with (root / "accounts.beancount").open("a", encoding="utf-8") as f:
        f.write(f"2000-01-01 pad {BANK} Equity:Opening-Balances\n")
    assert "FAIL" in (out := run(root, capsys)) and f"pad {BANK}" in out


def test_rename_and_app_edit(root, capsys):
    import edit
    books(root, OLD)
    run(root, capsys, JANUARY)
    entries = loader.load_file(str(root / "main.beancount"))[0]
    market = next(e for e in entries if getattr(e, "payee", "") is None and e.narration == "Market")
    edit.save_entry(root, market, entries, [{"account": "Expenses:Gifts"}], note="stall")  # cash, no IBAN
    cli.rename(CASH, "Assets:Me:Wallet")
    run(root, capsys)
    txns, errors = load(root)
    assert errors == [] and total(txns, "Assets:Me:Wallet") == {"EUR": Decimal(100)}
    e = next(x for x in txns if x.meta.get("id") == market.meta["id"])
    assert e.postings[1].account == "Expenses:Gifts" and e.meta["note"] == "stall" and not (root / merge.ORPHANS).exists()
    toys = one(txns, "TOYS")
    entries = loader.load_file(str(root / "main.beancount"))[0]
    rows = edit.rule_preview(root, toys, entries, "Expenses:Food")["rows"]
    assert [r["edited"] for r in rows] == [True]  # a rule does not move what the old bookkeeping categorized


def test_gap_between_statements_with_equal_balances_keeps_the_old_years(root, capsys):
    """Statements of 2017 and 2019 end and begin with 0; only the old bookkeeping has 2018."""
    with (root / "accounts.beancount").open("a", encoding="utf-8") as f:
        f.write("2000-01-01 open Income:Salary\n")
    books(root, """2018-03-01 * "Employer"
  Assets:Me:Bank:Current  500.00 EUR
  Income:Salary
2018-03-09 * "Grocer"
  Assets:Me:Bank:Current  -500.00 EUR
  Expenses:Food
""")
    run(root, capsys, csv("10.00", [("20171205", "-10.00", "BAKERY")]))
    run(root, capsys, csv("0.00", [("20190105", "20.00", "REFUND")]))
    out = run(root, capsys)
    txns, errors = load(root)
    assert errors == []
    assert total(txns, "Expenses:Food") == {"EUR": Decimal(500)} and total(txns, "Income:Salary") == {"EUR": Decimal(-500)}, out


def test_note_on_a_transfer_stays_when_the_statement_comes(root, capsys):
    """The person writes a note on a withdrawal of the old bookkeeping; later the bank's statement takes its day."""
    books(root, OLD)
    run(root, capsys, JANUARY)
    f = root / "ledger/Books/2019.beancount"
    head = '2019-12-20 * "Cash from the machine"\n'
    text = f.read_text(encoding="utf-8")
    assert head in text
    f.write_text(text.replace(head, head + '  note: "lent to a friend"\n'), encoding="utf-8")
    run(root, capsys)
    assert [e for e in load(root)[0] if "lent to a friend" in e.meta.get("note", "")]
    out = run(root, capsys, DECEMBER)
    assert [e for e in load(root)[0] if "lent to a friend" in e.meta.get("note", "")], out
    assert not (root / merge.ORPHANS).exists()


def test_newer_old_file_keeps_an_edit_on_its_payment(root, capsys):
    """The newer file has one more payment of the same amount and day, before the edited one."""
    books(root, OLD)
    run(root, capsys, JANUARY)
    f = root / "ledger/Books/2019.beancount"
    text = f.read_text(encoding="utf-8")
    start = text.index('2019-12-28 * "Market"')
    f.write_text(text[:start] + text[start:].replace("Expenses:Food", "Expenses:Gifts", 1), encoding="utf-8")
    run(root, capsys)
    market = lambda: next(e for e in load(root)[0] if e.narration == "Market" and str(e.date) == "2019-12-28")
    assert market().postings[1].account == "Expenses:Gifts"
    books(root, OLD.replace('2019-12-28 * "Market"', '2019-12-28 * "Cinema"\n  Assets:Me:Cash  -30.00 EUR\n  Expenses:Food\n'
                            '2019-12-28 * "Market"').replace(
                                "2020-02-01 balance Assets:Me:Cash  100.00", "2020-02-01 balance Assets:Me:Cash  70.00"))
    out = run(root, capsys)
    assert "FAIL" not in out
    assert (market().postings[1].account, one(load(root)[0], "Cinema").postings[1].account) == ("Expenses:Gifts", "Expenses:Food"), out


def test_deleting_the_only_source_takes_it_back(root, capsys):
    """Old bookkeeping without any statement yet: the converted file is deleted, the original .xlsx stays."""
    books(root, OLD)
    (root / "documents/Books/2026-01-01.old.xlsx").write_bytes(b"the original")
    cli.reimport()
    assert total(load(root)[0], CASH) == {"EUR": Decimal(100)}
    (root / "documents/Books/old.beancount").unlink()
    cli.reimport()
    out = capsys.readouterr().out
    assert total(load(root)[0], CASH) == {} and not list((root / "ledger/Books").glob("*")), out


def test_day_files_give_the_category_to_the_payment_of_its_day(root, capsys):
    """Two payments of one amount, three days apart; the old bookkeeping has the second, on its exact day."""
    books(root, '2020-01-05 * "Toy shop" "Birthday of a friend" #gift\n  Assets:Me:Bank:Current  -25.00 EUR\n  Expenses:Gifts\n')
    for day, balance, payee in (("2020-01-03", "75.00", "PHARMACY 3"), ("2020-01-05", "50.00", "TOYS 12 TOWN")):
        (root / "inbox" / f"{day}.json").write_text(json.dumps({
            "format": "kingsmint-psd2", "version": 1, "iban": IBAN, "date": day, "currency": "EUR", "balance": balance,
            "transactions": [{"amount": "-25.00", "payee": payee}]}), encoding="utf-8")
    importer.main([])
    out = capsys.readouterr().out
    run(root, capsys)
    txns, errors = load(root)
    assert errors == [], out
    got = {e.payee: e.postings[1].account for e in txns if e.postings[0].account == BANK and e.postings[0].units.number == -25}
    assert got == {"PHARMACY 3": "Expenses:Uncategorized", "TOYS 12 TOWN": "Expenses:Gifts"}, out


def day_file(root, capsys, day, balance, amount, payee):
    """A day of a connected bank, imported."""
    (root / "inbox" / f"{day}.json").write_text(json.dumps({
        "format": "kingsmint-psd2", "version": 1, "iban": IBAN, "date": day, "currency": "EUR", "balance": balance,
        "transactions": [{"amount": amount, "payee": payee}]}), encoding="utf-8")
    with merge.writing(root):
        importer.main([])
    return capsys.readouterr().out


def change(root, file, start, *changes):
    """The person's edit by hand of the transaction that starts with `start`."""
    f = root / "ledger" / file
    before, rest = f.read_text(encoding="utf-8").split(start)
    entry, *after = (start + rest).split("\n\n")
    for old, new in changes:
        assert old in entry
        entry = entry.replace(old, new, 1)
    f.write_text(before + "\n\n".join([entry, *after]), encoding="utf-8")


def test_next_day_file_keeps_the_category_and_tags_of_the_person(root, capsys):
    """The person takes the old tag off a payment and gives it the category that a rule has too; the next day comes."""
    with (root / "rules.beancount").open("a", encoding="utf-8") as f:
        f.write('\n2000-01-01 custom "rule" "TOYS" Expenses:Food\n')
    books(root, '2020-01-05 * "Toy shop" "Birthday of a friend" #gift\n  Assets:Me:Bank:Current  -25.00 EUR\n  Expenses:Gifts\n')
    day_file(root, capsys, "2020-01-05", "75.00", "-25.00", "TOYS 12 TOWN")
    look = lambda: (lambda e: (e.postings[1].account, sorted(e.tags)))(one(load(root)[0], "TOYS"))
    assert look() == ("Expenses:Gifts", ["gift"])
    change(root, "Assets-Me-Bank-Current/psd2-2020-01.beancount", '2020-01-05 * "TOYS', (" #gift", ""), ("Expenses:Gifts", "Expenses:Food"))
    run(root, capsys)
    assert look() == ("Expenses:Food", [])  # a reimport keeps it
    out = day_file(root, capsys, "2020-01-06", "70.00", "-5.00", "BAKERY")
    assert look() == ("Expenses:Food", []), out


def test_import_after_the_source_is_deleted_books_nothing_twice(root, capsys):
    """The source is deleted, and the next command is an import of a statement, not a reimport."""
    books(root, OLD)
    run(root, capsys, JANUARY)
    (root / "documents/Books/old.beancount").unlink()
    out = run(root, capsys, DECEMBER)
    grocer = [e.payee for e in load(root)[0] if e.postings[0].account == BANK and e.postings[0].units.number == -40]
    assert grocer == ["GROCER 5"], out


def test_note_on_one_side_of_a_transfer_stays_when_its_statement_comes(root, capsys):
    """One account has its statement, the person writes a note on the other side, then the other statement comes."""
    books(root, '2020-01-05 * "To savings"\n  Assets:Me:Bank:Current  -25.00 EUR\n  Assets:Me:Bank:Savings\n')
    run(root, capsys, JANUARY)
    change(root, "Books/2020.beancount", '2020-01-05 * "To savings"', ('"To savings"\n', '"To savings"\n  note: "for the roof"\n'))
    run(root, capsys)
    noted = lambda: [e for e in load(root)[0] if "for the roof" in e.meta.get("note", "")]
    assert noted()
    out = run(root, capsys, csv("0.00", [("20200105", "25.00", "INCOMING")]), SAVINGS)
    assert total(load(root)[0], SAVE) == {"EUR": Decimal(25)}
    assert noted(), out


def test_newer_old_file_with_a_corrected_text_keeps_the_edit(root, capsys):
    """The newer file only corrects the text of a payment whose category the person changed in the ledger."""
    books(root, OLD)
    run(root, capsys, JANUARY)
    change(root, "Books/2019.beancount", '2019-12-28 * "Market"', ("Expenses:Food", "Expenses:Gifts"))
    run(root, capsys)
    books(root, OLD.replace('2019-12-28 * "Market"', '2019-12-28 * "Farmers market"'))
    out = run(root, capsys)
    assert one(load(root)[0], "Farmers market").postings[1].account == "Expenses:Gifts", out


def test_gap_before_day_files_with_equal_balances_keeps_the_old_years(root, capsys):
    """A statement of 2017 ends with 0, the connected bank's first day in 2019 begins with 0; the old file has 2018."""
    books(root, """2018-03-01 * "Refund"
  Assets:Me:Bank:Current  500.00 EUR
  Expenses:Gifts
2018-03-09 * "Grocer"
  Assets:Me:Bank:Current  -500.00 EUR
  Expenses:Food
""")
    run(root, capsys, csv("10.00", [("20171205", "-10.00", "BAKERY")]))
    out = day_file(root, capsys, "2019-01-05", "20.00", "20.00", "SALARY")
    assert total(load(root)[0], "Expenses:Food") == {"EUR": Decimal(500)}, out


def test_same_amount_and_category_but_other_texts(root, capsys):
    """Two coffees of one day: the category is sure, whose text is whose is not."""
    books(root, "".join(f'2020-01-05 * "{x}"\n  Assets:Me:Bank:Current  -3.50 EUR\n  Expenses:Food\n' for x in ("With Eva", "With Adam")))
    out = run(root, capsys, csv("100.00", [("20200105", "-3.50", "CAFE ONE"), ("20200106", "-3.50", "CAFE TWO")]))
    txns = load(root)[0]
    assert [(one(txns, x).postings[1].account, one(txns, x).meta.get("note")) for x in ("CAFE ONE", "CAFE TWO")] == [("Expenses:Food", None)] * 2
    assert "2 of these gave only the category" in out


def pdfs(root, monkeypatch, **statements):
    """PDFs in inbox/ by name: (first day, last day, opening, [(day, amount, payee, fee)]) of January 2020."""
    def parsed(first, last, opening, rows):
        txns = [Txn(dt.date(2020, 1, d), Decimal(a), p, fee=Decimal(f)) for d, a, p, f in rows]
        closing = Decimal(opening) + sum(t.amount + t.fee for t in txns)
        return Statement(IBAN, Decimal(opening), closing, dt.date(2020, 1, first), dt.date(2020, 1, last), txns)
    monkeypatch.setattr(importer, "pdf_text", lambda p: p.read_text(encoding="utf-8"))
    monkeypatch.setattr(importer, "PARSERS", [(k, lambda _, v=v: parsed(*v)) for k, v in statements.items()])
    for name in statements:
        (root / "inbox" / f"{name}.pdf").write_text(name, encoding="utf-8")


HALVES = {"first": (1, 15, "100", [(5, "-25.00", "TOYS", "0")]), "second": (16, 31, "75", [(20, "-10.00", "SHOP", "0")])}
TOY = '2020-01-05 * "Toy shop"\n  Assets:Me:Bank:Current  -25.00 EUR\n  Expenses:Gifts\n'


def test_two_statements_of_one_month(root, capsys, monkeypatch):
    """The second waits in the inbox, as without an old bookkeeping; a CSV of the PDFs' year too."""
    books(root, TOY)
    pdfs(root, monkeypatch, **HALVES)
    out = run(root, capsys, JANUARY)
    assert "skip second.pdf" in out and (root / "inbox/second.pdf").exists() and (root / "inbox" / f"{IBAN}.csv").exists()
    assert one(load(root)[0], "TOYS").postings[1].account == "Expenses:Gifts"
    # both in documents/ already: said, and no difference entry makes the balance fit
    (root / "inbox/second.pdf").rename(root / "documents/Assets/Me/Bank/Current" / f"2020-01-16_2020-01-31.{IBAN}.pdf")
    out = run(root, capsys)
    assert "FAIL 2020-01-16" in out and one(load(root)[0], "TOYS") and "is booked to" not in out
    with pytest.raises(SystemExit) as failed:
        cli.check()
    assert failed.value.code == 1


def test_uncategorized_beside_a_transfer(root, capsys):
    books(root, """2020-01-05 * "Withdrawal with a fee"
  Assets:Me:Cash  24.00 EUR
  Assets:Me:Bank:Current  -25.00 EUR
  Expenses:Uncategorized  1.00 EUR
2020-01-10 * "The bank first"
  Assets:Me:Bank:Current  -50.00 EUR
  Assets:Me:Cash  48.00 EUR
  Expenses:Uncategorized  2.00 EUR
""")
    run(root, capsys, JANUARY)
    txns, errors = load(root)
    assert errors == [] and total(txns, "Assets:Transit") == {} and total(txns, CASH) == {"EUR": Decimal(72)}
    atm = one(txns, "ATM 7")
    assert atm.flag == "!" and total([atm, one(txns, "TOYS"), *[e for e in txns if e.narration == "Withdrawal with a fee"]],
                                     "Expenses:Uncategorized") == {"EUR": Decimal(3)}


def test_one_opening_of_several_accounts(root, capsys):
    books(root, '2020-01-03 * "Opening"\n  Assets:Me:Bank:Current  855.00 EUR\n  Assets:Me:Cash  50.00 EUR\n'
                "  Equity:Opening-Balances  -905.00 EUR\n")
    out = run(root, capsys, JANUARY)
    txns, errors = load(root)
    assert errors == [] and total(txns, "Assets:Transit") == {} and total(txns, CASH) == {"EUR": Decimal(50)}
    assert "are not in its statements" not in out


def test_rules_decide_what_the_old_bookkeeping_left_open(root, capsys):
    """Both previews say what the reimport then does."""
    import edit
    books(root, '2020-01-05 ! "Toy shop"\n  Assets:Me:Bank:Current  -25.00 EUR\n  Expenses:Uncategorized\n')
    run(root, capsys, JANUARY)
    entries = loader.load_file(str(root / "main.beancount"))[0]
    rows = edit.rule_preview(root, one(load(root)[0], "TOYS"), entries, "Expenses:Gifts")["rows"]
    assert [r["edited"] for r in rows] == [False]
    with (root / "rules.beancount").open("a", encoding="utf-8") as f:
        f.write('\n2000-01-01 custom "rule" "TOYS" Expenses:Gifts\n')
    importer.preview()
    assert "1 transactions would change" in capsys.readouterr().out
    run(root, capsys)
    assert one(load(root)[0], "TOYS").postings[1].account == "Expenses:Gifts"


def test_metadata_of_each_type(root, capsys):
    books(root, OLD.replace('2019-12-28 * "Market"\n', '2019-12-28 * "Market"\n  memo:\n  stall: "5 \\"B\\""\n  receipt: TRUE\n'
                                                       "  weight: 1.5\n  paid: 2019-12-29\n"))
    run(root, capsys, JANUARY)
    txns, errors = load(root)
    e = next(e for e in txns if e.meta.get("stall"))
    assert errors == [] and total(txns, CASH) == {"EUR": Decimal(100)} and "memo" not in e.meta
    assert (e.meta["stall"], e.meta["receipt"], e.meta["weight"], e.meta["paid"]) == ("5 'B'", True, Decimal("1.5"), dt.date(2019, 12, 29))


def test_edit_of_one_of_two_equal_payments_is_not_guessed(root, capsys):
    books(root, "".join(f'2019-12-05 * "{x}"\n  Assets:Me:Bank:Current  -40.00 EUR\n  Expenses:Food\n' for x in ("Alpha", "Beta")))
    run(root, capsys, JANUARY)
    change(root, "Books/2019.beancount", '2019-12-05 * "Beta"', ('"Beta"\n', '"Beta"\n  note: "of Beta"\n'))
    out = run(root, capsys, csv("1000.00", [("20191205", "-40.00", "BETA SHOP"), ("20191205", "-40.00", "ALPHA SHOP")]))
    assert not [e for e in load(root)[0] if e.meta.get("note")]
    assert "WARN 1 edited entries" in out and "of Beta" in (root / merge.ORPHANS).read_text(encoding="utf-8")


def test_old_category_replaces_a_rule_with_splits(root, capsys, monkeypatch):
    with (root / "rules.beancount").open("a", encoding="utf-8") as f:
        f.write('\n2000-01-01 custom "rule" "TOYS" Expenses:Food Expenses:Cash 0.5\n')
    books(root, TOY)
    pdfs(root, monkeypatch, month=(1, 31, "100", [(5, "-24.00", "TOYS", "-1.00")]))
    run(root, capsys)
    with merge.writing(root):
        importer.main([])
    toys = one(load(root)[0], "TOYS")
    assert [(p.account, p.units.number) for p in toys.postings[1:]] == [("Expenses:Bank:Fees", 1), ("Expenses:Gifts", 24)]


def test_a_month_whose_statement_is_gone_stays(root, capsys):
    """An import beside an old bookkeeping ends with a reimport, which cannot write that month again."""
    books(root, OLD)
    run(root, capsys, JANUARY)
    (doc,) = (root / "documents/Assets/Me/Bank/Current").iterdir()
    doc.rename(root / "kept.csv")
    before, march = files(root), csv("779.00", [("20210305", "-7.00", "SHOP")])
    out = run(root, capsys, march)
    assert f"FAIL ledger/Assets-Me-Bank-Current/csv-2020.beancount: its statement {doc.name} is not in documents/" in out
    assert files(root) == before and (root / "inbox" / f"{IBAN}.csv").exists()
    (root / "kept.csv").rename(doc)
    assert "FAIL" not in run(root, capsys, march) and one(load(root)[0], "TOYS") and one(load(root)[0], "SHOP")
