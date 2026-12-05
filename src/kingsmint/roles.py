"""The accounts the Kingsmint app needs, by their role: the `km-role` metadata of an account's `open`, else the name
accounts.beancount gives it. The importer and the rules keep the names, so the accounts only they write keep theirs too:
Assets:Transit (and `kingsmint check` of it), Expenses:Bank:Fees, the Uncategorized accounts."""

from beancount.core.data import Close, Open

ROLES = {
    "cash": "Expenses:Cash",  # cash, spent when withdrawn; cash.beancount moves it to the categories
    "opening": "Equity:Opening-Balances",  # an asset's value when acquired, money from outside the tracked accounts
    "revaluation": "Equity:Revaluation",  # an asset's value above or below what it cost: not income
    "interest": "Expenses:Loans:Interest",  # what a debt grew by beyond the payments
    "gains": "Income:Investments:Gains",  # an investment's sale
    "investment-fees": "Expenses:Investments:Fees",  # a trade's fee
}


def roles(entries) -> dict[str, str]:
    """The account of each role: the first `open` with that `km-role` that is not closed, else its name."""
    marked, shut = {}, {e.account for e in entries if isinstance(e, Close)}
    for e in entries:
        if isinstance(e, Open) and (role := e.meta.get("km-role")) in ROLES and e.account not in shut:
            marked.setdefault(role, e.account)
    return ROLES | marked


def problems(entries) -> list[str]:
    """A `km-role` that is not a role, or a role on several accounts."""
    out, seen = [], {}
    for e in entries:
        if isinstance(e, Open) and "km-role" in e.meta:
            role = e.meta["km-role"]
            if role not in ROLES:
                out.append(f'{e.account} has km-role: "{role}", which is none of {", ".join(ROLES)}')
            elif role in seen:
                out.append(f'{seen[role]} and {e.account} both have km-role: "{role}": keep it on one')
            else:
                seen[role] = e.account
    return out
