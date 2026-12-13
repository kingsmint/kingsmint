"""The tutorial's sample statements (docs/demo/make.py): each imports, and each transfer has both sides."""
import shutil
import sys
from pathlib import Path

import pytest
from beancount import loader
from test_statements import kingsmint

ROOT = Path(__file__).parent.parent
DEMO = ROOT / "docs/demo"
sys.path.insert(0, str(DEMO))
import make  # noqa: E402

ACCOUNTS = f"""
2000-01-01 open Assets:Me:Bank:VUB:Current EUR
  iban: "{make.CURRENT}"
2000-01-01 open Assets:Me:Bank:VUB:Savings EUR
  iban: "{make.SAVINGS}"
2000-01-01 open Assets:Co:Bank:Tatra:Current EUR
  iban: "{make.COMPANY}"
2000-01-01 open Assets:Me:Bank:Vzor:Travel EUR
  iban: "{make.TRAVEL}"
2000-01-01 open Assets:Me:Investments:Lynx:Cash
  ibkr: "U0000001"
2000-01-01 open Assets:Me:Investments:Lynx:Securities "FIFO"
2000-01-01 open Income:Investments:Gains
2000-01-01 open Income:Investments:Interest
2000-01-01 open Expenses:Investments:Fees
""" + "".join(f"2000-01-01 pad {a} Equity:Opening-Balances\n" for a in (
    "Assets:Me:Bank:VUB:Current", "Assets:Me:Bank:VUB:Savings", "Assets:Co:Bank:Tatra:Current", "Assets:Me:Bank:Vzor:Travel"))

# what the agent writes with the add-bank skill, for the made-up bank
PARSER = r'''
"""Banka Vzor."""
import datetime as dt
import re
from decimal import Decimal
from kingsmint.banks.common import Statement, Txn
MARKER = "BANKA VZOR, a.s."
def parse_pdf(text):
    number = lambda label: Decimal(re.search(label + r"\s+(\S+)", text)[1])
    start, end = map(dt.date.fromisoformat, re.search(r"Obdobie\s+(\S+) až (\S+)", text).groups())
    st = Statement(re.search(r"Účet\s+(SK\d+)", text)[1], number("Počiatočný zostatok"), number("Konečný zostatok"), start, end)
    before = st.opening
    for m in re.finditer(r"^(\d{4}-\d\d-\d\d)\s+\S+\s+(.+?)\s{2,}.*?(\S+)$", text, re.M):
        after = Decimal(m[3])
        st.txns.append(Txn(dt.date.fromisoformat(m[1]), after - before, m[2]))
        before = after
    return st
'''


@pytest.fixture
def ledger(tmp_path):
    root = tmp_path / "ledger"
    shutil.copytree(ROOT / "template", root)
    main = root / "main.beancount"
    main.write_text(main.read_text(encoding="utf-8").replace("TITLE", "Test").replace("CURRENCY", "EUR")
                    .replace("LOCALE", "sk_SK").replace("LANGUAGE_CODE", "sk"), encoding="utf-8")
    for f in (DEMO / "vypisy").iterdir():
        shutil.copy(f, root / "inbox")
    with (root / "accounts.beancount").open("a", encoding="utf-8") as f:
        f.write(ACCOUNTS)
    with (root / "rules.beancount").open("a", encoding="utf-8") as f:  # transfers that no IBAN shows, which the agent asks about
        f.write('\n2000-01-01 custom "rule" "Na cestovanie|Investovanie" Assets:Transit\n'
                '2000-01-01 custom "rule" "Úrok" Income:Investments:Interest\n')
    return root


def test_demo_statements(ledger):
    out = kingsmint(ledger, "import").stdout
    assert out.count("ok  ") == 8 and "skip banka-vzor-cestovanie-2026.pdf: unknown bank" in out and "FAIL" not in out, out
    (ledger / "banks").mkdir()
    (ledger / "banks/vzor.py").write_text(PARSER, encoding="utf-8")
    out = kingsmint(ledger, "import").stdout
    assert out.startswith("ok   banka-vzor"), out
    check = kingsmint(ledger, "check")
    assert check.stdout == "", check.stdout + check.stderr
    entries = loader.load_file(str(ledger / "main.beancount"))[0]
    income = sum(p.units.number for e in entries for p in getattr(e, "postings", []) if p.account.startswith("Income:Uncategorized"))
    assert income == -(3 * 4200 + 1500 + 50)  # the clients and the friend; no transfer is an income


def test_household_book_ends_where_the_statements_begin():
    rows = make.household()
    assert sum(r[4] for r in rows if r[1] == "VÚB") == 1850
    assert sum(r[4] for r in rows if r[1] == "Sporenie") == 5200
    assert sum(r[4] for r in rows if r[1] == "Hotovosť") > 0
    assert next(r for r in rows if r[3] == "Oprava bŕzd")[4] < 0
