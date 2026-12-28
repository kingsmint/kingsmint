"""The pages of the questions in docs/ are those that web/build.py writes."""

import runpy
from pathlib import Path


def test_pages_are_built():
    pages = runpy.run_path(str(Path(__file__).parents[1] / "web" / "build.py"))["pages"]()
    old = [str(p) for p, text in pages.items() if not p.exists() or p.read_text("utf-8") != text]
    assert not old, "run: uv run python web/build.py"
