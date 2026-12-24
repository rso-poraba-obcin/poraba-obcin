"""Learn the short names of builders from bank accounts: services/analytics-api/.../builders.txt

The name of a company changes over the years, its account does not. If one name on an account
says "gradbeništvo", the short names on it that start with the same word are the same builder.
analytics-api has no accounts, so the result is a file that can be read and corrected.

Input is an extract from the database of `processing`:

    psql -d processing -AtF $'\\t' -c "SELECT recipient, account, sum(amount) FROM payments
        WHERE category = 'spending' GROUP BY 1, 2" > names.tsv
    uv run python scripts/build_builders.py names.tsv

Only companies are written, no sole traders.
"""

from __future__ import annotations

import sys
from collections import Counter, defaultdict
from pathlib import Path

from analytics_api import builders

MIN_AMOUNT = 100_000  # EUR in all years
MIN_SHARE = 0.8  # of the money under this short name; less: several companies share it

# Large builders whose full name was never written, or whose short name is not unique.
ADD = """AGM NEMEC;CP PTUJ;CPG;CPK;GODINA;HIDROTEHNIK;KOLEKTOR KOLING;KPL;RIKO;STRABAG;TEGAR
TELEG M;TOMGRAD;TRGOGRAD;VOC CELJE;VOC CELJE VZDRŽEVANJE IN OBNOVA CEST
VOC VZDRŽEVANJE IN OBNOVA CEST;HIDROTEHNIK VODNOGOSPODARSKO PODJETJE""".replace("\n", ";").split(
    ";"
)
REMOVE = {"MERCATOR"}  # a shop that shares an account with a builder

HEADER = """\
# Short names of builders whose name does not say so, see builders.py.
# Written by scripts/build_builders.py.
"""


def learn(rows: list[tuple[str, str, float]]) -> list[str]:
    by_account: dict[str, Counter[str]] = defaultdict(Counter)
    for name, account, amount in rows:
        by_account[account][name] += amount
    total: Counter[str] = Counter()
    linked: Counter[str] = Counter()
    for names in by_account.values():
        first_words = {
            builders.short_name(n).split()[0]
            for n in names
            if builders.says_builder(n) and builders.short_name(n)
        }
        for name, amount in names.items():
            short = builders.short_name(name)
            if not short or not builders.COMPANY.search(name):
                continue
            total[short] += amount
            if short.split()[0] in first_words and not builders.OTHERS.search(name):
                linked[short] += amount
    learnt = {
        short
        for short, amount in linked.items()
        if amount >= MIN_AMOUNT
        and amount >= MIN_SHARE * total[short]
        and not builders.WORDS.search(short)
    }
    return sorted((learnt | set(ADD)) - REMOVE)


def main() -> None:
    rows = []
    for line in Path(sys.argv[1]).read_text(encoding="utf-8").splitlines():
        name, account, amount = line.split("\t")
        rows.append((name, account, float(amount)))
    found = learn(rows)
    out = Path(builders.__file__).parent / "data" / "builders.txt"
    out.write_text(HEADER + "\n".join(found) + "\n", encoding="utf-8", newline="\n")
    print(f"{out}: {len(found)} names")


if __name__ == "__main__":
    main()
