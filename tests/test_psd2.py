"""PSD2 day files: the parser, the ids a statement would give, and the priority of statements."""
import datetime as dt
import json
import shutil
from decimal import Decimal
from pathlib import Path

from beancount import loader

from kingsmint import importer
from kingsmint.banks.common import Statement, Txn
from kingsmint.banks.intl.psd2 import parse_json

ROOT = Path(__file__).parent.parent
EXAMPLES = json.loads((ROOT / "docs/psd2.schema.json").read_text(encoding="utf-8"))["examples"]
IBAN = "SK0000000000000000000001"
ACCOUNT = "Assets:Me:Bank:Current"


def test_parse():
    st = parse_json(EXAMPLES[0])
    assert (st.iban, str(st.start), st.currency, st.closing, st.opening) == (IBAN, "2025-07-02", "EUR", Decimal("960.40"), Decimal("1000.00"))
    assert st.txns[2].vs == "2025042" and st.txns[2].iban == "SK0000000000000000000002"
    assert parse_json(EXAMPLES[1]).txns[0].ref == "RF18 5390 0754 7034"


def test_merchant_category():
    obj = {**EXAMPLES[0], "transactions": [{"amount": "-12.30", "payee": "Example Shop", "mcc": "5411"}]}
    st = parse_json(obj)
    rules = [(dt.date.min, importer.re.compile("mcc:5411"), "Expenses:Food:Groceries", [], "rules.beancount:1")]
    assert importer.match(st.txns[0], {}, rules)[0] == "Expenses:Food:Groceries"
    assert 'mcc: "5411"' in importer.render(st, ACCOUNT, {}, rules, "x.json")


def test_rule_without_diacritics():
    obj = {**EXAMPLES[0], "transactions": [{"amount": "-5.00", "payee": "Nadácia Príklad", "narration": "Dar"}]}
    rules = [(dt.date.min, importer.re.compile("Nadacia Priklad"), "Expenses:Gifts:Charity", [], "rules.beancount:1")]
    assert importer.match(parse_json(obj).txns[0], {}, rules)[0] == "Expenses:Gifts:Charity"
    school = [(dt.date.min, importer.re.compile("^Popl(?!atok za ŠKD)"), "Expenses:Bank:Fees", [], "rules.beancount:1")]
    obj = {**EXAMPLES[0], "transactions": [{"amount": "-5.00", "payee": "Poplatok za ŠKD"}]}
    assert importer.match(parse_json(obj).txns[0], {}, school)[0] == "Expenses:Uncategorized"


def test_same_ids_as_a_statement():
    st = parse_json(EXAMPLES[0])
    pdf = Txn(st.start, Decimal("-12.30"), "EXAMPLE SHOP BRATISLAVA", "other text the PDF parser reads")
    assert importer.txn_id(IBAN, st.txns[1], 1) == importer.txn_id(IBAN, pdf, 1)
    text = importer.render(st, ACCOUNT, {}, [], "x.json")
    assert f'id: "{importer.txn_id(IBAN, pdf, 0)}"' in text and f'id: "{importer.txn_id(IBAN, pdf, 1)}"' in text


def test_import(tmp_path, monkeypatch, capsys):
    shutil.copytree(ROOT / "template", tmp_path, dirs_exist_ok=True)
    main = tmp_path / "main.beancount"
    main.write_text(main.read_text(encoding="utf-8").replace("TITLE", "Test").replace("CURRENCY", "EUR")
                    .replace("LOCALE", "sk_SK").replace("LANGUAGE_CODE", "sk"), encoding="utf-8")
    with (tmp_path / "accounts.beancount").open("a", encoding="utf-8") as f:
        f.write(f'2000-01-01 open {ACCOUNT} EUR\n  iban: "{IBAN}"\n2000-01-01 pad {ACCOUNT} Equity:Opening-Balances\n')
    monkeypatch.setattr(importer, "ROOT", tmp_path)
    monkeypatch.setattr(importer, "LEDGER", main)
    june = {**EXAMPLES[1], "date": "2025-06-30", "balance": "1000.00", "transactions": [{"amount": "5.00"}]}
    for name, obj in [("a.json", EXAMPLES[0]), ("b.json", EXAMPLES[1]), ("c.json", june)]:
        (tmp_path / "inbox" / name).write_text(json.dumps(obj), encoding="utf-8")
    (tmp_path / "inbox" / "other.json").write_text("[]", encoding="utf-8")
    importer.main([])
    out = capsys.readouterr().out
    assert "skip other.json: unknown file" in out and "FAIL" not in out, out
    docs = tmp_path / "documents/Assets/Me/Bank/Current"
    assert sorted(f.name for f in docs.iterdir()) == [f"2025-06-30_2025-06-30.{IBAN}.json", f"2025-07-02_2025-07-02.{IBAN}.json",
                                                       f"2025-07-03_2025-07-03.{IBAN}.json"]
    ledger = tmp_path / "ledger/Assets-Me-Bank-Current"
    assert sorted(f.name for f in ledger.iterdir()) == ["psd2-2025-06.beancount", "psd2-2025-07.beancount"]
    july = (ledger / "psd2-2025-07.beancount").read_text(encoding="utf-8")
    assert july.count("Card payment") == 2 and "2025-07-04 balance Assets:Me:Bank:Current 2460.40 EUR" in july
    _, errors, _ = loader.load_file(str(main))
    assert not errors, errors

    # an edit of a PSD2 transaction, then a statement of June: the statement covers June, its file goes away
    (ledger / "psd2-2025-07.beancount").write_text(july.replace('"Salary"', '"Salary, edited"'), encoding="utf-8")
    (docs / f"2025-06-01_2025-06-30.{IBAN}.pdf").write_bytes(b"a statement")
    importer.main(["--force", str(tmp_path / "documents")])  # a statement that cannot be read covers nothing
    assert sorted(f.name for f in ledger.iterdir()) == ["psd2-2025-06.beancount", "psd2-2025-07.beancount"]
    st = Statement(IBAN, Decimal(995), Decimal(1000), dt.date(2025, 6, 1), dt.date(2025, 6, 30), [Txn(dt.date(2025, 6, 30), Decimal(5))])
    monkeypatch.setattr(importer, "pdf_text", lambda f: "a statement")
    monkeypatch.setattr(importer, "PARSERS", [("a statement", lambda text: st)])
    importer.main(["--force", str(tmp_path / "documents")])
    assert sorted(f.name for f in ledger.iterdir()) == ["2025-06.beancount", "psd2-2025-07.beancount"]
    assert not (tmp_path / ".kingsmint/base/ledger/Assets-Me-Bank-Current/psd2-2025-06.beancount").exists()
    assert "Salary, edited" in (ledger / "psd2-2025-07.beancount").read_text(encoding="utf-8")

    # the same day fetched again replaces the older file
    (tmp_path / "inbox" / "d.json").write_text(json.dumps({**EXAMPLES[1], "balance": "2470.40", "transactions": [
        *EXAMPLES[1]["transactions"], {"amount": "10.00", "narration": "Late booking"}]}), encoding="utf-8")
    importer.main([])
    assert "Late booking" in (ledger / "psd2-2025-07.beancount").read_text(encoding="utf-8")
    assert "Salary, edited" in (ledger / "psd2-2025-07.beancount").read_text(encoding="utf-8")


def test_other_currency_of_the_iban(tmp_path, monkeypatch, capsys):
    """A USD day file of an EUR account's IBAN (a multi-currency account) is refused, not posted in EUR."""
    shutil.copytree(ROOT / "template", tmp_path, dirs_exist_ok=True)
    with (tmp_path / "accounts.beancount").open("a", encoding="utf-8") as f:
        f.write(f'2000-01-01 open {ACCOUNT} EUR\n  iban: "{IBAN}"\n')
    main = tmp_path / "main.beancount"
    main.write_text(main.read_text(encoding="utf-8").replace("TITLE", "Test").replace("CURRENCY", "EUR")
                    .replace("LOCALE", "sk_SK").replace("LANGUAGE_CODE", "sk"), encoding="utf-8")
    monkeypatch.setattr(importer, "ROOT", tmp_path)
    monkeypatch.setattr(importer, "LEDGER", main)
    (tmp_path / "inbox" / "usd.json").write_text(json.dumps({**EXAMPLES[1], "currency": "USD"}), encoding="utf-8")
    importer.main([])
    assert "FAIL usd.json: USD day of Assets:Me:Bank:Current, which is in EUR" in capsys.readouterr().out
    assert not (tmp_path / "documents/Assets/Me/Bank/Current").exists() and not (tmp_path / "ledger/Assets-Me-Bank-Current").exists()


def test_psd2_fee_rule(tmp_path, monkeypatch, capsys):
    """A bank that gives an ATM fee as its own PSD2 transaction: the rule joins it to the withdrawal, as the
    statement shows it, so the id is the statement's; psd2-check shows the difference without the rule."""
    shutil.copytree(ROOT / "template", tmp_path, dirs_exist_ok=True)
    main = tmp_path / "main.beancount"
    main.write_text(main.read_text(encoding="utf-8").replace("TITLE", "Test").replace("CURRENCY", "EUR")
                    .replace("LOCALE", "sk_SK").replace("LANGUAGE_CODE", "sk"), encoding="utf-8")
    with (tmp_path / "accounts.beancount").open("a", encoding="utf-8") as f:
        f.write(f'2000-01-01 open {ACCOUNT} EUR\n  iban: "{IBAN}"\n2000-01-01 pad {ACCOUNT} Equity:Opening-Balances\n')
    monkeypatch.setattr(importer, "ROOT", tmp_path)
    monkeypatch.setattr(importer, "LEDGER", main)
    day = {"format": "kingsmint-psd2", "version": 1, "iban": IBAN, "currency": "EUR", "date": "2025-07-02", "balance": "946.00",
           "aggregator": "enablebanking", "transactions": [{"amount": "-50.00", "payee": "Cash withdrawal", "narration": "ATM Example"},
                                                           {"amount": "-4.00", "narration": "Fee: cash withdrawal"}]}
    (tmp_path / "inbox" / "d.json").write_text(json.dumps(day), encoding="utf-8")
    importer.main([])
    # the statement of the day: one withdrawal of 50 with a fee of 4, as a PDF parser gives it
    withdrawal = Txn(dt.date(2025, 7, 2), Decimal("-50.00"), "Cash withdrawal", "ATM Example", fee=Decimal("-4.00"))
    folder = tmp_path / "ledger/Assets-Me-Bank-Current"
    (folder / "2025-07.beancount").write_text(f'2025-07-02 * "Cash withdrawal" ""\n  id: "{importer.txn_id(IBAN, withdrawal, 0)}"\n', encoding="utf-8")
    (tmp_path / f"documents/Assets/Me/Bank/Current/2025-07-01_2025-07-31.{IBAN}.pdf").write_bytes(b"a statement")
    capsys.readouterr()
    importer.check_psd2()
    out = capsys.readouterr().out
    assert "0 of 2 PSD2 transactions" in out and "joins it with -4.00" in out, out

    with (tmp_path / "rules.beancount").open("a", encoding="utf-8") as f:
        f.write('2000-01-01 custom "psd2-fee" "^SK\\\\d\\\\d0000" "\\\\bFee: cash withdrawal" "\\\\bCash withdrawal"\n')
    importer.check_psd2()
    out = capsys.readouterr().out
    assert "ok   Assets:Me:Bank:Current: 1 of 1 PSD2 transactions" in out, out

    # the statement's balance at the next day: equal, then 50 off (a provider's balance without the right date)
    statement = folder / "2025-07.beancount"
    statement.write_text(statement.read_text(encoding="utf-8") + "\n2025-07-03 balance Assets:Me:Bank:Current 946.00 EUR\n", encoding="utf-8")
    importer.check_psd2()
    assert "the PSD2 day ends" not in capsys.readouterr().out
    statement.write_text(statement.read_text(encoding="utf-8").replace("946.00 EUR", "896.00 EUR"), encoding="utf-8")
    importer.check_psd2()
    assert "WARN Assets:Me:Bank:Current 2025-07-02: the PSD2 day ends at 946.00, the statement at 896.00 (+50.00)" in capsys.readouterr().out



def test_transfer_to_an_own_account_with_psd2_days(tmp_path, monkeypatch, capsys):
    """An own account without statements after `statements_until`, whose transfers a rule books from the other side:
    on its PSD2 days the transfer goes through Assets:Transit, so it is not booked twice."""
    shutil.copytree(ROOT / "template", tmp_path, dirs_exist_ok=True)
    main = tmp_path / "main.beancount"
    main.write_text(main.read_text(encoding="utf-8").replace("TITLE", "Test").replace("CURRENCY", "EUR")
                    .replace("LOCALE", "sk_SK").replace("LANGUAGE_CODE", "sk"), encoding="utf-8")
    savings, saving_iban = "Assets:Me:Bank:Savings", "SK0000000000000000000009"
    with (tmp_path / "accounts.beancount").open("a", encoding="utf-8") as f:
        f.write(f'2000-01-01 open {ACCOUNT} EUR\n  iban: "{IBAN}"\n2000-01-01 pad {ACCOUNT} Equity:Opening-Balances\n'
                f'2000-01-01 open {savings} EUR\n  iban: "{saving_iban}"\n  statements_until: 2020-01-01\n'
                f'2000-01-01 pad {savings} Equity:Opening-Balances\n')
    with (tmp_path / "rules.beancount").open("a", encoding="utf-8") as f:
        f.write(f'2020-01-02 custom "rule" "{saving_iban}" {savings}\n')
    monkeypatch.setattr(importer, "ROOT", tmp_path)
    monkeypatch.setattr(importer, "LEDGER", main)
    out = {"format": "kingsmint-psd2", "version": 1, "iban": IBAN, "currency": "EUR", "date": "2025-07-02", "balance": "900.00",
           "transactions": [{"amount": "-100.00", "payee": "Savings", "iban": saving_iban}]}
    into = {**out, "iban": saving_iban, "balance": "100.00", "transactions": [{"amount": "100.00", "payee": "Me", "iban": IBAN}]}
    other = {**out, "date": "2025-07-03", "balance": "850.00", "transactions": [{"amount": "-50.00", "payee": "Savings", "iban": saving_iban}]}
    for name, obj in [("a.json", out), ("b.json", into), ("c.json", other)]:
        (tmp_path / "inbox" / name).write_text(json.dumps(obj), encoding="utf-8")
    importer.main([])
    july = (tmp_path / "ledger/Assets-Me-Bank-Current/psd2-2025-07.beancount").read_text(encoding="utf-8")
    first, second = july.split("2025-07-03 *")
    assert "Assets:Transit" in first and savings not in first, july  # the savings side has this day: a transfer
    assert savings in second, july  # no PSD2 day of the savings account: the rule books it


def test_expected_payment_matched_on_a_psd2_day_stays_with_the_statement(tmp_path, monkeypatch, capsys):
    """An expected payment takes the transaction of a PSD2 day; the statement of that day later replaces the PSD2
    file with the same transaction id, so the category stays and the entry is not matched again."""
    shutil.copytree(ROOT / "template", tmp_path, dirs_exist_ok=True)
    main = tmp_path / "main.beancount"
    main.write_text(main.read_text(encoding="utf-8").replace("TITLE", "Test").replace("CURRENCY", "EUR")
                    .replace("LOCALE", "sk_SK").replace("LANGUAGE_CODE", "sk"), encoding="utf-8")
    with (tmp_path / "accounts.beancount").open("a", encoding="utf-8") as f:
        f.write(f'2000-01-01 open {ACCOUNT} EUR\n  iban: "{IBAN}"\n2000-01-01 open Expenses:Gifts\n')
    with (tmp_path / "expected.beancount").open("a", encoding="utf-8") as f:
        f.write(f'\n2026-11-03 custom "expected" {ACCOUNT} -12.30 EUR Expenses:Gifts\n  note: "a gift"\n')
    monkeypatch.setattr(importer, "ROOT", tmp_path)
    monkeypatch.setattr(importer, "LEDGER", main)
    day = {"format": "kingsmint-psd2", "version": 1, "iban": IBAN, "currency": "EUR", "date": "2026-11-05",
           "balance": "87.70", "transactions": [{"amount": "-12.30", "payee": "SHOP 185", "narration": "Card payment"}]}
    (tmp_path / "inbox" / "a.json").write_text(json.dumps(day), encoding="utf-8")
    importer.main([])
    tid = importer.txn_id(IBAN, Txn(dt.date(2026, 11, 5), Decimal("-12.30")), 0)
    assert f"ok   expected 2026-11-03 -12.30 EUR {ACCOUNT}: {tid}" in capsys.readouterr().out
    ledger = tmp_path / "ledger/Assets-Me-Bank-Current"
    assert "Expenses:Gifts" in (ledger / "psd2-2026-11.beancount").read_text(encoding="utf-8")
    written = (tmp_path / "expected.beancount").read_text(encoding="utf-8")
    assert f'  matched: "{tid}"' in written

    # the statement of November (Tatra CSV) covers the PSD2 day: the same id, the category from the entry
    (tmp_path / "inbox" / f"{IBAN}.csv").write_text(
        "Dátum spracovania;Suma;Typ;Popis;Informácia pre príjemcu;IBAN\n"
        "01.11.2026;100,00;Kredit;Vklad;Deposit;\n"
        "05.11.2026;12,30;Debet;Platba kartou;123456******7890 TOWN JAN NOVAK 20261101 10:00:00 12.30EUR SHOP 185;\n",
        encoding="utf-8")
    importer.main([])
    out = capsys.readouterr().out
    assert "FAIL" not in out and "expected" not in out, out
    files = sorted(f.name for f in ledger.iterdir())
    assert "psd2-2026-11.beancount" not in files, files
    gift = next(b for f in ledger.iterdir() for b in f.read_text(encoding="utf-8").split("\n\n") if tid in b)
    assert gift.rstrip().endswith("Expenses:Gifts") and 'note: "a gift"' in gift
    assert (tmp_path / "expected.beancount").read_text(encoding="utf-8") == written
    _, errors, _ = loader.load_file(str(main))
    assert not errors, errors


def test_transfer_between_psd2_days_and_in_the_same_run(tmp_path, monkeypatch, capsys):
    """The savings account's day files are Nov 1 and Nov 4: Nov 3 had no booking of its own, so the server wrote no
    file, and a transfer to it from the current account's statement is still between own accounts. Its day files
    come in the same run as the statement, which is imported first."""
    shutil.copytree(ROOT / "template", tmp_path, dirs_exist_ok=True)
    main = tmp_path / "main.beancount"
    main.write_text(main.read_text(encoding="utf-8").replace("TITLE", "Test").replace("CURRENCY", "EUR")
                    .replace("LOCALE", "sk_SK").replace("LANGUAGE_CODE", "sk"), encoding="utf-8")
    savings, saving_iban = "Assets:Me:Bank:Savings", "SK0000000000000000000009"
    with (tmp_path / "accounts.beancount").open("a", encoding="utf-8") as f:
        f.write(f'2000-01-01 open {ACCOUNT} EUR\n  iban: "{IBAN}"\n'
                f'2000-01-01 open {savings} EUR\n  iban: "{saving_iban}"\n  statements_until: 2020-01-01\n')
    with (tmp_path / "rules.beancount").open("a", encoding="utf-8") as f:
        f.write(f'2020-01-02 custom "rule" "{saving_iban}" {savings}\n')
    monkeypatch.setattr(importer, "ROOT", tmp_path)
    monkeypatch.setattr(importer, "LEDGER", main)
    day = {"format": "kingsmint-psd2", "version": 1, "iban": saving_iban, "currency": "EUR"}
    for date, balance, amount in [("2026-11-01", "10.00", "10.00"), ("2026-11-04", "60.00", "50.00")]:
        (tmp_path / "inbox" / f"{date}.json").write_text(json.dumps(
            {**day, "date": date, "balance": balance, "transactions": [{"amount": amount, "payee": "Me"}]}), encoding="utf-8")
    (tmp_path / "inbox" / f"{IBAN}.csv").write_text(
        "Dátum spracovania;Suma;Typ;Popis;Informácia pre príjemcu;IBAN\n"
        "01.11.2026;100,00;Kredit;Vklad;Deposit;\n"
        f"03.11.2026;20,00;Debet;Prevod;Savings;{saving_iban}\n", encoding="utf-8")
    importer.main([])
    text = "".join(f.read_text(encoding="utf-8") for f in (tmp_path / "ledger/Assets-Me-Bank-Current").iterdir())
    transfer = next(b for b in text.split("\n\n") if b.startswith("2026-11-03 *"))
    assert "Assets:Transit" in transfer and savings not in transfer, transfer


def test_psd2_days_stay_until_a_statement_is_written(tmp_path, monkeypatch):
    """An older kingsmint wrote 2025 only of a CSV export of 2025 to Dec 2026 (PDF statements cover 2026): the PSD2 days
    of November 2026, after the last PDF, stay."""
    monkeypatch.setattr(importer, "ROOT", tmp_path)
    docs = tmp_path / "documents/Assets/Me/Bank/Current"
    docs.mkdir(parents=True)
    (docs / f"2025-01-01_2026-12-01.{IBAN}.csv").write_text("x", encoding="utf-8")
    (docs / f"2026-10-01_2026-10-31.{IBAN}.pdf").write_bytes(b"x")
    ledger = tmp_path / "ledger/Assets-Me-Bank-Current"
    ledger.mkdir(parents=True)
    for name, start, after in (("csv-2025", "2025-01-01", "2026-01-01"), ("2026-10", "2026-10-01", "2026-11-01")):
        (ledger / f"{name}.beancount").write_text(f"{start} balance {ACCOUNT} 0 EUR\n{after} balance {ACCOUNT} 0 EUR\n", encoding="utf-8")
    day = {"format": "kingsmint-psd2", "version": 1, "iban": IBAN, "currency": "EUR", "balance": "1.00",
           "transactions": [{"amount": "1.00", "payee": "X"}]}
    for date in ("2025-11-05", "2026-10-05", "2026-11-05"):
        (docs / f"{date}_{date}.{IBAN}.json").write_text(json.dumps({**day, "date": date}), encoding="utf-8")
    importer.write_psd2(ACCOUNT, {}, [])
    assert sorted(f.name for f in ledger.glob("psd2-*")) == ["psd2-2026-11.beancount"]
