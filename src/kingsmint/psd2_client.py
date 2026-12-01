"""`kingsmint psd2`: the ledger's side of the kingsmint server's PSD2 API. .kingsmint/psd2/server.json names the
server and a random id of the ledger; the device key (Ed25519) for that pair is in the system keychain, so each ledger
on a computer has its own key, and the server allowlists the key's fingerprint for one ledger. Consents are sealed by
that server and kept in .kingsmint/psd2/ (any device of the ledger can fetch with them); day files go to inbox/ for
`kingsmint import`."""
import base64
import datetime as dt
import hashlib
import http.client
import importlib.metadata
import json
import re
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from decimal import Decimal
from pathlib import Path

from . import importer

SERVICE = "kingsmint"
# Cloudflare's browser integrity check refuses Python's own user agent (error 1010)
AGENT = f"kingsmint/{importlib.metadata.version('kingsmint')}"
WAIT, POLL = 600, 3  # s: how long connect and complete wait for the user at the bank, and how often they ask
OVERLAP = 7  # days fetched again: a bank may book a payment days late, and a newer day file replaces the older one


class Psd2Error(Exception):
    pass


def b64u(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def folder() -> Path:
    return importer.ROOT / ".kingsmint" / "psd2"


def settings() -> dict:
    """{"server": url, "ledger": id} of this ledger, kept with its consents: a consent works only with the server
    that sealed it."""
    f = folder() / "server.json"
    if not f.exists():
        raise Psd2Error("this ledger has no kingsmint server: run `uv run kingsmint psd2 device SERVER`")
    return json.loads(f.read_text(encoding="utf-8"))


def origin(url: str) -> str:
    """The server's address as the server sees its own origin (lower case, no default port, no path): the DPoP proof's
    `htu` is built from it and must match."""
    u = urllib.parse.urlsplit(url.strip())
    try:
        port = u.port
    except ValueError:
        port = -1
    host = (u.hostname or "").lower()
    local = u.scheme == "http" and host in ("localhost", "127.0.0.1")
    if (u.scheme != "https" and not local) or not host or port == -1 or u.path not in ("", "/") or u.query \
            or u.fragment or u.username or u.password:
        raise Psd2Error("the kingsmint server's address is https://host (http only for localhost), without a path")
    default = {"https": 443, "http": 80}[u.scheme]
    return f"{u.scheme}://{host}{f':{port}' if port and port != default else ''}"


def set_server(url: str):
    url = origin(url)
    f = folder() / "server.json"
    old = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    if old.get("server", url) != url and any(folder().glob("*.consent")):
        print(f"WARN the consents in .kingsmint/psd2/ were sealed by {old['server']}; connect the banks again")
    folder().mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"server": url, "ledger": old.get("ledger") or b64u(secrets.token_bytes(12))},
                            indent=2) + "\n", encoding="utf-8")


def server() -> str:
    return settings()["server"]


def device_key(create=False):
    """The Ed25519 key of this device for this ledger and server, from the system keychain; a new one when `create`."""
    import keyring
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    s = settings()
    user = f"psd2 ledger {s['ledger']} {s['server']}"
    try:
        seed = keyring.get_password(SERVICE, user)
        if seed is None and create:
            seed = b64u(secrets.token_bytes(32))
            keyring.set_password(SERVICE, user, seed)
    except keyring.errors.KeyringError as e:
        raise Psd2Error(f"the system keychain is not available ({e})") from None
    if seed is None:
        raise Psd2Error("this device has no key for the server: run `uv run kingsmint psd2 device`")
    return Ed25519PrivateKey.from_private_bytes(base64.urlsafe_b64decode(seed + "=" * (-len(seed) % 4)))


def public(key) -> bytes:
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    return key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)


def fingerprint(key) -> str:
    return b64u(hashlib.sha256(public(key)).digest())


def jwt(header, payload, key) -> str:
    data = f"{b64u(json.dumps(header).encode())}.{b64u(json.dumps(payload).encode())}"
    return f"{data}.{b64u(key.sign(data.encode()))}"


class Client:
    """Signs in with a challenge, then sends each request with the token and a DPoP proof of the device key."""

    def __init__(self, base: str, key):
        self.base, self.key, self.token, self.until = base, key, None, 0.0

    def http(self, method, url, body=None, headers=None):
        req = urllib.request.Request(url, method=method, data=None if body is None else json.dumps(body).encode(),
                                     headers={"content-type": "application/json", "user-agent": AGENT, **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            try:
                err = json.loads(e.read())
            except (ValueError, OSError, http.client.HTTPException):
                err = None
            err = err if isinstance(err, dict) else {}
            # the bank's own status, for each account (`errors`) or the call (`status`): 429 is the bank's daily limit
            banks = [str(x.get("status")) for x in err.get("errors", []) if isinstance(x, dict)] \
                or ([str(err["status"])] if isinstance(err.get("status"), int) else [])
            raise Psd2Error(f"{method} {urllib.parse.urlsplit(url).path}: HTTP {e.code} {err.get('error', '')}".rstrip()
                            + (f" (bank status {', '.join(banks)})" if banks else "")
                            + (f": {err['reason']}" if isinstance(err.get("reason"), str) else "")) from None
        except urllib.error.URLError as e:
            raise Psd2Error(f"the server {self.base} is not reachable ({e.reason})") from None
        except (OSError, http.client.HTTPException, ValueError) as e:  # a timeout or a broken answer
            raise Psd2Error(f"{method} {urllib.parse.urlsplit(url).path}: no valid answer ({type(e).__name__}: {e})") from None

    def login(self):
        nonce = self.http("POST", f"{self.base}/v1/auth/challenge")["nonce"]
        signature = b64u(self.key.sign(f"kingsmint-auth-v1:{nonce}".encode()))
        try:
            t = self.http("POST", f"{self.base}/v1/auth/token",
                          {"public_key": b64u(public(self.key)), "nonce": nonce, "signature": signature})
        except Psd2Error as e:
            if "HTTP 403" in str(e) or "HTTP 401" in str(e):
                raise Psd2Error(f"the server does not know this device ({e}); its fingerprint, for the server's "
                                f"allowlist: {fingerprint(self.key)}") from None
            raise
        self.token, self.until = t["access_token"], time.time() + t["expires_in"] - 30

    def call(self, method, path, body=None):
        if not self.token or self.until < time.time():
            self.login()
        url = f"{self.base}{path}"
        u = urllib.parse.urlsplit(url)
        proof = jwt({"typ": "dpop+jwt", "alg": "EdDSA", "jwk": {"kty": "OKP", "crv": "Ed25519", "x": b64u(public(self.key))}},
                    {"htm": method, "htu": f"{u.scheme}://{u.netloc}{u.path}", "iat": int(time.time()),
                     "jti": b64u(secrets.token_bytes(16)), "ath": b64u(hashlib.sha256(self.token.encode()).digest())},
                    self.key)
        return self.http(method, url, body, {"authorization": f"DPoP {self.token}", "dpop": proof})


def client() -> Client:
    return Client(server(), device_key())


def device(url=None):
    if url:
        set_server(url)
    key = device_key(create=True)
    print(f"device key in the system keychain; fingerprint for the server's allowlist: {fingerprint(key)}")


def banks(country):
    for b in client().call("GET", f"/v1/psd2/banks?country={urllib.parse.quote(country.upper())}"):
        print(f"{b['id']}  {b['name']}{'  ' + b['bic'] if b.get('bic') else ''}")


def connect(bank_id, days=None):
    if days and not days.isdigit():
        raise Psd2Error("DAYS is a number of days")
    body = {"bank_id": bank_id, **({"history_days": int(days)} if days else {})}
    c = client()
    r = c.call("POST", "/v1/psd2/consents", body)
    print(f"consent {r['consent_id']}\nopen at the bank: {r['link']}", flush=True)
    webbrowser.open(r["link"])  # the system browser: the bank's page is not in kingsmint's hands
    print(f"waiting for the bank, up to {WAIT // 60} minutes…", flush=True)
    try:
        complete(r["consent_id"], c=c)
    except KeyboardInterrupt:
        sys.exit(f"stopped; once the bank has confirmed: uv run kingsmint psd2 complete {r['consent_id']}")


def complete(consent_id, redirected=None, c=None):
    """The consent, once the bank has confirmed it: the redirect page hands the bank's answer to the server, so the
    client waits for it; `redirected` (the page's address, with ?code=) is for when that did not work."""
    code = urllib.parse.parse_qs(urllib.parse.urlsplit(redirected).query).get("code", [None])[0] if redirected else None
    c, until = c or client(), time.monotonic() + WAIT
    while (r := c.call("POST", f"/v1/psd2/consents/{urllib.parse.quote(consent_id, safe='')}/complete",
                       {"code": code} if code else {})).get("status") == "pending":
        if code or time.monotonic() > until:
            raise Psd2Error(f"the bank has not confirmed the consent; when it has: uv run kingsmint psd2 complete {consent_id}")
        time.sleep(POLL)
    folder().mkdir(parents=True, exist_ok=True)
    f = folder() / f"{''.join(c if c.isalnum() or c in '.-' else '_' for c in consent_id)}.consent"
    f.write_text(r["consent"], encoding="utf-8")
    print(f"{r['accounts']} accounts; consent in {f.relative_to(importer.ROOT).as_posix()}")


def hint(statuses) -> str:
    """What the bank's status means for the user."""
    if "429" in statuses:
        return "; the bank's limit of daily access: fetch again tomorrow"
    if {"401", "403", "409"} & set(statuses):
        return "; the consent expired or was revoked: connect the bank again"
    return ""


def fetch(date_from=None, today=None):
    """Each consent's new day files to inbox/ (from the last fetch, OVERLAP days back), and the payments not in a day
    file yet: today's bookings and pending ones, which are never imported; a pending one may go to expected.beancount."""
    today = today or dt.date.today()
    consents = sorted(folder().glob("*.consent")) if folder().is_dir() else []
    if not consents:
        raise Psd2Error("no consent in .kingsmint/psd2/: connect a bank first (`uv run kingsmint psd2 connect`)")
    c = client()
    accounts, own = importer.load()[:2]  # iban -> account; iban -> (statements until, currency)
    inbox = importer.ROOT / "inbox"
    inbox.mkdir(exist_ok=True)
    recent, failed, ignored = [], 0, set()
    for f in consents:
        mark = f.with_suffix(".fetched")
        start = date_from or (str(dt.date.fromisoformat(mark.read_text().strip()) - dt.timedelta(OVERLAP))
                              if mark.exists() else None)
        try:
            r = c.call("POST", "/v1/psd2/transactions", {"consent": f.read_text(encoding="utf-8").strip(),
                                                         **({"date_from": start} if start else {})})
        except Psd2Error as e:
            print(f"FAIL {f.name}: {e}{hint(re.findall(r'\d{3}', str(e).partition('bank status')[2]))}")
            failed += 1
            continue
        written = 0
        for day in r["files"]:
            iban, currency, date = (str(day.get(k, "")) for k in ("iban", "currency", "date"))
            if not (re.fullmatch(r"[A-Z]{2}\d\d[A-Z0-9]{8,30}", iban) and re.fullmatch(r"[A-Z]{3}", currency)
                    and re.fullmatch(r"\d{4}-\d\d-\d\d", date)):
                print(f"WARN {f.name}: a day file with a wrong iban, currency or date from the server: not written")
                continue
            # an account the ledger does not track, or another currency of its IBAN: `import` would refuse it
            if iban not in accounts or own[iban][1] not in (None, currency):
                ignored.add((iban, currency))
                continue
            (inbox / f"{date}.{iban}.{currency}.json").write_text(
                json.dumps(day, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            written += 1
        errors = r.get("errors", [])
        for e in errors:
            print(f"WARN {f.name}: account {e.get('account')} of the consent failed (bank status {e.get('status')})"
                  f"{hint([str(e.get('status'))])}")
        if not errors:  # else the next fetch starts from the last one that got every account, with no gap
            mark.write_text(f"{today}\n", encoding="utf-8")
        print(f"ok   {f.name}: {written} day files to inbox/")
        recent += [x for x in r["recent"] if Decimal(x["amount"])]  # 0.00: a card check, not a payment
    for iban, currency in sorted(ignored):
        print(f"WARN {iban} {currency}: not an account in accounts.beancount (or not its currency): its days not written")
    recent = [x for x in recent if x["account"] in accounts]
    for x in sorted(recent, key=lambda x: (x["status"], x["date"])):
        account = accounts[x["account"]]  # the account's IBAN; x["iban"] is the counterparty's
        amount = Decimal(x["amount"])
        known = next((e for e in importer.EXPECTED if not e.matched and e.account == account and e.amount == amount
                      and e.currency == x["currency"] and abs((dt.date.fromisoformat(x["date"]) - e.date).days) <= importer.WINDOW), None)
        text = " | ".join(s for s in (x.get("payee"), x.get("narration")) if s)
        print(f"{x['status']:<8}{x['date']}  {amount:>10} {x['currency']}  {account}  {text}"
              + (f"  (expected.beancount:{known.lineno})" if known else ""))
    if any(x["status"] == "pending" for x in recent):
        print("pending: booked in a later day file; to give one a category, note or tags now, add it to expected.beancount")
    if failed:
        sys.exit(1)


def main(args):
    cmd, rest = (args[0], args[1:]) if args else ("", [])
    try:
        if cmd == "device" and len(rest) <= 1:
            device(*rest)
        elif cmd == "banks" and len(rest) == 1:
            banks(rest[0])
        elif cmd == "connect" and len(rest) in (1, 2):
            connect(*rest)
        elif cmd == "complete" and len(rest) in (1, 2):
            complete(*rest)
        elif cmd == "fetch" and len(rest) <= 1:
            if rest and not re.fullmatch(r"\d{4}-\d\d-\d\d", rest[0]):
                raise Psd2Error("the date is YYYY-MM-DD")
            fetch(*rest)
        else:
            return False
    except Psd2Error as e:
        sys.exit(f"FAIL {e}")
    return True
