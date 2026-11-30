"""Expected payments (expected.beancount): recorded before the bank books them, matched at import. Synthetic data."""
import datetime as dt
import shutil
from pathlib import Path

from kingsmint import importer, merge

IBAN = "SK0011112222333344445555"
ACCOUNT = "Assets:Me:Bank:Current"
OUT = Path("ledger/Assets-Me-Bank-Current/csv-2026.beancount")
HEAD = ("Dátum spracovania;Suma;Typ;Popis;Informácia pre príjemcu;IBAN\n"
        "01.11.2026;100,00;Kredit;Vklad;Deposit;\n")


def ledger(tmp_path, monkeypatch, expected, rows):
    """The template with one current account, `expected` in expected.beancount, and a Tatra CSV of `rows`
    (date, amount, merchant) in inbox/."""
    shutil.copytree(Path(__file__).parent.parent / "template", tmp_path, dirs_exist_ok=True)
    with (tmp_path / "accounts.beancount").open("a", encoding="utf-8") as f:
        f.write(f'2000-01-01 open {ACCOUNT} EUR\n  iban: "{IBAN}"\n' + "".join(
            f"2000-01-01 open Expenses:{a}\n" for a in ["Gifts", "Coffee", "Food", "Transport:Fuel"]))
    with (tmp_path / "expected.beancount").open("a", encoding="utf-8") as f:
        f.write("\n" + expected)
    csv = HEAD + "".join(f"{d};{a.replace('.', ',')};Debet;Platba kartou;123456******7890 TOWN JAN NOVAK 20261101 "
                         f"10:00:00 {a}EUR {m};\n" for d, a, m in rows)
    (tmp_path / "inbox" / f"{IBAN}.csv").write_text(csv, encoding="utf-8")
    monkeypatch.setattr(importer, "ROOT", tmp_path)
    monkeypatch.setattr(importer, "LEDGER", tmp_path / "main.beancount")
    monkeypatch.chdir(tmp_path)


def run(tmp_path, capsys, clear=False):
    with merge.writing(tmp_path):
        importer.main(["--force", "documents"] if clear else [], clear=clear)
    return capsys.readouterr().out


def txn(tmp_path, merchant):
    return next(b for b in (tmp_path / OUT).read_text().split("\n\n") if merchant in b)


GIFT = '''2026-11-03 custom "expected" Assets:Me:Bank:Current -12.30 EUR Expenses:Gifts
  text: "SHOP 185"
  note: "a gift for mum"
  tags: "gift family"
; the next entry
'''


def test_one_payment(tmp_path, monkeypatch, capsys):
    ledger(tmp_path, monkeypatch, GIFT, [("05.11.2026", "12.30", "SHOP 185"), ("06.11.2026", "4.00", "BAKERY")])
    out = run(tmp_path, capsys)
    tid = importer.txn_id(IBAN, importer.Txn(dt.date(2026, 11, 5), importer.Decimal("-12.30")), 0)
    assert f"ok   expected 2026-11-03 -12.30 EUR {ACCOUNT}: {tid}" in out and "WARN" not in out
    gift = txn(tmp_path, "SHOP 185")
    assert gift.startswith('2026-11-05 * "SHOP 185"') and gift.splitlines()[0].endswith(" #gift #family")
    assert '  note: "a gift for mum"' in gift and gift.rstrip().endswith("  Expenses:Gifts")
    assert "#gift" not in txn(tmp_path, "BAKERY")
    written = (tmp_path / "expected.beancount").read_text()
    assert written.endswith(GIFT.replace("Expenses:Gifts\n", f'Expenses:Gifts\n  matched: "{tid}"\n', 1))  # the rest byte for byte
    first = (tmp_path / OUT).read_text()
    out = run(tmp_path, capsys, clear=True)  # reimport: the same output, no second match
    assert "expected" not in out and (tmp_path / OUT).read_text() == first
    assert (tmp_path / "expected.beancount").read_text() == written
    importer.show_expected(dt.date(2026, 11, 30))
    assert capsys.readouterr().out == "no expected payments waiting\n"


def test_fuel_preauthorisation(tmp_path, monkeypatch, capsys):
    fuel = '2026-11-10 custom "expected" Assets:Me:Bank:Current -100.00 EUR Expenses:Transport:Fuel\n'
    ledger(tmp_path, monkeypatch, fuel, [("12.11.2026", "43.20", "FUEL STATION"), ("20.11.2026", "5.00", "SHOP")])
    out = run(tmp_path, capsys)  # the statement goes past the window: the booking did not come as expected
    assert "ok   expected" not in out and "WARN expected 2026-11-10 -100.00 EUR" in out and "kingsmint expected" in out
    assert "Expenses:Transport:Fuel" not in txn(tmp_path, "FUEL STATION")
    assert "  matched: " not in (tmp_path / "expected.beancount").read_text()
    importer.show_expected(dt.date(2026, 11, 20))
    shown = capsys.readouterr().out
    assert "2026-11-10 -100.00 EUR Assets:Me:Bank:Current -> Expenses:Transport:Fuel" in shown and "waiting" in shown
    assert "candidate km-" in shown and "-43.20 EUR  FUEL STATION" in shown


COFFEE = '2026-11-{day} custom "expected" Assets:Me:Bank:Current -3.50 EUR Expenses:{cat}\n'


def test_identical_coffees(tmp_path, monkeypatch, capsys):
    ledger(tmp_path, monkeypatch, COFFEE.format(day="04", cat="Coffee") + COFFEE.format(day="05", cat="Coffee"),
           [("05.11.2026", "3.50", "CAFE ONE"), ("06.11.2026", "3.50", "CAFE TWO")])
    out = run(tmp_path, capsys)
    assert out.count("ok   expected") == 2 and "WARN" not in out
    assert "Expenses:Coffee" in txn(tmp_path, "CAFE ONE") and "Expenses:Coffee" in txn(tmp_path, "CAFE TWO")
    assert (tmp_path / "expected.beancount").read_text().count("  matched: ") == 2


def test_different_coffees(tmp_path, monkeypatch, capsys):
    ledger(tmp_path, monkeypatch, COFFEE.format(day="04", cat="Coffee") + COFFEE.format(day="05", cat="Food"),
           [("05.11.2026", "3.50", "CAFE ONE"), ("06.11.2026", "3.50", "CAFE TWO")])
    out = run(tmp_path, capsys)
    assert "ok   expected" not in out and out.count("WARN expected") == 2
    assert "Expenses:Uncategorized" in txn(tmp_path, "CAFE ONE") and "Expenses:Uncategorized" in txn(tmp_path, "CAFE TWO")
    assert "  matched: " not in (tmp_path / "expected.beancount").read_text()


def test_stale(tmp_path, monkeypatch, capsys):
    ledger(tmp_path, monkeypatch, GIFT, [("20.11.2026", "4.00", "BAKERY")])
    out = run(tmp_path, capsys)
    assert "expected" not in out  # no transaction in its window
    before = (tmp_path / "expected.beancount").read_text()
    importer.show_expected(dt.date(2026, 11, 18))
    shown = capsys.readouterr().out
    assert "stale (15 days): maybe a cancelled payment; delete the entry, or match it" in shown
    assert "text: SHOP 185  note: a gift for mum  #gift #family" in shown and "no payment of the account" in shown
    assert (tmp_path / "expected.beancount").read_text() == before


def test_matched_by_hand(tmp_path, monkeypatch, capsys):
    """The owner writes `matched:` after `kingsmint expected`: the reimport takes the entry's category."""
    fuel = '2026-11-10 custom "expected" Assets:Me:Bank:Current -100.00 EUR Expenses:Transport:Fuel\n'
    ledger(tmp_path, monkeypatch, fuel, [("12.11.2026", "43.20", "FUEL STATION")])
    run(tmp_path, capsys)
    tid = importer.txn_id(IBAN, importer.Txn(dt.date(2026, 11, 12), importer.Decimal("-43.20")), 0)
    with (tmp_path / "expected.beancount").open("a", encoding="utf-8") as f:
        f.write(f'  matched: "{tid}"\n')
    out = run(tmp_path, capsys, clear=True)
    assert "WARN" not in out and "Expenses:Transport:Fuel" in txn(tmp_path, "FUEL STATION")
    importer.preview()
    assert "no changes" in capsys.readouterr().out  # `kingsmint rules` knows the entry decides


def test_no_warn_while_the_window_is_open(tmp_path, monkeypatch, capsys):
    """Paid on the 30th, the statement ends on the 30th: the booking may come in the next one, so no WARN yet."""
    late = '2026-11-28 custom "expected" Assets:Me:Bank:Current -9.90 EUR Expenses:Gifts\n'
    ledger(tmp_path, monkeypatch, late, [("29.11.2026", "4.00", "OTHER SHOP")])
    out = run(tmp_path, capsys)
    assert "expected" not in out


def test_matched_line_keeps_the_file(tmp_path, monkeypatch, capsys):
    """CRLF stays CRLF; an entry at the end without a newline; a note over two lines is not split."""
    crlf = ('2026-11-03 custom "expected" Assets:Me:Bank:Current -12.30 EUR Expenses:Gifts\r\n  note: "a\r\nb"\r\n'
            '2026-11-04 custom "expected" Assets:Me:Bank:Current -4.00 EUR Expenses:Food')
    ledger(tmp_path, monkeypatch, "", [("05.11.2026", "12.30", "SHOP 185"), ("06.11.2026", "4.00", "BAKERY")])
    (tmp_path / "expected.beancount").write_bytes(crlf.encode())
    run(tmp_path, capsys)
    written = (tmp_path / "expected.beancount").read_bytes().decode()
    ids = [line.split('"')[1] for line in written.splitlines() if "matched:" in line]
    assert len(ids) == 2
    assert written == ('2026-11-03 custom "expected" Assets:Me:Bank:Current -12.30 EUR Expenses:Gifts\r\n'
                       f'  matched: "{ids[0]}"\r\n  note: "a\r\nb"\r\n'
                       '2026-11-04 custom "expected" Assets:Me:Bank:Current -4.00 EUR Expenses:Food\r\n'
                       f'  matched: "{ids[1]}"\r\n')


def test_not_opened_category_and_text_tie_break(tmp_path, monkeypatch, capsys):
    """A category that is not opened is refused; text decides between two bookings of the same amount."""
    entries = ('2026-11-03 custom "expected" Assets:Me:Bank:Current -9.00 EUR Expenses:Typo\n'
               '2026-11-03 custom "expected" Assets:Me:Bank:Current -5.00 EUR Expenses:Food\n  text: "bakery"\n')
    ledger(tmp_path, monkeypatch, entries, [("04.11.2026", "9.00", "SHOP"), ("04.11.2026", "5.00", "CAFE"), ("05.11.2026", "5.00", "BAKERY")])
    out = run(tmp_path, capsys)
    assert "Expenses:Typo" not in txn(tmp_path, "SHOP") and "Expenses:Food" in txn(tmp_path, "BAKERY")
    assert "Expenses:Food" not in txn(tmp_path, "CAFE") and out.count("ok   expected") == 1


def test_two_candidates_without_text_and_a_double_match(tmp_path, monkeypatch, capsys):
    """One payment, two bookings of its amount, no text: the owner decides. Two entries matched by hand to one id: shown."""
    entry = '2026-11-03 custom "expected" Assets:Me:Bank:Current -5.00 EUR Expenses:Food\n'
    ledger(tmp_path, monkeypatch, entry, [("04.11.2026", "5.00", "CAFE"), ("05.11.2026", "5.00", "BAKERY")])
    out = run(tmp_path, capsys)
    assert "ok   expected" not in out and "WARN expected 2026-11-03 -5.00 EUR" in out
    tid = next(line.split('"')[1] for line in txn(tmp_path, "CAFE").splitlines() if "id:" in line)
    (tmp_path / "expected.beancount").write_text((tmp_path / "expected.beancount").read_text()
                                                 + f'  matched: "{tid}"\n' + entry + f'  matched: "{tid}"\n')
    importer.show_expected(dt.date(2026, 11, 10))
    assert f"{tid} is matched by 2 entries" in capsys.readouterr().out


def test_candidates_are_payments_nearest_amount_first(tmp_path, monkeypatch, capsys):
    """`kingsmint expected` lists payments only (no income), the nearest amount first, at most CANDIDATES."""
    entry = '2026-11-03 custom "expected" Assets:Me:Bank:Current -20.00 EUR Expenses:Food\n'
    rows = [("04.11.2026", f"{a}.00", f"SHOP {a}") for a in range(1, 13)]
    ledger(tmp_path, monkeypatch, entry, rows)
    (tmp_path / "inbox" / f"{IBAN}.csv").write_text(
        (tmp_path / "inbox" / f"{IBAN}.csv").read_text() + "05.11.2026;500,00;Kredit;Prijem;SALARY;\n", encoding="utf-8")
    run(tmp_path, capsys)
    importer.show_expected(dt.date(2026, 11, 10))
    shown = capsys.readouterr().out
    amounts = [line.split()[3] for line in shown.splitlines() if line.strip().startswith("candidate")]
    assert amounts == [f"-{a}.00" for a in (12, 11, 10, 9, 8, 7, 6, 5, 4, 3)]
    assert "and 2 more, further from its amount" in shown and "SALARY" not in shown


def test_rules_preview_skips_a_match_on_a_transfer(tmp_path, monkeypatch, capsys):
    """`matched:` written by hand on a transfer between own accounts: the import keeps Assets:Transit, and
    `kingsmint rules` does not report a change it would not make."""
    entry = '2026-11-03 custom "expected" Assets:Me:Bank:Current -50.00 EUR Expenses:Gifts\n'
    ledger(tmp_path, monkeypatch, entry, [("04.11.2026", "4.00", "SHOP")])
    other = "SK9911112222333344449999"
    with (tmp_path / "accounts.beancount").open("a", encoding="utf-8") as f:
        f.write(f'2000-01-01 open Assets:Me:Bank:Savings EUR\n  iban: "{other}"\n')
    csv = tmp_path / "inbox" / f"{IBAN}.csv"
    csv.write_text(csv.read_text() + f"04.11.2026;-50,00;Debet;Prevod;SAVINGS;{other}\n", encoding="utf-8")
    run(tmp_path, capsys)
    tid = next(line.split('"')[1] for line in txn(tmp_path, "SAVINGS").splitlines() if "id:" in line)
    assert "Assets:Transit" in txn(tmp_path, "SAVINGS")
    with (tmp_path / "expected.beancount").open("a", encoding="utf-8") as f:
        f.write(f'  matched: "{tid}"\n')
    run(tmp_path, capsys, clear=True)
    assert "Assets:Transit" in txn(tmp_path, "SAVINGS")
    importer.preview()
    out = capsys.readouterr().out
    assert "Expenses:Gifts" not in out and "no changes" in out
