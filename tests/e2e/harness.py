"""The app without Tauri, for end-to-end tests in a browser: the app's page (app/dist) with tauri.js in place of
window.__TAURI__, and the ledger's real server (app/server/server.py: Fava, the RPC methods, kingsmint). The commands
that main.rs runs in Rust are short Python here; `rpc` goes to the server's methods, as main.rs sends it to the
server's stdin. Like the app, the page and Fava are on two origins: the page on one port, the ledger's server on
another. A thread watches the ledger's files and sends `ledger-changed`, as main.rs's `watch` does."""

import importlib.util
import itertools
import json
import logging
import queue
import re
import shutil
import sys
import threading
from pathlib import Path

from werkzeug.exceptions import NotFound
from werkzeug.middleware.shared_data import SharedDataMiddleware
from werkzeug.serving import make_server
from werkzeug.wrappers import Request, Response

logging.getLogger("werkzeug").setLevel(logging.WARNING)  # not a line per request, as server.py

APP = Path(__file__).parents[2] / "app"
DIST = APP / "dist"
MAIN_RS = APP / "src-tauri" / "src" / "main.rs"
sys.path.insert(0, str(APP / "server"))  # as `python server/server.py` has it: server.py imports its neighbours
spec = importlib.util.spec_from_file_location("app_server", APP / "server" / "server.py")
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)

UNWATCHED = {".venv", ".git", ".jj", "documents", "node_modules"}  # main.rs UNWATCHED

# the commands of main.rs that the harness refuses: a new ledger needs uv sync (the tests of the real app, not these)
REFUSED = {"new_ledger", "sample_ledger"}


class CommandError(Exception):
    """A command's error, which the page gets as the rejection of its invoke, as from Tauri."""


def commands_in_main_rs() -> set[str]:
    """The commands the app's page may invoke: generate_handler! in main.rs."""
    return set(re.findall(r"\w+", re.search(r"generate_handler!\[(.*?)\]", MAIN_RS.read_text(), re.S)[1]))


def snapshot(root: Path) -> dict[Path, int]:
    """The modification times of the files the app watches."""
    times = {}
    for top in root.iterdir():
        if top.name in UNWATCHED:
            continue
        for p in [top, *top.rglob("*")] if top.is_dir() else [top]:
            try:
                if p.is_file():
                    times[p] = p.stat().st_mtime_ns
            except OSError:  # removed meanwhile
                pass
    return times


class Harness:
    def __init__(self, ledger: Path):
        self.dir = ledger
        self.settings: dict = {}  # app_settings
        self.tabs: dict = {}  # save_tabs, per ledger
        self.calls: list[tuple] = []  # the commands with nothing to do here: (name, args)
        self.sessions = itertools.count(1)  # the terminals' numbers; the page starts two at once
        self.agents = ["claude"]  # what the page finds installed; its terminals are fake (pty_start)
        self.trash = ledger.parent / "trash"
        self.opened = True  # False: the first start, no ledger open yet (the start screen)
        self.stopped = threading.Event()
        self.subscribers: list[queue.Queue] = []
        ledger_app = server.make_app(ledger / "main.beancount", DIST)
        self.methods = ledger_app.state.methods
        self.ledger_server = make_server("127.0.0.1", 0, ledger_app, threaded=True)
        self.page_server = make_server("127.0.0.1", 0, self.page, threaded=True)
        self.static = SharedDataMiddleware(NotFound(), {"/": str(DIST)})
        self.url = f"http://127.0.0.1:{self.page_server.port}/index.html"
        self.commands = {
            "rpc": self.rpc,
            "log": lambda message: print(f"page: {message}", file=sys.stderr),
            "agents": lambda: self.agents,
            "setup_log": lambda: [],
            "ledger_dir": lambda: str(self.dir) if self.opened else None,
            "recent_ledgers": lambda: [str(self.dir)] if self.opened else [],
            "default_ledger": self.default_ledger,
            "open_ledger": self.open_ledger,
            "server_url": lambda: f"http://127.0.0.1:{self.ledger_server.port}/",
            "app_settings": lambda: self.settings,
            "save_app_settings": lambda settings: setattr(self, "settings", settings),
            "load_tabs": lambda dir: self.tabs.get(dir),
            "save_tabs": lambda dir, tabs: self.tabs.__setitem__(dir, tabs),
            "inbox_add": self.inbox_add,
            "inbox_remove": self.inbox_remove,
            "claude_extension": lambda: "",
            "agent_version": lambda agent, path=None: {"path": f"/usr/local/bin/{agent}", "version": "1.0.0"},
            "conversations": lambda **args: [],  # the fake agents keep no conversations
            "pty_start": self.pty_start,
            "pty_resize": self.pty_resize,
            **{name: self.record(name) for name in ["inbox_reveal", "open_url", "feedback", "check_updates",
                                                    "claude_extension_install", "pty_write", "pty_kill"]},
            **{name: self.refuse(name) for name in REFUSED},
        }

    def start(self):
        # each server looks for its shutdown every 20 ms, not 500 (the default): a test's end does not wait for it
        for server in (self.ledger_server, self.page_server):
            threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        threading.Thread(target=self.watch, daemon=True).start()

    def stop(self):
        self.stopped.set()
        self.page_server.shutdown()
        self.ledger_server.shutdown()

    def record(self, name):
        return lambda **args: self.calls.append((name, args))

    def refuse(self, name):
        def refused(**args):
            raise CommandError(f"{name}: not in the e2e harness")
        return refused

    def pty_start(self, **args):
        """A terminal without a program: it says one line, as an agent does when it starts (a task waits for that),
        then takes what the page writes (pty_write in self.calls)."""
        self.calls.append(("pty_start", args))
        session = next(self.sessions)
        # while it starts, as an agent that loads: an event before the page has the session number finds no tab;
        # again at each resize, as an agent draws its screen again
        for delay in (0.5, 2):
            threading.Timer(delay, self.say, [session]).start()
        return session

    def pty_resize(self, session, **args):
        self.calls.append(("pty_resize", {"session": session, **args}))
        self.say(session)

    def say(self, session):
        self.emit("pty-data", {"session": session, "data": list(b"fake agent ready\r\n")})

    def written(self) -> str:
        """What the page wrote to the terminals."""
        return "".join(args["data"] for name, args in self.calls if name == "pty_write")

    def rpc(self, method, params=None):
        try:
            return self.methods[method](**(params or {}))
        except Exception as e:  # as rpc.py answers it
            raise CommandError(f"{type(e).__name__}: {e}") from e

    def open_ledger(self, dir):
        # shortcut: one ledger per harness; start a harness per ledger when a test switches ledgers
        if dir != str(self.dir):
            raise CommandError(f"{dir}: the harness has {self.dir} only")
        return dir

    def default_ledger(self, title, language):
        """main.rs default_ledger: the first start's ledger, made in ~/Kingsmint.
        shortcut: this harness's ledger stands in for it (the sample, made already); a new empty ledger needs uv sync"""
        self.opened = True
        return str(self.dir)

    def inbox_add(self, paths):
        """main.rs copy_to_inbox: copies any file into inbox/; returns the names it skipped."""
        inbox = self.dir / "inbox"
        inbox.mkdir(exist_ok=True)
        skipped = []
        for p in map(Path, paths):
            if not p.is_file():
                skipped.append(f"{p.name} (not a file)")
            elif (inbox / p.name).exists():
                skipped.append(f"{p.name} (already in inbox/)")
            else:
                shutil.copy(p, inbox / p.name)
        return skipped

    def inbox_remove(self, name):
        """main.rs inbox_remove, with a folder beside the ledger as the Trash."""
        if Path(name).name != name:
            raise CommandError(f"{name}: not a file name")
        self.trash.mkdir(exist_ok=True)
        shutil.move(self.dir / "inbox" / name, self.trash / name)

    def emit(self, event, payload):
        message = json.dumps({"event": event, "payload": payload}, default=str, ensure_ascii=False)
        for q in list(self.subscribers):
            q.put(message)

    def watch(self):
        """main.rs watch: once the files stopped changing for 300 ms, the ledger's state as `ledger-changed`."""
        seen = snapshot(self.dir)
        while not self.stopped.wait(0.1):
            now = snapshot(self.dir)
            if now == seen:
                continue
            while not self.stopped.wait(0.3) and (later := snapshot(self.dir)) != now:
                now = later
            seen = now
            self.emit("ledger-changed", {"dir": str(self.dir), "state": self.methods["state"]()})

    def events(self):
        q = queue.Queue()
        self.subscribers.append(q)

        def stream():
            try:
                yield ": open\n\n"
                while not self.stopped.is_set():
                    try:
                        yield f"data: {q.get(timeout=0.5)}\n\n"
                    except queue.Empty:
                        pass
            finally:
                self.subscribers.remove(q)
        return Response(stream(), mimetype="text/event-stream", headers={"Cache-Control": "no-store"})

    def page(self, environ, start_response):
        request = Request(environ)
        if request.path == "/__events":
            return self.events()(environ, start_response)
        if request.path != "/__invoke":
            return self.static(environ, start_response)
        call = json.loads(request.get_data())
        try:
            answer = {"ok": self.commands[call["cmd"]](**call["args"])}
        except CommandError as e:
            answer = {"error": str(e)}
        # default=str, as rpc.py: Decimal exactly, dates in ISO
        return Response(json.dumps(answer, default=str, ensure_ascii=False), mimetype="application/json")(
            environ, start_response)
