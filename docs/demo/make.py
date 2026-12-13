# /// script
# dependencies = ["openpyxl"]
# ///
"""The sample files of the tutorial: uv run docs/demo/make.py

Three months of made-up statements of Jana Vzorová and her company Vzorka s.r.o., and her made-up household book before
them. No person, company account, IBAN (bank code 0000 does not exist) or amount is real, and each PDF says so. The
amounts of a transfer are the same in both accounts, and every statement reconciles (tests/test_demo.py imports them).
"""
import csv
import datetime as dt
import gzip
import io
import sys
import zipfile
from decimal import Decimal as D
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parents[1] / "tests"))
from pdf import text_pdf  # noqa: E402


def iban(number):  # with valid check digits, as a bank's
    bban = f"0000{number:016d}"
    return f"SK{98 - int(bban + '282000') % 97:02d}{bban}"


CURRENT, SAVINGS, COMPANY, TRAVEL, LYNX = (iban(n) for n in (1111111111, 1111111122, 2222222222, 3333333333, 4444444444))
CLIENT_A, CLIENT_B, LANDLORD, FRIEND, TAX, SOCIAL, BOOKS, ENERGY = (iban(n) for n in range(5000000001, 5000000009))
SAMPLE = "UKÁŽKA - vymyslené údaje, nie je to skutočný výpis z banky"
ME, CO = "Jana Vzorová", "Vzorka s.r.o."
MONTHS = [(9, 30), (10, 31), (11, 30)]


def sk(x):  # 1.234,50
    return f"{x:,.2f}".replace(",", " ").replace(".", ",").replace(" ", ".")


# (day, amount, partner, text, partner's IBAN); without an IBAN it is a card payment, a fee or interest
current = {
    9: [(1, -640, "Byty Nova s.r.o.", "Nájom", LANDLORD), (2, "-62.35", "Lidl Bratislava", "", ""), (3, -95, "Energie Západ a.s.", "Elektrina a plyn", ENERGY),
        (5, "-17.99", "Netflix", "", ""), (9, "-71.20", "Tesco Bratislava", "", ""), (10, 2100, CO, "Odmena", COMPANY),
        (12, -300, ME, "Sporenie", SAVINGS), (12, -200, ME, "Na cestovanie", TRAVEL), (15, -500, ME, "Investovanie", LYNX),
        (18, "-58.40", "Slovnaft", "", ""), (20, "-34.50", "Pizzeria Roma", "", ""), (24, "-66.10", "Lidl Bratislava", "", ""),
        (27, "-24.00", "SumUp *Stanok", "", "")],
    10: [(1, -640, "Byty Nova s.r.o.", "Nájom", LANDLORD), (3, -95, "Energie Západ a.s.", "Elektrina a plyn", ENERGY), (5, "-17.99", "Netflix", "", ""),
         (6, "-74.85", "Lidl Bratislava", "", ""), (8, -150, "Peter Skúšobný", "Požičané", FRIEND), (10, 2100, CO, "Odmena", COMPANY),
         (12, -300, ME, "Sporenie", SAVINGS), (12, -200, ME, "Na cestovanie", TRAVEL), (15, -500, ME, "Investovanie", LYNX),
         (16, "-61.30", "Slovnaft", "", ""), (22, "-38.20", "Lekáreň Zdravie", "", ""), (27, "-69.45", "Tesco Bratislava", "", "")],
    11: [(2, -640, "Byty Nova s.r.o.", "Nájom", LANDLORD), (3, -95, "Energie Západ a.s.", "Elektrina a plyn", ENERGY), (5, "-17.99", "Netflix", "", ""),
         (7, "-68.15", "Lidl Bratislava", "", ""), (10, 2100, CO, "Odmena", COMPANY), (11, 50, "Peter Skúšobný", "Splátka", FRIEND),
         (12, -300, ME, "Sporenie", SAVINGS), (12, -200, ME, "Na cestovanie", TRAVEL), (16, -500, ME, "Investovanie", LYNX),
         (18, "-82.60", "Tesco Bratislava", "", ""), (21, "-46.00", "Paypal *Market", "", ""), (25, "-42.80", "Bistro Centrum", "", "")],
}
company = {
    9: [(4, 4200, "Klient Alfa s.r.o.", "Faktúra 2026015", CLIENT_A), (10, -2100, ME, "Odmena", CURRENT), (15, -120, "Účtovníčka Presná", "Účtovníctvo 8/2026", BOOKS),
        (21, "-49.00", "Softvér Cloud", "", ""), (25, -640, "Daňový úrad", "DPH 8/2026", TAX), (30, "-6.00", "", "Poplatok za vedenie účtu", "")],
    10: [(5, 4200, "Klient Alfa s.r.o.", "Faktúra 2026016", CLIENT_A), (8, -310, "Sociálna poisťovňa", "Odvody 9/2026", SOCIAL), (10, -2100, ME, "Odmena", CURRENT),
         (15, -120, "Účtovníčka Presná", "Účtovníctvo 9/2026", BOOKS), (21, "-49.00", "Softvér Cloud", "", ""), (30, "-6.00", "", "Poplatok za vedenie účtu", "")],
    11: [(4, 4200, "Klient Alfa s.r.o.", "Faktúra 2026017", CLIENT_A), (6, 1500, "Klient Beta a.s.", "Faktúra 2026018", CLIENT_B), (9, -310, "Sociálna poisťovňa", "Odvody 10/2026", SOCIAL),
         (10, -2100, ME, "Odmena", CURRENT), (16, -120, "Účtovníčka Presná", "Účtovníctvo 10/2026", BOOKS), (19, "-389.00", "Alza.sk", "", ""),
         (21, "-49.00", "Softvér Cloud", "", ""), (30, "-6.00", "", "Poplatok za vedenie účtu", "")],
}
# the account at a bank that kingsmint does not know: the October holiday was paid from it, from two countries
travel = [("2026-09-12", 200, "Prevod", ME + " / Na cestovanie"), ("2026-10-12", 200, "Prevod", ME + " / Na cestovanie"), ("2026-10-22", "-11.50", "Karta", "ASFINAG Vignette Wien"),
          ("2026-10-22", "-64.20", "Karta", "OMV Tankstelle Linz"), ("2026-10-25", "-412.00", "Karta", "Hotel Alpenblick Salzburg"), ("2026-10-23", "-38.70", "Karta", "SPAR Salzburg"),
          ("2026-10-24", "-57.40", "Karta", "Gasthof Zur Post Salzburg"), ("2026-10-24", "-29.00", "Karta", "Museum Salzburg"), ("2026-11-12", 200, "Prevod", ME + " / Na cestovanie")]
travel.sort(key=lambda r: r[0])


def vub(path, month, last, opening, rows):
    out = ["VÚB, a.s.", SAMPLE, "VÝPIS Z ÚČTU", "Typ:        BEŽNÝ ÚČET", f"Názov:      {ME.upper()}", f"Číslo:      {CURRENT}",
           "Vlastné použiteľné prostriedky", f"  k {dt.date(2026, month, 1) - dt.timedelta(days=1):%d.%m.%Y}      {sk(opening)}",
           "Dátum   Popis transakcie                           Suma     Poplatok"]
    for i, (day, amount, name, text, partner) in enumerate(rows):
        ref, date = f"UK{month:02d}{i:02d}A1B2C3D", f"{day:02d}/{month:02d}"
        out.append(f"{date}  {partner or 'Platba kartou':<42}{sk(D(amount)):>14}")
        if partner:
            out += [f"       {'Prevod z iného účtu' if D(amount) > 0 else 'Platba na iný účet':<30}{ref}", f"       Názov: {name}", f"       Účel platby: {text}"]
        else:
            out.append(f"{date} {name + '12:30':<36}{ref}")
    closing = opening + sum(D(r[1]) for r in rows)
    text_pdf(path, "\n".join([*out, f"Vlast. použit. prostr. k {last}.{month:02d}.2026", f"  {sk(closing)}", "ROZPIS POPLATKOV"]))
    return closing


def tatra(path, month, last, opening, rows):
    num = lambda x: f"{abs(x):,.2f}{'-' if x < 0 else ''}"
    before = dt.date(2026, month, 1) - dt.timedelta(days=1)
    out = ["Tatra banka, a.s.", SAMPLE, f"Podnikateľský účet        2222222222    Mena  EUR                 Dátum {last}.{month:02d}.2026",
           f"IBAN {COMPANY}", f"Majiteľ účtu:  {CO}", f"Posledný výpis {before:%d.%m.%Y}           {num(opening)}"]
    for day, amount, name, text, partner in rows:
        amount, date = D(amount), f"{day:02d}.{month:02d}.2026"
        kind = ("Prevod v prospech" if amount > 0 else "Prevod na ťarchu") if partner else "Platba kartou" if name else text
        out.append(f"{date}  {kind:<26}{date}  {num(amount):>16}")
        if partner:
            out += [f"            {'Platiteľ' if amount > 0 else 'Príjemca'}: {partner}", f"              {name}", f"            Detail: {text}"]
        elif name:
            out.append(f"            Miesto platby: BRATISLAVA      {name}")
    closing = opening + sum(D(r[1]) for r in rows)
    text_pdf(path, "\n".join([*out, f"SPOLU{num(closing - opening):>58}", f"Zostatok na účte ku dňu vystavenia výpisu:            {num(closing)}"]))
    return closing


def unknown_bank(path):
    balance = opening = D("350.00")
    rows = []
    for date, amount, kind, text in travel:
        amount = D(amount)
        balance += amount
        rows.append(f"{date}  {kind:<9}{text:<36}{f'{-amount:.2f}' if amount < 0 else '':>9}{f'{amount:.2f}' if amount > 0 else '':>10}{balance:>10.2f}")
    text_pdf(path, "\n".join(["BANKA VZOR, a.s.", SAMPLE, "", "PREHĽAD ÚČTU", f"Klient     {ME}", "Produkt    Účet na cestovanie", f"Účet       {TRAVEL}   EUR",
                              "Obdobie    2026-09-01 až 2026-11-30", "", f"{'Dátum':<12}{'Druh':<9}{'Popis':<36}{'Debet':>9}{'Kredit':>10}{'Zostatok':>10}",
                              f"{'':<12}{'Počiatočný zostatok':<64}{opening:>10.2f}", *rows, f"{'':<12}{'Konečný zostatok':<64}{balance:>10.2f}"]))


def savings(path):
    rows, balance = [], D(5200)
    for month, last in MONTHS:
        interest = (balance * D("0.02") / 12).quantize(D("0.01"))
        for day, amount, partner, name, info in [(12, D(300), CURRENT, ME, "Sporenie"), (last, interest, "", "Úrok", "")]:
            balance += amount
            rows.append(f"2026{month:02d}{day:02d};{f'{amount:.2f}'.replace('.', ',')};{partner};{name};{info};NOTPROVIDED;{f'{balance:.2f}'.replace('.', ',')}")
    head = "Dátum zaúčtovania;Suma;Účet partnera;Názov partnera;Doplňujúce informácie;Referencia partnera;Účtovný zostatok"
    path.write_text("\n".join([head, *rows]) + "\n", encoding="utf-8")


def lynx(path):
    """Euros and dollars: deposits, an exchange, two purchases and interest. The prices are made up."""
    sections = [
        ("Statement", "Field Name,Field Value", ["Title,Activity Statement", 'Period,"September 1, 2026 - November 30, 2026"']),
        ("Account Information", "Field Name,Field Value", [f"Name,{ME} (sample)", "Account,U0000001", "Customer Type,Individual", "Base Currency,EUR", "Master Name,Lynx B.V."]),
        ("Cash Report", "Currency Summary,Currency,Total", ["Starting Cash,EUR,1000", "Starting Cash,USD,0", "Ending Cash,EUR,1177.37", "Ending Cash,USD,241"]),
        ("Deposits & Withdrawals", "Currency,Settle Date,Description,Amount", [f"EUR,2026-{d},Electronic Fund Transfer,500" for d in ("09-16", "10-16", "11-17")] + ["Total,,,1500"]),
        ("Trades", "DataDiscriminator,Asset Category,Currency,Symbol,Date/Time,Quantity,T. Price,Proceeds,Comm/Fee,Basis",
         ['Order,Stocks,EUR,VWCE,"2026-09-18, 10:00:00",6,120,-720,-1.25,721.25', 'Order,Stocks,USD,AAPL,"2026-10-21, 16:00:00",2,230,-460,-1,461']),
        ("Trades", "DataDiscriminator,Asset Category,Currency,Symbol,Date/Time,Quantity,T. Price,Proceeds,Comm in EUR", ['Order,Forex,USD,EUR.USD,"2026-10-20, 10:00:00",-600,1.17,702,-1.8']),
        ("Interest", "Currency,Date,Description,Amount", ["EUR,2026-11-04,EUR Credit Interest for Oct-2026,0.42", "Total,,,0.42"]),
        ("Open Positions", "DataDiscriminator,Asset Category,Currency,Symbol,Quantity,Cost Basis,Close Price", ["Summary,Stocks,EUR,VWCE,16,1871.25,124", "Summary,Stocks,USD,AAPL,2,461,236"]),
        ("Mark-to-Market Performance Summary", "Asset Category,Symbol,Current Price", ["Forex,USD,0.855"]),
    ]
    path.write_text("".join(f"{name},Header,{head}\n" + "".join(f"{name},Data,{row}\n" for row in rows) for name, head, rows in sections), encoding="utf-8")


def household():
    """January to August 2026 as Jana kept them: (date, account, category, text, amount), a transfer as two rows.

    She was still employed. The balances of the last day are the ones the statements begin with."""
    rows = [(dt.date(2026, 1, 1), "VÚB", "Začiatok", "Zostatok z minulého roka", D("1210.10")), (dt.date(2026, 1, 1), "Hotovosť", "Začiatok", "V peňaženke", D(40)),
            (dt.date(2026, 1, 1), "Sporenie", "Začiatok", "Zostatok z minulého roka", D(2800))]
    for m in range(1, 9):
        day = lambda d: dt.date(2026, m, d)
        rows += [(day(1), "VÚB", "Bývanie", "Nájom", D(-640)), (day(3), "VÚB", "Bývanie", "Elektrina a plyn", D(-95)), (day(5), "VÚB", "Zábava", "Netflix", D("-17.99")),
                 (day(8), "VÚB", "Potraviny", "Lidl", D("-118.40") - m), (day(10), "VÚB", "Výplata", "Stará práca s.r.o.", D(1600)),
                 (day(12), "VÚB", "Presun", "Sporenie", D(-300)), (day(12), "Sporenie", "Presun", "Sporenie", D(300)), (day(15), "VÚB", "Presun", "Výber z bankomatu", D(-100)), (day(15), "Hotovosť", "Presun", "Výber z bankomatu", D(100)),
                 (day(17), "Hotovosť", "Potraviny", "Trh", D(-32)), (day(21), "VÚB", "Auto", "Tankovanie", D("-58.50")), (day(23), "Hotovosť", "Reštaurácie", "Obed s rodinou", D(-61))]
    # July: a repair, so that the last balance is the one the first bank statement begins with
    rows.append((dt.date(2026, 7, 20), "VÚB", "Auto", "Oprava bŕzd", D(1850) - sum(r[4] for r in rows if r[1] == "VÚB")))
    return sorted(rows, key=lambda r: r[0])


def excel(path):
    from openpyxl import Workbook
    from openpyxl.styles import Font
    book = Workbook()
    sheet = book.active
    sheet.title = "Rozpočet 2026"
    sheet.append(["Dátum", "Účet", "Kategória", "Popis", "Suma", "Zostatok účtu"])
    balance = {}
    for date, account, category, text, amount in household():
        balance[account] = balance.get(account, 0) + amount
        sheet.append([date, account, category, text, float(amount), float(balance[account])])
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    for row in sheet.iter_rows(min_row=2):
        row[0].number_format, row[4].number_format, row[5].number_format = "d.m.yyyy", "#,##0.00", "#,##0.00"
    for column, width in zip("ABCDEF", (12, 12, 18, 28, 12, 15)):
        sheet.column_dimensions[column].width = width
    sheet.freeze_panes = "A2"
    book.save(path)


def gnucash(path):
    """The same household book as GnuCash saves it: XML in gzip, amounts as fractions."""
    rows = household()
    guid = lambda n: f"{n:032x}"
    kinds = {"VÚB": "BANK", "Hotovosť": "CASH", "Sporenie": "BANK", "Začiatok": "EQUITY", "Výplata": "INCOME"}
    names = list(dict.fromkeys(["VÚB", "Sporenie", "Hotovosť", *(r[2] for r in rows if r[2] != "Presun")]))
    ids = {n: guid(i + 2) for i, n in enumerate(names)}
    eur = "<{0}:space>CURRENCY</{0}:space><{0}:id>EUR</{0}:id>".format("cmdty")
    out = ['<?xml version="1.0" encoding="utf-8" ?>', "<gnc-v2 " + " ".join(f'xmlns:{n}="http://www.gnucash.org/XML/{n}"' for n in ("gnc", "act", "book", "cd", "cmdty", "split", "trn", "ts")) + ">",
           '<gnc:count-data cd:type="book">1</gnc:count-data>', '<gnc:book version="2.0.0">', f'<book:id type="guid">{guid(1000)}</book:id>',
           f'<gnc:commodity version="2.0.0">{eur}</gnc:commodity>',
           f'<gnc:account version="2.0.0"><act:name>Root Account</act:name><act:id type="guid">{guid(1)}</act:id><act:type>ROOT</act:type></gnc:account>']
    out += [f'<gnc:account version="2.0.0"><act:name>{n}</act:name><act:id type="guid">{ids[n]}</act:id><act:type>{kinds.get(n, "EXPENSE")}</act:type>'
            f'<act:commodity>{eur}</act:commodity><act:commodity-scu>100</act:commodity-scu><act:parent type="guid">{guid(1)}</act:parent></gnc:account>' for n in names]
    number = 2000
    for date, account, category, text, amount in rows:
        if category == "Presun" and account != "VÚB":
            continue  # the other row of the same transfer
        other = category if category != "Presun" else "Hotovosť" if "bankomat" in text else "Sporenie"
        cents = int(amount * 100)
        splits = ""
        for target, value in ((account, cents), (other, -cents)):
            number += 1
            splits += (f'<trn:split><split:id type="guid">{guid(number)}</split:id><split:reconciled-state>n</split:reconciled-state><split:value>{value}/100</split:value>'
                       f'<split:quantity>{value}/100</split:quantity><split:account type="guid">{ids[target]}</split:account></trn:split>')
        number += 1
        out.append(f'<gnc:transaction version="2.0.0"><trn:id type="guid">{guid(number)}</trn:id><trn:currency>{eur}</trn:currency>'
                   f'<trn:date-posted><ts:date>{date} 10:59:00 +0000</ts:date></trn:date-posted><trn:date-entered><ts:date>{date} 10:59:00 +0000</ts:date></trn:date-entered>'
                   f'<trn:description>{text}</trn:description><trn:splits>{splits}</trn:splits></gnc:transaction>')
    path.write_bytes(gzip.compress("\n".join([*out, "</gnc:book>", "</gnc-v2>"]).encode(), mtime=0))


def main(folder=HERE):
    for name in ("vypisy", "stare-uctovnictvo"):
        (folder / name).mkdir(parents=True, exist_ok=True)
    s = folder / "vypisy"
    personal, business = D("1850.00"), D("8400.00")
    for month, last in MONTHS:
        personal = vub(s / f"vub-osobny-2026-{month:02d}.pdf", month, last, personal, current[month])
        business = tatra(s / f"tatra-firma-2026-{month:02d}.pdf", month, last, business, company[month])
    savings(s / f"{SAVINGS}.csv")
    unknown_bank(s / "banka-vzor-cestovanie-2026.pdf")
    lynx(s / "lynx-2026.csv")
    excel(folder / "stare-uctovnictvo/domaci-rozpocet.xlsx")
    gnucash(folder / "stare-uctovnictvo/domaci-rozpocet.gnucash")
    for name in ("vypisy", "stare-uctovnictvo"):
        with zipfile.ZipFile(folder / f"kingsmint-{name}.zip", "w", zipfile.ZIP_DEFLATED) as z:
            for f in sorted((folder / name).iterdir()):
                z.writestr(zipfile.ZipInfo(f.name, (2026, 12, 1, 0, 0, 0)), f.read_bytes())


if __name__ == "__main__":
    main()
