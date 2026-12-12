"""`kingsmint sync`: the ledger shared with the owner's phone through the kingsmint server, end to end encrypted.

The ledger's own key (AES-256, in the system keychain) encrypts everything; the server keeps only ciphertext and never
gets the key, which reaches a phone only in the pairing link (its QR code). This computer uploads a snapshot of the
ledger's text files; a phone sends its changes as ops, {"method", "params"} of the app's methods, which the app applies
here (app/server/server.py, sync_apply) and then deletes on the server."""
import contextlib
import gzip
import hashlib
import io
import json
import secrets
import sys
import tarfile
import time
import urllib.parse
from pathlib import Path

from . import importer, merge, psd2_client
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


def writing(root) -> bool:
    """kingsmint writes the ledger's files now (merge.writing's mark, younger than 10 minutes: else from a kingsmint
    that was killed)."""
    try:
        return time.time() - (root / merge.WRITING).stat().st_mtime < 600
    except OSError:
        return False


def server_snapshot(c) -> bytes | None:
    """The snapshot on the server, sealed; None when it has none."""
    try:
        return c.call("GET", "/v1/sync/snapshot", raw_answer=True)
    except Psd2Error as e:
        if "HTTP 404" in str(e):
            return None
        raise


def upload_key(c) -> bytes:
    """The ledger's key, for an upload or a pairing; a new one only when the server has no snapshot of the ledger yet.
    A computer without the key (a second one, a reset keychain) must not upload under a new key: the phones could not
    open the snapshot, nor this computer their changes."""
    try:
        return ledger_key()
    except Psd2Error:
        if server_snapshot(c) is not None:
            if any(not d.get("this") for d in c.call("GET", "/v1/devices")):
                raise Psd2Error("the ledger's phones use a key that is not on this computer: pair the phones from the "
                                "computer that paired them, or remove them in the ledger's settings and pair them "
                                "again") from None
            # no other device can open that snapshot (a lost keychain): a new key, whose upload replaces it
            (psd2_client.folder() / "sync-pushed").unlink(missing_ok=True)
        return ledger_key(create=True)


def pair_link() -> str:
    """A one-time pairing link for a phone (10 minutes): the server, the server's code, and the ledger's key, after
    `#`, which a browser never sends to a server."""
    c = psd2_client.client()
    key = upload_key(c)
    code = c.call("POST", "/v1/devices/pairing")["code"]
    payload = {"server": psd2_client.server(), "code": code, "key": b64u(key)}
    return f"https://kingsmint.app/pair#{b64u(json.dumps(payload, separators=(',', ':')).encode())}"


def has_key() -> bool:
    """A phone was paired with this ledger on this computer (its key is here)."""
    try:
        ledger_key()
        return True
    except Psd2Error:
        return False


def opens(key: bytes, blob: bytes) -> bool:
    try:
        unseal(key, "snapshot", blob)
        return True
    except Psd2Error:
        return False


def push(force=True, c=None, lock=None, replace=False) -> str | None:
    """Uploads the ledger's snapshot; its version. Not `force`: only when the files changed since the last upload
    from this computer, or the server no longer has that upload (None then). Nothing while kingsmint writes the ledger
    (an import): the phones would get it half written. `lock`: the app's, which its changes hold while they write.
    `replace`: over another computer's upload that this key opens ("Add a phone": this computer's ledger wins)."""
    c = c or psd2_client.client()
    key = upload_key(c)
    with lock or contextlib.nullcontext():
        if writing(importer.ROOT):
            return None
        data = snapshot()
    # the files, the key and the server: a new key or another server uploads again
    digest = hashlib.sha256(key + psd2_client.server().encode() + data).hexdigest()
    # no suffix: not in the snapshot; "<digest> <version>", and while an upload runs the hash of what it sends
    last = psd2_client.folder() / "sync-pushed"
    was, version, sent = ((last.read_text() if last.exists() else "").split() + ["", "", ""])[:3]
    if not force and was == digest:
        try:  # 304: the server still has it; a server that lost it (404) gets it again
            c.call("GET", "/v1/sync/snapshot", headers={"if-none-match": f'"{version}"'})
        except Psd2Error as e:
            if "HTTP 304" in str(e):
                return None
    # only over this computer's last upload: another computer's (with the key) is never overwritten unseen
    sealed = seal(key, "snapshot", data)
    last.write_text(f"{was} {version} {hashlib.sha256(sealed).hexdigest()}")  # an answer lost on the way: still ours
    try:
        r = c.call("PUT", "/v1/sync/snapshot", sealed, headers={"if-match": f'"{version}"'} if version else None)
    except Psd2Error as e:
        if "HTTP 412" not in str(e):
            raise
        theirs = server_snapshot(c)
        if theirs is not None and hashlib.sha256(theirs).hexdigest() != sent and not (replace and opens(key, theirs)):
            raise Psd2Error("another computer uploaded this ledger for the phones since this one did: keep the ledger "
                            "on one computer, or press \"Add a phone\" on this one to upload its ledger") from None
        # the server lost it, or has this computer's upload whose answer was lost, or "Add a phone" replaces it
        r = c.call("PUT", "/v1/sync/snapshot", sealed)
    version = r["version"]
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
                data = unseal(key, "op", unb64u(o["body"]))
            except Psd2Error as e:  # another key's (another computer's), or no kingsmint op: never deleted here
                out.append({**item, "error": str(e), "foreign": True})
                continue
            try:
                op = json.loads(data)
                if not (isinstance(op, dict) and isinstance(op.get("method"), str) and isinstance(op.get("params"), dict)):
                    raise Psd2Error("not an op")
                item["op"] = op
            except (Psd2Error, ValueError) as e:
                item["error"] = str(e)
            out.append(item)
        if not page["more"] or not page["ops"]:
            return out
        after = page["ops"][-1]["id"]


# the phone edit being written now: one that a closed app left here is not written again (a cash payment twice)
STARTED = Path(".kingsmint") / "psd2" / "sync-started"
# the phones' edits that the ledger refused, one JSON line each: what the phones' owner did not get
REFUSED = Path(".kingsmint") / "psd2" / "sync-refused"
APPLIED_KEEP = 5000  # op ids remembered: far more than the server's queue holds (1000)


def applied() -> set[str]:
    """The phones' op ids (the `op` inside each op) this computer applied: an op that comes again is not applied again."""
    f = importer.ROOT / APPLIED
    return set(f.read_text().split()) if f.exists() else set()


def mark_applied(op_id: str):
    f = importer.ROOT / APPLIED
    ids = (f.read_text().split() if f.exists() else [])[-APPLIED_KEEP + 1:] + [op_id]
    f.write_text("\n".join(ids) + "\n")


def refused(op: dict, error: str):
    f = importer.ROOT / REFUSED
    with f.open("a", encoding="utf-8") as out:
        out.write(json.dumps({**op, "error": error}, ensure_ascii=False) + "\n")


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
            push(replace=True)  # the phone needs the snapshot under the key in the link
            print(f"open this link on the phone within 10 minutes (it holds the ledger's key):\n{link}")
        elif cmd == "push" and len(args) == 1:
            print(f"snapshot uploaded, version {push()}")
        else:
            return False
    except Psd2Error as e:
        sys.exit(f"FAIL {e}")
    return True
