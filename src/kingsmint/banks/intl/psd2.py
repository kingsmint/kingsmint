"""PSD2 account data from any aggregator (GoCardless, Enable Banking, ...): one JSON file per account and booked
day, in the format of docs/psd2.schema.json. The file of a day is a statement of that day: its transactions sum to
the day's balance less the balance before it. Amounts are strings, so no float rounds them.
"""

import datetime as dt
import re
from decimal import Decimal

from kingsmint.banks.common import Statement, Txn, reference

FORMAT = "kingsmint-psd2"


def num(s):
    if not isinstance(s, str) or not re.fullmatch(r"-?\d+(\.\d+)?", s):
        raise ValueError(f"amount {s!r} is not a decimal string such as \"-12.30\"")
    return Decimal(s)


def parse_json(obj):
    """A Statement of the file's day; raises ValueError for a file of another format or version."""
    if obj.get("format") != FORMAT or obj.get("version") != 1:
        raise ValueError(f"not a {FORMAT} version 1 file")
    day = dt.date.fromisoformat(obj["date"])
    txns = []
    for x in obj["transactions"]:
        t = Txn(day, num(x["amount"]), x.get("payee", ""), x.get("narration", ""), x.get("iban", "").replace(" ", ""))
        t.mcc = x.get("mcc", "")
        reference(t, x.get("reference", ""))  # "/VS123/SS/KS0308" fills the variable symbol, as in the PDF parsers
        txns.append(t)
    closing = num(obj["balance"])
    return Statement(obj["iban"].replace(" ", ""), closing - sum(t.amount for t in txns), closing, day, day, txns, obj["currency"])
