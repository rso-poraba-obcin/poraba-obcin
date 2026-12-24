"""Build the list of elected mayors for the timeline in the UI (JSON).

Source: Državna volilna komisija (DVK), results of the local elections 2014, 2018, 2022 and
2026. By-elections are not published in one place, so they are listed below with their source.

Standard library only:

    python scripts/build_mayors.py --cache folder

Downloads are kept in the folder. The site with the results of 2026 (volitve.dvk-rs.si) refuses
scripts: save its three files there in a browser, the script says under which names.

A mayor counts from the day of the deciding round. The time between a resignation or death and
the by-election (when a deputy stands in) is not shown.
"""

from __future__ import annotations

import argparse
import csv
import html
import json
import re
import sys
import unicodedata
import urllib.error
import urllib.request
from difflib import SequenceMatcher
from pathlib import Path

PUBLIC = Path(__file__).resolve().parent.parent / "services" / "ui" / "public"
DVK = "https://www.dvk-rs.si/arhivi"

# year: (first round, second round, first-round files, second-round file)
ELECTIONS = {
    2014: (
        "2014-10-05",
        "2014-10-19",
        [f"{DVK}/lv2014/rezultati/zupani_prvi_krog.html"],
        f"{DVK}/lv2014/rezultati/zupani.html",
    ),
    2018: (
        "2018-11-18",
        "2018-12-02",
        [f"{DVK}/lv2018/rezultati/zupani_prvi_krog.html"],
        f"{DVK}/lv2018/rezultati/zupani.html",
    ),
    2022: (
        "2022-11-20",
        "2022-12-04",
        [f"{DVK}/volitve2022/lv2022/data/{f}_obcine.csv" for f in ("mestne", "ostale")],
        f"{DVK}/volitve2022/lv2022/data/drugi_krog.csv",
    ),
    2026: (
        "2026-11-15",
        "2026-11-29",
        [f"https://volitve.dvk-rs.si/lv2026/data/{f}_obcine.csv" for f in ("mestne", "ostale")],
        "https://volitve.dvk-rs.si/lv2026/data/drugi_krog.csv",
    ),
}

# municipality, day of the deciding round, mayor, source
BY_ELECTIONS = [
    (
        "Mislinja",
        "2015-05-10",
        "Bojan Borovnik",
        "https://www.rtvslo.si/lokalne-novice/novi-zupan-obcine-mislinja-bojan-borovnik/364773",
    ),
    (
        "Puconci",
        "2016-03-20",
        "Ludvik Novak",
        "https://lendavainfo.com/po-smrti-zupana-obcina-puconci-z-novim-zupanom/",
    ),
    (
        "Šentjernej",
        "2020-03-08",
        "Jože Simončič",
        "https://www.gov.si/novice/2019-12-30-nadomestne-volitve-zupana-v-obcini-sentjernej/",
    ),
    (
        "Starše",
        "2020-10-11",
        "Stanislav Greifoner",
        "https://www.rtvslo.si/slovenija/nadomestne-lokalne-volitve-2020/stanislav-greifoner-izbran-za-nadomestnega-zupana-stars/538824",
    ),
    (
        "Velenje",
        "2020-10-11",
        "Peter Dermol",
        "https://www.delo.si/novice/slovenija/peter-dermol-je-novi-velenjski-zupan",
    ),
    (
        "Kobilje",
        "2021-11-07",
        "Darko Horvat",
        "https://n1info.si/novice/slovenija/obcina-kobilje-nadomestne-volitve/",
    ),
    (
        "Rače-Fram",
        "2023-05-21",
        "Samo Rajšp",
        "https://n1info.si/novice/slovenija/v-obcini-race-fram-volijo-novega-zupana/",
    ),
    (
        "Kočevje",
        "2024-10-06",
        "Gregor Košir",
        "https://siol.net/novice/slovenija/v-obcini-kocevje-zmagal-gregor-kosir-645455",
    ),
    (
        "Dornava",
        "2025-07-06",
        "Milan Šilak",
        "https://n1info.si/novice/slovenija/obcina-dornava-ima-novega-zupana/",
    ),
    (
        "Žetale",
        "2025-11-23",
        "Matjaž Kopše",
        "https://www.rtvslo.si/lokalne-novice/stajerska/v-zetalah-za-nadomestnega-zupana-izvoljen-matjaz-kopse/765003",
    ),
    (
        "Gornji Petrovci",
        "2026-01-18",
        "Milan Horvat",
        "https://www.rtvslo.si/lokalne-novice/prekmurje/v-obcini-gornji-petrovci-so-po-31-letih-dobili-novega-zupana/770527",
    ),
]


# The page of 2018 was published with some letters lost. Names that no other election of the same
# municipality repeats, completed from https://kdo-vodi.si (CC BY 4.0):
DAMAGED = "\ufffd"
COMPLETED = ["Franc Pukšič", "Igor Ahačevčič", "Miroslav Vošner"]


# The same person under a short first name.
ALIASES = {"Toni Špeh": "Anton Špeh"}


def fold(s: str) -> str:
    s = unicodedata.normalize("NFD", s.lower().replace("đ", "d"))
    return re.sub(r"[^a-z]", "", s.encode("ascii", "ignore").decode())


def municipality_key(name: str) -> str:
    return fold(re.sub(r"\bslov\.", "slovenskih", name.split("/")[0], flags=re.I))


def damaged_like(damaged: str, name: str) -> bool:
    """Is it the same text, if every damaged letter may be any letter?"""
    pattern = re.escape(damaged).replace(DAMAGED, ".")
    return re.fullmatch(pattern, name, re.I) is not None


# --------------------------------------------------------------------------- DVK files


def _decode(raw: bytes) -> str:
    """The files of 2014 and parts of 2018 are in Windows-1250, the rest in UTF-8."""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1250")


def read_html(data: bytes) -> list[tuple[str, str, float]]:
    """(municipality, candidate, percent). The name of a municipality is only in its first row."""
    rows, current = [], None
    for row in re.split(rb"<tr", data):  # some rows are not closed
        cells = [
            " ".join(html.unescape(re.sub("<[^>]*>", " ", _decode(c))).split())
            for c in re.findall(rb"<td.*?</td>", row, re.S | re.I)
        ]
        cells = [c for c in cells if c]
        percent = next((i for i, c in enumerate(cells) if re.fullmatch(r"[\d,]+ %", c)), None)
        if percent is None or percent < 2:
            continue
        if percent == 3:
            current = cells[0]
        if current:
            value = float(cells[percent][:-2].replace(",", "."))
            rows.append((current, cells[percent - 2], value))
    return rows


def read_csv(data: bytes) -> list[tuple[str, str, float]]:
    """A line with only a name starts a municipality; its first list are the candidates."""
    rows, current, lines = [], None, data.decode("utf-8-sig").splitlines()
    for r in csv.reader(lines, delimiter=";", quoting=csv.QUOTE_NONE):
        if len(r) == 1 and r[0].strip() and not r[0].strip().isdigit():
            current, last = r[0].strip(), 0
        elif len(r) == 5 and current and r[0] == str(last + 1) and not r[1].isdigit():
            last += 1
            rows.append((current, r[1], float(r[4].replace(",", "."))))
    return rows


# --------------------------------------------------------------------------- names


TITLES = (
    r"\b(mag|dr|prof|spec|univ|dipl|ing|inž|vet|med|prav|posl|ved|jav|upr|farm)\b\.?"
    r"|\bfarmacije\b"
)


def clean_name(name: str) -> str:
    """ "DR. ANDREJ FIŠTRAVEC" -> "Andrej Fištravec"."""
    name = re.sub(r"\([^)]*\)|,.*", " ", name)
    name = re.sub(TITLES, " ", name, flags=re.I)
    words = " ".join(name.split()).split(" ")
    name = " ".join(
        "-".join(
            p if re.fullmatch(r"[^\W\d_a-zčšž][a-zčšžćđëöüáé\ufffd]+", p) else p.capitalize()
            for p in w.split("-")
        )
        for w in words
    )
    return ALIASES.get(name, name)


def same_person(a: str, b: str) -> bool:
    """Also with a second surname, a typing error or a short first name."""
    x, y = ([fold(w) for w in re.split(r"[\s-]+", n)] for n in (a, b))
    similar = any(SequenceMatcher(None, p, q).ratio() >= 0.8 for p in x[1:] for q in y[1:])
    return x[0][:1] == y[0][:1] and similar


# --------------------------------------------------------------------------- build


def fetch(url: str, year: int, cache: Path) -> bytes:
    file = cache / f"{year}-{url.rsplit('/', 1)[1]}"
    if not file.exists():
        try:
            with urllib.request.urlopen(url, timeout=60) as r:
                file.write_bytes(r.read())
        except urllib.error.HTTPError as e:
            sys.exit(f"{url}: {e}. Save it in a browser as {file}")
    return file.read_bytes()


def code_of(name: str, codes: dict[str, str], names: dict[str, str]) -> str:
    if DAMAGED in name:
        (code,) = [c for c, n in names.items() if damaged_like(name, n.split("/")[0])]
        return code
    return codes[municipality_key({"Sveti Jurij": "Sveti Jurij ob Ščavnici"}.get(name, name))]


def winners(
    year: int, codes: dict[str, str], names: dict[str, str], cache: Path
) -> dict[str, tuple[str, str]]:
    """Municipality code -> (day of the deciding round, mayor)."""
    first, second, first_files, second_file = ELECTIONS[year]
    result: dict[str, tuple[str, str]] = {}
    open_: set[str] = set()
    for day, urls in ((first, first_files), (second, [second_file])):
        votes: dict[str, list[tuple[float, str]]] = {}
        for url in urls:
            read = read_csv if url.endswith(".csv") else read_html
            for municipality, candidate, percent in read(fetch(url, year, cache)):
                code = code_of(municipality, codes, names)
                votes.setdefault(code, []).append((percent, clean_name(candidate)))
        for code, candidates in votes.items():
            percent, name = max(candidates)
            if percent > 50:
                result[code] = (day, name)
                open_.discard(code)
            else:
                open_.add(code)
    if open_ or len(result) != len(codes):
        sys.exit(f"{year}: {len(result)} mayors, no winner in {sorted(open_)}")
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=PUBLIC / "zupani.json")
    args = parser.parse_args()
    args.cache.mkdir(parents=True, exist_ok=True)

    borders = json.loads((PUBLIC / "obcine.geojson").read_text(encoding="utf-8"))
    names = {f["properties"]["sifra"]: f["properties"]["naziv"] for f in borders["features"]}
    codes = {municipality_key(name): code for code, name in names.items()}

    terms: dict[str, list[tuple[str, str]]] = {code: [] for code in names}
    for year in ELECTIONS:
        for code, term in winners(year, codes, names, args.cache).items():
            terms[code].append(term)
    for municipality, day, name, _source in BY_ELECTIONS:
        terms[codes[municipality_key(municipality)]].append((day, name))

    mayors = {}
    for code, elected in sorted(terms.items()):
        elected.sort()
        whole = [n for _, n in elected if DAMAGED not in n] + COMPLETED
        for i, (day, name) in enumerate(elected):
            if DAMAGED in name:
                found = next((n for n in whole if damaged_like(name, n)), None)
                if not found:
                    print(f"{names[code]}: complete {name}")
                elected[i] = (day, found or name)
        spelled: list[dict[str, str]] = []
        for day, name in elected:
            # One person keeps one spelling, the latest.
            for earlier in spelled:
                if same_person(earlier["name"], name):
                    if earlier["name"] != name:
                        print(f"{names[code]}: {earlier['name']} = {name}")
                    earlier["name"] = name
            spelled.append({"from": day, "name": name})
        mayors[code] = spelled

    data = {
        "source": "Državna volilna komisija",
        "elections": [{"year": y, "first": e[0], "second": e[1]} for y, e in ELECTIONS.items()],
        "mayors": mayors,
    }
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    args.output.write_text(text + "\n", encoding="utf-8", newline="\n")
    print(f"{args.output}: {len(mayors)} municipalities, {len(text) // 1024} KB")


if __name__ == "__main__":
    main()
