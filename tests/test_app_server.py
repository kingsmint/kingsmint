"""The desktop app's server (app/server/server.py): Fava under /fava with the app's files, and the RPC methods."""
import base64
import datetime as dt
import importlib.util
import re
import shutil
import threading
import sys
import types
from pathlib import Path

import pytest
from decimal import Decimal

from beancount import loader
from beancount.core.data import Document
from werkzeug.test import Client

SERVER = Path(__file__).parent.parent / "app" / "server"
sys.path.insert(0, str(SERVER))  # as `python server/server.py` has it: server.py imports jj_versions
spec = importlib.util.spec_from_file_location("app_server", SERVER / "server.py")
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)


def test_server(tmp_path):
    (tmp_path / "main.beancount").write_text('option "title" "Test"\n2000-01-01 open Assets:Cash EUR\n')
    (tmp_path / "ui").mkdir()
    (tmp_path / "ui" / "index.html").write_text("<p>app</p>")
    shutil.copy(SERVER.parent / "ui" / "i18n.json", tmp_path / "ui")
    c = Client(server.make_app(tmp_path / "main.beancount", tmp_path / "ui"))
    assert c.get("/index.html").text == "<p>app</p>"  # the files Fava's pages get from the app
    r = c.get("/fava/", follow_redirects=False)
    base = r.headers["location"]
    assert r.status_code == 302 and base.startswith("/fava/test/"), base
    page = c.get(base).text
    assert 'href="/fava/static/' in page  # Fava's links start with the mount
    assert '<link rel="stylesheet" href="/fava.css">' in page
    r = c.get("/ledger/account/Assets:Cash/?time=2025", follow_redirects=False)
    assert r.headers["location"] == "/fava/test/account/Assets:Cash/?time=2025"
    changed = lambda: c.get("/fava/test/api/changed").json["data"]  # noqa: E731
    changed()
    assert changed() is False
    c.application.state.checker.reload()
    assert changed() is True  # Fava's page loads the ledger again
    assert c.application.state.methods["history"]() == {"versions": None}  # no versions yet
    assert c.application.state.methods["settings"](lang="sk")["settings"]["title"] == "Test"
    inbox = c.application.state.methods["inbox"](lang="sk")  # no kingsmint in tmp_path: nothing waits, nothing imported
    assert inbox["statements"] == [] and inbox["coverage"] == [] and inbox["imported"] is False and inbox["month"]


def app(tmp_path, main='option "title" "Test"\n'):
    (tmp_path / "main.beancount").write_text(main + '2000-01-01 open Assets:Cash EUR\n')
    (tmp_path / "ui").mkdir()
    (tmp_path / "ui" / "index.html").write_text("<p>app</p>")
    shutil.copy(SERVER.parent / "ui" / "i18n.json", tmp_path / "ui")
    return Client(server.make_app(tmp_path / "main.beancount", tmp_path / "ui"))


@pytest.mark.parametrize("system, name", [("Darwin", "Mac"), ("Windows", "Windows"), ("", "desktop")])
def test_activation_does_not_send_the_computers_name(tmp_path, monkeypatch, system, name):
    sent = []
    monkeypatch.setattr(server.psd2_client, "set_server", lambda url: None)
    monkeypatch.setattr(server.psd2_client, "activate", lambda session_id, name: sent.append((session_id, name)))
    monkeypatch.setattr(server.psd2_client, "join", lambda code, name: sent.append((code, name)))
    monkeypatch.setattr(server.platform, "node", lambda: "Janas-MacBook-Pro.local")
    monkeypatch.setattr(server.platform, "system", lambda: system)
    methods = app(tmp_path).application.state.methods
    methods["billing_activate"](session_id="cs_test_1")
    methods["billing_join"](code="code-1")
    assert sent == [("cs_test_1", name), ("code-1", name)]


def test_the_plan_shows_without_the_subscriptions_ledgers(tmp_path, monkeypatch):
    """A server from before several ledgers, then a ledger's kingsmint from before: the plan is there, and no list."""
    client = server.psd2_client
    monkeypatch.setattr(client, "status", lambda: {"server": "https://api.test", "fingerprint": "fp", "consents": []})
    monkeypatch.setattr(client, "client", lambda: None)
    monkeypatch.setattr(client, "account", lambda c=None: {"plan": "kingsmint", "features": ["sync"]})

    def older(c=None):
        raise client.Psd2Error("GET /v1/billing/ledgers: HTTP 404")
    monkeypatch.setattr(client, "ledgers", older)
    status = app(tmp_path).application.state.methods["billing_status"]
    assert status() == {"available": True, "join": True, "shared": None, "plan": "kingsmint", "features": ["sync"]}
    monkeypatch.delattr(client, "join")
    monkeypatch.delattr(client, "ledgers")
    assert status() == {"available": True, "join": False, "shared": None, "plan": "kingsmint", "features": ["sync"]}


def test_dns_rebinding_refused(tmp_path):
    # a page of evil.example whose name points to 127.0.0.1 reaches the server under that name
    c = app(tmp_path)
    evil = {"host": "evil.example:8123", "origin": "http://evil.example:8123"}
    assert c.get("/index.html", headers=evil).status_code == 400
    assert c.get("/fava/", headers=evil).status_code == 400
    assert c.get("/index.html").status_code == 200


def test_html_document_sandboxed(tmp_path):
    # a ledger's HTML file runs on the app's origin, where scripts could call the app's commands
    doc = tmp_path / "documents" / "Assets" / "Cash"
    doc.mkdir(parents=True)
    (doc / "2025-01-01.statement.html").write_text("<html><head></head><script>top.__TAURI__</script></html>")
    (doc / "2025-01-02.statement.pdf").write_bytes(b"%PDF-1.4")
    c = app(tmp_path, 'option "title" "Test"\noption "documents" "documents"\n')
    get = lambda name: c.get("/fava/test/document/", query_string={"filename": str(doc / name)})  # noqa: E731
    r = get("2025-01-01.statement.html")
    assert r.status_code == 200 and r.headers["content-security-policy"] == "sandbox"
    assert "/fava.css" not in r.text  # not themed as Fava's page
    r = get("2025-01-02.statement.pdf")
    assert r.status_code == 200 and "content-security-policy" not in r.headers
    assert "content-security-policy" not in c.get("/fava/test/income_statement/").headers


def test_settings_saved_without_version(tmp_path, monkeypatch):
    # jj fails after the files are written: the answer says so, and the files are saved
    c = app(tmp_path, 'option "title" "Test"\ncustom "fava-option" "locale" "en_US"\ncustom "fava-option" "language" "en"\n')
    (tmp_path / ".jj").mkdir()

    def broken(*_):
        raise server.versions.VersionError("jj broke")
    monkeypatch.setattr(server.versions, "save", broken)
    methods = c.application.state.methods
    assert methods["save_settings"](title="New", locale="en_US", language="sk") == {"changed": None, "error": "jj broke"}
    assert methods["settings"]()["settings"]["title"] == "New"  # the files are written anyway


def test_page_ids_unique():
    # main.js finds elements by id; a second element with the same id is never found
    ids = re.findall(r'\bid="([^"]+)"', (Path(__file__).parent.parent / "app" / "ui" / "index.html").read_text())
    assert not [i for i in set(ids) if ids.count(i) > 1]


def test_fava_css_maps_fava_variables():
    # a Fava release that renames a variable would leave its color unmapped
    import fava
    fava_css = (Path(fava.__file__).parent / "static" / "app.css").read_text()
    ours = re.findall(r"^\s*(--[a-z-]+):", (Path(__file__).parent.parent / "app" / "ui" / "public" / "fava.css").read_text(), re.M)
    assert ours and not [v for v in ours if f"{v}:" not in fava_css]


def test_rpc_query_and_reports(tmp_path):
    c = app(tmp_path, 'option "title" "Test"\n2000-01-01 open Expenses:Food EUR\n'
                      '2025-01-05 * "Shop"\n  Assets:Cash  -12.50 EUR\n  Expenses:Food\n')
    methods = c.application.state.methods
    r = methods["query"](bql="SELECT account, sum(number) AS total WHERE account ~ 'Expenses' GROUP BY account")
    assert r == {"columns": ["account", "total"], "rows": [("Expenses:Food", Decimal("12.50"))]}
    (tmp_path / "reports").mkdir()
    (tmp_path / "reports" / "food.toml").write_text('name = "Food"\nquery = "SELECT 1"\nview = "bar"\n')
    (tmp_path / "reports" / "broken.toml").write_text('name = "no query"\n')
    assert methods["reports"]() == [{"file": "broken.toml", "error": "KeyError: 'query'"},
                                    {"file": "food.toml", "name": "Food", "query": "SELECT 1", "view": "bar"}]
    assert methods["state"]() == {"inbox": [], "check": "", "imported": False, "upgrade": False, "locale": ""}  # no kingsmint here: no check


def test_rpc_answers_on_the_first_stdout_and_exits_with_stdin():
    import json
    import subprocess

    script = ("import rpc, time; out = rpc.claim_stdout(); print('noise'); "
              "rpc.serve({'add': lambda a, b: a + b}, out); time.sleep(30)")
    p = subprocess.Popen([sys.executable, "-c", script], cwd=SERVER, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True)
    p.stdin.write('{"id": 1, "method": "add", "params": {"a": 2, "b": 3}}\n{"id": 2, "method": "nope"}\n')
    p.stdin.flush()
    answers = sorted((json.loads(p.stdout.readline()) for _ in range(2)), key=lambda m: m["id"])
    assert answers == [{"id": 1, "result": 5}, {"id": 2, "error": "KeyError: 'nope'"}]
    p.stdin.close()
    assert p.wait(timeout=10) == 0 and "noise" in p.stderr.read()  # prints go to stderr, not into the answers


def test_dashboard(ledger, tmp_path):
    """The overview (app/server/dashboard.py) on the sample, through the server's RPC methods."""
    ui = tmp_path / "ui"
    ui.mkdir()
    shutil.copy(SERVER.parent / "ui" / "i18n.json", ui)
    methods = server.make_app(ledger / "main.beancount", ui).state.methods

    d = methods["dashboard"]()
    assert d["period"] <= d["periods"][0]  # the last full month, not after the statements
    assert len(d["window"]) == 13 and d["window"][-1] == d["period"] == d["ends"][-1]
    flows = d["flows"]
    income, expenses = flows["Income"][-1], flows["Expenses"][-1]
    assert income > 0 and expenses > 0 and all(len(v) == 13 for v in flows.values())
    areas = [a for a in flows if a.count(":") == 1 and a.startswith("Expenses:")]
    assert abs(sum(flows[a][-1] for a in areas) - expenses) < 0.05  # the areas add up to the expenses
    food = [a for a in flows if a.startswith("Expenses:Food:")]
    assert food and abs(sum(flows[a][-1] for a in food) - flows["Expenses:Food"][-1]) < 0.05
    assert {kind for kind in (a["kind"] for a in d["accounts"])} == {"current", "savings"}
    assert all(len(a["history"]) == 13 for a in d["accounts"])
    r = d["runway"]
    assert r["liquid"] == pytest.approx(sum(a["history"][-1] for a in d["accounts"]))  # both bank accounts are liquid
    assert [a["account"] for a in r["liquid_by_account"]] == ["Assets:Me:Bank"]  # the query's rows, by root(account, 3)
    assert r["liquid_by_account"][0]["amount"] == pytest.approx(r["liquid"])
    assert set(r["baseline"]) == {"today", "reduced", "minimum"} and r["baseline"]["today"] > 0
    assert r["query"].startswith("SELECT")  # Baseline by account: what the baseline is made of

    # Trends: 24 months before, so each of the last 13 has the same month a year before; the same amounts
    wide = methods["dashboard"](period=d["period"], span=24)
    assert len(wide["window"]) == 25 and wide["window"][-13:] == d["window"]
    assert wide["flows"]["Expenses"][-13:] == flows["Expenses"]

    month = {"start": d["period"], "end": d["period"]}
    t = methods["transactions"](**month)
    assert abs(sum(r["amount"] for r in t["rows"]) - (income - expenses)) < 0.05
    top = methods["transactions"](**month, account="Expenses:Food")
    assert abs(sum(r["amount"] for r in top["rows"]) + flows["Expenses:Food"][-1]) < 0.05
    rec = methods["recurring"]()  # suggestions only: the owner confirms them
    assert rec["monthly"] == 0 and any(p["state"] == "suggested" and p["period"] == 1 for p in rec["payees"])
    assert not any(m["recurring"] for m in methods["transactions"](**month, account="Expenses")["merchants"])
    assert all(len(r["hash"]) == 32 and r["document"] for r in top["rows"])  # Fava's hash; the sample names statements
    row = top["rows"][-1]
    e = methods["entry"](hash=row["hash"])
    assert e["payee"] == row["payee"] and e["amount"] == row["amount"] and e["statement"]  # the sample has its statements
    assert abs(sum(p["value"] for p in e["postings"])) < 0.01 and e["history"][0]["hash"] == row["hash"]
    assert "filename" not in e["meta"] and methods["entry"](hash="0" * 32) is None
    bank = next(a for a in d["accounts"] if a["kind"] == "current")
    rows = methods["transactions"](**month, account=bank["account"])["rows"]
    assert rows[-1]["balance"] == pytest.approx(bank["history"][-1])  # money in positive, the balance after each
    assert all(abs(b["balance"] - a["balance"] - b["amount"]) < 0.01 for a, b in zip(rows, rows[1:]))

    # a year that is not over: it and the years before count the same months, up to the last full one
    y = methods["dashboard"](unit="year")
    assert y["period"] == d["period"][:4] and y["periods"][0] == y["period"] and y["window"][-1] == y["period"]
    n = int(d["period"][5:])
    assert y["months"] == n and y["ends"][-1] == d["period"]
    year = y["window"][-2]
    assert y["ends"][-2] == f"{year}-{n:02}"
    rows = methods["transactions"](start=f"{year}-01", end=f"{year}-{n:02}")["rows"]
    flows = y["flows"]
    assert abs(sum(r["amount"] for r in rows) - (flows["Income"][-2] - flows["Expenses"][-2])) < 0.05
    full = methods["dashboard"](period=year, unit="year")
    assert full["months"] == 12 and full["ends"][-1] == f"{year}-12"
    assert all(v > 0 for v in flows["Expenses"])  # no year without data in its counted months


def test_runway_edit_and_save(ledger, tmp_path):
    """The runway's edit view: a preview of liquid, need and cut without writing, then the save into accounts.beancount
    and its undo, which gives the file back as it was."""
    shutil.copytree(ledger, tmp_path / "l")
    ui = tmp_path / "ui"
    ui.mkdir()
    shutil.copy(SERVER.parent / "ui" / "i18n.json", ui)
    methods = server.make_app(tmp_path / "l" / "main.beancount", ui).state.methods
    accounts = tmp_path / "l" / "accounts.beancount"
    before = accounts.read_text()

    now = methods["runway_edit"]()
    assets = {a["account"]: a for a in now["assets"]}
    savings = assets["Assets:Me:Bank:VUB:Savings"]
    assert savings["counted"] and savings["amount"] > 0
    assert now["meta"]["Expenses:Cash"] == {"need": "unknown", "cut": "0.5"}
    assert now["by_account"]["columns"][:2] == ["need", "account"]

    edits = {"Assets:Me:Bank:VUB:Savings": {"liquid": "false"}, "Expenses:Cash": {"need": "essential"}}
    preview = methods["runway_edit"](changes=edits)
    assert preview["liquid"] == pytest.approx(now["liquid"] - savings["amount"])
    assert not {a["account"]: a for a in preview["assets"]}["Assets:Me:Bank:VUB:Savings"]["counted"]
    assert preview["meta"]["Expenses:Cash"] == {"need": "essential"}  # an essential need drops the cut
    assert preview["baseline"]["minimum"] > now["baseline"]["minimum"]  # cash now counts as essential
    assert accounts.read_text() == before  # a preview writes nothing

    for bad in ({"Expenses:Cash": {"cut": 1.5}}, {"Expenses:Food:Groceries": {"need": "optional", "cut": 0.5}},
                {"Assets:Me:Bank:VUB:Savings": {"need": "essential"}}, {"Expenses:Nope": {"need": "essential"}}):
        with pytest.raises(ValueError):
            methods["runway_edit"](changes=bad)

    assert methods["runway_save"](changes=edits)["changed"]
    text = accounts.read_text()
    assert 'open Assets:Me:Bank:VUB:Savings EUR\n  iban: "SK5400000000009876543210"\n  liquid: "false"\n' in text
    assert 'open Expenses:Cash\n  km-role: "cash"\n  need: "essential"\n2000' in text
    assert methods["dashboard"]()["runway"]["liquid"] == pytest.approx(preview["liquid"])  # the ledger loads again
    methods["runway_save"](changes={"Assets:Me:Bank:VUB:Savings": {"liquid": None},
                                    "Expenses:Cash": {"need": "unknown", "cut": 0.5}})
    assert accounts.read_text() == before  # the undo: the old values


def test_cash_save(ledger, tmp_path):
    """A cash payment from the app goes to cash.beancount with its receipt; the overview shows the cash withdrawn,
    entered and the rest."""
    root = tmp_path / "ledger"
    shutil.copytree(ledger, root)
    ui = tmp_path / "ui"
    ui.mkdir()
    shutil.copy(SERVER.parent / "ui" / "i18n.json", ui)
    methods = server.make_app(root / "main.beancount", ui).state.methods
    d = methods["dashboard"]()
    day = d["period"] + "-20"
    assert d["cash"] == {"withdrawn": 100.0, "entered": 0.0}  # the sample withdraws 100 each month

    receipt = {"name": "Bloček.JPG", "data": base64.b64encode(b"jpeg").decode()}
    assert methods["cash_save"](date=day, amount="12,5", account="Expenses:Food:Groceries", payee="Trh Ďurčo",
                                receipt=receipt) == {"saved": True, "error": "", "version": False}
    assert methods["cash_save"](date=day, amount="3", account="Expenses:Gifts", payee="Trh Ďurčo",
                                receipt=None) == {"saved": True, "error": "", "version": False}
    moved = root / "documents" / "Expenses" / "Cash" / f"{day}.trh-durco.jpg"
    assert moved.read_bytes() == b"jpeg"
    text = (root / "cash.beancount").read_text()
    ids = re.findall(r'id: "(cash-[0-9a-f]{8})"', text)
    assert len(ids) == 2 and text.endswith(
        f'\n{day} * "Trh Ďurčo"\n  id: "{ids[0]}"\n  document: "{moved.name}"\n  Expenses:Food:Groceries  12.50 EUR\n'
        f'  Expenses:Cash  -12.50 EUR\n\n{day} * "Trh Ďurčo"\n  id: "{ids[1]}"\n  Expenses:Gifts  3.00 EUR\n'
        '  Expenses:Cash  -3.00 EUR\n')
    d = methods["dashboard"]()
    assert d["cash"] == {"withdrawn": 100.0, "entered": 15.5} and d["flows"]["Expenses:Cash"][-1] == 84.5
    # in the transactions, a cash payment is one row of its category, which counts 0: spent when withdrawn
    rows = methods["transactions"](start=d["period"], end=d["period"])["rows"]
    mine = [r for r in rows if r["payee"] == "Trh Ďurčo"]
    assert [(r["account"], r["amount"], r["cash"]) for r in mine] == [
        ("Expenses:Food:Groceries", 0.0, -12.5), ("Expenses:Gifts", 0.0, -3.0)]
    flows = d["flows"]
    assert abs(sum(r["amount"] for r in rows) - (flows["Income"][-1] - flows["Expenses"][-1])) < 0.05
    cash = methods["transactions"](start=d["period"], end=d["period"], account="Expenses:Cash")["rows"]
    assert sorted(r["amount"] for r in cash) == [-100.0, 3.0, 12.5] and not any("cash" in r for r in cash)
    hashes = [r["hash"] for r in mine]
    detail = methods["entry"](hash=hashes[0])
    assert detail["amount"] == -12.5 and detail["cash"] is True  # the detail: what the category got; the app changes it
    entries, errors, _ = loader.load_file(str(root / "main.beancount"))
    assert not [e for e in errors if "cash" in str(e.source.get("filename", "")) or "document" in e.message.lower()]
    assert any(isinstance(e, Document) and e.filename == str(moved) for e in entries)  # Fava finds the receipt

    before = (root / "cash.beancount").read_text()
    for bad in (dict(amount="0"), dict(amount="x"), dict(amount="-5"), dict(payee='Trh "X"'), dict(payee="a\nb"),
                dict(payee=" "), dict(account="Expenses:Cash"), dict(account="Assets:Me:Bank:Current"),
                dict(account="Expenses:Nope"), dict(date="2026-13-01"), dict(date="1999-01-01"),
                dict(receipt={"name": "virus.exe", "data": "eA=="}), dict(receipt={"name": "a.pdf", "data": "not base64!"}),
                dict(receipt={"name": "a.pdf", "data": ""})):
        args = dict(date=day, amount="5", account="Expenses:Gifts", payee="Trh") | bad
        assert methods["cash_save"](**args)["error"], bad
    for bad in (dict(postings=[{"account": "Expenses:Gifts", "amount": "1"}, {"account": "Expenses:Food"}]),
                dict(postings=[{"account": "Expenses:Cash"}]), dict(postings=[{"account": "Assets:Me:Bank:Current"}]),
                dict(payee='Trh "X"'), dict(payee="a\nb"), dict(payee=" ")):
        assert methods["entry_save"](hash=hashes[1], **bad)["error"], bad  # the detail's change of a cash payment
    assert (root / "cash.beancount").read_text() == before

    # the detail changes a cash payment like a bank's (category, text, note; its receipt stays), and removes it
    lines = (root / "cash.beancount").read_text().count("\n")
    r = methods["entry_save"](hash=hashes[0], postings=[{"account": "Expenses:Gifts"}], payee="Trh", note="zelenina")
    assert not r["error"] and r["entry"]["cash"] and r["entry"]["title"] == "Trh", r  # the detail shows it again
    text = (root / "cash.beancount").read_text()
    assert text.count("\n") == lines + 1  # the note; the comments and blank lines above stay
    assert (f'{day} * "Trh"\n  id: "{ids[0]}"\n  document: "{moved.name}"\n  note: "zelenina"\n'
            '  Expenses:Gifts  12.50 EUR\n  Expenses:Cash  -12.50 EUR\n') in text
    # a change makes new hashes (Fava's, of the loaded entries): the page asks for the detail again, as here
    rows = methods["transactions"](start=d["period"], end=d["period"])["rows"]
    hashes = [r["hash"] for r in rows if r["payee"] == "Trh Ďurčo"]
    assert len(hashes) == 1 and methods["cash_remove"](hash=hashes[0])["saved"]
    text = (root / "cash.beancount").read_text()
    assert ids[1] not in text and ids[0] in text and text.endswith("  Expenses:Cash  -12.50 EUR\n")
    assert methods["cash_remove"](hash="0" * 32)["error"] and methods["cash_remove"](hash=hashes[0])["error"]
    rows = methods["transactions"](start=d["period"], end=d["period"])["rows"]
    assert not any(methods["entry"](hash=r["hash"])["cash"] for r in rows if r["payee"] != "Trh")  # bank rows

    # an older payment without an id (written before ids), with a tag, is changed too: it gets an id and keeps the
    # tag; one of another shape (a payee and a text) is Fava's
    with open(root / "cash.beancount", "a") as f:
        f.write(f'\n{day} * "Stánok" #trip\n  Expenses:Gifts  2.00 EUR\n  Expenses:Cash  -2.00 EUR\n'
                f'\n{day} * "Pekáreň" "chlieb"\n  Expenses:Gifts  1.00 EUR\n  Expenses:Cash  -1.00 EUR\n'
                # what a rewrite would lose, or what the form refuses: written by hand, Fava's
                f'\n{day} * "Komentár"\n  ; pre dvoch\n  Expenses:Gifts  1.00 EUR\n  Expenses:Cash  -1.00 EUR\n'
                f'\n{day} * "Meta"\n  Expenses:Gifts  1.00 EUR ; chlieb\n    receipt: "77"\n  Expenses:Cash  -1.00 EUR\n'
                f'\n{day} * "Vrátené"\n  Expenses:Gifts  -1.00 EUR\n  Expenses:Cash  1.00 EUR\n'
                f'\n{day} * "Číslo"\n  note: 5\n  Expenses:Gifts  1.00 EUR\n  Expenses:Cash  -1.00 EUR\n')
    methods = server.make_app(root / "main.beancount", ui).state.methods  # the file as written by hand
    rows = methods["transactions"](start=d["period"], end=d["period"])["rows"]
    old = {r["payee"]: r["hash"] for r in rows if r["payee"] in ("Stánok", "Pekáreň", "Komentár", "Meta", "Vrátené", "Číslo")}
    assert methods["entry"](hash=old["Stánok"])["editable"]
    assert not any(methods["entry"](hash=old[p])["cash"] for p in ("Pekáreň", "Komentár", "Meta", "Vrátené", "Číslo"))
    assert not methods["entry_save"](hash=old["Stánok"], payee="Stánok na trhu")["error"]
    assert re.search(r'"Stánok na trhu" #trip\n  id: "cash-[0-9a-f]{8}"\n  Expenses:Gifts  2.00 EUR',
                     (root / "cash.beancount").read_text())
    # tags the detail adds go after the others, not sorted: the payment stays the app's and a change keeps their order
    cid = re.search(r'"Stánok na trhu" #trip\n  id: "(cash-[0-9a-f]{8})"', (root / "cash.beancount").read_text())[1]
    assert not methods["tags_save"](id=cid, add="aa").get("error")
    assert methods["entry"](id=cid)["cash"]
    assert not methods["entry_save"](id=cid, payee="Stánok na trhu")["error"]
    assert '"Stánok na trhu" #trip #aa\n' in (root / "cash.beancount").read_text()
    assert methods["cash_remove"](hash=old["Pekáreň"])["error"]

    # by its id, which a change keeps: also one changed since the page (or a phone) asked for it
    assert not methods["entry_save"](id=cid, note="dve")["error"]
    text = (root / "cash.beancount").read_text()
    bank = next(r["id"] for r in rows if r.get("id") and not r["id"].startswith("cash-"))
    for bad in (dict(id="cash-ffffffff"), dict(id=bank), dict()):  # gone, a bank's, none named
        assert methods["cash_remove"](**bad)["error"], bad
    assert (root / "cash.beancount").read_text() == text
    assert methods["cash_remove"](id=cid)["saved"]
    assert cid not in (root / "cash.beancount").read_text() and methods["cash_remove"](id=cid)["error"]  # once
    # copied by hand with its id: the hash tells the copy from the original
    copy = f'\n{day} * "Kópia"\n  id: "{cid}"\n  Expenses:Gifts  7.00 EUR\n  Expenses:Cash  -7.00 EUR\n'
    (root / "cash.beancount").write_text(text + copy)
    methods = server.make_app(root / "main.beancount", ui).state.methods
    h = next(r["hash"] for r in methods["transactions"](start=d["period"], end=d["period"])["rows"] if r["payee"] == "Kópia")
    assert methods["entry"](id=cid, hash=h)["title"] == "Kópia" and methods["cash_remove"](id=cid)["error"]
    assert methods["cash_remove"](id=cid, hash=h)["saved"] and (root / "cash.beancount").read_text() == text
    methods = server.make_app(root / "main.beancount", ui).state.methods

    # what changed, for the version: a mark alone is none, a removed note is named
    entries, _, _ = loader.load_file(str(root / "main.beancount"))
    stanok = next(e for e in entries if getattr(e, "narration", "") == "Stánok na trhu")
    assert server.edit.save_entry(root, stanok, entries, None, None, "kúpené", None)[1] == ["note"]
    entries, _, _ = loader.load_file(str(root / "main.beancount"))
    stanok = next(e for e in entries if getattr(e, "narration", "") == "Stánok na trhu")
    assert server.edit.save_entry(root, stanok, entries, None, None, None, True)[1] == ["flag"]
    entries, _, _ = loader.load_file(str(root / "main.beancount"))
    stanok = next(e for e in entries if getattr(e, "narration", "") == "Stánok na trhu")
    assert stanok.flag == "!" and server.edit.save_entry(root, stanok, entries, None, None, "", None)[1] == ["note"]
    assert "kúpené" not in (root / "cash.beancount").read_text()

@pytest.mark.skipif(not shutil.which("jj"), reason="needs jj")
def test_flags_make_no_version(ledger, tmp_path):
    """A flag is no version of its own: the history shows it as a change since the last version."""
    root = tmp_path / "ledger"
    shutil.copytree(ledger, root)
    ui = tmp_path / "ui"
    ui.mkdir()
    shutil.copy(SERVER.parent / "ui" / "i18n.json", ui)
    server.versions.init(root, "Start")
    methods = server.make_app(root / "main.beancount", ui).state.methods
    d = methods["dashboard"]()
    rows = [r for r in methods["transactions"](start=d["period"], end=d["period"])["rows"]
            if r["id"] and not any(a.endswith("Uncategorized") for a in [r["account"], *r["others"]])]
    ids = list(dict.fromkeys(r["id"] for r in rows))[:2]
    for tid in ids:
        assert not methods["entry_save"](id=tid, flagged=True)["error"]
    assert [v.message for v in server.versions.history(root)] == ["Start"] and server.versions.dirty(root)


def test_overview_takes_a_period_of_the_other_unit(ledger, tmp_path):
    """A page that changed only its unit (a layout saved meanwhile) asks a year with a month, or a month with a year: the
    overview answers with that month's year, or that year's December, not an error."""
    ui = tmp_path / "ui"
    ui.mkdir()
    shutil.copy(SERVER.parent / "ui" / "i18n.json", ui)
    methods = server.make_app(ledger / "main.beancount", ui).state.methods
    month = methods["dashboard"]()["periods"][3]
    assert methods["dashboard"](unit="year", period=month)["period"] == month[:4]
    year = methods["dashboard"](unit="year")["periods"][-1]
    assert methods["dashboard"](unit="month", period=year)["period"] == f"{year}-12"
    now = methods["dashboard"](unit="year")["period"]  # the year that is not over: its last full month, not December
    assert methods["dashboard"](unit="month", period=now)["period"] == methods["dashboard"]()["period"]


def test_assets_without_statements(ledger, tmp_path):
    """An asset that no statement shows: opened with its value on a day, then a new value, both in
    property.beancount. The value counts in the net worth; the difference goes to Equity:Revaluation, not to income."""
    root = tmp_path / "ledger"
    shutil.copytree(ledger, root)
    ui = tmp_path / "ui"
    ui.mkdir()
    shutil.copy(SERVER.parent / "ui" / "i18n.json", ui)
    methods = server.make_app(root / "main.beancount", ui).state.methods
    d = methods["dashboard"]()
    assert d["editable"] and not any(a["valued"] for a in d["accounts"])  # the sample's accounts all have statements
    flat = "Assets:Me:Property:Byt-Ružinov"
    ok = {"saved": True, "error": "", "version": False}
    assert methods["asset_save"](kind="property", owner="Me", name="Byt Ružinov", date="2020-03-01",
                                 value="150000") == ok
    assert methods["asset_save"](kind="other", owner="Co", name="auto", date="2024-01-01") == ok  # no value
    assert methods["asset_value"](account=flat, date="2024-12-31", value="210000,5") == ok
    assert methods["asset_value"](account=flat, date="2025-06-30", value="200000") == ok  # Equity:Revaluation once
    text = (root / "property.beancount").read_text()
    assert text.endswith(f'\n2020-03-01 open {flat}\n  liquid: "false"\n2020-03-01 * "Byt Ružinov" "Value when acquired"\n'
                         f'  {flat}  150000.00 EUR\n  Equity:Opening-Balances\n'
                         '\n2024-01-01 open Assets:Co:Auto\n  km-owner: "Co"\n  liquid: "false"\n'
                         '\n2000-01-01 open Equity:Revaluation  ; an asset\'s value above or below what it cost\n  km-role: "revaluation"\n'
                         f'\n2024-12-31 pad {flat} Equity:Revaluation\n2025-01-01 balance {flat}  210000.50 EUR\n'
                         f'\n2025-06-30 pad {flat} Equity:Revaluation\n2025-07-01 balance {flat}  200000.00 EUR\n')
    _, errors, _ = loader.load_file(str(root / "main.beancount"))
    assert not errors
    d = methods["dashboard"]()
    auto = next(a for a in d["accounts"] if a["account"] == "Assets:Co:Auto")
    assert auto["history"][-1] == 0 and auto["owner"] == "Co" and auto["name"] == "Auto"  # shows with no value
    assert d["owners"] == ["Co", "Me"]
    mine = next(a for a in d["accounts"] if a["account"] == flat)
    assert mine["valued"] and mine["kind"] == "property" and mine["history"][-1] == 200000.0
    assert not any(a.startswith("Income") and "Revaluation" in a for a in d["flows"])
    listed = methods["transactions"](start="2020-03", end="2025-07", account=flat)
    assert listed["valued"] and [(r["amount"], "revalued" in r) for r in listed["rows"]] == [
        (150000.0, False), (60000.5, True), (-10000.5, True)]
    assert not methods["transactions"](start="2025-07", end="2025-07", account="Assets:Me:Bank:VUB:Current")["valued"]
    quiet = methods["transactions"](start="2023-01", end="2023-02", account=flat)  # no row: the balance before
    assert quiet["rows"] == [] and quiet["opening"] == 150000.0
    assert "opening" not in methods["transactions"](start="2023-01", end="2023-01")  # income and expenses: no balance

    pad = next(r for r in listed["rows"] if r.get("revalued"))
    assert methods["entry"](hash=pad["hash"])["revalued"] == {"account": flat, "date": "2024-12-31", "value": 210000.5}
    assert methods["entry"](hash=listed["rows"][0]["hash"])["revalued"] is None
    # changed: the old pad and balance go, the new ones come at the end; then removed
    assert methods["asset_value"](account=flat, date="2024-12-30", value="220000", replace="2024-12-31") == ok
    text = (root / "property.beancount").read_text()
    assert "2024-12-31 pad" not in text and "2025-01-01 balance" not in text
    assert text.endswith(f"\n2024-12-30 pad {flat} Equity:Revaluation\n2024-12-31 balance {flat}  220000.00 EUR\n")
    assert methods["asset_value_remove"](account=flat, date="2024-12-30") == ok
    assert "2024-12-30 pad" not in (root / "property.beancount").read_text()
    assert methods["asset_value_remove"](account=flat, date="2024-12-30")["error"]  # gone already
    _, errors, _ = loader.load_file(str(root / "main.beancount"))
    assert not errors

    before = (root / "property.beancount").read_text()
    for bad in (dict(kind="car"), dict(owner="Bank"), dict(owner='"'), dict(name=" "), dict(name="Byt \"A\""), dict(name="Byt Ružinov"),
                dict(date="2020-02-30"), dict(value="-1"), dict(value="x")):
        args = dict(kind="property", owner="Me", name="Chata", date="2020-03-01") | bad
        assert methods["asset_save"](**args)["error"], bad
    for bad in (dict(account="Assets:Me:Bank:VUB:Current"), dict(account="Assets:Transit"), dict(date="2019-01-01"),
                dict(date="2025-06-30"), dict(value="-5")):
        args = dict(account=flat, date="2026-01-31", value="1") | bad
        assert methods["asset_value"](**args)["error"], bad
    assert (root / "property.beancount").read_text() == before
    # any owner: a name the account part cannot hold also goes to km-owner; a known owner's other asset needs none
    assert methods["asset_save"](kind="property", owner="Jana Nová", name="Chata", date="2020-03-01")["saved"]
    assert methods["asset_save"](kind="other", owner="Me", name="Bicykel", date="2020-03-01")["saved"]
    text = (root / "property.beancount").read_text()
    assert text.endswith('\n2020-03-01 open Assets:Jana-Nová:Property:Chata\n  km-owner: "Jana Nová"\n  liquid: "false"\n'
                         '\n2020-03-01 open Assets:Me:Bicykel\n  liquid: "false"\n')
    d = methods["dashboard"]()
    assert d["owners"] == ["Co", "Jana Nová", "Me"]
    chata = next(a for a in d["accounts"] if a["account"] == "Assets:Jana-Nová:Property:Chata")
    assert (chata["owner"], chata["name"]) == ("Jana Nová", "Chata")


def test_debts_without_statements(ledger, tmp_path):
    """A debt that no statement shows: opened with what is owed, then a new balance; what it grew by beyond the
    payments goes to Expenses:Loans:Interest, an essential expense."""
    root = tmp_path / "ledger"
    shutil.copytree(ledger, root)
    ui = tmp_path / "ui"
    ui.mkdir()
    shutil.copy(SERVER.parent / "ui" / "i18n.json", ui)
    methods = server.make_app(root / "main.beancount", ui).state.methods
    debt = "Liabilities:Pôžička-Od-Rodičov"
    ok = {"saved": True, "error": "", "version": False}
    assert methods["asset_save"](kind="liabilities", owner="Me", name="pôžička od rodičov", date="2024-01-01",
                                 value="5000") == ok
    assert methods["asset_value"](account=debt, date="2024-12-31", value="5100") == ok
    text = (root / "property.beancount").read_text()
    assert text.endswith(f'\n2024-01-01 open {debt}\n2024-01-01 * "pôžička od rodičov" "Value when acquired"\n'
                         f'  {debt}  -5000.00 EUR\n  Equity:Opening-Balances\n'
                         '\n2000-01-01 open Expenses:Loans:Interest  ; a debt\'s interest and fees\n  km-role: "interest"\n  need: "essential"\n'
                         f'\n2024-12-31 pad {debt} Expenses:Loans:Interest\n2025-01-01 balance {debt}  -5100.00 EUR\n')
    _, errors, _ = loader.load_file(str(root / "main.beancount"))
    assert not errors
    listed = methods["transactions"](start="2024-01", end="2024-12", account=debt)
    assert listed["valued"] and [r["amount"] for r in listed["rows"]] == [-5000.0, -100.0]
    assert methods["entry"](hash=listed["rows"][1]["hash"])["revalued"]["value"] == 5100.0  # what is owed
    d = methods["dashboard"](period="2024-12")
    assert next(a for a in d["accounts"] if a["account"] == debt)["kind"] == "liabilities"
    assert d["flows"]["Expenses:Loans:Interest"][-1] == 100.0


def test_investment_with_a_ticker(ledger, tmp_path):
    """An investment is a platform: it starts with units of a ticker at their value then, at cost; the ticker's
    commodity gets `ticker:` for kingsmint rates. A new price replaces the app's price of that day; the units stay and
    the net worth counts them at the last price."""
    root = tmp_path / "ledger"
    shutil.copytree(ledger, root)
    ui = tmp_path / "ui"
    ui.mkdir()
    shutil.copy(SERVER.parent / "ui" / "i18n.json", ui)
    methods = server.make_app(root / "main.beancount", ui).state.methods
    xtb = "Assets:Me:Investments:Xtb"
    ok = {"saved": True, "error": "", "version": False}
    assert methods["asset_save"](kind="investments", owner="Me", name="xtb", date="2024-01-15",
                                 value="1104,6", ticker=" vwce.de ", units="10,5") == ok
    assert methods["asset_value"](account=xtb, date="2024-12-31", value="1", ticker="VWCE.DE") == ok
    assert methods["asset_value"](account=xtb, date="2024-12-31", value="120", ticker="VWCE.DE") == ok  # replaces it
    text = (root / "property.beancount").read_text()
    assert text.endswith(f'\n2024-01-15 open {xtb} "FIFO"\n  liquid: "false"\n'
                         '2024-01-15 commodity VWCE.DE\n  ticker: "VWCE.DE"\n'
                         '2024-01-15 * "xtb" "Value when acquired"\n'
                         f'  {xtb}  10.5 VWCE.DE {{{{1104.60 EUR}}}}\n  Equity:Opening-Balances\n'
                         '\n2024-12-31 price VWCE.DE  120.00 EUR\n')
    _, errors, _ = loader.load_file(str(root / "main.beancount"))
    assert not errors
    info = methods["transactions"](start="2024-01", end="2024-12", account=xtb)
    assert info["tickers"] == ["VWCE.DE"] and info["investment"] and info["valued"]
    d = methods["dashboard"](period="2024-12")
    mine = next(a for a in d["accounts"] if a["account"] == xtb)
    assert mine["valued"] and mine["history"][-1] == 1260.0 and mine["history"][-12] == 1104.6  # 10.5 × 120, × 105.2
    for bad in (dict(kind="property"), dict(ticker="1X"), dict(ticker="EUR"), dict(ticker="usd"), dict(units="0"),
                dict(units="x"), dict(value="")):
        args = dict(kind="investments", owner="Me", name="Iný fond", date="2024-01-15", value="1", ticker="X",
                    units="1") | bad
        assert methods["asset_save"](**args)["error"], bad
    assert methods["asset_value"](account=xtb, date="2024-12-31", value="1", replace="2024-12-31",
                                  ticker="VWCE.DE")["error"]
    assert methods["asset_value"](account=xtb, date="2024-12-31", value="1")["error"]  # which ticker's price
    with (root / "property.beancount").open("a") as f:  # a price written by hand, with its own metadata
        f.write('\n2025-01-31 price VWCE.DE  99 EUR\n  source: "broker"\n')
    methods = server.make_app(root / "main.beancount", ui).state.methods
    before = (root / "property.beancount").read_text()
    assert "Fava" in methods["asset_value"](account=xtb, date="2025-01-31", value="100", ticker="VWCE.DE")["error"]
    assert (root / "property.beancount").read_text() == before


def test_trades_on_an_investment(ledger, tmp_path):
    """Money paid to a platform, then buys and a sale of tickers on it, as the broker import books them: the units at
    their cost, the fee as an expense, a sale's gain as income, first in first out; and the units held now, bought
    for the platform's money."""
    root = tmp_path / "ledger"
    shutil.copytree(ledger, root)
    ui = tmp_path / "ui"
    ui.mkdir()
    shutil.copy(SERVER.parent / "ui" / "i18n.json", ui)
    methods = server.make_app(root / "main.beancount", ui).state.methods
    xtb = "Assets:Me:Investments:Xtb"
    assert methods["asset_save"](kind="investments", owner="Me", name="Xtb", date="2024-01-01")["saved"]
    with (root / "property.beancount").open("a") as f:  # a deposit from the bank, as a categorized payment gives
        f.write(f'\n2024-01-05 * "Xtb" "Deposit"\n  {xtb}  1000.00 EUR\n  Equity:Opening-Balances\n')
    methods = server.make_app(root / "main.beancount", ui).state.methods
    trade = lambda **k: methods["asset_trade"](**({"account": xtb, "ticker": "VWCE.DE"} | k))  # noqa: E731
    assert trade(date="2024-01-10", units="3", total="362,40", fee="1") == {"saved": True, "error": "", "version": False}
    assert trade(date="2024-02-10", units="2", total="300")["saved"]
    assert trade(date="2024-02-11", units="4", total="5000")["error"]  # 336.60 EUR left
    assert trade(date="2024-02-11", units="4", total="5000", outside=True)["saved"]  # paid from outside
    assert trade(date="2024-03-10", units="-4", total="600", fee="1")["saved"]
    assert trade(date="2024-03-11", units="-6", total="1")["error"]  # holds 5
    assert trade(date="2024-03-12", units="7", now=True, ticker="CSPX")["saved"]  # 7 more for the 935.60 EUR left
    assert trade(date="2024-03-13", units="5", now=True)["error"]  # holds 5 already
    assert trade(date="2024-03-13", units="6", now=True)["error"]  # no money left
    assert trade(date="2024-03-13", units="0", total="1")["error"] and trade(date="2024-03-13", units="1")["error"]
    assert trade(date="2024-03-13", units="1", total="1", ticker="USD")["error"]
    _, errors, _ = loader.load_file(str(root / "main.beancount"))
    assert not errors
    text = (root / "property.beancount").read_text()
    assert '\n2000-01-01 open Expenses:Investments:Fees  ; an investment\'s fees\n  km-role: "investment-fees"\n  need: "income-linked"\n' in text
    assert '2024-03-10 * "Xtb" "Sell 4 VWCE.DE"\n  Assets:Me:Investments:Xtb  -4 VWCE.DE {} @@ 600.00 EUR\n' in text
    assert '2024-03-12 commodity CSPX\n  ticker: "CSPX"\n2024-03-12 * "Xtb" "Units now 7 CSPX"\n' in text
    flows = methods["dashboard"](period="2024-03")["flows"]
    assert flows["Income:Investments:Gains"][-1] == 87.6  # 600 for 3 at 120.80 and 1 at 150; the fee apart
    # put in: the deposit and the buy from outside; the trades on it and the sale's money stay inside
    mine = next(a for a in methods["dashboard"](period="2024-03")["accounts"] if a["account"] == xtb)
    assert mine["invested"] == 6000
    info = methods["transactions"](start="2024-01", end="2024-12", account=xtb)
    assert info["tickers"] == ["CSPX", "VWCE.DE"] and info["investment"]
    bank = "Assets:Me:Bank:VUB:Current"
    assert methods["asset_trade"](account=bank, date="2024-03-13", ticker="X", units="1", total="1")["error"]


def test_trades_in_any_order(ledger, tmp_path):
    """One copies a platform's history in any order: a trade on a day before others may take only the units and the
    money the later ones leave; a change Beancount could not book (it would drop the later sale) is not written. An
    investment opened without "FIFO" refuses a sale of one of several lots."""
    root = tmp_path / "ledger"
    shutil.copytree(ledger, root)
    ui = tmp_path / "ui"
    ui.mkdir()
    shutil.copy(SERVER.parent / "ui" / "i18n.json", ui)
    xtb, old = "Assets:Me:Investments:Xtb", "Assets:Me:Investments:Old"
    with (root / "property.beancount").open("a") as f:
        f.write(f'\n2024-01-01 open {xtb} "FIFO"\n2024-01-01 open {old}\n'
                f'2024-01-05 * "Xtb" "Deposit"\n  {xtb}  1000.00 EUR\n  {old}  1000.00 EUR\n'
                '  Equity:Opening-Balances\n')
    methods = server.make_app(root / "main.beancount", ui).state.methods
    trade = lambda **k: methods["asset_trade"](**({"account": xtb, "ticker": "VWCE.DE"} | k))  # noqa: E731
    assert trade(date="2024-01-10", units="5", total="500")["saved"]
    assert trade(date="2024-03-10", units="-5", total="600")["saved"]
    before = (root / "property.beancount").read_text()
    assert "later" in trade(date="2024-02-01", units="-3", total="330")["error"]  # the March sale needs all 5
    assert trade(date="2024-03-01", units="900", total="900")["error"]  # 500 EUR left until the March sale
    assert "later" in trade(date="2024-03-01", units="4", total="501")["error"]
    assert trade(date="2024-03-01", units="4", total="500")["saved"]
    assert (root / "property.beancount").read_text() != before
    for day, total in (("2024-01-10", "100"), ("2024-02-10", "200")):
        assert methods["asset_trade"](account=old, date=day, ticker="X.DE", units="1", total=total)["saved"]
    assert "FIFO" in methods["asset_trade"](account=old, date="2024-03-01", ticker="X.DE", units="-1",
                                            total="300")["error"]
    _, errors, _ = loader.load_file(str(root / "main.beancount"))
    assert not errors


def test_a_value_that_cannot_be_entered(ledger, tmp_path):
    """The value an asset has already (a pad with nothing to pad breaks the ledger), and an account in another
    currency (a EUR mortgage of a CZK ledger: not a ticker, its price would be the rate of EUR) are refused, and the
    file stays."""
    root = tmp_path / "ledger"
    shutil.copytree(ledger, root)
    ui = tmp_path / "ui"
    ui.mkdir()
    shutil.copy(SERVER.parent / "ui" / "i18n.json", ui)
    methods = server.make_app(root / "main.beancount", ui).state.methods
    flat = "Assets:Me:Property:Byt"
    assert methods["asset_save"](kind="property", owner="Me", name="Byt", date="2020-03-01", value="1000")["saved"]
    assert methods["asset_save"](kind="liabilities", owner="Me", name="Pôžička", date="2020-03-01")["saved"]
    assert methods["asset_value"](account="Liabilities:Pôžička", date="2020-06-30", value="0")["error"]  # owes 0 already
    assert methods["asset_value"](account=flat, date="2024-12-31", value="1000")["error"]
    assert methods["asset_value"](account=flat, date="2024-12-31", value="1200")["saved"]
    # the same as the value it replaces is no change of the ledger: refused, as it would be the value before it
    assert methods["asset_value"](account=flat, date="2024-12-31", value="1000", replace="2024-12-31")["error"]
    assert methods["asset_value"](account=flat, date="2024-12-31", value="1300", replace="2024-12-31")["saved"]
    # moved after a later value: the balance there is that value's, not what the stale padding gives
    assert methods["asset_value"](account=flat, date="2025-01-31", value="1500")["saved"]
    assert methods["asset_value"](account=flat, date="2025-03-31", value="1500", replace="2024-12-31")["error"]
    assert methods["asset_value"](account=flat, date="2025-03-31", value="1600", replace="2024-12-31")["saved"]
    with (root / "property.beancount").open("a") as f:
        f.write("\n2020-01-01 open Liabilities:Hypoteka-Eur USD\n")
    before = (root / "property.beancount").read_text()
    methods = server.make_app(root / "main.beancount", ui).state.methods
    assert methods["transactions"](start="2024-01", end="2024-12", account="Liabilities:Hypoteka-Eur")["tickers"] == []
    assert "Fava" in methods["asset_value"](account="Liabilities:Hypoteka-Eur", date="2024-12-31", value="5")["error"]
    assert (root / "property.beancount").read_text() == before
    _, errors, _ = loader.load_file(str(root / "main.beancount"))
    assert not errors


def test_prices_once(tmp_path, monkeypatch):
    """The price refresh saves prices.beancount as its own version, and tries again after a failure or a ticker Yahoo
    did not answer for."""
    from kingsmint import rates
    saved = []
    monkeypatch.setattr(server.versions, "save_prices", saved.append)
    lock = threading.Lock()
    monkeypatch.setattr(rates, "write", lambda root: ["X.DE: Yahoo Finance does not know it"])
    assert server.prices_once(tmp_path, lock) is False and saved == [tmp_path]
    monkeypatch.setattr(rates, "write", lambda root: [f"VWCE.DE: Yahoo Finance did not answer; {rates.AGAIN}"])
    assert server.prices_once(tmp_path, lock) is True
    monkeypatch.setattr(rates, "write", lambda root: (_ for _ in ()).throw(RuntimeError("cannot download")))
    assert server.prices_once(tmp_path, lock) is True and len(saved) == 2


def test_budgets_in_the_overview(tmp_path, monkeypatch):
    """The budgets go with the overview: the forms only when main.beancount loads budgets.beancount, and a budgets
    failure leaves the rest of the overview."""
    ui = tmp_path / "ui"
    ui.mkdir()
    shutil.copy(SERVER.parent / "ui" / "i18n.json", ui)
    main = 'option "operating_currency" "EUR"\n2000-01-01 open Assets:Cash EUR\n2000-01-01 open Expenses:Food\n'
    (tmp_path / "main.beancount").write_text(main)
    (tmp_path / "budgets.beancount").write_text("")
    methods = server.make_app(tmp_path / "main.beancount", ui).state.methods
    assert methods["budgets"]()["file"] is False  # there, but not included: what the app wrote would not count
    (tmp_path / "main.beancount").write_text(main + 'include "budgets.beancount"\n')
    methods = server.make_app(tmp_path / "main.beancount", ui).state.methods
    assert methods["budgets"]()["file"] is True

    import budgets

    monkeypatch.setattr(budgets, "overview", lambda *a: 1 / 0)
    d = methods["dashboard"]()
    assert d["budgets"]["errors"] == ["Budgets: division by zero"] and "runway" in d


def test_runway_once_per_load(monkeypatch):
    """A switch of the period asks the overview again with the same entries: the runway's queries run once; a ledger
    loaded again (new entries) or another day runs them again."""
    import dashboard  # the module server.py uses: server/ is on sys.path

    calls = []
    monkeypatch.setattr(dashboard, "compute_runway", lambda entries, *a: calls.append(entries) or len(calls))
    monkeypatch.setattr(dashboard, "_last_runway", (None, None, None, None))
    entries, reloaded = [], []
    assert dashboard.runway(entries, [], {}, "EUR") == dashboard.runway(entries, [], {}, "EUR") == 1
    assert dashboard.runway(reloaded, [], {}, "EUR") == 2
    assert calls == [entries, reloaded] and calls[0] is entries

    later = types.SimpleNamespace(date=types.SimpleNamespace(today=lambda: dt.date(2099, 1, 1)))
    monkeypatch.setattr(dashboard, "dt", later)  # another day, for dashboard only
    assert dashboard.runway(reloaded, [], {}, "EUR") == 3


def test_parsed_query_runs_again():
    """A query parsed once (dashboard.parsed) runs on other entries as a query parsed again: the compiler keeps no
    state in the parsed query."""
    import beanquery
    import dashboard

    bql = "SELECT account, sum(position) WHERE account ~ '^Assets:' GROUP BY account ORDER BY account"
    assert dashboard.parsed(bql) is dashboard.parsed(bql)
    for n in (1, 2):
        entries, errors, options = loader.load_string(
            f'2024-01-01 open Assets:A\n2024-01-01 open Assets:B\n2024-01-01 open Income:X\n'
            f'2024-01-02 * "x"\n  Assets:A  {n} EUR\n  Income:X\n2024-01-03 * "y"\n  Assets:B  {10 * n} EUR\n  Income:X\n')
        conn = beanquery.connect("beancount:", entries=entries, errors=errors, options=options)
        assert conn.execute(dashboard.parsed(bql)).fetchall() == conn.execute(bql).fetchall()


def test_a_change_the_ledger_cannot_book_is_not_written(ledger, tmp_path, monkeypatch):
    """A change that parses but gives the ledger a new error (a sale of more than held: Beancount drops the entry) is
    not written: the files stay as they were, and no version is saved."""
    root = tmp_path / "ledger"
    shutil.copytree(ledger, root)
    ui = tmp_path / "ui"
    ui.mkdir()
    shutil.copy(SERVER.parent / "ui" / "i18n.json", ui)
    methods = server.make_app(root / "main.beancount", ui).state.methods
    before = (root / "property.beancount").read_text()

    def breaks(root, entries, currency, *args):
        with (root / "property.beancount").open("a") as f:
            f.write('\n2024-01-01 * "x"\n  Assets:Me:Bank:VUB:Current  -1 VWCE.DE {}\n  Equity:Opening-Balances\n')
        return "Broken"
    monkeypatch.setattr(server.edit, "revalue", breaks)
    r = methods["asset_value"](account="Assets:Me:Bank:VUB:Current", date="2024-01-01", value="1")
    assert r["error"].startswith("The ledger would not take it") and "saved" not in r
    assert (root / "property.beancount").read_text() == before


def card_payments() -> str:
    """A ledger, the bank's posting first as the import writes it, with a bank's generic payee ("Card payment", its narrations many and in many categories) and a
    landlord's (many narrations, one category)."""
    shops = ["SHOP ONE  CITY12:30", "Nákup: Fuel 1,  Street 1, City, dne 1.1.2026, částka 10 CZK"]
    shops += ["MCDONALD'S"] + [f"Shop {i}" for i in range(8)]
    cats = ["Food", "Fuel", "Books", "Fun"]
    text = "option \"operating_currency\" \"EUR\"\n2026-01-01 open Assets:Bank\n2026-01-01 open Expenses:Rent\n"
    text += "".join(f"2026-01-01 open Expenses:{c}\n" for c in cats)
    for i, n in enumerate(shops):
        text += f'2026-01-{i + 2:02d} * "Card payment" "{n}"\n  Assets:Bank\n  Expenses:{cats[i % 4]}  1 EUR\n'
        text += f'2026-01-{i + 2:02d} * "Landlord" "Rent {i}"\n  Assets:Bank\n  Expenses:Rent  2 EUR\n'
    text += '2026-01-20 * "Card payment" "Shop One City 09:15"\n  Assets:Bank\n  Expenses:Food  3 EUR\n'
    return text


def test_shop_of_a_generic_payee():
    """A generic payee is named by the shop in the narration; the landlord keeps the payee."""
    import dashboard

    entries, errors, options = loader.load_string(card_payments())
    assert not errors, errors
    assert dashboard.generic_payees(entries) == {"Card payment"}
    r = dashboard.transactions(entries, options, lambda c, d: None, "2026-01", "2026-01")
    named = {(x["title"], x["kind"]) for x in r["rows"]}
    assert {("Shop One City", "Card payment"), ("Fuel 1", "Card payment"), ("Mcdonald's", "Card payment"),
            ("Landlord", None)} <= named
    one = next(m for m in r["merchants"] if m["payee"] == "Shop One City")
    assert (one["count"], one["amount"]) == (2, -4.0)  # the shop's payments together, not all card payments
    last = next(e for e in entries if getattr(e, "narration", "") == "Shop One City 09:15")
    x = dashboard.entry(last, entries, options, lambda c, d: None, statement=False)
    assert (x["title"], x["kind"], len(x["history"])) == ("Shop One City", "Card payment", 2)


def test_categories_offered_by_shop(tmp_path):
    """A card payment is offered its shop's categories, not those of every card payment."""
    ui = tmp_path / "ui"
    ui.mkdir()
    shutil.copy(SERVER.parent / "ui" / "i18n.json", ui)
    (tmp_path / "main.beancount").write_text(card_payments())
    methods = server.make_app(tmp_path / "main.beancount", ui).state.methods
    rows = methods["transactions"]("2026-01", "2026-01")["rows"]
    last = next(r for r in rows if r["narration"] == "Shop One City 09:15")
    assert methods["entry"](hash=last["hash"])["suggested"] == ["Expenses:Food"]
    assert methods["transactions"]("2026-01", "2026-01")["suggested"]["Shop One City"] == ["Expenses:Food"]


def test_home_and_last():
    """The overview says where it opens (the last full month) and where the statements end."""
    import dashboard

    entries, errors, options = loader.load_string(card_payments())
    d = dashboard.overview(entries, errors, options, lambda c, day: None, "2026-01", today=dt.date(2026, 2, 5))
    assert (d["home"], d["last"]) == ("2026-01", "2026-01-20")
    d = dashboard.overview(entries, errors, options, lambda c, day: None, today=dt.date(2026, 1, 25))
    assert d["period"] == d["home"] == "2025-12"  # no period asked: the last full month


def test_categories_used_lately():
    """The picker's filler: the categories most used in the 90 days up to the last transaction, never Uncategorized."""
    import dashboard

    text = card_payments() + "2025-01-01 open Expenses:Old\n2025-01-01 open Assets:Cash\n2026-01-01 open Expenses:Uncategorized\n"
    text += "".join(f'2025-06-{d:02d} * "Old shop" ""\n  Assets:Cash\n  Expenses:Old  1 EUR\n' for d in range(1, 20))
    text += "".join(f'2026-01-{d:02d} * "New" ""\n  Assets:Bank\n  Expenses:Uncategorized  1 EUR\n' for d in range(1, 20))
    entries, errors, _ = loader.load_string(text)
    assert not errors, errors
    offer = dashboard.suggestions(entries)
    assert offer["used"][0] == "Expenses:Rent" and "Expenses:Old" not in offer["used"]
    assert "Expenses:Uncategorized" not in offer["used"] and offer["payees"]["New"] == []


def test_year_net_worth_at_year_end():
    """A year's balances are at its end, whichever year is chosen: the year that is not over makes its years before
    count only its months for the flows, not for the net worth."""
    import dashboard

    text = """
2024-01-01 open Assets:Bank EUR
2024-01-01 open Income:Salary
2024-01-01 open Expenses:Food
2024-01-05 * "Job" ""
  Assets:Bank  1000 EUR
  Income:Salary
2024-12-05 * "Job" ""
  Assets:Bank  500 EUR
  Income:Salary
2025-03-05 * "Shop" ""
  Assets:Bank  -100 EUR
  Expenses:Food
"""
    entries, errors, options = loader.load_string(text)
    assert not errors, errors
    worth = lambda d, y: d["accounts"][0]["history"][d["window"].index(y)]  # noqa: E731
    now = dashboard.overview(entries, errors, options, lambda c, day: None, unit="year", today=dt.date(2025, 6, 10))
    full = dashboard.overview(entries, errors, options, lambda c, day: None, "2024", "year", today=dt.date(2025, 6, 10))
    assert now["ends"] == ["2024-03", "2025-03"] and now["flows"]["Income"] == [1000, 0]  # the flows: Jan-Mar
    assert worth(now, "2024") == worth(full, "2024") == 1500  # the balance: December's
    assert worth(now, "2025") == 1400


def test_refunds_split_from_spending():
    """A month whose refund (a VAT refund as a negative expense) outweighs its spending: what was spent and what came
    back, by the leaf categories."""
    import dashboard

    text = """
2026-01-01 open Assets:Bank EUR
2026-01-01 open Expenses:Food
2026-01-01 open Expenses:Taxes:VAT
2026-01-01 open Expenses:Taxes:Income
2026-01-01 open Expenses:Car
2026-01-01 open Expenses:Car:Fuel
2026-01-01 open Expenses:Cash
2026-01-05 * "Station" ""
  Assets:Bank  -40 EUR
  Expenses:Car:Fuel
2026-01-07 * "ATM" ""
  Assets:Bank  -200 EUR
  Expenses:Cash
2026-02-04 * "Garage" ""
  Assets:Bank  -100 EUR
  Expenses:Car
2026-02-06 * "Market" "paid in cash"
  Expenses:Cash  -30 EUR
  Expenses:Food
2026-02-03 * "Shop" ""
  Assets:Bank  -50 EUR
  Expenses:Food
2026-02-10 * "Tax office" ""
  Assets:Bank  300 EUR
  Expenses:Taxes:VAT
2026-02-12 * "Tax office" ""
  Assets:Bank  -20 EUR
  Expenses:Taxes:Income
"""
    entries, errors, options = loader.load_string(text)
    assert not errors, errors
    d = dashboard.overview(entries, errors, options, lambda c, day: None, "2026-02")
    assert d["flows"]["Expenses"][-1] == -130
    # the parent's own 100 counts though its subaccount has postings in the window; the cash moved to Food is no refund
    # and no new spending (it was spent at the ATM): spent less refunds is the Expenses total
    assert d["split"] == {"spent": 170, "refunds": 300}


def test_psd2_methods(tmp_path, monkeypatch):
    """The inbox's banks: kingsmint psd2's state, the server set with this computer's key; the rest goes through
    psd2_client (tests/test_psd2_client.py)."""
    import keyring
    from kingsmint import importer

    (tmp_path / "main.beancount").write_text('option "title" "Test"\n')
    (tmp_path / "ui").mkdir()
    shutil.copy(SERVER.parent / "ui" / "i18n.json", tmp_path / "ui")
    monkeypatch.setattr(importer, "ROOT", tmp_path)
    store = {}
    monkeypatch.setattr(keyring, "get_password", lambda s, u: store.get((s, u)))
    monkeypatch.setattr(keyring, "set_password", lambda s, u, p: store.__setitem__((s, u), p))
    methods = server.make_app(tmp_path / "main.beancount", tmp_path / "ui").state.methods
    assert methods["psd2_status"]() == {"available": True, "default_server": "https://api.kingsmint.app", "banks": {},
                                        "server": None, "fingerprint": None, "consents": []}
    s = methods["psd2_device"]("https://API.kingsmint.example/")
    assert s["server"] == "https://api.kingsmint.example" and len(s["fingerprint"]) == 43 and len(store) == 1


def test_accounts_overview_and_accounts_from_the_bank(tmp_path, monkeypatch):
    from kingsmint import importer
    (tmp_path / "main.beancount").write_text('option "title" "Test"\ninclude "accounts.beancount"\n'
                                              '2000-01-01 open Equity:Opening-Balances\n2000-01-01 open Income:Salary\n'
                                              '2024-01-05 * "Salary"\n  Assets:Me:Bank:A:Current  100.00 EUR\n  Income:Salary\n')
    (tmp_path / "accounts.beancount").write_text('2000-01-01 open Assets:Me:Bank:A:Current EUR\n  iban: "SK0000000000000000000001"\n')
    (tmp_path / "ui").mkdir()
    shutil.copy(SERVER.parent / "ui" / "i18n.json", tmp_path / "ui")
    monkeypatch.setattr(importer, "ROOT", tmp_path)
    methods = server.make_app(tmp_path / "main.beancount", tmp_path / "ui").state.methods
    assert methods["accounts_overview"]() == [{"account": "Assets:Me:Bank:A:Current", "currency": "EUR", "balance": "100.00",
                                               "iban": "SK0000000000000000000001", "closed": False}]
    with pytest.raises(ValueError):
        methods["psd2_add_accounts"]([{"account": "Assets:x", "iban": "SK0000000000000000000002", "currency": "EUR"}])
    assert methods["psd2_add_accounts"]([{"account": "Assets:Me:Bank:A:Savings", "iban": "SK0000000000000000000002",
                                          "currency": "EUR"}]) == {"error": ""}
    names = [a["account"] for a in methods["accounts_overview"]()]
    assert names == ["Assets:Me:Bank:A:Current", "Assets:Me:Bank:A:Savings"]
    _, errors, _ = loader.load_file(str(tmp_path / "main.beancount"))
    # the pad waits for the bank's first day, which the app fetches right after
    assert [type(e).__name__ for e in errors] == ["PadError"], errors


def test_account_documents(tmp_path):
    (tmp_path / "main.beancount").write_text('option "title" "Test"\n')
    (tmp_path / "ui").mkdir()
    shutil.copy(SERVER.parent / "ui" / "i18n.json", tmp_path / "ui")
    docs = tmp_path / "documents/Assets/Me/Bank/A/Current"
    docs.mkdir(parents=True)
    for name in ("2026-09-01_2026-09-30.SK0000000000000000000001.pdf", "2026-10-01_2026-10-31.SK0000000000000000000001.pdf",
                 "2026-11-03_2026-11-03.SK0000000000000000000001.json", "2026-11-05_2026-11-05.SK0000000000000000000001.json"):
        (docs / name).write_bytes(b"x")
    methods = server.make_app(tmp_path / "main.beancount", tmp_path / "ui").state.methods
    r = methods["account_documents"]("Assets:Me:Bank:A:Current")
    assert [s["start"] for s in r["statements"]] == ["2026-10-01", "2026-09-01"] and r["statements"][0]["kind"] == "pdf"
    assert r["bank_days"] == ["2026-11-03", "2026-11-05"]
    assert r["bank_months"] == ["2026-11"] and r["with"] is None
    assert methods["account_documents"]("Assets:Me:Bank:B:Current") == {"statements": [], "bank_days": None, "bank_months": [],
                                                                       "with": None}
