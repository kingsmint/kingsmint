"""usage: uv run kingsmint COMMAND   (in the ledger directory)

  banks                        the supported banks and statement formats
  text FILE                    the text of a statement, as the parsers see it
  scan [PATH ...]              show what the statements in inbox/ (or PATHs) are, without importing
  import [--force] [PATH ...]  import new statements from inbox/ (or PATHs)
  rules                        what reimport would change with the current rules, by rule, without writing
  expected                     the payments in expected.beancount not matched to a booked transaction yet, with
                               the candidates; read-only
  reimport                     rebuild ledger/ from documents/, re-applying the rules; keeps edits to transactions
  reset ID                     the postings and flag of one transaction as kingsmint wrote them, dropping hand edits (an owner's ! stays)
  check                        validate the ledger, and that transfers between own accounts have both sides
  coverage                     the periods each account's imported statements cover, and the gaps
  rename OLD NEW               rename an account (and its sub-accounts) everywhere: files, ledger/, documents/
  psd2-check                   PSD2 days that a statement also covers: do their transactions get the statement's ids
  psd2 device [SERVER]         the ledger's kingsmint server, and this device's key for it (in the system keychain)
  psd2 banks COUNTRY           the banks the server connects, with their ids
  psd2 connect BANK_ID [DAYS]  a consent at the bank: opens it in the browser, waits, keeps the consent
  psd2 complete ID [ADDRESS]   waits for the bank again, or takes the page the bank opened (ADDRESS)
  psd2 fetch [YYYY-MM-DD]      new day files of each consent to inbox/, and today's and pending payments; then `import`
  sync pair                    a one-time link (its QR code) that pairs a phone with this ledger, with the ledger's key
  sync push                    upload the ledger's files, end to end encrypted, for the paired phones
  fava [FAVA OPTIONS]          open Fava on http://localhost:5050
  rates                        prices of the currencies (ECB) and tickers (Yahoo Finance) the ledger holds
  doctor                       check the tools and the ledger files
  upgrade [--apply|--done]     what to change in a ledger made with an older kingsmint; --apply: make the changes
                               that kingsmint can, list the rest; --done: it is changed
  skills                       copy this kingsmint's skills into .claude/skills/ of the ledger, for any agent
  runway                       liquid money, monthly baseline and runway in months, as JSON (saved queries in main.beancount)
  sample                       fill a new ledger with made-up statements, to try kingsmint
"""

import datetime as dt
import re
import shutil
import subprocess
import sys
from pathlib import Path

from beancount import loader
from beancount.core import data, inventory
from beancount.parser import printer

from kingsmint import books, importer, merge, migrations, psd2_client, rates, roles, sample, sync_client
from kingsmint.banks import CSV_PARSERS, PARSERS
from kingsmint.pdf import pdf_text


def run(cmd):
    try:
        sys.exit(subprocess.run(cmd).returncode)
    except KeyboardInterrupt:  # Ctrl+C stops the child too; exit without a traceback
        sys.exit(130)


TOOLS = [  # (any of these programs, why, where to get it)
    (["jj", "git"], "version control of the ledger", "https://jj-vcs.github.io/jj/latest/install-and-setup/ or https://git-scm.com/downloads"),
    (["curl"], "`kingsmint rates` downloads with it", "included in macOS, Windows 10+, and most Linux; https://curl.se/download.html"),
    (["claude"], "the kingsmint skills run in Claude Code", "https://claude.com/claude-code"),
]
LEDGER = ["main.beancount", "accounts.beancount", "rules.beancount", "inbox", "documents"]
PLACEHOLDERS = ["TITLE", "CURRENCY", "LOCALE", "LANGUAGE_CODE"]  # in template/main.beancount, filled by /kingsmint:setup


def coverage(entries, quiet=True):
    """{account: [(first, last), ...]}: the days each imported statement covers, from the importer's balances. Two
    spans whose balances join (the first one's closing balance is the next one's opening balance) are one: nothing
    moved on the days between them. A bank's day files have no file for a day without bookings, so such days
    would show as gaps. `quiet=False`: only such days join, up to a month; else the owner's old bookkeeping may have
    years of payments between two statements with the same balance."""
    spans = {}
    for e in entries:
        if isinstance(e, data.Balance) and Path(e.meta["filename"]).parent.parent.name == "ledger":
            key = (e.account, e.meta["filename"])
            first, last = spans.get(key, ((e.date, e.amount), (e.date, e.amount)))
            spans[key] = (min(first, (e.date, e.amount), key=lambda x: x[0]), max(last, (e.date, e.amount), key=lambda x: x[0]))
    out = {}
    for (account, name), ((first, opening), (last, closing)) in sorted(spans.items(), key=lambda kv: kv[1][0][0]):
        if first == last and Path(name).stem.isdigit():  # IBKR <year>.beancount: one closing balance for the year
            first = dt.date(int(Path(name).stem), 1, 1)
        # the closing balance is dated the day after the statement; an IBKR report has one balance date
        span = [first, last - dt.timedelta(days=1) if last > first else last, opening, closing]
        prev, day_file = out.get(account, []), Path(name).name.startswith("psd2-")
        if prev and first > prev[-1][1] and opening == prev[-1][3] and (
                quiet or (day_file or prev[-1][4]) and (first - prev[-1][1]).days <= 31):
            prev[-1][1], prev[-1][3], prev[-1][4] = max(prev[-1][1], span[1]), closing, day_file
            continue
        out.setdefault(account, []).append([*span, day_file])
    return {account: [(a, b) for a, b, *_ in spans] for account, spans in out.items()}


def gaps(spans):
    return [(a[1] + dt.timedelta(days=1), b[0] - dt.timedelta(days=1)) for a, b in zip(spans, spans[1:])
            if a[0] < a[1] and b[0] < b[1] and b[0] > a[1] + dt.timedelta(days=1)]


def duplicates(entries):
    """{id: [transaction, ...]} of ids that more than one transaction has: overlapping statements of one account."""
    seen = {}
    for e in entries:
        if isinstance(e, data.Transaction) and "id" in e.meta:
            seen.setdefault(e.meta["id"], []).append(e)
    return {i: es for i, es in seen.items() if len(es) > 1}


def transit(entries):
    """Assets:Transit balance on the last day every current account is imported, and the day since when it
    has not been empty; not empty = a transfer with a missing side."""
    ends = [spans[-1][1] for spans in coverage(entries).values()]
    if not ends:
        return None, inventory.Inventory(), None
    # shortcut: an account whose statements stop 2 months before the newest one counts as finished,
    # and transfers take up to a week; mark finished accounts with `statements_until` if this misfires
    day = min(d for d in ends if d >= max(ends) - dt.timedelta(days=62)) - dt.timedelta(days=7)
    total, since = inventory.Inventory(), None
    for e in entries:  # sorted by date
        if isinstance(e, data.Transaction) and e.date <= day:
            for p in e.postings:
                if p.account == "Assets:Transit":
                    total.add_amount(p.units)
                    since = None if total.is_empty() else since or e.date
    return day, total, since


def check():
    entries, errors, _ = loader.load_file("main.beancount")
    printer.print_errors(errors)
    day, total, since = transit(entries)
    fails = []
    if old := old_files():
        fails.append(f"{len(old)} files in ledger/ have no transaction ids (written by an older kingsmint), so edits "
                     "there would be lost on reimport; run `uv run kingsmint upgrade`")
    try:
        merge.collect(Path.cwd())  # what reimport reads before it deletes ledger/
    except ValueError as e:
        fails.append(str(e))
    fails += roles.problems(entries)
    if not total.is_empty():
        fails.append(f"Assets:Transit is {', '.join(str(p.units) for p in total)} since {since}: a transfer between own "
                     "accounts has one side only; import the other account's statement for that day")
    pairs, docs = {}, {f.name for f in Path("documents").rglob("*")}  # (file, file) -> dates of the movements both have
    gone = {}  # (file, file) -> their statements that are not in documents/: a reimport would lose the days of those
    for es in duplicates(entries).values():
        files = tuple(sorted({rel(e.meta["filename"]) for e in es}))
        pairs.setdefault(files, []).append(es[0].date)
        gone.setdefault(files, set()).update({e.meta["document"] for e in es if "document" in e.meta} - docs)
    fails += [f"{' and '.join(files)} have the same {len(dates)} movements ({min(dates)} .. {max(dates)}): the statements overlap; "
              + (f"{', '.join(sorted(gone[files]))} is not in documents/: import that statement again, and do not run `kingsmint "
                 "reimport` before, which would lose its days" if gone[files] else
                 "run `uv run kingsmint reimport`, which takes each day from one of them") for files, dates in pairs.items()]
    orphans = Path(merge.ORPHANS)
    if n := len(re.findall(r"(?m)^\d{4}-\d\d-\d\d ", orphans.read_text(encoding="utf-8") if orphans.exists() else "")):
        fails.append(f"{orphans.as_posix()}: {n} entries edited by hand that `reimport` no longer writes to ledger/; "
                     "copy what the user changed into the matching transaction in ledger/ (same date and amount), or "
                     "drop it, then delete the entry from this file")
    for f in fails:
        print(f"FAIL {f}")
    sys.exit(1 if errors or fails else 0)


def runway():
    """The runway from the saved queries `Liquid money` and `Baseline` (its `today` column), in the operating currency.
    null where a query is missing (a ledger older than the queries) or the baseline is 0 (no expenses yet)."""
    import json

    import beanquery

    entries, errors, options = loader.load_file("main.beancount")
    queries = {e.name: e.query_string for e in entries if isinstance(e, data.Query)}
    currency = (options["operating_currency"] or ["EUR"])[0]
    conn = beanquery.connect("beancount:", entries=entries, errors=errors, options=options)
    liquid = baseline = None
    if "Liquid money" in queries:
        liquid = sum(inv.get_currency_units(currency).number for _, inv in conn.execute(queries["Liquid money"]).fetchall())
    if "Baseline" in queries:
        baseline = (conn.execute(queries["Baseline"]).fetchone() or [None])[0]
    months = liquid / baseline if liquid is not None and baseline else None
    print(json.dumps({"currency": currency, "liquid": liquid and round(float(liquid)), "baseline": baseline and round(float(baseline)),
                      "months": months and round(float(months), 1)}))


def reimport():
    if not any(f.is_file() for f in Path("documents").rglob("*") if f.name != ".keep") and not Path("ledger", books.FOLDER).is_dir():
        sys.exit("nothing in documents/ to reimport from; run in the ledger directory")
    with merge.writing(Path.cwd()):
        importer.main(["--force", "documents"], clear=True)


def old_files():
    """Statement files in ledger/ that a kingsmint before transaction ids wrote: edits there would be lost."""
    return [f for f in sorted(Path("ledger").glob("*/*.beancount")) if re.fullmatch(r"\d{4}-\d\d|csv-\d{4}", f.stem)
            and (text := f.read_text(encoding="utf-8")).startswith("; generated by kingsmint")
            and re.search(r"(?m)^\d{4}-\d\d-\d\d [*!] ", text) and "\n  id: " not in text]


def rel(name):
    return Path(name).relative_to(Path.cwd()).as_posix() if Path(name).is_absolute() else name


def show_coverage():
    entries = loader.load_file("main.beancount")[0]
    cov = coverage(entries)
    closed = {e.account for e in entries if isinstance(e, data.Close)}
    # accounts that still get statements: missing up to the end of last month, the newest one a bank can issue
    current = {e.account for e in entries if isinstance(e, data.Open) and ("iban" in e.meta or "ibkr" in e.meta)
               and "statements_until" not in e.meta and e.account not in closed}
    for account in sorted(current - cov.keys()):
        print(f"{account}  never imported")
    month_end = dt.date.today().replace(day=1) - dt.timedelta(days=1)
    for account, spans in cov.items():
        missing = gaps(spans)
        if account in current and spans[-1][1] < month_end:
            missing.append((spans[-1][1] + dt.timedelta(days=1), month_end))
        print(f"{account}  {spans[0][0]} .. {spans[-1][1]}" + "".join(f"  missing {a} .. {b}" for a, b in missing))


def banks():
    """One line per parser module: its name and the first line of its docstring."""
    names = {p.__module__ for _, p in PARSERS + CSV_PARSERS} | {"kingsmint.banks.intl.ibkr"}
    for name in sorted(names):
        doc = (sys.modules[name].__doc__ or "").strip().splitlines() or [""]
        print(f"{name.removeprefix('kingsmint.banks.').replace('kingsmint_local.', 'local.')}  {doc[0]}")


CHANGELOG = Path(__file__).with_name("CHANGELOG.md")
VERSION_FILE = Path(".kingsmint-version")  # in the ledger: the kingsmint version whose template it matches


def releases():
    """[(version, its `### Ledger` text)] from CHANGELOG.md, newest first; the first is the installed version."""
    out = []
    for section in re.split(r"^## ", CHANGELOG.read_text(encoding="utf-8"), flags=re.M)[1:]:
        head, _, body = section.partition("\n")
        if re.fullmatch(r"\d+(\.\d+)*", head.strip()):
            m = re.search(r"^### Ledger\n(.*?)(?=^### |\Z)", body, re.M | re.S)
            out.append((head.strip(), m.group(1).strip() if m else ""))
    return out


def pending():
    """The ledger changes of the versions newer than the ledger's, oldest first. No file: made before 0.1.1."""
    have = VERSION_FILE.read_text(encoding="utf-8").strip() if VERSION_FILE.exists() else "0.1.0"
    key = lambda v: tuple(int(x) for x in v.split("."))
    return have, [(v, text) for v, text in reversed(releases()) if key(v) > key(have) and text]


def pin(installed):
    """pyproject.toml of the ledger takes the kingsmint it was upgraded with: a git source gets its tag, a release's
    wheel (a ledger of the Kingsmint app) the wheel of that release, so the Claude app's own kingsmint and `uv run`
    agree; a path source is the user's checkout, only checked."""
    p = Path("pyproject.toml")
    text = p.read_text(encoding="utf-8") if p.exists() else ""
    if m := re.search(r'^kingsmint = \{ *git = "([^"]+)"[^}\n]*\}', text, re.M):
        line = f'kingsmint = {{ git = "{m[1]}", tag = "v{installed}" }}'
        if m[0] != line:
            p.write_text(text.replace(m[0], line), encoding="utf-8")
            print(f"pyproject.toml: kingsmint from tag v{installed}; commit it with uv.lock")
    elif m := re.search(r'^kingsmint = \{ *url = "([^"]+/releases/download/)v[^"/]+/kingsmint-[^"/]+\.whl" *\}', text, re.M):
        line = f'kingsmint = {{ url = "{m[1]}v{installed}/kingsmint-{installed}-py3-none-any.whl" }}'
        if m[0] != line:
            p.write_text(text.replace(m[0], line), encoding="utf-8")
            print(f"pyproject.toml: kingsmint from the wheel of v{installed}; commit it with uv.lock")
    elif m := re.search(r'^kingsmint = \{ *path = "([^"]+)"', text, re.M):
        src = Path(m[1]).expanduser() / "pyproject.toml"
        v = re.search(r'^version = "([^"]+)"', src.read_text(encoding="utf-8"), re.M)[1] if src.exists() else "?"
        if v != installed:
            print(f"WARN pyproject.toml takes kingsmint {v} from {m[1]}, the ledger is at {installed}: update that "
                  f"checkout, or take the release: `uv add \"git+https://github.com/kingsmint/kingsmint\" --tag v{installed}`")


def check_text() -> str:
    """What `kingsmint check` says of the ledger: empty when it passes."""
    p = subprocess.run([sys.executable, "-c", "import sys; sys.argv[1:] = ['check']; from kingsmint.cli import main; main()"],
                       capture_output=True, text=True, encoding="utf-8")
    return (p.stdout + p.stderr).strip() if p.returncode else ""


def apply_upgrade():
    """The ledger changes of the newer versions, oldest first, made by their migrations (migrations.py). It stops at the
    first version whose changes need the agent, or whose changes make `kingsmint check` worse (then undone): the ledger
    is at the version before, and the rest is listed as `upgrade` lists it."""
    have, todo = pending()
    template = skills_source("template")
    before = check_text() if todo else ""
    for i, (v, text) in enumerate(todo):
        led = migrations.Ledger(Path.cwd(), template)
        left = migrations.MIGRATIONS[v](led) if v in migrations.MIGRATIONS else [text]
        if not left and (after := check_text()) and after != before:
            led.restore()
            left = [f"The changes of {v} made `kingsmint check` fail, so kingsmint undid them; make them by hand:\n\n"
                    f"{text}\n\nThe check said:\n{after}"]
        if left:
            print(f"## {v}\n\n" + "\n".join(f"- {s}" if not s.startswith("- ") else s for s in left) + "\n")
            for later, text in todo[i + 1:]:
                print(f"## {later}\n\n{text}\n")
            print(f"The template these refer to: {template}")
            print("Apply these to the ledger (they keep the owner's own edits), then run `kingsmint upgrade --done`.")
            return
        VERSION_FILE.write_text(v + "\n", encoding="utf-8")
        print(f"applied the ledger changes of kingsmint {v}")
    upgrade(["--done"])


def upgrade(args):
    installed = releases()[0][0]
    if args == ["--apply"]:
        return apply_upgrade()
    if args == ["--done"]:
        VERSION_FILE.write_text(installed + "\n", encoding="utf-8")
        print(f"ledger is at kingsmint {installed}")
        pin(installed)
        if old_files():
            print("reimport: the statements in ledger/ get transaction ids, so edits there survive later reimports")
            reimport()
        return
    have, todo = pending()
    if not todo:
        print(f"nothing to change: the ledger is at kingsmint {have}, installed {installed}")
    for v, text in todo:
        print(f"## {v}\n\n{text}\n")
    if todo:
        print(f"The template these refer to: {skills_source('template')}")
        print("Apply these to the ledger (they keep the owner's own edits), then run `kingsmint upgrade --done`.")


SKILLS = Path(".claude/skills")
SKILLS_PREFIX = "kingsmint-"  # the copies; other skills in .claude/skills/ are the owner's


def skills_source(name="skills"):
    """The skills (or the template) of this kingsmint: in the package (a wheel), or beside it in a checkout."""
    here = Path(__file__).parent
    return next(p for p in [here / name, here.parent.parent / name] if p.is_dir())


def skills():
    """Copies the skills an agent needs in a ledger (not setup: the ledger exists) into .claude/skills/kingsmint-*,
    replacing older copies and removing skills this version no longer has. They match the kingsmint the ledger runs,
    so any agent (Claude Code without the plugin, Codex, Cursor through AGENTS.md) follows the same steps."""
    src = skills_source()
    names = sorted(p.name for p in src.iterdir() if (p / "SKILL.md").exists() and p.name != "setup")
    SKILLS.mkdir(parents=True, exist_ok=True)
    for old in SKILLS.glob(SKILLS_PREFIX + "*"):
        if old.name.removeprefix(SKILLS_PREFIX) not in names:
            shutil.rmtree(old)
    for name in names:
        dest = SKILLS / (SKILLS_PREFIX + name)
        shutil.rmtree(dest, ignore_errors=True)
        shutil.copytree(src / name, dest)
    print(f"skills in {SKILLS}: {', '.join(names)}")


def doctor():
    problems = 0

    def report(ok, name, hint):
        nonlocal problems
        problems += not ok
        print(f"ok   {name}" if ok else f"FAIL {name}: {hint}")

    for names, why, where in TOOLS:
        report(any(shutil.which(n) for n in names), " or ".join(names), f"{why}; install: {where}")
    missing = [f for f in LEDGER if not Path(f).exists()]
    report(not missing, "ledger files", f"missing {', '.join(missing)}; run in the ledger directory, or create one with /kingsmint:setup")
    if not missing:
        left = [p for p in PLACEHOLDERS if f'"{p}"' in Path("main.beancount").read_text(encoding="utf-8")]
        report(not left, "setup", f"{', '.join(left)} not replaced in main.beancount; see the setup skill")
        errors = loader.load_file("main.beancount")[1]
        report(not errors, "ledger", f"{len(errors)} errors; see `uv run kingsmint check`")
        have, todo = pending()
        if todo:
            print(f"WARN ledger made with kingsmint {have}, installed {releases()[0][0]}: run `uv run kingsmint upgrade`")
    sys.exit(1 if problems else 0)


ACCOUNT = re.compile(r"[A-Z][A-Za-z0-9-]*(:[A-Z0-9][A-Za-z0-9-]*)+")
SKIP = {".venv", ".git", ".jj", "node_modules", "documents", "inbox"}


def rename(old, new, root=None):
    """Renames account `old` and its sub-accounts to `new` in every .beancount file of the ledger (kingsmint's base
    copies in .kingsmint/ too, so the merge of hand edits holds), in reports/*.toml, and moves their folders in ledger/
    and documents/. A change of owner is one: Assets:Me:Bank:X:Current -> Assets:Co:Bank:X:Current."""
    root = root or Path.cwd()
    if not ACCOUNT.fullmatch(old) or not ACCOUNT.fullmatch(new) or old.split(":")[0] != new.split(":")[0]:
        return print(f"FAIL {old} -> {new}: an account name, of the same type (Assets, Expenses, ...)")
    entries = loader.load_file(str(root / "main.beancount"))[0]
    names = {e.account for e in entries if isinstance(e, data.Open)}
    if old not in names:
        return print(f"FAIL {old}: no such account")
    if any(n == new or n.startswith(new + ":") for n in names):
        return print(f"FAIL {new}: the account exists")
    if new.startswith(old + ":") or old.startswith(new + ":"):  # a folder cannot move into itself
        return print(f"FAIL {old} -> {new}: not into its own sub-account or parent")
    token = re.compile(r"(?<![A-Za-z0-9:\-])" + re.escape(old) + r"(?=[:\s,;)\]\"']|$)", re.M)
    changed = 0
    files = [f for pattern in ("*.beancount", "reports/*.toml") for f in root.rglob(pattern)
             if not SKIP & set(f.relative_to(root).parts[:-1])] + books.sources(root)
    for f in files:
        text = f.read_text(encoding="utf-8")
        new_text = token.sub(new, text)
        if new_text != text:
            f.write_text(new_text, encoding="utf-8")
            changed += 1
    # the folders of the renamed accounts only: "-" is allowed in a name, so Tatra-Savings is not under Tatra
    moved = [a for a in names if a == old or a.startswith(old + ":")]
    for folder in (root / "ledger", root / merge.BASE / "ledger"):
        for a in moved:
            d = folder / a.replace(":", "-")
            if d.is_dir():
                d.rename(folder / (new + a[len(old):]).replace(":", "-"))
    docs_old, docs_new = root / "documents" / old.replace(":", "/"), root / "documents" / new.replace(":", "/")
    if docs_old.is_dir():
        docs_new.parent.mkdir(parents=True, exist_ok=True)
        docs_old.rename(docs_new)
    print(f"ok   {old} -> {new}: {changed} files")


def main():
    sys.stdout.reconfigure(encoding="utf-8")  # Windows pipes default to the ANSI code page
    cmd, args = (sys.argv[1], sys.argv[2:]) if len(sys.argv) > 1 else ("", [])
    if cmd == "banks":
        banks()
    elif cmd == "text" and len(args) == 1:
        f = Path(args[0])
        print(pdf_text(f) if f.suffix.lower() == ".pdf" else f.read_text(encoding="utf-8-sig"))
    elif cmd == "import":
        with merge.writing(Path.cwd()):
            importer.main(args)
    elif cmd == "scan":
        importer.scan([Path(a) for a in args] or [importer.ROOT / "inbox"])
    elif cmd == "rules":
        importer.preview()
    elif cmd == "expected" and not args:
        importer.show_expected()
    elif cmd == "reimport":
        reimport()
    elif cmd == "reset" and len(args) == 1:
        with merge.writing(Path.cwd()):
            merge.reset_id(Path.cwd(), args[0])
    elif cmd == "check":
        check()
    elif cmd == "coverage":
        show_coverage()
    elif cmd == "rename" and len(args) == 2:
        rename(*args)
    elif cmd == "psd2-check" and not args:
        importer.check_psd2()
    elif cmd == "psd2" and psd2_client.main(args):
        pass
    elif cmd == "sync" and sync_client.main(args):
        pass
    elif cmd == "fava":  # port 5050: 5000 is taken by AirPlay on macOS
        run(["fava", "--port", "5050", *args, "main.beancount"])
    elif cmd == "rates":
        rates.main()
    elif cmd == "doctor":
        doctor()
    elif cmd == "upgrade" and args in ([], ["--apply"], ["--done"]):
        upgrade(args)
    elif cmd == "skills" and not args:
        skills()
    elif cmd == "runway" and not args:
        runway()
    elif cmd == "sample" and not args:
        sample.main()
    else:
        sys.exit(__doc__)
