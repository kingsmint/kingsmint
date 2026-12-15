"""`kingsmint psd2`: sign-in with the device key, DPoP proofs, and what fetch writes. A fake server checks the
signatures as the kingsmint server does. Synthetic data."""
import base64
import datetime as dt
import hashlib
import json
import shutil
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import keyring
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from kingsmint import importer, psd2_client

IBAN = "SK0000000000000000000001"
ACCOUNT = "Assets:Me:Bank:Current"


def unb64u(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


class Fake(BaseHTTPRequestHandler):
    """The server's protocol: a challenge signed with the device key gives a token; each call carries the token and a
    DPoP proof signed by the same key, for this method and URL."""
    allowed: set = set()
    log: list = []
    pending = 0  # completes without a code that answer "pending": the user is still at the bank

    def log_message(self, *args):
        pass

    def reply(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def body(self):
        n = int(self.headers.get("content-length") or 0)
        return json.loads(self.rfile.read(n)) if n else {}

    def authorized(self):
        assert self.headers["user-agent"].startswith("kingsmint/")
        token = self.headers["authorization"].removeprefix("DPoP ")
        h, p, s = self.headers["dpop"].split(".")
        header, claims = json.loads(unb64u(h)), json.loads(unb64u(p))
        key = Ed25519PublicKey.from_public_bytes(unb64u(header["jwk"]["x"]))
        key.verify(unb64u(s), f"{h}.{p}".encode())  # raises when it does not verify
        port = self.server.server_address[1]
        assert header["alg"] == "EdDSA" and header["typ"] == "dpop+jwt" and token == f"token-{header['jwk']['x']}"
        assert claims["htm"] == self.command and claims["htu"] == f"http://localhost:{port}{self.path.split('?')[0]}"
        assert claims["ath"] == base64.urlsafe_b64encode(hashlib.sha256(token.encode()).digest()).rstrip(b"=").decode()
        return True

    def do_GET(self):
        if self.path == "/v1/billing/plans":  # no sign-in: the device has no ledger yet
            return self.reply(200, [{"price": "kingsmint_year", "plan": "kingsmint", "name": "Kingsmint", "amount": 4900,
                                     "currency": "eur", "interval": "year", "trial_days": 30}])
        assert self.authorized()
        if self.path == "/v1/billing/ledgers":
            return self.reply(200, {"limit": 3, "ledgers": [{"id": "l-1", "added_at": "2026-12-01T00:00:00Z", "this": True}]})
        self.reply(200, [{"id": "p:BANK_X", "name": "Example Bank", "bic": "EXAMSKBX"}])

    def do_DELETE(self):
        assert self.authorized()
        Fake.log.append((self.path, None))
        self.reply(200, {"ok": True})

    def do_POST(self):
        b = self.body()
        Fake.log.append((self.path, b))
        if self.path == "/v1/auth/challenge":
            return self.reply(200, {"nonce": "n-1"})
        if self.path == "/v1/auth/token":
            key = Ed25519PublicKey.from_public_bytes(unb64u(b["public_key"]))
            key.verify(unb64u(b["signature"]), f"kingsmint-auth-v1:{b['nonce']}".encode())
            fp = base64.urlsafe_b64encode(hashlib.sha256(unb64u(b["public_key"])).digest()).rstrip(b"=").decode()
            if fp not in Fake.allowed:
                return self.reply(403, {"error": "unknown device"})
            return self.reply(200, {"access_token": f"token-{b['public_key']}", "expires_in": 900, "plan": "kingsmint",
                                    "features": ["sync"]})
        if self.path == "/v1/billing/checkout":
            assert b == {"price": "kingsmint_year"}
            return self.reply(200, {"url": "https://checkout.test/pay", "session_id": "cs_test_1"})
        if self.path == "/v1/billing/checkout/cancel":
            return self.reply(200, {"status": "expired"} if b == {"session_id": "cs_test_1"} else {})
        if self.path == "/v1/billing/activate":
            key = Ed25519PublicKey.from_public_bytes(unb64u(b["public_key"]))
            key.verify(unb64u(b["signature"]), f"kingsmint-activate-v1:{b['session_id']}".encode())
            assert b["session_id"] == "cs_test_1" and b["name"] == "desk"
            if Fake.paying:
                Fake.paying -= 1
                return self.reply(202, {"status": "pending"})
            Fake.allowed.add(base64.urlsafe_b64encode(hashlib.sha256(unb64u(b["public_key"])).digest()).rstrip(b"=").decode())
            return self.reply(201, {"fingerprint": "fp", "plan": "kingsmint"})
        if self.path == "/v1/billing/join":
            key = Ed25519PublicKey.from_public_bytes(unb64u(b["public_key"]))
            key.verify(unb64u(b["signature"]), f"kingsmint-join-v1:{b['code']}".encode())
            if b["code"] != "code-1":
                return self.reply(401, {"error": "unknown or expired code"})
            Fake.allowed.add(base64.urlsafe_b64encode(hashlib.sha256(unb64u(b["public_key"])).digest()).rstrip(b"=").decode())
            return self.reply(201, {"fingerprint": "fp", "plan": "kingsmint"})
        assert self.authorized()
        if self.path == "/v1/billing/ledgers/code":
            return self.reply(200, {"code": "code-1", "expires_in": 600})
        if self.path == "/v1/billing/portal":
            return self.reply(200, {"url": "https://billing.test/session"})
        if self.path == "/v1/psd2/consents":
            return self.reply(200, {"consent_id": "p:c-1", "link": "https://bank.test/consent"})
        if self.path == "/v1/psd2/consents/p%3Ac-1/complete":
            assert b in ({"code": "abc"}, {})
            if not b and Fake.pending:
                Fake.pending -= 1
                return self.reply(202, {"status": "pending"})
            return self.reply(200, {"consent": "sealed-blob", "accounts": 1, "valid_until": "2027-05-05"})
        if self.path == "/v1/psd2/consents/p%3Ac-2/complete":
            return self.reply(409, {"error": "the bank refused the consent", "status": "failed", "reason": "access_denied"})
        if self.path == "/v1/psd2/transactions" and b["consent"] == "expired":  # every account failed at the bank
            return self.reply(502, {"error": "the bank data provider failed", "errors": [{"account": 0, "status": 401}]})
        if self.path == "/v1/psd2/transactions" and b["consent"] == "paused":
            return self.reply(200, {"files": [], "recent": [], "errors": [], "limits": [], "wait": 600})
        if self.path == "/v1/psd2/transactions" and b["consent"] == "limited":
            return self.reply(200, {"files": [], "recent": [], "errors": [], "limits": [{"account": 0, "left": 2}], "pause": 900})
        if self.path == "/v1/psd2/transactions" and b["consent"] == "partial":
            day = {"format": "kingsmint-psd2", "version": 1, "iban": IBAN, "currency": "EUR", "date": "2026-11-05",
                   "balance": "1.00", "transactions": []}
            return self.reply(200, {"recent": [], "errors": [{"account": 1, "status": 429}], "files": [
                day, {**day, "iban": "SK0000000000000000000003"}, {**day, "currency": "USD"},
                {**day, "date": "../../x"}]})
        if self.path == "/v1/psd2/transactions":
            assert b["consent"] == "sealed-blob"
            day = {"format": "kingsmint-psd2", "version": 1, "iban": IBAN, "currency": "EUR", "date": "2026-11-05",
                   "balance": "87.70", "transactions": [{"amount": "-12.30", "payee": "SHOP"}]}
            other = "SK0000000000000000000002"
            return self.reply(200, {"files": [day], "errors": [], "recent": [
                {"account": IBAN, "currency": "EUR", "date": "2026-11-06", "status": "pending", "amount": "-4.00",
                 "payee": "BAKERY", "iban": other},
                {"account": IBAN, "currency": "EUR", "date": "2026-11-06", "status": "pending", "amount": "-9.90",
                 "payee": "CAFE"},
                {"account": IBAN, "currency": "EUR", "date": "2026-11-06", "status": "pending", "amount": "0.00"}]})
        self.reply(404, {"error": "no route"})


@pytest.fixture
def server(tmp_path, monkeypatch):
    shutil.copytree(Path(__file__).parent.parent / "template", tmp_path, dirs_exist_ok=True)
    with (tmp_path / "accounts.beancount").open("a", encoding="utf-8") as f:
        f.write(f'2000-01-01 open {ACCOUNT} EUR\n  iban: "{IBAN}"\n2000-01-01 open Expenses:Food\n')
    with (tmp_path / "expected.beancount").open("a", encoding="utf-8") as f:
        f.write(f'\n2026-11-05 custom "expected" {ACCOUNT} -9.90 EUR Expenses:Food\n')
    monkeypatch.setattr(importer, "ROOT", tmp_path)
    monkeypatch.setattr(importer, "LEDGER", tmp_path / "main.beancount")
    store = {}
    monkeypatch.setattr(keyring, "get_password", lambda s, u: store.get((s, u)))
    monkeypatch.setattr(keyring, "set_password", lambda s, u, p: store.__setitem__((s, u), p))
    httpd = ThreadingHTTPServer(("localhost", 0), Fake)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    Fake.allowed, Fake.log, Fake.pending, Fake.paying = set(), [], 0, 0
    opened = []
    monkeypatch.setattr(psd2_client.webbrowser, "open", opened.append)
    monkeypatch.setattr(psd2_client, "POLL", 0)
    Fake.opened = opened
    store["url"] = f"http://localhost:{httpd.server_address[1]}"
    yield store
    httpd.shutdown()


def test_device_connect_complete_fetch(server, tmp_path, capsys):
    url, opened = server.pop("url"), Fake.opened
    with pytest.raises(psd2_client.Psd2Error, match="run `uv run kingsmint psd2 device SERVER`"):
        psd2_client.client()
    psd2_client.main(["device", url])
    fp = capsys.readouterr().out.split()[-1]
    psd2_client.device()  # the same key again, not a new one
    assert capsys.readouterr().out.split()[-1] == fp and len(server) == 1
    assert json.loads((tmp_path / ".kingsmint/psd2/server.json").read_text())["server"] == url
    seed = next(iter(server.values()))
    assert not any(seed in f.read_text(errors="ignore") for f in tmp_path.rglob("*") if f.is_file())  # not in the ledger
    with pytest.raises(SystemExit, match=f"allowlist: {fp}"):  # not allowed yet: the fingerprint to allow
        psd2_client.main(["banks", "SK"])
    Fake.allowed.add(fp)

    psd2_client.main(["banks", "sk"])
    assert "p:BANK_X  Example Bank  EXAMSKBX" in capsys.readouterr().out
    # connect opens the bank in the browser and waits until the redirect page has handed the code to the server
    Fake.pending = 2
    psd2_client.main(["connect", "p:BANK_X"])
    assert "https://bank.test/consent" in capsys.readouterr().out and opened == ["https://bank.test/consent"]
    assert Fake.log[-4][1] == {"bank_id": "p:BANK_X"} and Fake.pending == 0
    assert (tmp_path / ".kingsmint/psd2/p_c-1.consent").read_text() == "sealed-blob"
    psd2_client.main(["complete", "p:c-1", "https://example.com/?state=x&code=abc"])  # the address, when that failed
    assert Fake.log[-1][1] == {"code": "abc"}

    psd2_client.fetch(today=dt.date(2026, 11, 6))
    out = capsys.readouterr().out
    assert json.loads((tmp_path / f"inbox/2026-11-05.{IBAN}.EUR.json").read_text())["balance"] == "87.70"
    assert "date_from" not in Fake.log[-1][1]  # the first fetch: as far back as the consent goes
    assert f"pending 2026-11-06       -4.00 EUR  {ACCOUNT}  BAKERY\n" in out  # the account, not the counterparty
    assert "-9.90 EUR" in out and "(expected.beancount:" in out.split("-9.90 EUR")[1].splitlines()[0]
    assert "0.00 EUR" not in out
    psd2_client.fetch(today=dt.date(2026, 11, 20))
    assert Fake.log[-1][1]["date_from"] == "2026-10-30"  # the last fetch, 7 days back


def test_server_address(server):
    with pytest.raises(psd2_client.Psd2Error, match="https://"):
        psd2_client.set_server("http://example.com")


def test_each_ledger_has_its_own_key(server, tmp_path, monkeypatch, capsys):
    """Two ledgers on one computer, with the same server: the server binds a key to one ledger."""
    url = server.pop("url")
    psd2_client.device(url)
    first = capsys.readouterr().out.split()[-1]
    other = tmp_path / "other"
    other.mkdir()
    monkeypatch.setattr(importer, "ROOT", other)
    psd2_client.device(url)
    assert capsys.readouterr().out.split()[-1] != first and len(server) == 2


def test_another_server_warns_about_the_consents(server, tmp_path, capsys):
    url = server.pop("url")
    psd2_client.device(url)
    ledger = json.loads((tmp_path / ".kingsmint/psd2/server.json").read_text())["ledger"]
    (tmp_path / ".kingsmint/psd2/p_c-1.consent").write_text("sealed-blob")
    psd2_client.set_server("https://kingsmint.example")
    assert "sealed by " + url in capsys.readouterr().out
    assert json.loads((tmp_path / ".kingsmint/psd2/server.json").read_text()) == {
        "server": "https://kingsmint.example", "ledger": ledger}


def ready(server, tmp_path):
    psd2_client.device(server.pop("url"))
    Fake.allowed.add(psd2_client.fingerprint(psd2_client.device_key()))


def test_a_failed_account_keeps_the_mark(server, tmp_path, capsys):
    """One account of the consent failed (the bank's daily limit): the next fetch starts where the last full one did,
    so its days are fetched later. Days of an account the ledger does not track, of another currency of the IBAN,
    or with a name that is not a day file, are not written."""
    ready(server, tmp_path)
    (tmp_path / ".kingsmint/psd2/a.consent").write_text("partial")
    (tmp_path / ".kingsmint/psd2/a.fetched").write_text("2026-11-01\n")
    psd2_client.fetch(today=dt.date(2026, 11, 6))
    out = capsys.readouterr().out
    assert "account 1 of the consent failed (bank status 429); the bank's limit of daily access" in out
    assert (tmp_path / ".kingsmint/psd2/a.fetched").read_text() == "2026-11-01\n"
    assert sorted(f.name for f in (tmp_path / "inbox").glob("*.json")) == [f"2026-11-05.{IBAN}.EUR.json"]
    assert "WARN SK0000000000000000000003 EUR: not an account" in out and f"WARN {IBAN} USD: not an account" in out
    assert "wrong iban, currency or date" in out and not list(tmp_path.glob("x*"))
    psd2_client.fetch(today=dt.date(2026, 11, 7))
    assert Fake.log[-1][1]["date_from"] == "2026-10-25"
    psd2_client.fetch("2026-01-01", today=dt.date(2026, 11, 7))  # a date given: from it
    assert Fake.log[-1][1]["date_from"] == "2026-01-01"


def test_a_failed_consent_does_not_stop_the_others(server, tmp_path, capsys):
    ready(server, tmp_path)
    (tmp_path / ".kingsmint/psd2/a.consent").write_text("expired")
    (tmp_path / ".kingsmint/psd2/b.consent").write_text("sealed-blob")
    with pytest.raises(SystemExit):
        psd2_client.fetch(today=dt.date(2026, 11, 6))
    out = capsys.readouterr().out
    assert ("FAIL a.consent: POST /v1/psd2/transactions: HTTP 502 the bank data provider failed (bank status 401); "
            "the consent expired or was revoked: connect the bank again") in out
    assert "ok   b.consent: 1 day files" in out and not (tmp_path / ".kingsmint/psd2/a.fetched").exists()


def test_an_expired_token_signs_in_again(server, tmp_path, monkeypatch):
    ready(server, tmp_path)
    c = psd2_client.client()
    c.call("GET", "/v1/psd2/banks?country=SK")
    monkeypatch.setattr(c, "until", 0.0)
    c.call("GET", "/v1/psd2/banks?country=SK")
    assert [path for path, _ in Fake.log].count("/v1/auth/token") == 2


def test_no_answer_is_an_error_not_a_traceback(server, tmp_path, monkeypatch):
    ready(server, tmp_path)

    def broken(*a, **k):
        raise TimeoutError("timed out")
    monkeypatch.setattr(psd2_client.urllib.request, "urlopen", broken)
    with pytest.raises(psd2_client.Psd2Error, match="no valid answer.*TimeoutError"):
        psd2_client.client().login()


@pytest.mark.parametrize("url, origin", [("https://Kingsmint.Example:443/", "https://kingsmint.example"),
                                         ("https://kingsmint.example:8443", "https://kingsmint.example:8443"),
                                         ("http://localhost:8788/", "http://localhost:8788")])
def test_the_address_is_the_servers_origin(url, origin):
    assert psd2_client.origin(url) == origin


@pytest.mark.parametrize("url", ["http://example.com", "https://kingsmint.example/api", "https://h?x=1", "ftp://h",
                                 "https://h:99999"])
def test_a_wrong_address_is_refused(url):
    with pytest.raises(psd2_client.Psd2Error):
        psd2_client.origin(url)


def test_days_is_a_number(server, tmp_path):
    ready(server, tmp_path)
    with pytest.raises(SystemExit, match="DAYS is a number"):
        psd2_client.main(["connect", "p:BANK_X", "abc"])


def test_connect_waits_and_the_bank_refuses(server, tmp_path, monkeypatch):
    ready(server, tmp_path)
    with pytest.raises(SystemExit, match="the bank refused the consent: access_denied"):
        psd2_client.main(["complete", "p:c-2"])
    Fake.pending = 10**6  # the user never confirms: the wait ends
    monkeypatch.setattr(psd2_client, "WAIT", 0)
    with pytest.raises(SystemExit, match="has not confirmed the consent; when it has: uv run kingsmint psd2 complete p:c-1"):
        psd2_client.main(["complete", "p:c-1"])


def test_status_for_the_app(server, tmp_path):
    """What the app shows: the server, this device's fingerprint, and each consent with its bank and last fetch."""
    url = server.pop("url")
    assert psd2_client.status() == {"server": None, "fingerprint": None, "consents": []}
    psd2_client.device(url)
    fp = psd2_client.fingerprint(psd2_client.device_key())
    Fake.allowed.add(fp)
    assert psd2_client.start("p:BANK_X")["link"] == "https://bank.test/consent"
    Fake.pending = 1
    assert psd2_client.finish("p:c-1", bank="Example Bank", today=dt.date(2026, 11, 6)) == {"status": "pending"}
    assert psd2_client.finish("p:c-1", bank="Example Bank", today=dt.date(2026, 11, 6)) == {
        "status": "linked", "accounts": 1, "file": "p_c-1.consent", "valid_until": "2027-05-05", "account_info": []}
    psd2_client.fetch_data(today=dt.date(2026, 11, 7))
    assert psd2_client.status() == {"server": url, "fingerprint": fp, "consents": [
        {"file": "p_c-1.consent", "bank": "Example Bank", "bank_id": None, "accounts": 1, "connected": "2026-11-06", "valid_until": "2027-05-05",
         "ibans": [IBAN], "account_info": [], "next_fetch": None, "left": None, "fetched": "2026-11-07"}]}


def test_a_renewed_consent_replaces_the_old_one(server, tmp_path):
    ready(server, tmp_path)
    old = tmp_path / ".kingsmint/psd2/p_old.consent"
    old.write_text("old-blob")
    old.with_suffix(".fetched").write_text("2026-11-01\n")
    old.with_suffix(".json").write_text('{"bank": "Example Bank"}')
    psd2_client.finish("p:c-1", bank="Example Bank", bank_id="p:BANK_X", replaces="p_old.consent")
    assert sorted(f.name for f in (tmp_path / ".kingsmint/psd2").iterdir()) == [
        "p_c-1.consent", "p_c-1.fetched", "p_c-1.json", "server.json"]
    assert (tmp_path / ".kingsmint/psd2/p_c-1.fetched").read_text() == "2026-11-01\n"
    assert psd2_client.status()["consents"][0]["bank_id"] == "p:BANK_X"


def test_a_paused_consent_and_the_limits(server, tmp_path, monkeypatch):
    """The server paused the consent (a fetch minutes ago): nothing is written, the mark stays, the app learns when
    to try again. A provider's limit with the user shows as fetches left today; the user's fetch says so."""
    ready(server, tmp_path)
    (tmp_path / ".kingsmint/psd2/a.consent").write_text("paused")
    (tmp_path / ".kingsmint/psd2/b.consent").write_text("limited")
    (tmp_path / ".kingsmint/psd2/a.fetched").write_text("2026-11-01\n")
    r = psd2_client.fetch_data(today=dt.date.today(), user=True)
    a, b = r["consents"]
    assert a["wait"] == 600 and a["written"] == 0 and (tmp_path / ".kingsmint/psd2/a.fetched").read_text() == "2026-11-01\n"
    assert b["left"] == 2 and Fake.log[-1][1]["user_present"] is True
    s = {c["file"]: c for c in psd2_client.status()["consents"]}
    assert s["a.consent"]["next_fetch"] and s["b.consent"]["left"] == 2 and s["b.consent"]["next_fetch"]
    assert psd2_client.fetch_data(only=["b.consent"])["consents"][0]["file"] == "b.consent"


def test_subscribe_activate_portal(server, tmp_path):
    """A purchase: the plans and the payment page need no sign-in; activating signs the session id with a new device
    key and waits while the user pays; the device then signs in with the plan's features and opens the portal."""
    psd2_client.set_server(server.pop("url"))
    assert psd2_client.plans()[0]["price"] == "kingsmint_year"
    r = psd2_client.checkout("kingsmint_year")  # no key yet: without a sign-in
    assert r == {"url": "https://checkout.test/pay", "session_id": "cs_test_1"}
    assert psd2_client.cancel_checkout("cs_test_1") == {"status": "expired"}
    assert not any(p == "/v1/auth/challenge" for p, _ in Fake.log)
    Fake.paying = 1
    assert psd2_client.activate(" cs_test_1 ", "desk") == {"status": "pending"}
    assert psd2_client.activate("cs_test_1", "desk") == {"status": "active", "plan": "kingsmint"}
    assert psd2_client.account() == {"plan": "kingsmint", "features": ["sync"]}
    assert psd2_client.portal() == "https://billing.test/session"
    Fake.log.clear()
    assert psd2_client.checkout("kingsmint_year")["session_id"] == "cs_test_1"  # subscribing again: signed in
    assert [p for p, _ in Fake.log][-1] == "/v1/billing/checkout" and Fake.log[0][0] == "/v1/auth/challenge"


def test_a_ledger_joins_anothers_subscription(server, tmp_path):
    psd2_client.set_server(server.pop("url"))
    with pytest.raises(psd2_client.Psd2Error, match="HTTP 401 unknown or expired code"):
        psd2_client.join("used", "Mac")
    assert psd2_client.join(" code-1\n", "Mac") == {"plan": "kingsmint"}  # a new device key, and the code as pasted
    assert psd2_client.ledgers()["ledgers"][0]["this"]
    assert psd2_client.ledger_code() == {"code": "code-1", "expires_in": 600}
    psd2_client.remove_ledger("l/2")
    assert Fake.log[-1][0] == "/v1/billing/ledgers/l%2F2"


def test_hint_names_a_balance_not_final():
    assert "not final" in psd2_client.hint(["425"]) and psd2_client.reason(["425"]) == ""
