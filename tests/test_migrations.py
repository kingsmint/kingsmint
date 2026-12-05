"""`kingsmint upgrade --apply`: the migrations make a ledger of an older template equal to the current one."""
import re
import shutil
from pathlib import Path

from kingsmint import cli, migrations

TEMPLATE = Path(__file__).parent.parent / "template"
NEW = ["main.beancount", "CLAUDE.md", "AGENTS.md", ".gitignore", "budgets.beancount", "expected.beancount", "accounts.beancount"]


def old_ledger(tmp_path):
    """The current template as a ledger of 0.1.8 had it: the migrations' changes reversed."""
    shutil.copytree(TEMPLATE, tmp_path, dirs_exist_ok=True)
    led = migrations.Ledger(tmp_path, TEMPLATE)
    for fn in migrations.MIGRATIONS.values():
        fn(led)  # nothing to do on the current template ...
    assert led.before == {}  # ... and nothing done
    claude = (tmp_path / "CLAUDE.md").read_text()
    claude = claude.replace(led.paragraph("CLAUDE.md", "The owner's own reports") + "\n\n", "")
    claude = claude.replace(led.paragraph("CLAUDE.md", "Budgets live in") + "\n\n", "")
    claude = claude.replace(" Payments the owner records before the bank books them\n(category, note, tags) live in "
                            "`expected.beancount`; `uv run kingsmint expected` lists those not matched yet.", "")
    claude = claude.replace(" In the Kingsmint app, Fava already runs at\n`$KINGSMINT_FAVA_URL`: do not start another one, "
                            "and link its pages as the `explain` skill says.", "")
    claude = claude.replace("(skills `import`,\n`categorize`, `explain`, `add-bank`: from the `kingsmint` Claude Code "
                            "plugin, or copied into\n`.claude/skills/kingsmint-*` by `uv run kingsmint skills`).",
                            "(the `kingsmint` Claude Code\nplugin: skills `import`, `categorize`, `explain`, `add-bank`).")
    (tmp_path / "CLAUDE.md").write_text(claude.replace(model(), migrations.OLD_MODEL))
    accounts = (tmp_path / "accounts.beancount").read_text()
    accounts = re.sub(r"(?m)^  km-role: .*\n", "", accounts.replace(accounts[:accounts.index("; `iban`")],
                                                                     migrations.OLD_ACCOUNTS))
    (tmp_path / "accounts.beancount").write_text(accounts)
    main = (tmp_path / "main.beancount").read_text()
    main = main.replace('include "budgets.beancount"\n', "").replace('include "expected.beancount"\n', "")
    main = owned_by_me_and_co(main)
    main = main.replace("AND account !~ '^Assets:(Me|Co):(Property|Loans)(:|$)' ", "")
    main = main.replace("; Fava: the Trends report, expenses by year with the change against the year before (in kingsmint)\n"
                        '2000-01-01 custom "fava-extension" "kingsmint.fava"\n', "")
    main = main.replace('Mark illiquid assets with liquid: "false"; property and loans given\n'
                        "; (Assets:Me:Property, Assets:Me:Loans, and the same under Co) count as illiquid by their name too.",
                        'Mark illiquid assets (property, loans given) with liquid: "false".')
    (tmp_path / "main.beancount").write_text(main)
    (tmp_path / "AGENTS.md").unlink()
    (tmp_path / "budgets.beancount").unlink()
    (tmp_path / "expected.beancount").unlink()
    gitignore = (tmp_path / ".gitignore").read_text().split("# copies of kingsmint")[0]
    (tmp_path / ".gitignore").write_text(gitignore)
    (tmp_path / ".kingsmint-version").write_text("0.1.8\n")
    for name in NEW:
        assert name in ("AGENTS.md", "budgets.beancount", "expected.beancount") or \
            (tmp_path / name).read_text() != (TEMPLATE / name).read_text()


def model():
    text = (TEMPLATE / "CLAUDE.md").read_text()
    return text[text.index("- Assets are split by owner"):text.index("- Money between")]


def owned_by_me_and_co(main):
    """main.beancount as 0.2.6 had it: the runway of Me and Co only."""
    liquid = re.search(r"WHERE account ~ '\^Assets:' .*? GROUP BY account", main)[0]
    runway = main[main.index("; Runway = "):main.index('2000-01-01 query "Baseline"')]
    return main.replace(liquid, migrations.OLD_LIQUID).replace(runway, migrations.OLD_RUNWAY)


def changelog(tmp_path, monkeypatch):
    log = tmp_path / "CHANGELOG.md"
    log.write_text("## 0.2.7\n\n### Ledger\n\n- step of 0.2.7\n\n## 0.2.6\n\n### Ledger\n\n- step of 0.2.6\n\n"
                   "## 0.2.1\n\n- no ledger change\n\n## 0.2.0\n\n### Ledger\n\n- step of 0.2.0\n\n"
                   "## 0.1.9\n\n### Ledger\n\n- step of 0.1.9\n\n## 0.1.8\n\n### Ledger\n\n- old\n")
    monkeypatch.setattr(cli, "CHANGELOG", log)
    monkeypatch.setattr(cli, "pin", lambda installed: None)


def test_apply(tmp_path, monkeypatch, capsys):
    ledger = tmp_path / "ledger"
    old_ledger(ledger)
    changelog(tmp_path, monkeypatch)
    monkeypatch.setattr(cli, "check_text", lambda: "")
    monkeypatch.chdir(ledger)
    cli.upgrade(["--apply"])
    assert "ledger is at kingsmint 0.2.7" in capsys.readouterr().out
    for name in NEW:
        assert (ledger / name).read_text() == (TEMPLATE / name).read_text(), name
    assert (ledger / ".kingsmint-version").read_text() == "0.2.7\n"


def test_owner_text_goes_to_the_agent(tmp_path, monkeypatch, capsys):
    """The owner rewrote the first paragraph of CLAUDE.md: 0.1.9 stops there, and 0.2.0 waits for it."""
    ledger = tmp_path / "ledger"
    old_ledger(ledger)
    claude = (ledger / "CLAUDE.md").read_text().replace("(the `kingsmint` Claude Code\nplugin:", "(our plugin:")
    (ledger / "CLAUDE.md").write_text(claude)
    changelog(tmp_path, monkeypatch)
    monkeypatch.setattr(cli, "check_text", lambda: "")
    monkeypatch.chdir(ledger)
    cli.upgrade(["--apply"])
    out = capsys.readouterr().out
    assert "## 0.1.9\n\n- In `CLAUDE.md`, say where the skills come from" in out and "## 0.2.0\n\n- step of 0.2.0" in out
    assert "kingsmint upgrade --done" in out and (ledger / "AGENTS.md").exists()  # what it could do, it did
    assert (ledger / ".kingsmint-version").read_text() == "0.1.8\n"


def test_a_failing_check_undoes(tmp_path, monkeypatch, capsys):
    ledger = tmp_path / "ledger"
    old_ledger(ledger)
    changelog(tmp_path, monkeypatch)
    checks = iter(["", "FAIL something"])
    monkeypatch.setattr(cli, "check_text", lambda: next(checks))
    monkeypatch.chdir(ledger)
    before = {n: (ledger / n).read_text() for n in NEW if (ledger / n).exists()}
    cli.upgrade(["--apply"])
    assert "made `kingsmint check` fail" in capsys.readouterr().out
    assert {n: (ledger / n).read_text() for n in NEW if (ledger / n).exists()} == before


def test_expected_payments(tmp_path):
    """0.2.7 adds expected.beancount and its include to a ledger of 0.2.6, and nothing the second time."""
    shutil.copytree(TEMPLATE, tmp_path, dirs_exist_ok=True)
    (tmp_path / "expected.beancount").unlink()
    main = (tmp_path / "main.beancount").read_text().replace('include "expected.beancount"\n', "")
    (tmp_path / "main.beancount").write_text(main)
    led = migrations.Ledger(tmp_path, TEMPLATE)
    assert migrations.v0_2_7(led) == []
    for name in ("main.beancount", "expected.beancount", "CLAUDE.md"):
        assert (tmp_path / name).read_text() == (TEMPLATE / name).read_text(), name
    again = migrations.Ledger(tmp_path, TEMPLATE)
    assert migrations.v0_2_7(again) == [] and again.before == {}


def test_owners(tmp_path):
    """0.2.7 makes the runway of a 0.2.6 ledger take any owner's assets, and leaves a query the owner changed to the
    agent."""
    shutil.copytree(TEMPLATE, tmp_path, dirs_exist_ok=True)
    (tmp_path / "main.beancount").write_text(owned_by_me_and_co((TEMPLATE / "main.beancount").read_text()))
    led = migrations.Ledger(tmp_path, TEMPLATE)
    assert migrations.owners(led) == []
    assert (tmp_path / "main.beancount").read_text() == (TEMPLATE / "main.beancount").read_text()
    again = migrations.Ledger(tmp_path, TEMPLATE)
    assert migrations.owners(again) == [] and again.before == {}
    mine = owned_by_me_and_co((TEMPLATE / "main.beancount").read_text()).replace("(Me|Co):' AND", "(Me|Co|Jana):' AND")
    (tmp_path / "main.beancount").write_text(mine)
    left = migrations.owners(migrations.Ledger(tmp_path, TEMPLATE))
    assert len(left) == 1 and "Liquid money" in left[0]
    (tmp_path / "main.beancount").write_text((TEMPLATE / "main.beancount").read_text())
    claude = (tmp_path / "CLAUDE.md").read_text()
    (tmp_path / "CLAUDE.md").write_text(claude.replace(model(), "- Assets: ours.\n"))  # the owner's own line
    left = migrations.owners(migrations.Ledger(tmp_path, TEMPLATE))
    assert len(left) == 1 and "`CLAUDE.md`" in left[0]


def test_account_roles(tmp_path):
    """0.2.7 marks the accounts the app needs with km-role; an account renamed by the owner goes to the agent."""
    shutil.copytree(TEMPLATE, tmp_path, dirs_exist_ok=True)
    accounts = tmp_path / "accounts.beancount"
    plain = re.sub(r"(?m)^  km-role: .*\n", "", accounts.read_text())
    accounts.write_text(plain + '\n2000-01-01 open Equity:Revaluation  ; by the app\n')
    assert migrations.account_roles(migrations.Ledger(tmp_path, TEMPLATE)) == []
    assert accounts.read_text() == ((TEMPLATE / "accounts.beancount").read_text()
                                    + '\n2000-01-01 open Equity:Revaluation  ; by the app\n  km-role: "revaluation"\n')
    again = migrations.Ledger(tmp_path, TEMPLATE)
    assert migrations.account_roles(again) == [] and again.before == {}
    accounts.write_text(plain.replace("open Expenses:Cash\n", "open Expenses:Hotovost\n"))
    left = migrations.account_roles(migrations.Ledger(tmp_path, TEMPLATE))
    assert len(left) == 1 and "open Expenses:Cash" in left[0] and 'km-role: "cash"' in left[0]
