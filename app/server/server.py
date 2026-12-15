"""The app's local server for one ledger: Fava at /fava, /ledger/<page>, and the files the app adds to Fava's pages
(theme, dark mode, bridge.js) from UI_DIR. The app's page comes from the app itself (tauri://localhost), another
origin: a script in Fava's frame cannot call the app's commands.

The app asks it for the ledger's data on stdin (rpc.py), with the methods in `app.state.methods`: `query` (BQL on
Fava's loaded ledger), `dashboard`, `transactions`, `entry` and `recurring` (the overview), the changes of transactions (`entry_save`, `rule_preview`,
`rule_save`, `entry_reset`, `cash_save`, `recurring_set`), the assets no statement shows (`asset_save`, `asset_value`, `asset_value_remove`), the tags (`tags`, `tags_save`), the budgets (`budgets`, `budget_save`,
`budget_tag_save`), `reports` (reports/*.toml), `state` (statements
waiting, the check, a first import), `inbox`, `settings` and `save_settings`, and the versions (`history`, `versions_init`, `versions_restore`, `versions_save`).

The app runs it in the ledger, with the ledger's Python, so Fava and its kingsmint extensions are the ledger's version:

    uv run --no-sync python server/server.py main.beancount PORT UI_DIR

It needs nothing but the ledger's own packages: Fava brings werkzeug, which serves it.

It exits when its stdin closes, so it does not outlive the app, also when the app is killed. With KINGSMINT_FIRST_VERSION
(a new ledger), it first turns on versions with that message.
"""

import dataclasses
import datetime as dt
import datetime
import functools
import json
import logging
import os
import platform
import re
import sys
import threading
import tomllib
from collections import Counter
from types import SimpleNamespace
from pathlib import Path

import beanquery
import budgets
import dashboard
import inbox
import jj_versions as versions
import ledger_settings
import ledger_state
import rpc
from babel.numbers import format_decimal
from beancount.core import realization
from beancount.core.data import Close, Commodity, Open, Transaction
from fava.application import create_app
from fava.beans.funcs import hash_entry
from fava.helpers import FavaAPIError
from werkzeug.exceptions import NotFound
from werkzeug.middleware.dispatcher import DispatcherMiddleware
from werkzeug.middleware.shared_data import SharedDataMiddleware
from werkzeug.serving import make_server
from werkzeug.utils import redirect
from werkzeug.wrappers import Response

try:
    import edit
except ImportError:  # a ledger on a kingsmint without the merge of hand edits: no changes from the app
    edit = None

try:
    from kingsmint import psd2_client
except ImportError:  # a ledger on a kingsmint without `kingsmint psd2`: the inbox shows no banks
    psd2_client = None

try:
    from kingsmint import sync_client
except ImportError:  # a ledger on a kingsmint without `kingsmint sync`: no phone
    sync_client = None

# the methods a phone's op may call: changes of the ledger the app makes too; never a restore, an import, the banks
# can_edit's refusals: the ledger takes changes again once kingsmint is updated or installed, so a phone's change waits
CANNOT_EDIT = ("This ledger's kingsmint is too old", "kingsmint is not installed in this ledger")
SYNC_METHODS = {"entry_save", "entry_reset", "cash_save", "cash_remove", "tags_save", "budget_save", "budget_tag_save", "recurring_set",
                "rule_save", "runway_save", "save_settings"}

DEFAULT_SERVER = "https://api.kingsmint.app"


# The app's tokens on Fava's pages: Web Awesome's theme, the app's adjustments and themes (the app's setting), Fava's colors from them, dark mode;
# and bridge.js, which tells the app's page what happens in Fava's frame
THEME = (b'<link rel="stylesheet" href="/vendor/@awesome.me/webawesome/dist-cdn/styles/themes/default.css">'
         b'<link rel="stylesheet" href="/theme.css"><link rel="stylesheet" href="/themes.css">'
         b'<link rel="stylesheet" href="/fava.css"><script src="/dark.js"></script>'
         b'<script src="/bridge.js"></script>')


# A ledger's own files that a browser would run (HTML, SVG, XML), served by Fava's document and statement pages
ACTIVE = {"text/html", "application/xhtml+xml", "image/svg+xml", "text/xml", "application/xml"}


def themed(wsgi_app):
    """Fava's WSGI app with THEME at the end of each HTML page's head. A ledger's document runs in a sandbox: on the
    app's origin, its scripts could call the app's commands, terminals included."""
    def app(environ, start_response):
        response = Response.from_app(wsgi_app, environ)
        if re.match(r"/[^/]+/(document|statement)/", environ.get("PATH_INFO", "")):
            if response.mimetype in ACTIVE:
                response.headers["Content-Security-Policy"] = "sandbox"
        elif response.mimetype == "text/html":
            response.set_data(response.get_data().replace(b"</head>", THEME + b"</head>", 1))
        return response(environ, start_response)
    return app


def make_app(ledger: Path, ui: Path):
    """The server's WSGI app; `app.state` holds the RPC methods and the ledger's Checker."""
    fava = create_app([ledger], load=True)
    fava.wsgi_app = themed(fava.wsgi_app)
    root = ledger.parent
    strings = json.loads((ui / "i18n.json").read_text())["app"]

    # the number formats the settings offer, as Fava's locale option names them
    locales = ["sk_SK", "cs_CZ", "de_DE", "de_AT", "hu_HU", "pl_PL", "en_GB", "en_US"]

    def reload_fava():
        """Fava loads the ledger again. A load that ran during `kingsmint reimport` counts the files written meanwhile
        as seen, so Fava would keep a ledger with files missing; the state reloads when the files stopped changing."""
        # a path that does not exist moves the watcher's time on; Fava's page reloads at its next /api/changed
        fava.config["LEDGERS"].ledgers[0].watcher.notify(ledger.with_name(".kingsmint-reload"))

    checker = ledger_state.Checker(root, reload_fava)
    # Fava under /fava (DispatcherMiddleware sets SCRIPT_NAME, so Fava's links start with /fava); the rest from UI_DIR
    files = DispatcherMiddleware(SharedDataMiddleware(NotFound(), {"/": str(ui)}), {"/fava": fava})

    def app(environ, start_response):
        # DNS rebinding: a web page whose name points to 127.0.0.1 reaches this server under that name
        if environ.get("HTTP_HOST", "").rsplit(":", 1)[0] not in ("127.0.0.1", "localhost"):
            return Response("Invalid host", 400)(environ, start_response)
        path = environ.get("PATH_INFO", "")
        if path.startswith("/ledger/"):
            # Fava's page of this ledger, without its slug, which comes from the ledger's title: the agent's links
            # start with KINGSMINT_FAVA_URL (the app sets it to this) and still work after the title changes
            query = f"?{environ['QUERY_STRING']}" if environ.get("QUERY_STRING") else ""
            to = f"/fava/{fava.config['LEDGERS'].first_slug()}/{path.removeprefix('/ledger/')}{query}"
            return redirect(to, 302)(environ, start_response)
        return files(environ, start_response)

    def query(bql: str) -> dict:
        """BQL on the ledger Fava has loaded, so the ledger is loaded once; columns and rows."""
        l = fava.config["LEDGERS"].ledgers[0]
        l.changed()  # loads the ledger again after a change, as Fava does before it answers a page
        cursor = beanquery.connect("beancount:", entries=l.all_entries, errors=l.errors, options=l.options).execute(dashboard.parsed(bql))
        return {"columns": [c.name for c in cursor.description], "rows": cursor.fetchall()}

    def loaded():
        """Fava's ledger, loaded again after a change; and the price of a unit in the operating currency."""
        l = fava.config["LEDGERS"].ledgers[0]
        l.changed()
        currency = (l.options["operating_currency"] or ["EUR"])[0]
        return l, lambda c, day: l.prices.get_price((c, currency), day)

    def overview(period: str | None = None, unit: str = "month", span: int = 12) -> dict:
        l, rate = loaded()
        try:
            b = budget_data()
        except Exception as e:  # a budgets bug, or an entry it cannot count with, leaves the rest of the overview
            logging.exception("budgets")
            b = {"accounts": [], "tags": [], "errors": [f"Budgets: {e}"]}
        return dashboard.overview(l.all_entries, l.errors, l.options, rate, period, unit, span=span) | {
            "budgets": b, "editable": edit is not None}

    def transactions(start: str, end: str, account: str | None = None, tag: str | None = None) -> dict:
        l, rate = loaded()
        r = dashboard.transactions(l.all_entries, l.options, rate, start, end, account, tag)
        offer = dashboard.suggestions(l.all_entries)
        return r | {
            # the categories a row's picker offers first: by its title, and the most used lately
            "suggested": {t: offer["payees"].get(t, []) for t in {x["title"] for x in r["rows"]}}, "used": offer["used"],
            "editable": edit is not None, "accounts": open_accounts(l.all_entries), "roles": dashboard.roles(l.all_entries),
            "valued": account in dashboard.valued(l.all_entries),  # the owner enters its value (edit.revalue)
            # an investment: its trades and its tickers' prices
            "investment": account in dashboard.valued(l.all_entries) and dashboard.meanings(l.all_entries)[account]["kind"] == "investments",
            "tickers": dashboard.tickers(l.all_entries, account, (l.options["operating_currency"] or ["EUR"])[0])}

    def open_accounts(entries):
        return sorted(o.account for o in entries if isinstance(o, Open) and not o.account.startswith("Equity:"))

    def entry(hash: str | None = None, id: str | None = None) -> dict | None:
        """A transaction (the overview's transaction view) by its `id`, which a change keeps, else by Fava's hash, which
        each change makes new; None when the ledger no longer has it."""
        l, rate = loaded()
        e = dashboard.find(l.all_entries, hash, id)
        if e is None:
            return None
        try:
            statement = bool(l.statement_path(hash_entry(e), "document"))
        except FavaAPIError:
            statement = False
        name = dashboard.named(e, dashboard.generic_payees(l.all_entries))["title"]  # the shop, not "Card payment"
        offer = dashboard.suggestions(l.all_entries)
        return dashboard.entry(e, l.all_entries, l.options, rate, statement) | {
            "editable": edit is not None and (not edit.editable(e, l.all_entries) or edit.cash_entry(root, e, l.all_entries)),
            "cash": edit is not None and edit.cash_entry(root, e, l.all_entries),  # a cash payment: the detail removes it
            "edited": edit is not None and edit.hand_edited(root, e),
            "fee": edit is not None and edit.imported_fee(root, e),  # the import's bank fee: part of the statement row
            "suggested": offer["payees"].get(name, []),  # the payee's categories, the most used first
            "used": offer["used"],  # the most used lately
            "taggable": edit is not None and edit.in_ledger(root, e),  # tags also on transactions written by hand
            "revalued": edit is not None and edit.valuation(l.all_entries, e),  # a new value: its own detail
            "accounts": open_accounts(l.all_entries)}

    def tags() -> dict:
        """Each tag with what its transactions paid (dashboard.tags)."""
        l, rate = loaded()
        return dashboard.tags(l.all_entries, l.options, rate)

    def tags_save(hash: str | None = None, id: str | None = None, items: list[dict] | None = None,
                  add: str | None = None, remove: str | None = None) -> dict:
        """Adds the tag `add` (turned into a tag Beancount takes: edit.tag_slug) to the transactions `items` ([{id} or
        {hash}]), or to the one `id` or `hash`, or removes `remove`, as written (#Croatia). `tag`: the tag as written; for one transaction,
        `hash` and `entry`: the transaction now."""
        try:
            can_edit()
            add = None if add is None else edit.tag_slug(add)
            remove = None if remove is None else remove.strip().lstrip("#")
            txns = [changed_entry(r.get("hash"), r.get("id"))[1] for r in items or [{"hash": hash, "id": id}]]
            l, _ = loaded()
            paths = edit.save_tags(root, txns, add, remove)
        except ValueError as err:  # edit.EditError too
            return {"error": str(err)}
        error = ""
        try:
            if paths and versions.enabled(root):
                what = f"+#{add}" if add else f"-#{remove}"
                versions.save(root, f"Tags: {what} on {len(txns)} transaction{'s' if len(txns) > 1 else ''}")
        except versions.VersionError as err:
            error = str(err)
        l.load_file()
        result = {"saved": True, "error": error, "tag": add or remove, "count": len(txns)}
        if items is None:
            e = txns[0]
            return result | changed(edit.hash_at(l.all_entries, e.meta["filename"], e.meta["lineno"]))
        return result | {"hash": None}  # no transaction to show; the page loads the rows again

    def recurring() -> dict:
        l, rate = loaded()
        return dashboard.recurring(l.all_entries, l.options, rate) | {"editable": edit is not None}

    def recurring_set(changes: list) -> dict:
        """What the recurring payments do with payees ([[payee, state, period]], edit.set_recurring); one version."""
        try:
            can_edit()
            what = edit.set_recurring(root, changes)
        except ValueError as err:  # edit.EditError too
            return {"error": str(err)}
        error = save_version("Recurring: " + what)
        loaded()[0].load_file()
        return {"saved": True, "error": error}

    def can_edit(reimport=False):
        if edit is None:
            raise ValueError(f"{CANNOT_EDIT[0]} to keep changes: update it (the import skill, step 0)")
        if reimport and not inbox.installed(root):  # checked before a rule is written, which reimport would apply
            raise ValueError(f"{CANNOT_EDIT[1]} yet")

    def changed_entry(hash: str | None, id: str | None):
        """The transaction to change, from the files as they are now (their line numbers): by its `id`, which a change
        keeps, else by Fava's hash, which each change makes new (a transaction kingsmint did not write has no id)."""
        can_edit()
        l, _ = loaded()
        e = dashboard.find(l.all_entries, hash, id)
        if e is None:
            raise ValueError("The ledger no longer has this transaction")
        return l, e

    def save_version(message: str) -> str:
        """A version of the change; its error, which leaves the files written."""
        try:
            if versions.enabled(root):
                versions.save(root, message)
        except versions.VersionError as e:
            return str(e)
        return ""

    def reimport() -> list[str]:
        """`kingsmint reimport`: the lines that need the user (warnings, failures). Not a conflict: it reports a hand
        edit that a rule would change and that stays, as the rule's preview showed."""
        status, out = inbox.run(root, "reimport")
        if status:  # it stopped: all it said
            return [line for line in out.splitlines() if line.strip()] or [f"kingsmint reimport failed ({status})"]
        # not an expected payment: the import with the agent goes through those (`kingsmint expected`), not a rule change
        return [line for line in out.splitlines() if line.startswith(("WARN", "FAIL")) and ": conflict " not in line
                and not line.startswith("WARN expected")]

    def entry_save(hash: str | None = None, id: str | None = None, postings: list[dict] | None = None, payee: str | None = None,
                   note: str | None = None, flagged: bool | None = None) -> dict:
        """Writes one transaction's categories ([{account, amount}], the last without an amount; none keeps them),
        payee, note and the owner's mark (`flagged`) in its file, where a reimport keeps them; `hash` and `entry`: the transaction now."""
        try:
            l, e = changed_entry(hash, id)
            name, parts = edit.save_entry(root, e, l.all_entries, postings, payee, note, flagged)
        except ValueError as err:  # edit.EditError too
            return {"error": str(err)}
        error = ""
        # changes to one transaction in a row are one version. A flag is none: a mark to come back to, which the
        # next version takes along; the history shows it as a change since the last version, which undo takes back
        try:
            if versions.enabled(root) and parts != ["flag"]:
                path = Path(e.meta["filename"]).resolve().relative_to(root.resolve()).as_posix()
                versions.save_change(root, f"Transaction: {name}", parts, [path])
        except versions.VersionError as err:
            error = str(err)
        l.load_file()
        return changed(edit.hash_at(l.all_entries, e.meta["filename"], e.meta["lineno"]), error=error, saved=True)

    def cash_save(date: str, amount: str, account: str, payee: str, receipt: dict | None = None) -> dict:
        """Adds a cash payment to cash.beancount (edit.add_cash), with its receipt; a version of it."""
        return written(edit.add_cash, date, amount, account, payee, receipt)

    def cash_remove(hash: str | None = None, id: str | None = None) -> dict:
        """Removes a cash payment in the app's shape (edit.remove_cash; the detail's `cash`), by its `id`, which a change
        keeps, else by Fava's hash; a version of it. What has no version yet (a mark) gets one before, so Undo gives the
        payment back as it was. The detail changes its category, text and note as a bank's transaction (entry_save)."""
        try:
            if versions.enabled(root) and versions.dirty(root):
                versions.save(root, "Changes since the last version")
        except versions.VersionError:
            pass  # the removal's own version says why
        r = written(edit.remove_cash, hash, id)
        return r | {"hash": None} if r.get("saved") else r  # no transaction to show, as tags_save of many

    def asset_save(kind: str, owner: str, name: str, date: str, value: str | None = None, ticker: str | None = None,
                   units: str | None = None) -> dict:
        """Opens an asset that no statement shows, with its value, or its units of a ticker at a price (edit.add_asset);
        a version of it."""
        r = written(edit.add_asset, kind, owner, name, date, value, ticker, units)
        if ticker and r.get("saved"):
            PRICES.set()
        return r

    def asset_value(account: str, date: str, value: str, replace: str | None = None, ticker: str | None = None) -> dict:
        """The value of an asset that no statement shows on a day (edit.revalue), in place of the one on `replace`, or
        the price of its `ticker`; a version of it."""
        return written(edit.revalue, account, date, value, replace, ticker)

    def asset_trade(account: str, date: str, ticker: str, units: str, total: str | None = None, fee: str | None = None,
                    outside: bool = False, now: bool = False) -> dict:
        """A buy or a sale of a ticker on an investment (edit.trade); a version of it. A new ticker's prices download
        at once."""
        l, _ = loaded()
        before = {e.currency for e in l.all_entries if isinstance(e, Commodity)}
        r = written(edit.trade, account, date, ticker, units, total, fee, outside, now)
        if r.get("saved") and str(ticker).strip().upper() not in before:
            PRICES.set()
        return r

    def asset_value_remove(account: str, date: str) -> dict:
        """Removes the value of an asset on a day (edit.unvalue); a version of it."""
        return written(edit.unvalue, account, date)

    def error_key(e) -> tuple:
        """A ledger error, the same before and after a change that moves lines: its message and its entry's day."""
        return e.message, getattr(getattr(e, "entry", None), "date", None)

    def written(change, *args) -> dict:
        """`change(root, entries, currency, *args)` written, and a version of it named by the message it returns."""
        files = [root / "property.beancount", root / "cash.beancount"]  # what the changes write
        try:
            can_edit()
            l, _ = loaded()
            before = {f: f.read_bytes() for f in files if f.exists()}
            errors = Counter(error_key(e) for e in l.errors)
            message = change(root, l.all_entries, (l.options["operating_currency"] or ["EUR"])[0], *args)
        except ValueError as err:  # edit.EditError too
            return {"error": str(err)}
        l.load_file()
        grown = Counter(error_key(e) for e in l.errors) - errors
        if new := [e.message for e in l.errors if error_key(e) in grown]:
            # a change the ledger cannot book (Beancount drops the entry it breaks): the files as they were
            for f in files:
                if f in before:
                    f.write_bytes(before[f])
                elif f.exists():
                    f.unlink()
            l.load_file()
            return {"error": f"The ledger would not take it: {new[0]}"}
        error = save_version(message)
        return {"saved": True, "error": error, "version": not error and versions.enabled(root)}

    def changed(hash: str | None, **result) -> dict:
        """What a change gives the page: the transaction's new hash and the transaction itself, so the page shows it
        without asking again."""
        return result | {"hash": hash, "entry": hash and entry(hash)}

    def rule_preview(account: str, hash: str | None = None, id: str | None = None) -> dict:
        """What a rule for the counterparty of a transaction would change (edit.rule_preview); nothing is written."""
        try:
            l, e = changed_entry(hash, id)
            return edit.rule_preview(root, e, l.all_entries, account)
        except ValueError as err:  # edit.EditError too
            return {"error": str(err)}

    def rule_save(account: str, hash: str | None = None, id: str | None = None) -> dict:
        """Adds the rule for the counterparty of a transaction and runs `kingsmint reimport`; `messages`: its
        conflicts and warnings; `hash`: the transaction's new hash."""
        try:
            can_edit(reimport=True)
            l, e = changed_entry(hash, id)
            what = edit.add_rule(root, e, account)
            messages = reimport()
        except ValueError as err:  # edit.EditError too
            return {"error": str(err)}
        error = save_version("Rule: " + what)
        l.load_file()
        return changed(edit.hash_of(l.all_entries, e.meta.get("id")), messages=messages, error=error, saved=True)

    def entry_reset(hash: str | None = None, id: str | None = None) -> dict:
        """The transaction takes the categories and flag the rules give (`kingsmint reset`, then reimport); `hash`:
        its new hash."""
        try:
            can_edit(reimport=True)
            l, e = changed_entry(hash, id)
            if "id" not in e.meta:
                raise ValueError("kingsmint did not write this transaction: no rules apply to it")
            messages = [line for line in inbox.kingsmint(root, "reset", e.meta["id"]).splitlines()
                        if line.startswith("FAIL")] + reimport()
        except ValueError as err:  # edit.EditError too
            return {"error": str(err)}
        error = save_version(f"Back to the rules: {e.date} {e.payee or e.narration}")
        l.load_file()
        return changed(edit.hash_of(l.all_entries, e.meta["id"]), messages=messages, error=error, saved=True)

    def budget_data(offset: int = 0) -> dict:
        """The budgets (budgets.py), the account budgets `offset` periods back; `expense_accounts`: those to budget,
        `file`: whether the ledger loads budgets.beancount, so what the app writes there counts."""
        l, rate = loaded()
        return budgets.overview(l.all_entries, l.options, rate, offset) | {
            "expense_accounts": budgets.expense_accounts(l.all_entries),
            "file": str((root / budgets.FILE).resolve()) in {str(Path(f).resolve()) for f in l.options["include"]}}

    def budget_save(account: str, period: str, limit, since: str | None = None) -> dict:
        """An account's budget from `since` (budgets.set_account), saved as a version; `error` when it is not written,
        `version_error` when the version fails after the file was written."""
        l, _ = loaded()
        try:
            currency = (l.options["operating_currency"] or ["EUR"])[0]
            what = budgets.set_account(root, l.all_entries, currency, account, period, limit, since)
        except budgets.BudgetError as e:
            return {"error": str(e)}
        error = save_version("Budget: " + what)
        l.load_file()
        return {"changed": what, "version_error": error}

    def budget_tag_save(tag: str, limit, start: str, end: str | None = None, name: str | None = None,
                        old: str | None = None) -> dict:
        """A tag's budget (budgets.set_tag), saved as a version; `tag`: as written."""
        l, _ = loaded()
        try:
            currency = (l.options["operating_currency"] or ["EUR"])[0]
            tag, what = budgets.set_tag(root, currency, tag, limit, start, end, name, old)
        except budgets.BudgetError as e:
            return {"error": str(e)}
        error = save_version("Budget: " + what)
        l.load_file()
        return {"tag": tag, "changed": what, "version_error": error}

    def reports() -> list[dict]:
        """The reports in reports/*.toml: name, query (BQL), view (table, bar, line). A broken file comes with its
        error, so it does not hide the others."""
        found = []
        for f in sorted((root / "reports").glob("*.toml")):
            try:
                d = tomllib.loads(f.read_text(encoding="utf-8"))
                found.append({"file": f.name, "name": d["name"], "query": d["query"], "view": d.get("view", "table")})
            except (OSError, ValueError, KeyError) as e:
                found.append({"file": f.name, "error": f"{type(e).__name__}: {e}"})
        return found

    def inbox_data(lang: str = "en") -> dict:
        """The statements in inbox/ (what `kingsmint scan` says), the imported periods, whether a statement was
        imported, and the last full month in `lang`, for the month close."""
        return {"statements": [dataclasses.asdict(s) for s in inbox.statements(root)],
                "coverage": [dataclasses.asdict(c) for c in inbox.coverage(root)],
                "imported": inbox.imported(root), "month": inbox.last_month(lang if lang in strings else "en")}

    def settings_data(lang: str = "en") -> dict:
        """The ledger's settings, the number formats to offer (with an example in each), and the accounts of its
        statements."""
        s = ledger_settings.read(root)
        names = strings.get(lang, strings["en"]).get("locales") or strings["en"]["locales"]
        offered = [[code, f"{names.get(code, code)} ({format_decimal(1098707.95, '#,##0.00', locale=code)})"]
                   for code in locales]
        if s.locale not in locales:  # keep a value we do not list
            offered.insert(0, [s.locale, s.locale])
        return {"settings": dataclasses.asdict(s), "locales": offered,
                "accounts": [dataclasses.asdict(a) for a in ledger_settings.accounts(root)]}

    def save_settings(title: str, locale: str, language: str) -> dict:
        """Writes the settings (SettingsError for a bad value): what changed; the files are written also when the
        version fails, which comes as `error`."""
        try:
            return {"changed": ledger_settings.save(root, title, locale, language), "error": ""}
        except versions.VersionError as e:
            return {"changed": None, "error": str(e)}

    def runway_edit(changes: dict | None = None) -> dict | None:
        """The runway with edits of the accounts' liquid, need and cut that are not saved yet: a preview."""
        l, _ = loaded()
        currency = (l.options["operating_currency"] or ["EUR"])[0]
        r = dashboard.runway_edit(l.all_entries, l.errors, l.options, currency, changes or {})
        return r and dataclasses.asdict(r)

    def runway_save(changes: dict) -> dict:
        """Writes the edits into the `open` entries (ValueError, SettingsError for a bad one): what changed; the files
        are written also when the version fails, which comes as `error`."""
        l, _ = loaded()  # the files as they are now: their line numbers
        try:
            changed = ledger_settings.save_meta(root, l.all_entries, dashboard.checked(l.all_entries, changes))
            error = ""
        except versions.VersionError as e:
            changed, error = None, str(e)
        l.load_file()  # now, not when Fava's watcher sees the file: the page loads the runway right after the save
        return {"changed": changed, "error": error}

    def history() -> dict:
        """The versions, newest first, and whether files changed since the last; `versions` is None before the
        versions are on. An error of jj comes as `error`, as in the other version methods."""
        if not versions.enabled(root):
            return {"versions": None}
        try:
            return {"versions": [dataclasses.asdict(v) for v in versions.history(root)], "dirty": versions.dirty(root)}
        except versions.VersionError as e:
            return {"versions": [], "dirty": False, "error": str(e)}

    def versions_init() -> dict:
        try:
            versions.init(root, "Start versions")
        except versions.VersionError as e:
            return {"error": str(e)}
        return {}

    def versions_restore(id: str | None = None) -> dict:
        """Back to version `id`, or without it, undo the last change: the version, and the statements moved back to
        inbox/."""
        try:
            return dataclasses.asdict(versions.restore(root, id))
        except versions.VersionError as e:
            return {"error": str(e)}
        finally:
            loaded()[0].load_file()  # now: Fava's watcher sees the files later, and a change meanwhile reads old lines

    def versions_save(message: str) -> None:
        """A point to return to, before a task for the agent; none without versions."""
        if versions.enabled(root):
            versions.save(root, message)

    # The banks of `kingsmint psd2` (the ledger runs in the server's directory, which kingsmint takes as the ledger).
    # The bank's page opens in the system browser (the app's open_url), never in the app: the page then hands the
    # bank's answer to the kingsmint server, and the app asks psd2_complete until the consent is there.
    def psd2_status() -> dict:
        """kingsmint psd2's state, and `banks`: account -> the bank (the consent's name) whose fetch brings its days."""
        if not psd2_client or not hasattr(psd2_client, "status"):
            return {"available": False}
        s = psd2_client.status()
        iban = {e.meta["iban"]: e.account for e in loaded()[0].all_entries if isinstance(e, Open) and "iban" in e.meta}
        banks = {iban[i]: c["bank"] for c in s["consents"] for i in c["ibans"] if i in iban}
        return {"available": True, "default_server": DEFAULT_SERVER, "banks": banks, **s}

    def psd2_device(server: str) -> dict:
        psd2_client.set_server(server)
        psd2_client.device_key(create=True)
        return psd2_status()

    def psd2_banks(country: str) -> list:
        return psd2_client.bank_list(country)

    def psd2_connect(bank_id: str) -> dict:
        return psd2_client.start(bank_id)

    def psd2_complete(consent_id: str, bank: str, bank_id: str | None = None, replaces: str | None = None) -> dict:
        return psd2_client.finish(consent_id, bank=bank, bank_id=bank_id, replaces=replaces)

    # The subscription (Stripe, through the kingsmint server). The payment page opens in the system browser; the app
    # then asks billing_activate until the payment is there. A purchase on the web gives its session id as a code.
    def billing_status() -> dict:
        """The ledger's `plan` (None: no subscription) and `features` (None: unknown, a server without plans or no
        answer, which hides nothing); `error` when the server did not answer. `join`: the ledger's kingsmint can join
        another ledger's subscription; `shared`: the subscription's ledgers (psd2_client.ledgers), None: not known."""
        s = psd2_status()
        if not s.get("available") or not hasattr(psd2_client, "account"):  # the ledger's kingsmint is older
            return {"available": False}
        known = {"available": True, "join": hasattr(psd2_client, "join"), "shared": None}
        if not s.get("fingerprint"):
            return {**known, "plan": None, "features": []}
        try:
            c = psd2_client.client()
            known.update(psd2_client.account(c))
        except psd2_client.Psd2Error as e:
            if "does not know this device" in str(e):  # a key without a subscription
                return {**known, "plan": None, "features": []}
            return {**known, "plan": None, "features": None, "error": str(e)}
        if known["join"]:
            try:
                known["shared"] = psd2_client.ledgers(c)
            except psd2_client.Psd2Error:  # an older server, or one without Stripe: the plan shows without the list
                pass
        return known

    def billing_server():
        if not (psd2_client.folder() / "server.json").exists():  # the first purchase: kingsmint's server
            psd2_client.set_server(DEFAULT_SERVER)

    def billing_plans() -> list:
        billing_server()
        return psd2_client.plans()

    def billing_checkout(price: str) -> dict:
        billing_server()
        return psd2_client.checkout(price)

    def billing_cancel(session_id: str) -> dict:
        return psd2_client.cancel_checkout(session_id)

    # the kind of computer, not its name ("Janas-MacBook-Pro.local"): the server keeps it, and its operator could read it
    computer = {"Darwin": "Mac"}.get(platform.system(), platform.system() or "desktop")

    def billing_activate(session_id: str) -> dict:
        billing_server()
        return psd2_client.activate(session_id, computer)

    # several ledgers on one subscription: a code made in one of them, entered in another
    def billing_code() -> dict:
        return psd2_client.ledger_code()

    def billing_join(code: str) -> dict:
        billing_server()
        return psd2_client.join(code, computer)

    def billing_remove(ledger_id: str) -> None:
        psd2_client.remove_ledger(ledger_id)

    def billing_portal() -> dict:
        return {"url": psd2_client.portal()}

    def accounts_overview() -> list:
        """The asset accounts with a statement source (an IBAN or a broker number): balance, currency, IBAN, and
        whether it is closed. The page shows them with the imported periods (`inbox`) and the connected banks."""
        l, _ = loaded()
        real = realization.realize(l.all_entries)
        closed = {e.account for e in l.all_entries if isinstance(e, Close)}
        out = []
        brokers = {e.account.rsplit(":", 1)[0] for e in l.all_entries if isinstance(e, Open) and "ibkr" in e.meta}
        for e in l.all_entries:
            # with a statement source, or a broker's securities (the sibling of the account with its number)
            if not isinstance(e, Open) or not e.account.startswith("Assets:") or not (
                    {"iban", "ibkr"} & set(e.meta) or e.account.rsplit(":", 1)[0] in brokers):
                continue
            currency = (e.currencies or [None])[0]
            units = realization.get(real, e.account).balance.reduce(lambda p: p.units)
            # an account without its currency in `open` (a broker's cash): the currency it holds; one that holds
            # several (securities) has no one balance, the page shows how many it holds
            held = {p.units.currency for p in units if p.units.number}
            if not e.currencies and len(held) > 1:
                out.append({"account": e.account, "currency": None, "balance": None, "holdings": len(held),
                            "iban": e.meta.get("iban"), "closed": e.account in closed})
                continue
            first = next((p.units for p in units if not currency or p.units.currency == currency), None)
            currency = currency or (first.currency if first else None)
            amount = first.number if first else 0
            out.append({"account": e.account, "currency": currency, "balance": str(amount), "iban": e.meta.get("iban"),
                        "closed": e.account in closed})
        return out

    def account_documents(account: str) -> dict:
        """An account's statements in documents/ (newest first: name, first and last day, its absolute path for
        Fava's document page), the days its bank's day files cover, as one span, and the months they fall in."""
        folder = root / "documents" / account.replace(":", "/")
        # a broker's securities: its statements are with the account that has its number (`ibkr`), its sibling
        sibling = None
        if not folder.is_dir():
            l, _ = loaded()
            parent = account.rsplit(":", 1)[0]
            sibling = next((e.account for e in l.all_entries if isinstance(e, Open) and "ibkr" in e.meta
                            and e.account.rsplit(":", 1)[0] == parent and e.account != account), None)
        files, days = [], []
        for f in sorted(folder.iterdir(), reverse=True) if folder.is_dir() else []:
            m = re.match(r"(\d{4}-\d\d-\d\d)_(\d{4}-\d\d-\d\d)\.", f.name)
            if not f.is_file() or not m:
                continue
            if f.suffix.lower() == ".json":
                days.append(m[1])
            else:
                files.append({"name": f.name, "start": m[1], "end": m[2], "kind": f.suffix.lower().lstrip("."), "path": str(f)})
        return {"statements": files, "bank_days": [min(days), max(days)] if days else None,
                "bank_months": sorted({d[:7] for d in days}), "with": sibling}

    def account_rename(old: str, new: str) -> dict:
        """`kingsmint rename`: the account and its sub-accounts everywhere (a change of owner too); then a version.
        `error`: the line kingsmint printed when it refused, or the version's error."""
        with checker.lock:
            _, out = inbox.run(root, "rename", old, new)
            if not out.startswith("ok"):
                return {"error": out.strip() or "kingsmint rename failed"}
            error = ""
            try:
                if versions.enabled(root):
                    versions.save(root, f"Rename {old} to {new}")
            except versions.VersionError as e:
                error = str(e)
            loaded()[0].load_file()
        return {"error": error}

    def psd2_add_accounts(accounts: list) -> dict:
        """New accounts the bank showed: an `open` with the IBAN and a `pad` from opening balances (the bank's first
        day has a balance) in accounts.beancount, then a version. `accounts`: [{account, iban, currency}]."""
        lines = []
        start = (datetime.date.today() - datetime.timedelta(days=400)).replace(day=1)
        for a in accounts:
            if not re.fullmatch(r"Assets(:[A-Z][A-Za-z0-9-]*)+", a["account"]) or not re.fullmatch(r"[A-Z]{2}\d\d[A-Z0-9]{8,30}", a["iban"]) \
                    or not re.fullmatch(r"[A-Z]{3}", a["currency"]):
                raise ValueError(f"not an account to add: {a}")
            lines.append(f'\n{start} open {a["account"]} {a["currency"]}\n  iban: "{a["iban"]}"\n'
                         f'{start} pad {a["account"]} Equity:Opening-Balances\n')
        with checker.lock:
            with (root / "accounts.beancount").open("a", encoding="utf-8") as f:
                f.write("".join(lines))
            error = ""
            try:
                if versions.enabled(root):
                    versions.save(root, f"Accounts from the bank: {', '.join(a['account'] for a in accounts)}")
            except versions.VersionError as e:
                error = str(e)
            loaded()[0].load_file()
        return {"error": error}

    def import_files(files: list, message: str) -> dict:
        """`kingsmint import` of just these files of inbox/ (a statement whose account kingsmint knows, or a bank's
        day file: no choice to make, unlike a new account), then a version. The new transactions (by id: a file
        imported again brings the same ids), how many of them the rules left Uncategorized, and the lines that need
        the user (FAIL, WARN, skip); `ids`: the new transactions' ids."""
        done = {"transactions": 0, "ids": [], "messages": [], "uncategorized": 0, "error": ""}
        if not files:
            return done
        ids = lambda l: {e.meta["id"]: e for e in l.all_entries if isinstance(e, Transaction) and "id" in e.meta}  # noqa: E731
        with checker.lock:
            before = set(ids(loaded()[0]))
            _, out = inbox.run(root, "import", *files)
            done["messages"] = [line for line in out.splitlines() if line.startswith(("FAIL", "WARN", "skip"))]
            l, _ = loaded()
            l.load_file()
            new = [e for i, e in ids(l).items() if i not in before]
            done["transactions"] = len(new)
            done["ids"] = [e.meta["id"] for e in new]  # the page's link to them in the transactions view
            done["uncategorized"] = sum(1 for e in new if any(p.account.endswith(":Uncategorized") for p in e.postings))
            try:
                if versions.enabled(root) and new:
                    versions.save(root, f"{message}: {len(new)} transactions")
            except versions.VersionError as e:
                done["error"] = str(e)
        return done

    def import_statements(names: list) -> dict:
        """The statements in inbox/ whose account kingsmint knows, imported by the app (`names`: their file names)."""
        safe = [n for n in names if "/" not in n and "\\" not in n and (root / "inbox" / n).is_file()]
        return import_files([f"inbox/{n}" for n in safe], "Statements")

    def psd2_sync(only: list | None = None, user: bool = True) -> dict:
        """The banks' new days, imported at once (import_files), and what fetch_data gives: per consent, and the
        payments not booked yet. `user`: the user asked now; the app's morning update is not the user."""
        r = psd2_client.fetch_data(only=only, user=user)
        files = [f"inbox/{name}" for c in r["consents"] for name in c["files"]]
        return {**r, "imported": import_files(files, "Banks")}

    # The phones (`kingsmint sync`): they need the ledger's kingsmint server, as the banks do.
    def sync_status() -> dict:
        """`devices`: the ledger's devices on the server (this computer's too); `error`: the server's answer when it
        did not give them."""
        if not (psd2_client and sync_client and psd2_status().get("server")):
            return {"available": False}
        try:
            return {"available": True, "devices": sync_client.devices()}
        except psd2_client.Psd2Error as e:
            return {"available": True, "devices": [], "error": str(e)}

    def sync_pair() -> dict:
        """A one-time link for a phone (10 minutes), which the page shows as a QR code; the snapshot it gets first."""
        link = sync_client.pair_link()
        sync_client.push(lock=checker.lock, replace=True)  # always: the phone may need the snapshot under a key it never had
        return {"link": link, "expires_in": 600}

    def sync_remove(fingerprint: str) -> dict:
        sync_client.remove(fingerprint)
        return sync_status()

    def sync_apply() -> dict:
        """The phones' ops, applied in order with the app's own methods (each saves its version), deleted on the server;
        then a new snapshot for the phones when the files changed. `applied`: how many; `errors`: [{id, error}]:
        - an op the ledger refused (a bad change, a method a phone may not call): deleted, and kept in sync-refused; the
          phone shows the snapshot, where its change is missing;
        - an op that this computer's key does not open: left on the server, for the computer that has the key;
        - a failure of this computer (the disk, kingsmint not installed yet, an import that writes the ledger): that op
          and the later ones wait for the next run (`waiting`);
        - the upload failed (`id` None): the phones get the changes with a later one.
        Nothing when no phone was paired on this computer."""
        if not sync_client.has_key():
            return {"paired": False}
        try:
            can_edit()
        except ValueError as e:  # the ledger takes no change now: the ops wait on the server
            return {"paired": True, "applied": 0, "errors": [{"id": None, "error": str(e), "waiting": True}], "version": None}
        applied, errors, finished = 0, [], []
        seen = sync_client.applied()
        started = root / sync_client.STARTED
        interrupted = started.read_text().strip() if started.exists() else None
        c = psd2_client.client()  # one login for all: each login and delete counts against the ledger's requests a minute
        for o in sync_client.ops(c):
            op, error = o.get("op"), o.get("error")
            if o.get("foreign"):  # sealed with another key: never deleted here, it is another computer's to apply
                errors.append({"id": o["id"], "error": error, "foreign": True})
                continue
            if sync_client.writing(root):  # an import writes the ledger (the CLI, an agent): it would find it half written
                errors.append({"id": o["id"], "error": "kingsmint imports into the ledger now", "waiting": True})
                break
            oid = op.get("op") if op and isinstance(op.get("op"), str) else None
            if oid and oid in seen:  # sent twice (a lost answer), or the server replays it: applied already
                finished.append(o["id"])
                continue
            if not error and op["method"] not in SYNC_METHODS:
                error = f"a phone cannot call {op['method']}"
            elif not error and oid and oid == interrupted and op["method"] == "cash_save":
                # the app closed while it wrote it: written or not, a second time could book it twice
                error = "the app closed while it wrote this cash payment: check that the ledger has it once"
            elif not error:
                if oid:
                    started.write_text(oid)
                wait = crashed = False
                cash = root / "cash.beancount"
                before = cash.read_bytes() if cash.exists() else None
                try:
                    r = app.state.methods[op["method"]](**op["params"])
                    # saved with an error: written, only its version failed
                    error = r.get("error") if isinstance(r, dict) and not r.get("saved") else None
                    wait = str(error or "").startswith(CANNOT_EDIT)  # kingsmint to update or install first
                except OSError as e:  # this computer failed (the disk, a lock)
                    error, wait, crashed = f"{type(e).__name__}: {e}", True, True
                except Exception as e:  # a wrong op or a bug: refused for good, so it never blocks the later ones
                    error = f"{type(e).__name__}: {e}"
                    wait = isinstance(e, ValueError) and str(e).startswith(CANNOT_EDIT)
                if wait:  # this op and the later ones wait for the next run
                    # a cash payment written before the failure: kept as started, so the next run reports it once
                    if not (crashed and (cash.read_bytes() if cash.exists() else None) != before):
                        started.unlink(missing_ok=True)
                    errors.append({"id": o["id"], "error": error, "waiting": True})
                    break
            if oid:
                sync_client.mark_applied(oid)  # before the delete: a failed delete never applies it twice
                seen.add(oid)
            started.unlink(missing_ok=True)
            if error:
                errors.append({"id": o["id"], "error": error})
                sync_client.refused(op or {}, error)
            else:
                applied += 1
            finished.append(o["id"])
            if len(finished) >= 50:  # in batches: an app closed mid-way leaves the rest, mark_applied skips the done ones
                sync_client.done(finished, c)
                finished = []
        if finished:
            sync_client.done(finished, c)
        version = None
        try:
            version = sync_client.push(force=False, c=c, lock=checker.lock)
        except psd2_client.Psd2Error as e:  # shown in the settings: the phones get no new snapshot until it works
            errors.append({"id": None, "error": str(e)})
        return {"paired": True, "applied": applied, "errors": errors, "version": version}

    app.state = SimpleNamespace(checker=checker)
    def exclusive(method):
        """A change of the ledger's files, under the check's lock: `kingsmint check` never reads the files while a
        method writes them (a reimport rewrites all of ledger/), so it never reports a ledger half written."""
        @functools.wraps(method)
        def run(*args, **kwargs):
            with checker.lock:
                return method(*args, **kwargs)
        return run

    app.state.methods = {"query": query, "dashboard": overview, "transactions": transactions, "entry": entry,
                         "entry_save": exclusive(entry_save), "rule_preview": rule_preview,
                         "rule_save": exclusive(rule_save), "entry_reset": exclusive(entry_reset), "cash_save": exclusive(cash_save),
                         "cash_remove": exclusive(cash_remove),
                         "asset_save": exclusive(asset_save), "asset_trade": exclusive(asset_trade), "asset_value": exclusive(asset_value),
                         "asset_value_remove": exclusive(asset_value_remove),
                         "recurring": recurring, "recurring_set": exclusive(recurring_set),
                         "reports": reports, "tags": tags, "tags_save": exclusive(tags_save),
                         "budgets": budget_data, "budget_save": exclusive(budget_save),
                         "budget_tag_save": exclusive(budget_tag_save),
                         "inbox": inbox_data, "settings": settings_data,
                         "save_settings": exclusive(save_settings), "runway_edit": runway_edit,
                         "runway_save": exclusive(runway_save), "history": history, "versions_init": versions_init,
                         "versions_restore": exclusive(versions_restore), "versions_save": versions_save,
                         "psd2_status": psd2_status, "psd2_device": psd2_device, "psd2_banks": psd2_banks,
                         "psd2_connect": psd2_connect, "psd2_complete": psd2_complete, "psd2_sync": psd2_sync,
                         "billing_status": billing_status, "billing_plans": billing_plans,
                         "billing_checkout": billing_checkout, "billing_activate": billing_activate,
                         "billing_cancel": billing_cancel,
                         "billing_portal": billing_portal, "billing_code": billing_code, "billing_join": billing_join,
                         "billing_remove": billing_remove,
                         "accounts_overview": accounts_overview, "psd2_add_accounts": psd2_add_accounts,
                         "import_statements": import_statements,
                         "account_documents": account_documents, "account_rename": account_rename,
                         "state": lambda: dataclasses.asdict(checker.state())}
    if sync_client:
        app.state.methods.update(sync_apply=sync_apply, sync_status=sync_status, sync_pair=sync_pair, sync_remove=sync_remove)
    return app


PRICES = threading.Event()  # set: a new ticker, whose prices refresh_prices downloads at once


def refresh_prices(root: Path, lock) -> None:
    """Once a day while the app runs, at once after PRICES, and an hour after a failure: prices.beancount again
    (prices_once), when the ledger's kingsmint writes the tickers' too. Fava loads the new file by itself."""
    from kingsmint import rates
    if not hasattr(rates, "write"):  # an older kingsmint: `kingsmint rates` by hand
        return
    path, again = root / "prices.beancount", False
    while True:
        if again or PRICES.is_set() or not path.exists() or dt.date.fromtimestamp(path.stat().st_mtime) < dt.date.today():
            PRICES.clear()
            again = prices_once(root, lock)
        PRICES.wait(3600)


def prices_once(root: Path, lock) -> bool:
    """kingsmint rates once, saved as the version "Prices" under the check's lock (versions.save_prices), so an undo
    after it undoes the owner's change, not the prices. Returns whether to try again: a download failed."""
    from kingsmint import rates
    try:
        missing = rates.write(root)
    except Exception:
        logging.exception("prices")
        return True
    for line in missing:
        logging.warning("prices: %s", line)
    try:
        with lock:
            versions.save_prices(root)
    except versions.VersionError:
        logging.exception("prices: version")
    return any(line.endswith(rates.AGAIN) for line in missing)

if __name__ == "__main__":
    out = rpc.claim_stdout()
    ledger, port, ui = Path(sys.argv[1]).resolve(), int(sys.argv[2]), Path(sys.argv[3])
    if first := os.environ.get("KINGSMINT_FIRST_VERSION"):
        try:
            versions.init(ledger.parent, first)
        except versions.VersionError as e:  # the ledger works without versions; History offers to turn them on
            print(f"cannot start the versions: {e}", file=sys.stderr)
    ledger_state.upgrade(ledger.parent)
    app = make_app(ledger, ui)
    threading.Thread(target=refresh_prices, args=(ledger.parent, app.state.checker.lock), daemon=True).start()
    rpc.serve(app.state.methods, out)
    logging.getLogger("werkzeug").setLevel(logging.WARNING)  # not a line per request
    make_server("127.0.0.1", port, app, threaded=True).serve_forever()
