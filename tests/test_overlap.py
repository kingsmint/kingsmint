"""Statements of one account that overlap: a year and its months, exports, half months. Synthetic data."""
import datetime as dt
import re
from decimal import Decimal

import pytest
from beancount import loader
from test_books import BANK, IBAN, books, change, csv, files, load, root, run, total  # noqa: F401 (root: a fixture)

from kingsmint import cli, importer, merge
from kingsmint.banks.common import Statement, Txn

D = dt.date
ROWS = [(D(2020, m, d), Decimal(-m * d), f"SHOP{m}-{d}") for m in range(1, 13) for d in (10, 20)]
MONTHS = {f"m{m:02}": (D(2020, m, 1), D(2020 + m // 12, m % 12 + 1, 1) - dt.timedelta(1)) for m in range(1, 13)}
PDFS = {**MONTHS, "year": (D(2020, 1, 1), D(2020, 12, 31)), "half1": (D(2020, 1, 1), D(2020, 1, 15)),
        "half2": (D(2020, 1, 16), D(2020, 1, 31)), "late": (D(2020, 1, 21), D(2020, 1, 31)), "spring": (D(2020, 2, 15), D(2020, 5, 15)),
        "across": (D(2020, 1, 15), D(2020, 2, 14))}
TATRA = "Dátum spracovania;Suma;Typ;Popis;Informácia pre príjemcu;IBAN\n"


def statement(start, end, rows=ROWS):
    opening = 1000 + sum(a for d, a, _ in rows if d < start)
    txns = [Txn(d, a, p) for d, a, p in rows if start <= d <= end]
    return Statement(IBAN, opening, opening + sum(t.amount for t in txns), start, end, txns)


def export(start, end):
    """A VUB export, with balances."""
    st = statement(start, end)
    return csv(st.opening, [(f"{t.date:%Y%m%d}", str(t.amount), t.payee) for t in st.txns])


CSVS = {"csv": export(D(2020, 1, 1), D(2020, 12, 31)), "csv-june": export(D(2020, 1, 1), D(2020, 6, 30)),
        "csv-late": export(D(2020, 4, 1), D(2020, 12, 31)), "csv-autumn": export(D(2020, 4, 1), D(2020, 10, 31)),
        "tatra": TATRA + "".join(f"{d:%d.%m.%Y};{-a};Debet;Platba;{p};\n" for d, a, p in ROWS)}


@pytest.fixture
def give(root, capsys, monkeypatch):  # noqa: F811
    """Puts statements in inbox/ and imports them; the output."""
    parsers = [(f"<{name}>", lambda _, days=days: statement(*days)) for name, days in PDFS.items()]
    monkeypatch.setattr(importer, "pdf_text", lambda f: f.read_text(encoding="utf-8"))
    monkeypatch.setattr(importer, "PARSERS", parsers)

    def put(*names):
        for name in names:
            if name in CSVS:
                (root / "inbox" / f"{IBAN}.csv").write_text(CSVS[name], encoding="utf-8")
            else:
                (root / "inbox" / f"{name}.pdf").write_text(f"<{name}>", encoding="utf-8")
        with merge.writing(root):
            importer.main([])
        return capsys.readouterr().out
    return put


def pad(root):  # noqa: F811
    with (root / "accounts.beancount").open("a", encoding="utf-8") as f:
        f.write(f"2000-01-01 pad {BANK} Equity:Opening-Balances\n")


def ledger(root):  # noqa: F811
    return {f.name: f.read_text(encoding="utf-8") for f in (root / "ledger/Assets-Me-Bank-Current").glob("*.beancount")}


@pytest.mark.parametrize("old", [False, True], ids=["", "old-bookkeeping"])
@pytest.mark.parametrize("batches", [
    [["year"], [*MONTHS]], [[*MONTHS], ["year"]], [["year", *MONTHS]], [["m01", "m02", "m03"], ["year"]], [["m03"], ["csv"]],
    [["csv"], [*MONTHS]], [["m01", "m02", "m03"], ["csv"]], [["csv-june"], ["csv"]], [["csv"], ["csv-june"]], [["spring"], ["m02", "m05"], ["csv"]],
    [["csv-june"], ["csv-autumn"], ["m11", "m12"]], [["half1"], ["half2"], ["csv"]], [["half2"], ["half1", "year"]], [["m06"], ["tatra"]],
    [["csv"], ["year"], ["half1"]], [["across"], ["m01"], ["csv"]], [["csv-late"], ["csv"]], [["csv"], ["csv-late"]]], ids=lambda b: "-then-".join("+".join(x) if len(x) < 4 else f"{x[0]}..{x[-1]}" for x in b))
def test_each_payment_once(root, capsys, give, batches, old):  # noqa: F811
    """In any order, and the import leaves what a reimport writes."""
    if old:
        books(root, f'2019-12-01 * "Opening balance"\n  {BANK}  1000.00 EUR\n  Equity:Opening-Balances\n')
    else:
        pad(root)
    for batch in batches:
        assert "FAIL" not in (out := give(*batch)) and "skip" not in out, out
        assert len([x for x in out.splitlines() if x.startswith("ok   ")]) >= len(batch), out  # each file is named
    assert not [f for f in (root / "inbox").iterdir() if f.name != ".keep"]
    imported = ledger(root)
    txns, errors = load(root)
    assert errors == []
    assert sorted((e.date, e.postings[0].units.number) for e in txns if "SHOP" in f"{e.payee} {e.narration}") == [(d, a) for d, a, _ in ROWS]
    assert cli.gaps(cli.coverage(loader.load_file("main.beancount")[0])[BANK]) == []
    run(root, capsys)
    assert ledger(root) == imported
    with pytest.raises(SystemExit) as done:
        cli.check()
    assert done.value.code == 0


def test_an_edit_stays_when_another_statement_takes_the_day(root, capsys, give):  # noqa: F811
    pad(root)
    give("m01", "m02")
    change(root, "Assets-Me-Bank-Current/2020-01.beancount", '2020-01-10 ! "SHOP1-10"', ("Expenses:Uncategorized", "Expenses:Food"))
    out = give("year")
    e = next(e for e in load(root)[0] if e.payee == "SHOP1-10")
    assert "WARN" not in out and e.postings[1].account == "Expenses:Food" and "2020-12-31" in e.meta["document"]
    assert sorted(ledger(root)) == ["2020-12.beancount"]
    assert [f.name for f in (root / merge.BASE / "ledger/Assets-Me-Bank-Current").iterdir()] == ["2020-12.beancount"]


def test_days_that_no_statement_has_are_missing(root, give):  # noqa: F811
    """Two parts of one month with days between them: not hidden in one file."""
    pad(root)
    give("half1")
    give("late")
    assert sorted(ledger(root)) == ["2020-01-15.beancount", "2020-01.beancount"]
    assert cli.gaps(cli.coverage(loader.load_file("main.beancount")[0])[BANK]) == [(D(2020, 1, 16), D(2020, 1, 20))]


def test_the_last_day_of_an_older_export(root, capsys, give):  # noqa: F811
    """Exported at noon: the newer export has the payment of that afternoon too."""
    pad(root)
    run(root, capsys, csv("100", [("20200105", "-1", "A"), ("20200110", "-2", "B")]))
    out = run(root, capsys, csv("100", [("20200105", "-1", "A"), ("20200110", "-2", "B"), ("20200110", "-3", "C"), ("20200111", "-4", "E")]))
    txns, errors = load(root)
    assert "FAIL" not in out and errors == [] and total([e for e in txns if e.flag != "P"], BANK) == {"EUR": Decimal(-10)}


def test_statements_that_date_a_payment_differently(root, capsys, give, monkeypatch):  # noqa: F811
    """Where one takes over from the other, the payment would be missing: the check fails."""
    pad(root)
    give("spring")
    moved = [(D(2020, 5, 16) if d == D(2020, 5, 20) else d, a, p) for d, a, p in ROWS]
    moved = [(D(2020, 5, 15) if d == D(2020, 5, 16) else d, a, p) for d, a, p in moved]
    st = statement(D(2020, 5, 1), D(2020, 6, 30), moved)
    monkeypatch.setattr(importer, "PARSERS", [("<june>", lambda _: st), *importer.PARSERS])
    (root / "inbox/june.pdf").write_text("<june>", encoding="utf-8")
    give()
    assert any("Balance failed" in e for e in load(root)[1])
    with pytest.raises(SystemExit) as done:
        cli.check()
    assert done.value.code == 1


def test_nothing_is_lost_when_a_statement_cannot_be_read_again(root, give, monkeypatch):  # noqa: F811
    pad(root)
    give("m01", "m02")
    before = ledger(root)
    monkeypatch.setattr(importer, "PARSERS", [p for p in importer.PARSERS if p[0] != "<m01>"])
    out = give("year")
    assert "FAIL year.pdf" in out and (root / "inbox/year.pdf").exists() and ledger(root) == before


def test_old_files_stay_when_a_new_one_cannot_be_written(root, give, monkeypatch):  # noqa: F811
    pad(root)
    give("m01", "m02")
    before = ledger(root)
    monkeypatch.setattr(importer, "render", lambda *_: 1 / 0)
    assert "FAIL ledger/Assets-Me-Bank-Current/2020-12.beancount" in give("year") and ledger(root) == before


def test_a_month_whose_statement_is_gone(root, give):  # noqa: F811
    """It cannot be written again, so a statement with its days waits, and only --force replaces it."""
    pad(root)
    give("m01")
    lose(root)
    before = ledger(root)
    assert re.search(r"skip year.pdf: ledger/Assets-Me-Bank-Current/2020-01.beancount has .*use --force", give("year"))
    assert (root / "inbox/year.pdf").exists() and ledger(root) == before
    (root / "inbox/year.pdf").unlink()
    assert "ok   m02.pdf" in give("m02")
    (root / "inbox/year.pdf").write_text("<year>", encoding="utf-8")
    with merge.writing(root):
        importer.main(["--force"])
    assert sorted(ledger(root)) == ["2020-12.beancount"] and load(root)[1] == []


def lose(root):  # noqa: F811
    """The statements are no longer in documents/."""
    for doc in (root / "documents/Assets/Me/Bank/Current").iterdir():
        doc.unlink()


def test_a_year_whose_statement_is_gone(root, capsys, give):  # noqa: F811
    """A month inside it waits, also with --force: the year has other days. The year imported again writes it."""
    pad(root)
    give("year")
    lose(root)
    before = ledger(root)
    for args in ([], ["--force"]):
        (root / "inbox/m03.pdf").write_text("<m03>", encoding="utf-8")
        importer.main(args)
        assert re.search("skip m03.pdf: .*2020-12.beancount has .*import that statement too", capsys.readouterr().out)
        assert (root / "inbox/m03.pdf").exists() and ledger(root) == before
    # an older kingsmint wrote both: the check does not say to run the reimport, which would lose the year
    month = before["2020-12.beancount"].replace("2020-01-01_2020-12-31", "2020-03-01_2020-03-31")
    (root / "ledger/Assets-Me-Bank-Current/2020-03.beancount").write_text(month, encoding="utf-8")
    with pytest.raises(SystemExit):
        cli.check()
    assert "import that statement again, and do not run" in capsys.readouterr().out
    (root / "ledger/Assets-Me-Bank-Current/2020-03.beancount").unlink()
    assert "skip" not in give("year") and ledger(root) == before and load(root)[1] == []


@pytest.mark.parametrize("why", ["other days", "locked"])
def test_force_replaces_only_what_is_imported(root, capsys, give, monkeypatch, why):  # noqa: F811
    """The new statement has all days of one lost month, and it is refused or cannot be moved: that month stays."""
    pad(root)
    give("m01", "half1" if why == "locked" else "spring")
    lose(root)
    before = ledger(root)
    if why == "locked":
        move = importer.shutil.move
        monkeypatch.setattr(importer.shutil, "move", lambda src, dst: 1 / 0 if src.name == "year.pdf" else move(src, dst))
    (root / "inbox/m11.pdf").write_text("<m11>", encoding="utf-8")  # imported beside it
    name = "year" if why == "locked" else "to-april"
    monkeypatch.setattr(importer, "PARSERS", [("<to-april>", lambda _: statement(D(2020, 1, 1), D(2020, 4, 30))), *importer.PARSERS])
    (root / f"inbox/{name}.pdf").write_text(f"<{name}>", encoding="utf-8")
    importer.main(["--force"])
    assert ("FAIL" if why == "locked" else "skip") + f" {name}.pdf" in capsys.readouterr().out
    after = ledger(root)
    assert after.pop("2020-11.beancount") and after == before and (root / f"inbox/{name}.pdf").exists()


def test_the_rest_of_a_month_whose_statement_is_gone(root, give):  # noqa: F811
    """Other days of the same month do not take the place of its file."""
    pad(root)
    give("half1")
    lose(root)
    before = ledger(root)["2020-01.beancount"]
    assert "ok   half2.pdf -> ledger/Assets-Me-Bank-Current/2020-01-31.beancount" in give("half2")
    assert ledger(root)["2020-01.beancount"] == before


def test_a_statement_that_is_gone_comes_back_beside_an_old_bookkeeping(root, give):  # noqa: F811
    books(root, f'2019-12-01 * "Opening balance"\n  {BANK}  1000.00 EUR\n  Equity:Opening-Balances\n')
    give("m01")
    lose(root)
    assert "nothing was imported" in give("m02") and "ok   m02.pdf" in give("m01")
    assert sorted(ledger(root)) == ["2020-01.beancount", "2020-02.beancount"] and load(root)[1] == []


def test_exports_that_end_on_one_day(root, capsys, give):  # noqa: F811
    """The one with the payment of that afternoon, whichever comes first and whichever begins first."""
    pad(root)
    noon = csv("100", [("20200102", "-10", "A"), ("20200105", "-1", "B"), ("20200110", "-2", "C")])
    evening = csv("90", [("20200105", "-1", "B"), ("20200110", "-2", "C"), ("20200110", "-3", "E")])
    for first, second in ((noon, evening), (evening, noon)):
        lose(root) if ledger(root) else None
        for name in ledger(root):
            (root / "ledger/Assets-Me-Bank-Current" / name).unlink()
        run(root, capsys, first)
        run(root, capsys, second)
        imported = ledger(root)
        txns, errors = load(root)
        assert errors == [] and total([e for e in txns if e.flag != "P"], BANK) == {"EUR": Decimal(-16)}
        run(root, capsys)
        assert ledger(root) == imported


def test_a_chain_of_exports_without_balances(root, capsys, give):  # noqa: F811
    """Only the last one shares days with a statement that has a balance."""
    pad(root)
    give("m12")
    for a, b in ((1, 7), (6, 12)):
        rows = "".join(f"{d:%d.%m.%Y};{-x};Debet;Platba;{p};\n" for d, x, p in ROWS if a <= d.month <= b)
        run(root, capsys, TATRA + rows)
    txns, errors = load(root)
    assert errors == [] and total([e for e in txns if e.flag != "P"], BANK) == {"EUR": sum(a for _, a, _ in ROWS)}
    assert f"2020-01-10 balance {BANK} 1000.00 EUR" in "".join(ledger(root).values())


def test_one_file_that_cannot_be_moved(root, give, monkeypatch):  # noqa: F811
    pad(root)
    move = importer.shutil.move

    def locked(src, dst):
        if src.name == "m02.pdf":
            raise PermissionError("open in another program")
        return move(src, dst)
    monkeypatch.setattr(importer.shutil, "move", locked)
    out = give("m01", "m02", "m03")
    assert "FAIL m02.pdf: PermissionError" in out and sorted(ledger(root)) == ["2020-01.beancount", "2020-03.beancount"]
    monkeypatch.setattr(importer.shutil, "move", move)
    assert "ok   m02.pdf" in give() and load(root)[1] == []


def test_two_files_of_one_name(root, give):  # noqa: F811
    pad(root)
    for folder, name in (("a", "m01"), ("b", "m02")):
        (root / "inbox" / folder).mkdir()
        (root / "inbox" / folder / "statement.pdf").write_text(f"<{name}>", encoding="utf-8")
    assert give().count("ok   statement.pdf -> ") == 2
