"""`kingsmint sync`: the ledger's key, the encryption, the snapshot, and a phone's ops applied by the app's server.
Synthetic data; the server is a fake of its sync API."""
import io
import json
import shutil
import tarfile
import urllib.parse

import keyring
import pytest

from kingsmint import importer, psd2_client, sync_client
from test_app_server import SERVER, server


class FakeServer:
    """The kingsmint server's sync API, as psd2_client.Client.call sees it."""

    def __init__(self):
        self.snapshot, self.ops, self.n, self.phones, self.fail_delete = None, [], 0, ["ph/1"], False
        self.version, self.uploads = None, 0

    def call(self, method, path, body=None, headers=None, raw_answer=False):
        headers = headers or {}
        if (method, path) == ("GET", "/v1/sync/snapshot"):
            if self.snapshot is None:
                raise psd2_client.Psd2Error("GET /v1/sync/snapshot: HTTP 404 no snapshot yet")
            if headers.get("if-none-match") == f'"{self.version}"':
                raise psd2_client.Psd2Error("GET /v1/sync/snapshot: HTTP 304")
            assert raw_answer
            return self.snapshot
        if (method, path) == ("POST", "/v1/devices/pairing"):
            return {"code": "c0de", "expires_in": 600}
        if (method, path) == ("PUT", "/v1/sync/snapshot"):
            if "if-match" in headers and headers["if-match"] != f'"{self.version}"':
                raise psd2_client.Psd2Error("PUT /v1/sync/snapshot: HTTP 412 the snapshot changed since that version")
            self.uploads += 1
            self.snapshot, self.version = body, f"v{self.uploads}"
            return {"version": self.version}
        if method == "GET" and path.startswith("/v1/sync/ops"):
            after = path.partition("after=")[2]
            page = [o for o in self.ops if o["id"] > after][:2]  # small pages: the client reads them all
            return {"ops": page, "more": len(page) == 2}
        if (method, path) == ("GET", "/v1/devices"):
            return [{"fingerprint": "desk", "name": None, "source": "allowlist", "this": True},
                    *({"fingerprint": f, "name": "Phone", "source": "paired", "added_at": 1, "this": False} for f in self.phones)]
        if method == "DELETE" and path.startswith("/v1/devices/"):
            self.phones.remove(urllib.parse.unquote(path.rsplit("/", 1)[1]))
            return {"removed": True}
        if (method, path) == ("POST", "/v1/sync/ops/delete"):
            if self.fail_delete:
                raise psd2_client.Psd2Error("the server is not reachable")
            self.ops = [o for o in self.ops if o["id"] not in body["ids"]]
            return {"deleted": len(body["ids"])}
        raise AssertionError((method, path))

    def add(self, key, op, kind="op"):
        self.n += 1
        body = sync_client.seal(key, kind, json.dumps(op).encode())
        self.ops.append({"id": f"{self.n:012}", "device": "phone", "at": "2026-12-06T10:00:00Z",
                         "body": psd2_client.b64u(body)})


@pytest.fixture
def fake(monkeypatch, tmp_path):
    store = {}
    monkeypatch.setattr(keyring, "get_password", lambda s, u: store.get((s, u)))
    monkeypatch.setattr(keyring, "set_password", lambda s, u, p: store.__setitem__((s, u), p))
    f = FakeServer()
    monkeypatch.setattr(psd2_client, "client", lambda: f)
    return f


def use(monkeypatch, root):
    monkeypatch.setattr(importer, "ROOT", root)
    monkeypatch.setattr(importer, "LEDGER", root / "main.beancount")
    psd2_client.set_server("https://api.kingsmint.example")


def test_seal_opens_only_with_the_key_and_kind():
    key, other = b"k" * 32, b"o" * 32
    blob = sync_client.seal(key, "op", b"data")
    assert sync_client.unseal(key, "op", blob) == b"data"
    for k, kind, b in [(other, "op", blob), (key, "snapshot", blob), (key, "op", blob[:-1] + bytes([blob[-1] ^ 1])),
                       (key, "op", b"xx")]:
        with pytest.raises(psd2_client.Psd2Error):
            sync_client.unseal(k, kind, b)


def test_pair_and_push(fake, monkeypatch, tmp_path):
    use(monkeypatch, tmp_path)
    (tmp_path / "main.beancount").write_text('option "title" "T"\n')
    (tmp_path / "ledger").mkdir()
    (tmp_path / "ledger" / "2026.beancount").write_text("; a\n")
    for skipped in ("documents/a.beancount", "inbox/x.json", ".jj/repo.toml"):
        (tmp_path / skipped).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / skipped).write_text("x")
    link = sync_client.pair_link()
    payload = json.loads(sync_client.unb64u(link.split("#")[1]))
    assert payload["server"] == "https://api.kingsmint.example" and payload["code"] == "c0de"
    key = sync_client.unb64u(payload["key"])
    assert key == sync_client.ledger_key() and len(key) == 32  # the same key from now on

    assert sync_client.push().startswith("v")
    assert sync_client.push(force=False) is None  # the same files: no upload
    kept, fake.snapshot = fake.snapshot, None  # the server lost it (a restart, a new bucket)
    assert sync_client.push(force=False).startswith("v")
    assert sync_client.unseal(key, "snapshot", fake.snapshot) == sync_client.unseal(key, "snapshot", kept)
    tar = tarfile.open(fileobj=io.BytesIO(sync_client.unseal(key, "snapshot", fake.snapshot)))
    assert sorted(tar.getnames()) == [".kingsmint/psd2/server.json", "ledger/2026.beancount", "main.beancount"]
    assert sync_client.snapshot() == sync_client.snapshot()  # the same files, the same bytes

    fake.snapshot = None
    assert sync_client.main(["pair"]) and fake.snapshot  # the CLI's link comes with the phone's snapshot


def test_sync_apply(fake, monkeypatch, tmp_path, ledger):
    """The app's server applies a phone's cash payment, refuses a method a phone may not call and an op another key
    sealed, deletes them all on the server, and uploads a new snapshot with the change."""
    root = tmp_path / "ledger"
    shutil.copytree(ledger, root)
    use(monkeypatch, root)
    ui = tmp_path / "ui"
    ui.mkdir()
    shutil.copy(SERVER.parent / "ui" / "i18n.json", ui)
    methods = server.make_app(root / "main.beancount", ui).state.methods
    assert methods["sync_apply"]() == {"paired": False}  # no phone paired here yet
    assert methods["sync_status"]()["devices"][1]["fingerprint"] == "ph/1"
    pair = methods["sync_pair"]()
    assert pair["link"].startswith("https://kingsmint.app/pair#") and fake.snapshot  # the phone's first snapshot is there
    assert methods["sync_remove"](fingerprint="ph/1")["devices"] == [methods["sync_status"]()["devices"][0]]  # quoted in the path
    key = sync_client.ledger_key(create=True)
    day = methods["dashboard"]()["period"] + "-20"
    fake.add(key, {"method": "cash_save", "params": {"date": day, "amount": "4", "account": "Expenses:Gifts",
                                                      "payee": "Phone Shop"}})
    fake.add(key, {"method": "versions_restore", "params": {}})
    fake.add(b"x" * 32, {"method": "cash_save", "params": {}})
    fake.add(key, {"method": "cash_save", "params": {"date": "nope"}})
    r = methods["sync_apply"]()
    assert r["applied"] == 1 and [e["id"] for e in r["errors"]] == ["000000000002", "000000000003", "000000000004"]
    assert "cannot call versions_restore" in r["errors"][0]["error"]
    assert [o["id"] for o in fake.ops] == ["000000000003"]  # another key's: left for the computer that has the key
    assert [json.loads(line)["method"] for line in (root / sync_client.REFUSED).read_text().splitlines()] == [
        "versions_restore", "cash_save"]  # the owner can see what the ledger did not take
    fake.ops = []
    assert '"Phone Shop"' in (root / "cash.beancount").read_text()
    tar = tarfile.open(fileobj=io.BytesIO(sync_client.unseal(key, "snapshot", fake.snapshot)))
    assert '"Phone Shop"' in tar.extractfile("cash.beancount").read().decode()
    assert methods["sync_apply"]() == {"paired": True, "applied": 0, "errors": [], "version": None}  # nothing new

    # an op applied, its delete failed: the next run, and the same op sent twice, do not book it again
    pay = {"op": "o-1", "method": "cash_save", "params": {"date": day, "amount": "5", "account": "Expenses:Gifts",
                                                        "payee": "Twice Shop"}}
    fake.add(key, pay)
    fake.add(key, pay)
    fake.fail_delete = True
    with pytest.raises(psd2_client.Psd2Error):
        methods["sync_apply"]()
    fake.fail_delete = False
    assert methods["sync_apply"]()["applied"] == 0 and fake.ops == []
    tar = tarfile.open(fileobj=io.BytesIO(sync_client.unseal(key, "snapshot", fake.snapshot)))
    assert "o-1" in tar.extractfile(".kingsmint/psd2/sync-applied").read().decode().split()  # the phone sees it applied
    assert (root / "cash.beancount").read_text().count('"Twice Shop"') == 1

    # this computer fails (no space left): the op waits on the server, and is not marked applied
    def full(**params):
        raise OSError(28, "No space left on device")
    real = methods["cash_save"]
    methods["cash_save"] = full
    fake.add(key, {"op": "o-2", "method": "cash_save", "params": {"date": day, "amount": "6", "account": "Expenses:Gifts",
                                                                    "payee": "Later Shop"}})
    r = methods["sync_apply"]()
    assert r["applied"] == 0 and r["errors"][0]["waiting"] and len(fake.ops) == 1 and "o-2" not in sync_client.applied()
    methods["cash_save"] = real
    assert methods["sync_apply"]()["applied"] == 1 and fake.ops == []
    assert (root / "cash.beancount").read_text().count('"Later Shop"') == 1

    # the app closed while it wrote a cash payment: it is reported, not booked a second time
    (root / sync_client.STARTED).write_text("o-3")
    fake.add(key, {"op": "o-3", "method": "cash_save", "params": {"date": day, "amount": "7", "account": "Expenses:Gifts",
                                                                    "payee": "Closed Shop"}})
    r = methods["sync_apply"]()
    assert r["applied"] == 0 and "closed while it wrote" in r["errors"][0]["error"] and fake.ops == []
    assert '"Closed Shop"' not in (root / "cash.beancount").read_text() and not (root / sync_client.STARTED).exists()


def test_a_second_computer_never_replaces_the_phones_key(fake, monkeypatch, tmp_path):
    """The ledger on a computer without its key (another one, a reset keychain): no new key while the server has a
    snapshot, and no upload over another computer's."""
    use(monkeypatch, tmp_path)
    (tmp_path / "main.beancount").write_text('option "title" "T"\n')
    first = sync_client.push()
    monkeypatch.setattr(keyring, "get_password", lambda s, u: None)  # this computer has no key
    with pytest.raises(psd2_client.Psd2Error, match="not on this computer"):
        sync_client.push()
    with pytest.raises(psd2_client.Psd2Error, match="not on this computer"):
        sync_client.pair_link()
    assert fake.version == first


def test_push_only_over_its_own_upload(fake, monkeypatch, tmp_path):
    use(monkeypatch, tmp_path)
    (tmp_path / "main.beancount").write_text('option "title" "T"\n')
    sync_client.push()
    fake.version = "other"  # another computer with the key uploaded since
    (tmp_path / "main.beancount").write_text('option "title" "T2"\n')
    with pytest.raises(psd2_client.Psd2Error, match="another computer"):
        sync_client.push(force=False)
    fake.snapshot = fake.version = None  # the server lost it: uploaded again
    assert sync_client.push(force=False)
    (tmp_path / "main.beancount").write_text('option "title" "T3"\n')
    (tmp_path / ".kingsmint" / "writing").write_text("1\n")  # an import writes the ledger: no half-written snapshot
    assert sync_client.push(force=False) is None
