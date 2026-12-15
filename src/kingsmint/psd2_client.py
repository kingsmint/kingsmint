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
        self.plan = self.features = None  # the sign-in's; features None: a server without plans (all of them)

    def http(self, method, url, body=None, headers=None, raw_answer=False):
        raw = isinstance(body, bytes)  # an encrypted sync body (sync_client)
        req = urllib.request.Request(url, method=method, data=body if raw or body is None else json.dumps(body).encode(),
                                     headers={"content-type": "application/octet-stream" if raw else "application/json",
                                              "user-agent": AGENT, **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                data = r.read()
                return data if raw_answer else json.loads(data or b"null")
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
        self.plan, self.features = t.get("plan"), t.get("features")

    def call(self, method, path, body=None, headers=None, raw_answer=False):
        if not self.token or self.until < time.time():
            self.login()
        url = f"{self.base}{path}"
        u = urllib.parse.urlsplit(url)
        proof = jwt({"typ": "dpop+jwt", "alg": "EdDSA", "jwk": {"kty": "OKP", "crv": "Ed25519", "x": b64u(public(self.key))}},
                    {"htm": method, "htu": f"{u.scheme}://{u.netloc}{u.path}", "iat": int(time.time()),
                     "jti": b64u(secrets.token_bytes(16)), "ath": b64u(hashlib.sha256(self.token.encode()).digest())},
                    self.key)
        return self.http(method, url, body, {"authorization": f"DPoP {self.token}", "dpop": proof, **(headers or {})},
                         raw_answer)


def client() -> Client:
    return Client(server(), device_key())


def device(url=None):
    if url:
        set_server(url)
    key = device_key(create=True)
    print(f"device key in the system keychain; fingerprint for the server's allowlist: {fingerprint(key)}")


def account(c=None) -> dict:
    """The plan of this device's ledger and its features ("sync", "ai", "psd2"), from the server's sign-in."""
    c = c or client()
    c.login()
    return {"plan": c.plan, "features": c.features}


def plans() -> list:
    """The subscriptions on sale: [{price, plan, name, amount (cents), currency, interval, trial_days}]."""
    c = Client(server(), None)
    return c.http("GET", f"{c.base}/v1/billing/plans")


def checkout(price) -> dict:
    """Stripe's payment page for `price` (one of plans()): {url, session_id}. The app opens the url in the system
    browser, then activates with the session id. A device of a ledger whose subscription ended signs in, so the
    ledger keeps its customer and its devices."""
    try:
        return client().call("POST", "/v1/billing/checkout", {"price": price})
    except Psd2Error as e:
        if "does not know this device" not in str(e) and "has no key" not in str(e):
            raise
    c = Client(server(), None)  # no ledger yet
    return c.http("POST", f"{c.base}/v1/billing/checkout", {"price": price})


def cancel_checkout(session_id) -> dict:
    """Closes the payment page, so that nobody pays on it later: {"status"}, "complete" when it was paid already."""
    c = Client(server(), None)
    return c.http("POST", f"{c.base}/v1/billing/checkout/cancel", {"session_id": session_id})


def activate(session_id, name) -> dict:
    """One try to join this device to the ledger of a paid checkout; its session id is also the activation code of a
    purchase on the web. {"status": "pending"} while the user pays, else {"status": "active", "plan": plan}."""
    key, session_id = device_key(create=True), session_id.strip()
    c = Client(server(), key)
    r = c.http("POST", f"{c.base}/v1/billing/activate",
               {"session_id": session_id, "public_key": b64u(public(key)), "name": name[:64],
                "signature": b64u(key.sign(f"kingsmint-activate-v1:{session_id}".encode()))})
    return {"status": "pending"} if r.get("status") == "pending" else {"status": "active", "plan": r["plan"]}


def ledgers(c=None) -> dict:
    """The ledgers of this ledger's subscription: {"limit": 3, "ledgers": [{id, added_at, this}]}; none without one."""
    return (c or client()).call("GET", "/v1/billing/ledgers")


def ledger_code() -> dict:
    """A one-time code that puts another ledger in this one's subscription: {code, expires_in}."""
    return client().call("POST", "/v1/billing/ledgers/code")


def join(code, name) -> dict:
    """This ledger in the subscription of the ledger that made `code`: {"plan": plan}. A ledger the server knows keeps
    its phones and its banks."""
    key, code = device_key(create=True), code.strip()
    c = Client(server(), key)
    r = c.http("POST", f"{c.base}/v1/billing/join",
               {"code": code, "public_key": b64u(public(key)), "name": name[:64],
                "signature": b64u(key.sign(f"kingsmint-join-v1:{code}".encode()))})
    return {"plan": r["plan"]}


def remove_ledger(ledger_id):
    """Takes a ledger out of the subscription; its files stay, sync, the banks and the AI end for it."""
    client().call("DELETE", f"/v1/billing/ledgers/{urllib.parse.quote(ledger_id, safe='')}")


def portal(c=None) -> str:
    """Stripe's customer portal for the ledger's subscription: the card, invoices, another plan, cancelling."""
    return (c or client()).call("POST", "/v1/billing/portal")["url"]


def consent_file(consent_id) -> Path:
    return folder() / f"{''.join(c if c.isalnum() or c in '.-' else '_' for c in consent_id)}.consent"


def status() -> dict:
    """The ledger's server, this device's fingerprint (None before `psd2 device`), and each consent: its bank, number
    of accounts, day of connecting and last valid day, the IBANs of its accounts (from its .json, which older consents
    lack; the IBANs come with a fetch), and its last full fetch."""
    f = folder() / "server.json"
    server_url = json.loads(f.read_text(encoding="utf-8"))["server"] if f.exists() else None
    fp = None
    if server_url:
        try:
            fp = fingerprint(device_key())
        except Psd2Error:
            pass
    consents = []
    for c in sorted(folder().glob("*.consent")) if folder().is_dir() else []:
        meta = json.loads(m.read_text(encoding="utf-8")) if (m := c.with_suffix(".json")).exists() else {}
        mark = c.with_suffix(".fetched")
        left = meta.get("left") if meta.get("left_day") == str(dt.date.today()) else None
        consents.append({"file": c.name, "bank": meta.get("bank") or c.stem, "bank_id": meta.get("bank_id"),
                         "accounts": meta.get("accounts"),
                         "connected": meta.get("connected"), "valid_until": meta.get("valid_until"),
                         "ibans": meta.get("ibans", []), "account_info": meta.get("account_info", []),
                         "next_fetch": meta.get("next_fetch"), "left": left,
                         "fetched": mark.read_text(encoding="utf-8").strip() if mark.exists() else None})
    return {"server": server_url, "fingerprint": fp, "consents": consents}


def bank_list(country, c=None) -> list:
    return (c or client()).call("GET", f"/v1/psd2/banks?country={urllib.parse.quote(country.upper())}")


def banks(country):
    for b in bank_list(country):
        print(f"{b['id']}  {b['name']}{'  ' + b['bic'] if b.get('bic') else ''}")


def start(bank_id, days=None, c=None) -> dict:
    """A consent at the bank: {consent_id, link}, the page to open in the system browser."""
    if days and not str(days).isdigit():
        raise Psd2Error("DAYS is a number of days")
    body = {"bank_id": bank_id, **({"history_days": int(days)} if days else {})}
    return (c or client()).call("POST", "/v1/psd2/consents", body)


def finish(consent_id, code=None, bank=None, today=None, c=None, bank_id=None, replaces=None) -> dict:
    """One try to complete the consent: {"status": "pending"} while the user is at the bank, else the consent is kept
    (with `bank`, its name, and `bank_id`, to renew it, in the .json beside it) and {"status": "linked", "accounts": n,
    "file": name, "valid_until": day}. `replaces`: the file of the consent this one renews, which goes away; its
    last fetch carries over, so the next fetch starts there."""
    r = (c or client()).call("POST", f"/v1/psd2/consents/{urllib.parse.quote(consent_id, safe='')}/complete",
                             {"code": code} if code else {})
    if r.get("status") == "pending":
        return {"status": "pending"}
    f = consent_file(consent_id)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(r["consent"], encoding="utf-8")
    info = r.get("account_info") or []
    write_meta(f, {"bank": bank or consent_id, "bank_id": bank_id, "accounts": r["accounts"],
                   "connected": str(today or dt.date.today()), "valid_until": r.get("valid_until"),
                   "account_info": info, "ibans": sorted({a["iban"] for a in info})})
    if replaces and (old := folder() / Path(replaces).name) != f and old.suffix == ".consent" and old.exists():
        if (mark := old.with_suffix(".fetched")).exists():
            mark.replace(f.with_suffix(".fetched"))
        old.with_suffix(".json").unlink(missing_ok=True)
        old.unlink()
    return {"status": "linked", "accounts": r["accounts"], "file": f.name, "valid_until": r.get("valid_until"),
            "account_info": info}


def write_meta(consent: Path, changes: dict):
    """The consent's .json beside it, with `changes`: what the app shows of the consent; no secret."""
    m = consent.with_suffix(".json")
    meta = json.loads(m.read_text(encoding="utf-8")) if m.exists() else {}
    m.write_text(json.dumps({**meta, **changes}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def connect(bank_id, days=None):
    c = client()
    r = start(bank_id, days, c)
    print(f"consent {r['consent_id']}\nopen at the bank: {r['link']}", flush=True)
    webbrowser.open(r["link"])  # the system browser: the bank's page is not in kingsmint's hands
    print(f"waiting for the bank, up to {WAIT // 60} minutes…", flush=True)
    try:
        complete(r["consent_id"], c=c, bank=bank_id, bank_id=bank_id)
    except KeyboardInterrupt:
        sys.exit(f"stopped; once the bank has confirmed: uv run kingsmint psd2 complete {r['consent_id']}")


def complete(consent_id, redirected=None, c=None, bank=None, bank_id=None):
    """The consent, once the bank has confirmed it: the redirect page hands the bank's answer to the server, so the
    client waits for it; `redirected` (the page's address, with ?code=) is for when that did not work."""
    code = urllib.parse.parse_qs(urllib.parse.urlsplit(redirected).query).get("code", [None])[0] if redirected else None
    c, until = c or client(), time.monotonic() + WAIT
    while (r := finish(consent_id, code, bank, c=c, bank_id=bank_id))["status"] == "pending":
        if code or time.monotonic() > until:
            raise Psd2Error(f"the bank has not confirmed the consent; when it has: uv run kingsmint psd2 complete {consent_id}")
        time.sleep(POLL)
    print(f"{r['accounts']} accounts; consent in {(folder() / r['file']).relative_to(importer.ROOT).as_posix()}")


def reason(statuses) -> str:
    """Why the bank failed, for the app to say: "limit" (its daily access), "expired" (connect it again), or ""."""
    if "429" in statuses:
        return "limit"
    if {"401", "403", "409"} & set(statuses):
        return "expired"
    return ""


def hint(statuses) -> str:
    """What the bank's status means for the user."""
    if "429" in statuses:
        return "; the bank's limit of daily access: fetch again tomorrow"
    if "425" in statuses:
        return "; the bank's balance of today is not final yet: today's payments are shown, its days come with a fetch tomorrow morning"
    if {"401", "403", "409"} & set(statuses):
        return "; the consent expired or was revoked: connect the bank again"
    return ""


def fetch_data(date_from=None, today=None, only=None, user=False) -> dict:
    """Each consent's new day files to inbox/ (from the last fetch, OVERLAP days back), and the payments not in a day
    file yet: today's bookings and pending ones, which are never imported; a pending one may go to expected.beancount.
    {"consents": [{file, error, written, warnings}], "ignored": ["IBAN CUR"], "recent": [{status, date, amount,
    currency, account, text, expected}]}; `expected`: the line in expected.beancount that already has it.
    `only`: the consent files to fetch (all by default); `user`: the user asked now (not the morning's fetch), so the
    server passes them to the bank, which lifts its daily limit where the provider can. A consent the server paused
    (a fetch in the last minutes) comes with `wait` (seconds) and nothing fetched; `left`: fetches left today, where
    the provider limits them even with the user."""
    today = today or dt.date.today()
    consents = sorted(folder().glob("*.consent")) if folder().is_dir() else []
    if not consents:
        raise Psd2Error("no consent in .kingsmint/psd2/: connect a bank first (`uv run kingsmint psd2 connect`)")
    if only is not None:
        consents = [f for f in consents if f.name in set(only)]
    c = client()
    accounts, own = importer.load()[:2]  # iban -> account; iban -> (statements until, currency)
    inbox = importer.ROOT / "inbox"
    inbox.mkdir(exist_ok=True)
    out, recent, ignored = [], [], set()
    for f in consents:
        res = {"file": f.name, "error": "", "reason": "", "written": 0, "warnings": [], "files": [], "wait": 0, "left": None}
        out.append(res)
        mark = f.with_suffix(".fetched")
        start_day = date_from or (str(dt.date.fromisoformat(mark.read_text().strip()) - dt.timedelta(OVERLAP))
                                  if mark.exists() else None)
        try:
            r = c.call("POST", "/v1/psd2/transactions", {"consent": f.read_text(encoding="utf-8").strip(),
                                                         **({"date_from": start_day} if start_day else {}),
                                                         **({"user_present": True} if user else {})})
        except Psd2Error as e:
            statuses = re.findall(r'\d{3}', str(e).partition('bank status')[2])
            res["error"], res["reason"] = f"{e}{hint(statuses)}", reason(statuses)
            continue
        if r.get("wait"):  # fetched a moment ago: the server asked the bank nothing
            res["wait"] = r["wait"]
            write_meta(f, {"next_fetch": _after(r["wait"])})
            continue
        lefts = [x["left"] for x in r.get("limits", []) if x.get("left") is not None]
        res["left"] = min(lefts) if lefts else None
        meta = {"left": res["left"], "left_day": str(today)}
        if r.get("pause"):
            meta["next_fetch"] = _after(r["pause"])
        write_meta(f, meta)
        for day in r["files"]:
            iban, currency, date = (str(day.get(k, "")) for k in ("iban", "currency", "date"))
            if not (re.fullmatch(r"[A-Z]{2}\d\d[A-Z0-9]{8,30}", iban) and re.fullmatch(r"[A-Z]{3}", currency)
                    and re.fullmatch(r"\d{4}-\d\d-\d\d", date)):
                res["warnings"].append("a day file with a wrong iban, currency or date from the server: not written")
                continue
            # an account the ledger does not track, or another currency of its IBAN: `import` would refuse it
            if iban not in accounts or own[iban][1] not in (None, currency):
                ignored.add(f"{iban} {currency}")
                continue
            (inbox / (name := f"{date}.{iban}.{currency}.json")).write_text(
                json.dumps(day, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            res["written"] += 1
            res["files"].append(name)
        errors = r.get("errors", [])
        res["warnings"] += [f"account {e.get('account')} of the consent failed (bank status {e.get('status')})"
                            f"{hint([str(e.get('status'))])}" for e in errors]
        if not errors:  # else the next fetch starts from the last one that got every account, with no gap
            mark.write_text(f"{today}\n", encoding="utf-8")
        # the consent's accounts, as far as a fetch shows them: the app puts the bank beside them
        seen = {str(d.get("iban")) for d in r["files"]} | {str(x.get("account")) for x in r["recent"]}
        old = json.loads(m.read_text(encoding="utf-8")).get("ibans", []) if (m := f.with_suffix(".json")).exists() else []
        if seen - set(old):
            write_meta(f, {"ibans": sorted(seen | set(old))})
        recent += [x for x in r["recent"] if Decimal(x["amount"]) and x["account"] in accounts]  # 0.00: a card check
    items = []
    for x in sorted(recent, key=lambda x: (x["status"], x["date"])):
        account = accounts[x["account"]]  # the account's IBAN; x["iban"] is the counterparty's
        amount = Decimal(x["amount"])
        known = next((e for e in importer.EXPECTED if not e.matched and e.account == account and e.amount == amount
                      and e.currency == x["currency"] and abs((dt.date.fromisoformat(x["date"]) - e.date).days) <= importer.WINDOW), None)
        items.append({"status": x["status"], "date": x["date"], "amount": str(amount), "currency": x["currency"],
                      "account": account, "text": " | ".join(s for s in (x.get("payee"), x.get("narration")) if s),
                      "expected": known.lineno if known else None})
    return {"consents": out, "ignored": sorted(ignored), "recent": items}


def _after(seconds) -> str:
    """The time, in UTC and ISO, `seconds` from now: when a paused consent can be fetched again."""
    return (dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=int(seconds))).isoformat(timespec="seconds")


def fetch(date_from=None, today=None):
    r = fetch_data(date_from, today, user=True)  # a command the user runs: the user is there
    for res in r["consents"]:
        if res["error"]:
            print(f"FAIL {res['file']}: {res['error']}")
            continue
        if res["wait"]:
            print(f"wait {res['file']}: fetched a moment ago; again in {(res['wait'] + 59) // 60} min")
            continue
        for w in res["warnings"]:
            print(f"WARN {res['file']}: {w}")
        print(f"ok   {res['file']}: {res['written']} day files to inbox/")
    for x in r["ignored"]:
        print(f"WARN {x}: not an account in accounts.beancount (or not its currency): its days not written")
    for x in r["recent"]:
        print(f"{x['status']:<8}{x['date']}  {Decimal(x['amount']):>10} {x['currency']}  {x['account']}  {x['text']}"
              + (f"  (expected.beancount:{x['expected']})" if x["expected"] else ""))
    if any(x["status"] == "pending" for x in r["recent"]):
        print("pending: booked in a later day file; to give one a category, note or tags now, add it to expected.beancount")
    if any(res["error"] for res in r["consents"]):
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
