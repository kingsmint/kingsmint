"""End-to-end tests of the app's page in a browser (harness.py). Run them with
`uv run --group e2e pytest tests/e2e -n 4` (four at once, pytest-xdist; each has its own ledger and servers), after
`uv run --group e2e playwright install chromium` once; `--browser webkit` is the engine of the Mac app. More than about
four at once and the tests wait on the CPU past their timeouts."""
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from playwright.sync_api import expect

from harness import APP, Harness
from kingsmint import importer

TAURI_JS = Path(__file__).with_name("tauri.js")
STRINGS, AGENT_STRINGS = (json.loads((APP / "ui" / "i18n.json").read_text())[k] for k in ("app", "agent"))


@pytest.fixture(scope="session")
def dist(tmp_path_factory):
    """The app's page, built from app/ui as the app bundles it: once, by the first of the workers (pytest -n) that
    takes the lock, as they share app/dist; the others wait for it."""
    shared = tmp_path_factory.getbasetemp()
    if "PYTEST_XDIST_WORKER" in os.environ:
        shared = shared.parent  # the run's folder, the workers' common one; without -n it is all runs' folder
    with open(shared / "dist.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)  # shortcut: POSIX only, as the kingsmint symlink below
        if not (shared / "dist.done").exists():
            subprocess.run(["sh", str(APP / "scripts" / "ui.sh")], check=True)
            (shared / "dist.done").touch()


def pytest_configure(config):
    config.addinivalue_line("markers", "ledger(change): change(path) changes the ledger's copy before its server "
                                       "starts")


@pytest.fixture
def harness(ledger, dist, tmp_path, monkeypatch, request):
    """A copy of the sample ledger with its server, before the page loads; a test's `ledger` marker changes the copy
    first, so the server never loads the sample as it was."""
    d = tmp_path / "ledger"
    shutil.copytree(ledger, d)
    if marker := request.node.get_closest_marker("ledger"):
        marker.args[0](d)
    # the ledger's kingsmint, which the server runs (`kingsmint check`): this checkout's, as `uv sync` would install it
    # shortcut: POSIX only (a symlink to the script); copy a launcher when the tests run on Windows
    bin_dir = d / ".venv" / "bin"
    bin_dir.mkdir(parents=True)
    (bin_dir / "kingsmint").symlink_to(Path(sys.executable).with_name("kingsmint"))
    # as the app makes its sample ledger (start_server in main.rs): at this kingsmint's version
    subprocess.run([bin_dir / "kingsmint", "upgrade", "--done"], cwd=d, check=True, capture_output=True)
    # jj of the versions without the user's config (signing, hooks, a default user)
    (tmp_path / "jj.toml").write_text("")
    monkeypatch.setenv("JJ_CONFIG", str(tmp_path / "jj.toml"))
    # the server runs in the ledger (ROOT = Path.cwd())
    monkeypatch.chdir(d)
    monkeypatch.setattr(importer, "ROOT", d)
    monkeypatch.setattr(importer, "LEDGER", d / "main.beancount")
    h = Harness(d)
    h.lang = lang = h.methods["settings"]()["settings"]["language"] or "en"
    h.t = STRINGS[lang].__getitem__  # the app's text of a key, in the ledger's language, which the app takes
    h.task = AGENT_STRINGS[lang].__getitem__  # a task's text for the agent
    h.start()
    yield h
    h.stop()


@pytest.fixture
def app(harness, page):
    """The harness, with the app's page loaded and the ledger shown."""
    load(page, harness)
    ready(page, harness)
    return harness


def ready(page, harness):
    """Waits until the loaded page shows the ledger, its language and its state."""
    page.locator("#cover").wait_for(state="detached")  # the server answered and the layout is shown
    expect(page.locator("html")).to_have_attribute("lang", harness.lang)
    # the ledger's number format (sk_SK), which comes with its state just after the first numbers: 1 234 €
    expect(page.locator(".tile strong").first).to_have_text(re.compile(r"\d\s€$"))


def load(page, harness):
    page.add_init_script(path=TAURI_JS)
    page.goto(harness.url)
