"""Generate SYNTHETIC fixtures in the real UJP TZIJZ export layout, for the mock UJP.

Layout matches a real export of https://storitve.ujp.gov.si/RPU/zdijz/Excel.aspx
(sheet "Podatki": date range and payer in rows 1-3, header in row 5, one payment per
row). Values are invented; recipients are not real companies.

Run:  docker run --rm -v "$PWD:/w" -w /w poraba/python-base:local sh -c \
        "uv pip install -q openpyxl && python scripts/generate_fixtures.py"
"""

import calendar
import random
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook

OUT = Path(__file__).resolve().parent.parent / "fixtures" / "ujp"
# SURS code -> (tax number, payer name as UJP writes it), months to generate
MONTHS = {
    "061": (("67593321", "MESTNA OBČINA LJUBLJANA"), ["2024-01", "2024-02"]),
    "052": (("55789935", "MESTNA OBČINA KRANJ"), ["2024-01"]),
}
RECIPIENTS = [
    ("GRADBENO PODJETJE D.O.O.", "SINTETIČNA ULICA 001, 1000 LJUBLJANA", "PLAČILO DOBAVITELJEM"),
    ("KOMUNALA D.O.O.", "SINTETIČNA ULICA 002, 4000 KRANJ", "KUPOPRODAJA BLAGA IN STORITEV"),
    ("ELEKTRO D.D.", "SINTETIČNA ULICA 003, 1000 LJUBLJANA", "PLAČILO STROŠKOV"),
    ("FIZIČNA OSEBA", "FIZIČNA OSEBA", "IZPLAČILO PLAČ"),
]


def main() -> None:
    for obcina, ((davcna, naziv), periods) in MONTHS.items():
        for period in periods:
            rnd = random.Random(f"{obcina}-{period}")  # deterministic -> stable hashes
            y, m = map(int, period.split("-"))
            wb = Workbook()
            ws = wb.active
            ws.title = "Podatki"
            ws.append(["Datum od", datetime(y, m, 1)])
            ws.append(["Datum do", datetime(y, m, calendar.monthrange(y, m)[1])])
            ws.append(["Plačnik", davcna, naziv])
            ws.append([])
            ws.append(["#", "DATUM", "ZNESEK", "VALUTA", "RAČUN", "PREJEMNIK", "SEDEŽ", "NAMEN"])
            for i in range(rnd.randint(5, 15)):
                prejemnik, sedez, namen = rnd.choice(RECIPIENTS)
                racun = (
                    "Fizična oseba" if prejemnik == "FIZIČNA OSEBA" else f"SI5600000000000{i:04d}"
                )
                ws.append(
                    [
                        i + 1,
                        datetime(y, m, rnd.randint(1, 28)),
                        round(rnd.uniform(50, 50000), 2),
                        "EUR",
                        racun,
                        prejemnik,
                        sedez,
                        namen,
                    ]
                )
            path = OUT / obcina / f"{period}.xlsx"
            path.parent.mkdir(parents=True, exist_ok=True)
            wb.properties.created = wb.properties.modified = datetime(2024, 1, 1)
            wb.save(path)
            print(path.relative_to(OUT.parent.parent))


if __name__ == "__main__":
    main()
