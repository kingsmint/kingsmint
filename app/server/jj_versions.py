"""Versions of a ledger: a jj repository, colocated with git. The app saves a version before each task it gives an
agent, the agent after each change (`jj commit`), and jj snapshots the files at every jj command anyway. A restore is
a new version, so it can be undone too."""

import os
import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

# the app's own jj (a sidecar of the app), else the one on PATH
JJ = os.environ.get("KINGSMINT_JJ") or "jj"

# The files a restore leaves as they are: which kingsmint the ledger runs. Going back to the accounting of last month
# must not quietly install last month's kingsmint, whose template the ledger no longer matches.
RECEIPTS = "Expenses/Cash/"  # in documents/: the receipts of cash payments (server/edit.py add_cash)
KEEP = '~(root-file:"pyproject.toml" | root-file:"uv.lock" | root-file:".kingsmint-version" | root-file:".python-version")'
# kingsmint rates writes it again each day: its own versions, which undo and restore pass over
PRICES = "prices.beancount"
# The phones' sync state (kingsmint/sync_client.py): which phone edits this computer applied, and its last upload. Not
# part of the accounting: undo and restore leave it as it is, so an undo never takes back an applied edit's mark (the
# phone would apply the edit again) and a version with only these files changed is no change of the owner.
NOT_SYNC = ('~root-file:".kingsmint/psd2/sync-applied" & ~root-file:".kingsmint/psd2/sync-pushed"'
            ' & ~root-file:".kingsmint/psd2/sync-started" & ~root-file:".kingsmint/psd2/sync-refused"')


class VersionError(Exception):
    pass


def jj(ledger: Path, *args: str) -> str:
    # not the server's stdin: on Windows, starting a child with it waits while the RPC thread reads it (rpc.py)
    try:
        out = subprocess.run([JJ, *args, "--color", "never"], cwd=ledger, capture_output=True, text=True,
                             stdin=subprocess.DEVNULL)
    except OSError as e:  # jj does not start: a failed version, after the change was written
        raise VersionError(f"jj does not start: {e}") from None
    if out.returncode:
        raise VersionError(out.stderr.strip())
    return out.stdout


def enabled(ledger: Path) -> bool:
    return (ledger / ".jj").exists()


def init(ledger: Path, message: str) -> None:
    """Makes the ledger a jj repository whose first version, `message`, holds the files as they are. A git
    repository (a ledger of the Claude app) keeps its history."""
    if not enabled(ledger):
        jj(ledger, "git", "init", "--colocate")
        # account history exports are often larger than jj's 1 MiB default, which jj leaves out of versions
        jj(ledger, "config", "set", "--repo", "snapshot.max-new-file-size", "100MiB")
        try:
            jj(ledger, "config", "get", "user.name")
        except VersionError:
            jj(ledger, "config", "set", "--repo", "user.name", "Kingsmint")
            jj(ledger, "config", "set", "--repo", "user.email", "kingsmint@localhost")
    jj(ledger, "commit", "-m", message)


def save(ledger: Path, message: str) -> None:
    """Saves a version, also with no change: then it marks a point to return to, such as "Before importing
    statements"."""
    if not enabled(ledger):
        raise VersionError("This ledger has no versions")
    jj(ledger, "commit", "-m", message)


def save_prices(ledger: Path) -> None:
    """Saves prices.beancount alone, as the version "Prices", or into the last version when that one is "Prices" too:
    the owner's changes stay for their own version, and the history gets no "Prices" each day."""
    if not enabled(ledger) or not jj(ledger, "diff", "-r", "@", "--name-only", f'root-file:"{PRICES}"').strip():
        return
    if jj(ledger, "log", "--no-graph", "-r", "@-", "-T", "description").strip() == "Prices":
        try:  # one that jj keeps (pushed, immutable) refuses: then a new version
            jj(ledger, "squash", "--into", "@-", f'root-file:"{PRICES}"')
            return
        except VersionError:
            pass
    jj(ledger, "commit", "-m", "Prices", f'root-file:"{PRICES}"')


def save_change(ledger: Path, subject: str, parts: list[str], paths: list[str], within: float = 900) -> None:
    """Saves a version "<subject>: <parts>", or adds the change to the last version when that one is "<subject>: ..."
    too, is younger than `within` seconds, and the change touches only `paths` (relative to the ledger): a run of
    changes to one transaction is one version, which names all its parts."""
    if not enabled(ledger):
        raise VersionError("This ledger has no versions")
    head = f"{subject}: "
    last = jj(ledger, "log", "--no-graph", "-r", "@-", "-T",
              'committer.timestamp().utc().format("%s") ++ "\x1f" ++ description').strip()
    when, _, message = last.partition("\x1f")
    changed = {p.replace("\\", "/") for p in jj(ledger, "diff", "-r", "@", "--name-only", NOT_SYNC).splitlines()}
    if message.startswith(head) and "\n" not in message and when.isdigit() and changed <= set(paths) \
            and time.time() - int(when) < within:
        old = message[len(head):].split(", ")
        try:  # into the last version; one that jj keeps (pushed, immutable) refuses, and the change is a new version
            jj(ledger, "squash", "--into", "@-", "-m", head + ", ".join(dict.fromkeys(old + parts)))
            return
        except VersionError:
            pass
    jj(ledger, "commit", "-m", head + ", ".join(parts))


@dataclass
class Version:
    id: str
    date: str
    message: str
    empty: bool  # changes no file: a mark such as "Before importing statements"


def dirty(ledger: Path) -> bool:
    """Files changed since the last version, other than the sync's state."""
    return bool(jj(ledger, "diff", "-r", "@", "--name-only", NOT_SYNC).strip())


def history(ledger: Path, limit: int = 30) -> list[Version]:
    """The last `limit` versions, newest first."""
    template = ('commit_id.short(8) ++ "\\x1f" ++ committer.timestamp().local().format("%Y-%m-%d %H:%M") ++ "\\x1f" '
                '++ if(empty, "1", "0") ++ "\\x1f" ++ description ++ "\\x1e"')
    out = jj(ledger, "log", "--no-graph", "-r", "::@- ~ root()", "-n", str(limit), "-T", template)
    versions = []
    for v in out.split("\x1e"):
        fields = v.lstrip("\n").split("\x1f", 3)
        if len(fields) == 4:
            versions.append(Version(fields[0], fields[1], fields[3].strip(), fields[2] == "1"))
    return versions


@dataclass
class Restored:
    id: str
    title: str
    back: list[str]  # statements moved back to inbox/, to import again, by their name there


def restore(ledger: Path, id: str | None = None) -> Restored:
    """Returns to version `id`, or without it, undoes the last change: the files become as they were, saved as a new
    version. Changes since the last version are saved first. Statements in documents/ that the old version lacks go to inbox/; one
    whose name is taken there by another file gets a number (s-2.pdf). Receipts of cash payments go with the version."""
    if id is not None and not re.fullmatch(r"[0-9a-f]{4,}", id):
        raise VersionError(f"bad version id {id}")
    if not enabled(ledger):  # else jj finds a repository above the ledger and restores that one
        raise VersionError("This ledger has no versions")
    if dirty(ledger):
        jj(ledger, "commit", "-m", "Changes since the last version", NOT_SYNC)
    # undo goes to the version before the newest one that changed files other than the prices: marks such as "Before
    # importing statements" change nothing
    target = jj(ledger, "log", "--no-graph", "-r", id or f'latest(::@- & files(~root-file:"{PRICES}" & {NOT_SYNC}))-', "-T",
                "commit_id").strip()
    if not target.strip("0"):
        raise VersionError("Nothing to undo: there is only one version")
    try:
        # jj prints the paths with `\` on Windows
        kept = {p.replace("\\", "/") for p in jj(ledger, "file", "list", "-r", target, "documents").splitlines()}
    except VersionError:  # the old version has no documents/
        kept = set()
    documents = ledger / "documents"
    statements = [(f.name, f.read_bytes()) for f in sorted(documents.rglob("*")) if f.is_file()
                  and f.relative_to(ledger).as_posix() not in kept
                  and not f.relative_to(documents).as_posix().startswith(RECEIPTS)] if documents.exists() else []
    jj(ledger, "restore", "--from", target, f'{KEEP} & ~root-file:"{PRICES}" & {NOT_SYNC}')  # the prices stay today's
    inbox = ledger / "inbox"
    inbox.mkdir(exist_ok=True)
    back = []
    for name, data in statements:
        path, n = inbox / name, 2
        while path.exists() and path.read_bytes() != data:
            path, n = inbox / f"{Path(name).stem}-{n}{Path(name).suffix}", n + 1
        if not path.exists():  # else the same statement is in inbox/ already
            path.write_bytes(data)
            back.append(path.name)
    title = jj(ledger, "log", "--no-graph", "-r", target, "-T", "description.first_line()").strip()
    jj(ledger, "commit", "-m", f"Restore {target[:8]}: {title}")
    return Restored(target[:8], title, back)
