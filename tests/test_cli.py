import datetime as dt
import shutil
from pathlib import Path

import pytest

from kingsmint import cli


def test_doctor_fails_outside_a_ledger(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit) as e:
        cli.doctor()
    assert e.value.code == 1
    assert "FAIL ledger files: missing main.beancount" in capsys.readouterr().out


def test_doctor_finds_unfilled_template(tmp_path, monkeypatch, capsys):
    shutil.copytree(Path(__file__).parent.parent / "template", tmp_path, dirs_exist_ok=True)
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit):
        cli.doctor()
    out = capsys.readouterr().out
    assert "FAIL setup: TITLE, CURRENCY, LOCALE, LANGUAGE_CODE not replaced" in out
    assert "ok   ledger\n" in out  # the core accounts load without errors


def test_gaps():
    d = dt.date
    spans = [(d(2025, 1, 1), d(2025, 1, 31)), (d(2025, 2, 1), d(2025, 2, 28)), (d(2025, 4, 1), d(2025, 4, 30)),
             (d(2026, 1, 1), d(2026, 1, 1))]  # the last is an IBKR report: one date, no gap to it
    assert cli.gaps(spans) == [(d(2025, 3, 1), d(2025, 3, 31))]


def test_coverage_joins_spans_whose_balances_meet(tmp_path):
    """A bank's day files skip days without bookings: a statement that ends with the balance the next day file
    starts with leaves no gap; a balance that moved meanwhile does."""
    from decimal import Decimal

    from beancount.core import amount, data

    def bal(name, day, n):
        return data.Balance({"filename": str(tmp_path / "ledger" / "A" / name), "lineno": 1}, day, "Assets:A",
                            amount.Amount(Decimal(n), "EUR"), None, None)
    d = dt.date
    entries = [bal("2026-10.beancount", d(2026, 10, 1), "10"), bal("2026-10.beancount", d(2026, 11, 1), "20"),
               bal("psd2-2026-11.beancount", d(2026, 11, 3), "20"), bal("psd2-2026-11.beancount", d(2026, 11, 6), "25"),
               bal("psd2-2026-12.beancount", d(2026, 12, 2), "30"), bal("psd2-2026-12.beancount", d(2026, 12, 3), "31")]
    spans = cli.coverage(entries)["Assets:A"]
    assert spans == [(d(2026, 10, 1), d(2026, 11, 5)), (d(2026, 12, 2), d(2026, 12, 2))]
    assert cli.gaps(spans) == []  # 6. 11. – 1. 12. moved 25 -> 30, but a one-day span reads as an IBKR report
    entries[-1] = bal("psd2-2026-12.beancount", d(2026, 12, 4), "31")
    assert cli.gaps(cli.coverage(entries)["Assets:A"]) == [(d(2026, 11, 6), d(2026, 12, 1))]


def test_local_parser(tmp_path, monkeypatch, capsys):
    from kingsmint import banks
    (tmp_path / "banks").mkdir()
    (tmp_path / "banks" / "demo.py").write_text('"""Demo banka: PDF statements."""\nMARKER = "Demo banka"\n'
                                               'def parse_pdf(text):\n    return "parsed"\n', encoding="utf-8")
    monkeypatch.setattr(banks, "PARSERS", list(banks.PARSERS))
    monkeypatch.setattr(cli, "PARSERS", banks.PARSERS)
    banks.load_local(tmp_path / "banks")
    assert banks.PARSERS[0][0] == "Demo banka" and banks.PARSERS[0][1]("x") == "parsed"
    cli.banks()
    out = capsys.readouterr().out
    assert "local.demo  Demo banka: PDF statements." in out and "sk.vub  VÚB banka" in out and "intl.ibkr" in out


def test_upgrade(tmp_path, monkeypatch, capsys):
    log = tmp_path / "CHANGELOG.md"
    log.write_text("# Changelog\n\n## Unreleased\n\n### Ledger\n\n- not yet\n\n## 0.3.0\n\n- user note\n\n### Ledger\n\n"
                   "- add rule C\n\n## 0.2.0\n\n- no ledger change\n\n## 0.1.1\n\n### Ledger\n\n- add rule B\n\n"
                   "### Other\n\n- not ledger\n\n## 0.1.0\n\n### Ledger\n\n- old\n", encoding="utf-8")
    monkeypatch.setattr(cli, "CHANGELOG", log)
    monkeypatch.chdir(tmp_path)
    cli.upgrade([])  # no .kingsmint-version: a ledger from 0.1.0
    out = capsys.readouterr().out
    assert out.index("- add rule B") < out.index("- add rule C")  # oldest first
    assert "not yet" not in out and "not ledger" not in out and "- old" not in out and "0.2.0" not in out
    template = Path(out.split("The template these refer to: ")[1].splitlines()[0])
    assert (template / "main.beancount").exists()
    cli.upgrade(["--done"])
    assert (tmp_path / ".kingsmint-version").read_text() == "0.3.0\n"
    cli.upgrade([])
    assert "nothing to change" in capsys.readouterr().out.splitlines()[-1]



def test_upgrade_pins_the_package(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "releases", lambda: [("0.3.0", "")])
    monkeypatch.setattr(cli, "old_files", lambda: [])
    src = '[tool.uv.sources]\nkingsmint = {{ {} }}  # set by /kingsmint:setup\n'
    (tmp_path / "pyproject.toml").write_text(src.format('git = "https://example.org/k", tag = "v0.2.0"'))
    cli.upgrade(["--done"])
    assert (tmp_path / "pyproject.toml").read_text() == src.format('git = "https://example.org/k", tag = "v0.3.0"')
    wheel = 'url = "https://example.org/k/releases/download/v{0}/kingsmint-{0}-py3-none-any.whl"'
    (tmp_path / "pyproject.toml").write_text(src.format(wheel.format("0.2.0")))
    cli.upgrade(["--done"])
    assert (tmp_path / "pyproject.toml").read_text() == src.format(wheel.format("0.3.0"))
    (tmp_path / "co").mkdir()
    (tmp_path / "co" / "pyproject.toml").write_text('[project]\nversion = "0.1.0"\n')
    (tmp_path / "pyproject.toml").write_text(src.format(f'path = "{(tmp_path / "co").as_posix()}", editable = true'))
    capsys.readouterr()
    cli.upgrade(["--done"])
    assert "WARN pyproject.toml takes kingsmint 0.1.0" in capsys.readouterr().out

TXN = '{date} * "Shop" "Card"\n  id: "km-000000000001"\n  Assets:Me:Bank:Current  -10.00 EUR\n  Expenses:Uncategorized\n'


def ledger_with(tmp_path, monkeypatch, files):
    shutil.copytree(Path(__file__).parent.parent / "template", tmp_path, dirs_exist_ok=True)
    with (tmp_path / "accounts.beancount").open("a", encoding="utf-8") as f:
        f.write("2000-01-01 open Assets:Me:Bank:Current\n")
    for name, text in files.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    monkeypatch.chdir(tmp_path)


def test_check_finds_overlapping_statements(tmp_path, monkeypatch, capsys):
    ledger_with(tmp_path, monkeypatch, {"ledger/A/2025-03.beancount": TXN.format(date="2025-03-31"),
                                        "ledger/A/2025-Q1.beancount": TXN.format(date="2025-03-31")})
    with pytest.raises(SystemExit) as e:
        cli.check()
    assert e.value.code == 1
    assert ("FAIL ledger/A/2025-03.beancount and ledger/A/2025-Q1.beancount have the same 1 movements "
            "(2025-03-31 .. 2025-03-31)") in capsys.readouterr().out


def test_check_fails_until_orphans_are_resolved(tmp_path, monkeypatch, capsys):
    ledger_with(tmp_path, monkeypatch, {".kingsmint/orphans.beancount": "\n" + TXN.format(date="2025-03-31")})
    with pytest.raises(SystemExit) as e:
        cli.check()
    assert e.value.code == 1 and "FAIL .kingsmint/orphans.beancount: 1 entries" in capsys.readouterr().out
    (tmp_path / ".kingsmint/orphans.beancount").write_text("", encoding="utf-8")
    with pytest.raises(SystemExit) as e:
        cli.check()
    assert e.value.code == 0


def test_check_fails_on_a_line_reimport_cannot_read(tmp_path, monkeypatch, capsys):
    ledger_with(tmp_path, monkeypatch, {"ledger/A/2025-03.beancount": "; generated by kingsmint\n\n" +
                                        TXN.format(date="2025-03-31").replace('"km-000000000001"', '"km-000000000001" ; why')})
    with pytest.raises(SystemExit) as e:
        cli.check()
    assert e.value.code == 1 and "FAIL ledger/A/2025-03.beancount:4: cannot read this line" in capsys.readouterr().out


OLD = "; generated by kingsmint from a.pdf -- edits are lost on `kingsmint reimport`\n\n" + TXN.format(date="2025-03-31").replace('  id: "km-000000000001"\n', "")


def test_ledger_from_an_older_kingsmint(tmp_path, monkeypatch, capsys):
    ledger_with(tmp_path, monkeypatch, {"ledger/A/2025-03.beancount": OLD, "ledger/B/2025.beancount": OLD})  # B: IBKR, no ids
    with pytest.raises(SystemExit) as e:
        cli.check()
    assert e.value.code == 1 and "FAIL 1 files in ledger/ have no transaction ids" in capsys.readouterr().out
    calls = []
    monkeypatch.setattr(cli, "reimport", lambda: calls.append(1))
    cli.upgrade(["--done"])
    assert calls == [1] and "reimport: the statements in ledger/ get transaction ids" in capsys.readouterr().out


def test_skills(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    stale = tmp_path / ".claude/skills/kingsmint-gone"
    own = tmp_path / ".claude/skills/mine"
    stale.mkdir(parents=True)
    own.mkdir()
    cli.skills()
    got = sorted(p.name for p in (tmp_path / ".claude/skills").iterdir())
    assert got == ["kingsmint-add-bank", "kingsmint-categorize", "kingsmint-explain", "kingsmint-import", "mine"]
    assert (tmp_path / ".claude/skills/kingsmint-import/SKILL.md").read_text().startswith("---\nname: import")
    cli.skills()  # again: replaces the copies
    assert "add-bank, categorize, explain, import" in capsys.readouterr().out


def test_rename_moves_an_account_everywhere(tmp_path, capsys):
    """A change of owner: the account, its sub-account, the rule that names it, its generated file and kingsmint's
    base copy, and its folders; an account whose name only starts the same stays."""
    old, new = "Assets:Me:Bank:A:Current", "Assets:Co:Bank:A:Current"
    (tmp_path / "main.beancount").write_text('include "accounts.beancount"\ninclude "rules.beancount"\n'
                                             'include "ledger/*/*.beancount"\n2000-01-01 open Income:Salary\n')
    (tmp_path / "accounts.beancount").write_text(f'2000-01-01 open {old} EUR\n  iban: "SK0000000000000000000001"\n'
                                                 f'2000-01-01 open {old}:Sub EUR\n2000-01-01 open {old}2 EUR\n')
    (tmp_path / "rules.beancount").write_text(f'2020-01-01 custom "rule" "SALARY" {old}\n')
    txn = f'2026-01-05 * "Salary"\n  id: "x"\n  {old}  10.00 EUR\n  Income:Salary\n'
    for base in ("", ".kingsmint/base/"):
        (tmp_path / f"{base}ledger/Assets-Me-Bank-A-Current").mkdir(parents=True)
        (tmp_path / f"{base}ledger/Assets-Me-Bank-A-Current/2026-01.beancount").write_text(txn)
    (tmp_path / "documents/Assets/Me/Bank/A/Current").mkdir(parents=True)
    (tmp_path / "documents/Assets/Me/Bank/A/Current/2026-01-01_2026-01-31.SK0000000000000000000001.pdf").write_bytes(b"x")
    cli.rename(old, new, tmp_path)
    assert "ok   " in capsys.readouterr().out
    accounts = (tmp_path / "accounts.beancount").read_text()
    assert f"open {new} EUR" in accounts and f"open {new}:Sub EUR" in accounts and f"open {old}2 EUR" in accounts
    assert new in (tmp_path / "rules.beancount").read_text()
    for base in ("", ".kingsmint/base/"):
        assert new in (tmp_path / f"{base}ledger/Assets-Co-Bank-A-Current/2026-01.beancount").read_text()
    assert (tmp_path / "documents/Assets/Co/Bank/A/Current").is_dir()
    from beancount import loader
    assert not loader.load_file(str(tmp_path / "main.beancount"))[1]
    cli.rename(new, f"{old}2", tmp_path)
    assert "the account exists" in capsys.readouterr().out


def test_rename_leaves_a_hyphenated_sibling_and_refuses_its_own_sub_account(tmp_path, capsys):
    old, sibling = "Assets:Me:Tatra", "Assets:Me:Tatra-Savings"
    (tmp_path / "main.beancount").write_text('include "accounts.beancount"\n')
    (tmp_path / "accounts.beancount").write_text(f"2000-01-01 open {old} EUR\n2000-01-01 open {sibling} EUR\n")
    for name in ("Assets-Me-Tatra", "Assets-Me-Tatra-Savings"):
        (tmp_path / "ledger" / name).mkdir(parents=True)
    cli.rename(old, f"{old}:Old", tmp_path)
    assert "not into its own sub-account" in capsys.readouterr().out
    assert f"open {old} EUR" in (tmp_path / "accounts.beancount").read_text()  # nothing written
    cli.rename(old, "Assets:Me:Main", tmp_path)
    assert "ok   " in capsys.readouterr().out
    assert sorted(p.name for p in (tmp_path / "ledger").iterdir()) == ["Assets-Me-Main", "Assets-Me-Tatra-Savings"]
