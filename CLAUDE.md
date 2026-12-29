# kingsmint

The engine of a kingsmint ledger: the `kingsmint` Python package (`src/kingsmint/`: the importer, the parsers in
`banks/<country>/<bank>.py`, ECB rates), the Claude Code plugin (`skills/`, `.claude-plugin/`), and `template/`, which
`/kingsmint:setup` copies into a new ledger repository. Users' ledgers depend on this package and run it in
their own directory (`ROOT = Path.cwd()`).

- This repository is public. Personal data (IBANs, names, amounts, real statements) never goes into
  code, tests, examples, or commit messages; tests use synthetic values.
- The app here (Beancount) gets only fixes; a new one replaces it. Its tests (`test.yml`) do not run when
  only the website changes (`web.yml` checks that). Before a release run them also on macOS, by hand:
  `gh workflow run test --ref <branch>`.
- `uv run --group dev pytest` must pass. A change of the app's page (`app/ui/`) or server (`app/server/`) also passes
  `uv run --group e2e pytest tests/e2e -n 4`: the page in a browser with the real server (`tests/e2e/harness.py`); a
  new command in `main.rs` needs its double there. A parser change is verified by importing real statements in a
  ledger that uses this checkout, where every statement must reconcile, and the output must be unchanged
  for the statements that worked before.
- `main` may hold unreleased changes, under `## Unreleased` in the CHANGELOG. Users install the plugin from the
  tag in `.claude-plugin/marketplace.json` (`ref`), and ledgers pin kingsmint to the tag of the plugin's version,
  so skills and package always come from the same tag. A release is one commit on `main`: the version in
  `pyproject.toml`, `.claude-plugin/plugin.json`, `desktop/manifest.json`, `app/src-tauri/tauri.conf.json`,
  `app/src-tauri/Cargo.toml` and `Cargo.lock`, the CHANGELOG heading and `uv.lock`, and
  `ref` set to `v<version>`. Then tag that commit `v<version>` and push the tag; the release workflow checks both.
- A change to `template/` that existing ledgers need gets a migration in `src/kingsmint/migrations.py` for its
  version, with its case in `tests/test_migrations.py`, besides its `### Ledger` line: `kingsmint upgrade --apply`
  makes the change when the app opens a ledger, and the line tells the agent what to do where the migration finds
  text the owner changed. A suggestion the owner may decline (marked "Optional") stays a line only.
- A commit message says what changed in the first line, and in the body why: the problem, what the user
  reported, what was tested. `src/kingsmint/CHANGELOG.md` gets a line for each change a user notices; a change to `template/` also gets
  a line under `### Ledger`, saying what to change in an existing ledger and why.
- The app's pages (`app/ui`) take their layout from Web Awesome's utility classes in the markup (`wa-stack`,
  `wa-cluster`, `wa-split`, `wa-grid`, `wa-gap-*`, `wa-align-*`, `wa-caption-s`, `wa-color-text-quiet`), as CUBE CSS
  composes; `style.css` holds only a block's own look that no utility gives: its border, colors, states.
- The question pages of kingsmint.org and their cards on the main pages are built: `uv run python web/build.py` writes them
  into `docs/`. The layout is in `web/question.html` and `web/card.html`, the texts in `web/questions/<question>.toml`
  (one file per question, both languages) and `web/texts.toml`, the look in `docs/style.css`. Never edit those pages by hand.
- Skills follow the writing rules for agent documents: steps with a clear end condition, reference only
  where a branch needs it.
