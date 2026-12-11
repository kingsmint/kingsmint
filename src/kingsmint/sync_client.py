"""`kingsmint sync`: the ledger shared with the owner's phone through the kingsmint server, end to end encrypted.

The ledger's own key (AES-256, in the system keychain) encrypts everything; the server keeps only ciphertext and never
gets the key, which reaches a phone only in the pairing link (its QR code). This computer uploads a snapshot of the
ledger's text files; a phone sends its changes as ops, {"method", "params"} of the app's methods, which the app applies
here (app/server/server.py, sync_apply) and then deletes on the server."""
import gzip
import hashlib
import io
import json
import secrets
import sys
import tarfile
import urllib.parse
from pathlib import Path

from . import importer, psd2_client
from .psd2_client import Psd2Error, b64u

FORMAT = b"KM1"  # then a 12-byte nonce and the AES-GCM ciphertext; the kind ("snapshot", "op") is the associated data
SKIP = {"documents", "inbox", ".venv", ".jj", ".git", ".claude", "node_modules", "__pycache__"}
SUFFIXES = {".beancount", ".toml", ".consent", ".json"}
# the phones' op ids applied here, in the snapshot: a phone applies its own ops to its copy at once, and after a new
# snapshot applies again only those the snapshot does not have yet
APPLIED = Path(".kingsmint") / "psd2" / "sync-applied"


def ledger_key(create=False) -> bytes:
    """The ledger's key from the system keychain; a new one when `create`."""
    import keyring

    s = psd2_client.settings()
    user = f"sync ledger {s['ledger']} {s['server']}"
    try:
        key = keyring.get_password(psd2_client.SERVICE, user)
        if key is None and create:
            key = b64u(secrets.token_bytes(32))
            keyring.set_password(psd2_client.SERVICE, user, key)
    except keyring.errors.KeyringError as e:
        raise Psd2Error(f"the system keychain is not available ({e})") from None
    if key is None:
        raise Psd2Error("this ledger has no sync key: run `uv run kingsmint sync pair`")
    return unb64u(key)


def unb64u(s: str) -> bytes:
    import base64

    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def seal(key: bytes, kind: str, data: bytes) -> bytes:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    nonce = secrets.token_bytes(12)
    return FORMAT + nonce + AESGCM(key).encrypt(nonce, data, kind.encode())


def unseal(key: bytes, kind: str, blob: bytes) -> bytes:
    from cryptography.exceptions import InvalidTag
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    if not blob.startswith(FORMAT) or len(blob) < len(FORMAT) + 12 + 16:
        raise Psd2Error(f"not a kingsmint {kind}")
    try:
        return AESGCM(key).decrypt(blob[3:15], blob[15:], kind.encode())
    except InvalidTag:
        raise Psd2Error(f"a {kind} that this ledger's key does not open") from None


def snapshot() -> bytes:
    """The ledger's text files as a tar.gz, in name order and without times, so the same files give the same bytes:
    the beancount files, reports, the bank consents (sealed by the server). Not documents/ nor inbox/."""
    root = importer.ROOT
    out = io.BytesIO()
    with gzip.GzipFile(fileobj=out, mode="wb", mtime=0) as gz, tarfile.open(fileobj=gz, mode="w") as tar:
        for p in sorted(root.rglob("*")):
            rel = p.relative_to(root)
            if p.is_file() and (p.suffix in SUFFIXES or rel == APPLIED) and not SKIP & set(rel.parts):
                info = tarfile.TarInfo(rel.as_posix())
                data = p.read_bytes()
                info.size, info.mode = len(data), 0o644
                tar.addfile(info, io.BytesIO(data))
    return out.getvalue()


def pair_link() -> str:
    """A one-time pairing link for a phone (10 minutes): the server, the server's code, and the ledger's key, after
    `#`, which a browser never sends to a server."""
    code = psd2_client.client().call("POST", "/v1/devices/pairing")["code"]
    payload = {"server": psd2_client.server(), "code": code, "key": b64u(ledger_key(create=True))}
    return f"https://kingsmint.app/pair#{b64u(json.dumps(payload, separators=(',', ':')).encode())}"


def has_key() -> bool:
    """A phone was paired with this ledger on this computer (its key is here)."""
    try:
        ledger_key()
        return True
    except Psd2Error:
        return False


def push(force=True, c=None) -> str | None:
    """Uploads the ledger's snapshot; its version. Not `force`: only when the files changed since the last upload
    from this computer, or the server no longer has that upload (None then)."""
    data, key, c = snapshot(), ledger_key(create=True), c or psd2_client.client()
    # the files, the key and the server: a new key or another server uploads again
    digest = hashlib.sha256(key + psd2_client.server().encode() + data).hexdigest()
    last = psd2_client.folder() / "sync-pushed"  # no suffix: not in the snapshot; "<digest> <version>"
    was, _, version = (last.read_text() if last.exists() else "").partition(" ")
    if not force and was == digest:
        try:  # 304: the server still has it; a server that lost it (404) gets it again
            c.call("GET", "/v1/sync/snapshot", headers={"if-none-match": f'"{version}"'})
        except Psd2Error as e:
            if "HTTP 304" in str(e):
                return None
    version = c.call("PUT", "/v1/sync/snapshot", seal(key, "snapshot", data))["version"]
    last.write_text(f"{digest} {version}")
    return version


def devices() -> list[dict]:
    """The ledger's devices on the server: [{fingerprint, name, source, added_at, this}]."""
    return psd2_client.client().call("GET", "/v1/devices")


def remove(fingerprint: str):
    """Removes a paired device: its tokens stop at once. It keeps the copy it has; new data it cannot get."""
    psd2_client.client().call("DELETE", f"/v1/devices/{urllib.parse.quote(fingerprint, safe='')}")


def ops(c=None) -> list[dict]:
    """The phones' ops that wait, oldest first: [{id, device, at, op}], `op` decrypted, or `error` when it does not
    open or is not an op."""
    c, key, out, after = c or psd2_client.client(), ledger_key(), [], ""
    while True:
        page = c.call("GET", f"/v1/sync/ops{f'?after={after}' if after else ''}")
        for o in page["ops"]:
            item = {k: o[k] for k in ("id", "device", "at")}
            try:
                op = json.loads(unseal(key, "op", unb64u(o["body"])))
                if not (isinstance(op, dict) and isinstance(op.get("method"), str) and isinstance(op.get("params"), dict)):
                    raise Psd2Error("not an op")
                item["op"] = op
            except (Psd2Error, ValueError) as e:
                item["error"] = str(e)
            out.append(item)
        if not page["more"] or not page["ops"]:
            return out
        after = page["ops"][-1]["id"]


APPLIED_KEEP = 5000  # op ids remembered: far more than the server's queue holds (1000)


def applied() -> set[str]:
    """The phones' op ids (the `op` inside each op) this computer applied: an op that comes again is not applied again."""
    f = importer.ROOT / APPLIED
    return set(f.read_text().split()) if f.exists() else set()


def mark_applied(op_id: str):
    f = importer.ROOT / APPLIED
    ids = (f.read_text().split() if f.exists() else [])[-APPLIED_KEEP + 1:] + [op_id]
    f.write_text("\n".join(ids) + "\n")


def done(ids: list[str], c=None):
    """Deletes the ops this computer applied (or could not apply) from the server."""
    c = c or psd2_client.client()
    for i in range(0, len(ids), 1000):
        c.call("POST", "/v1/sync/ops/delete", {"ids": ids[i:i + 1000]})


def main(args) -> bool:
    cmd = args[0] if args else ""
    try:
        if cmd == "pair" and len(args) == 1:
            link = pair_link()
            push()  # the phone needs the snapshot under the key in the link
            print(f"open this link on the phone within 10 minutes (it holds the ledger's key):\n{link}")
        elif cmd == "push" and len(args) == 1:
            print(f"snapshot uploaded, version {push()}")
        else:
            return False
    except Psd2Error as e:
        sys.exit(f"FAIL {e}")
    return True
