"""A receipt in documents/, linked to a transaction in ledger/: `kingsmint reimport` keeps the link and does not read
the receipt as a statement."""
import shutil

import pytest
from beancount import loader

from kingsmint import cli, importer


@pytest.fixture
def root(ledger, tmp_path, monkeypatch):
    root = tmp_path / "ledger"
    shutil.copytree(ledger, root)
    monkeypatch.chdir(root)
    monkeypatch.setattr(importer, "ROOT", root)
    monkeypatch.setattr(importer, "LEDGER", root / "main.beancount")
    return root


def test_receipt_survives_reimport(root, capsys):
    e = next(e for e in loader.load_file(str(root / "main.beancount"))[0] if "id" in e.meta and e.meta["filename"].startswith(str(root / "ledger")))
    name = f"{e.date}.receipt.pdf"
    folder = root / "documents" / e.postings[0].account.replace(":", "/")
    (folder / name).write_bytes(b"not a statement")  # pdf_text cannot read it: a FAIL if the import took it
    path = root / e.meta["filename"]
    text = path.read_text()
    line = f'  id: "{e.meta["id"]}"\n'
    path.write_text(text.replace(line, line + f'  document-receipt: "{name}"\n', 1))
    capsys.readouterr()
    cli.reimport()
    out = capsys.readouterr().out
    assert f"skip {name}: a document" in out and "FAIL" not in out, out
    entries, errors, _ = loader.load_file(str(root / "main.beancount"))
    assert not errors  # the link finds the file (fava.plugins.link_documents)
    assert next(x for x in entries if x.meta.get("id") == e.meta["id"]).meta["document-receipt"] == name
    assert (folder / name).exists()
