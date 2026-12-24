from __future__ import annotations

import csv
import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum
from functools import cache
from pathlib import Path

_CORRECTIONS = Path(__file__).parent / "data" / "corrections.csv"
_KNOWN_TOWNS = Path(__file__).parent / "data" / "known_towns.csv"


class Status(StrEnum):
    WAITING = "waiting"  # not looked up yet, or not in the register and Geoapify is next
    LOCATED = "located"
    NOT_FOUND = "not_found"  # no reliable result, or the street is in several towns
    UNSUPPORTED = "unsupported"  # no house number, or written in a foreign way


class Source(StrEnum):
    REGISTER = "register"  # GURS address register
    GEOAPIFY = "geoapify"


# --------------------------------------------------------------------------- recipients

# Self-employed people, farmers and other individuals. They may be listed at home, so their
# addresses are never located. This list wins over the next one.
_PERSON = re.compile(
    r"\bS ?\. ?P\b(?! ?\. ?A\b)|\bSP$|\bSAMOSTOJN|\bNOSIL(EC|KA)\b|\bDOPOLNIL|\bNOTAR(KA)?\b"
    r"|\bODVETNI(K|CA)\b|\bIZVRŠITELJ|\bKMETIJA\b|\bFIZIČN|\bCENILEC|\bTOLMAČ|\bSVOBODN"
    r"|\bZASEBN[AI] (ZDRAV|ZOBO|PATRON|BABI|VZGOJ)"
)
_LEGAL_FORM = re.compile(
    r"\bD ?\. ?[OD]\b|\bD ?\. ?N\b|\bK ?\. ?D\b|\bZ ?\. ?[OB]\b|\bS ?\. ?P ?\. ?A\b"
    r"|\bS ?\. ?R ?\. ?L\b|\bSO ?\. ?P\b|\b(DOO|DD|GMBH|AG|LTD|INC|LLC|SPA|SRL)\b"
)
# Words (or their beginnings, with *) that only occur in names of organisations and accounts.
_WORDS = """
    AGENCIJ* AVDITORIJ BANK* BOLNI* CENTER CENTR* CSD CUDV CZR ČD DARS DAVEK DAVČN* DDV DOM DRI
    DRUŠTV* DRUŽB* DSO DU DUO ELEKTRO* ETAŽN* FAKULTET* FESTIVAL FONDACIJ* FUNDACIJ* FURS GALERIJ*
    GARS GASIL* GB GD GIMNAZIJ* GLEDALIŠČ* GRADBEN* GZ GZS HRANILNIC* INSTITUT* INŠTITUT* JAVN* JKP
    JMSS JP JSKD JSS JZ KARITAS KD KGZS KINO KK KLUB* KNJIŽNIC* KOMUNAL* KRAJEVN* KS KUD LD LEKARN*
    LOVSK* MESTN* MGML MINISTR* MKL MUZEJ* NIJZ NK NLB NLZOH OBČIN* OBČ ODBOR* OBMOČN* ORGANIZACIJ*
    OSNOVN* OŠ OŠV OZG OZRK PD PGD PODJETJ* PODRAČUN* POKOJNINSK* POLICIJ* POŠTA PRIHODK* PRISP*
    PRORAČUN* RAZVOJN* REPUBLIK* RIC RK RKC RKS RS RTV SAMOSTAN* SINDIKAT* SKAVT* SKB SKLAD*
    SKUPNOST* SLOVENIJ* SLOVENSK* SODIŠČ* STANOVANJSK* STRANK* SVET SVZ ŠD ŠK ŠKOFIJ* ŠOL* ŠPORT*
    ŠRZ TABORNI* TD TELEKOM* TOŽILSTV* TURISTIČ* TURIZEM UNIVERZ* UPRAV* USTANOV* VDC VRTCI VRTEC
    VRTCA VVZ ZADRUG* ZAKLADNIŠK* ZAVAROVALNIC* ZAVOD* ZBORNIC* ZD ZDRAVSTVEN* ZDRUŽENJ* ZOD ZOO
    ZPIZ ZUDV ZVEZ* ZZZS ŽUPNI* ŽIVALSK*
"""
_ORGANISATION = re.compile(
    r"\b(?:" + "|".join(w.replace("*", r"\w*") for w in _WORDS.split()) + r")\b"
)


def is_organisation(name: str) -> bool:
    """Is this recipient recognisably not a private individual?

    UJP writes most individuals as "FIZIČNA OSEBA", but not all: sole traders and also bare
    personal names appear with an address. A name that is not recognised therefore counts as a
    person. Some organisations are missed, but nobody's home ends up on the map.
    """
    n = " ".join(name.upper().split())
    if _PERSON.search(n):
        return False
    return bool(_LEGAL_FORM.search(n) or _ORGANISATION.search(n))


def name_key(name: str) -> str:
    """Comparable form of a name: "KOMUNALA KRANJ, D.O.O." is also "KOMUNALA KRANJ D.O.O."."""
    return re.sub(r"[\W_]+", "", name.upper())


# --------------------------------------------------------------------------- addresses

# Until 2018 UJP wrote "TRG REPUBLIKE 002, 1000 LJUBLJANA", since then only "TRG REPUBLIKE 2".
_ADDRESS = re.compile(
    r"^(.+?)[\s.]+0*(\d{1,4})\s*/?\s*([A-ZČŠŽ]?)"  # street, number, suffix
    r"(?:\s*,\s*P\. ?P\. ?\d+)?"  # PO box
    r"(?:\s*,\s*([1-9]\d{3})\s+\D+)?$"  # postcode and town
)

# Both sides of a comparison use the short form, so "UL." finds "ulica" and "SV." finds
# "sveti", "sveta" and "svetega".
_SHORT = {
    "ULICA": "UL",
    "CESTA": "C",
    "SVETI": "SV",
    "SVETA": "SV",
    "SVETEGA": "SV",
    "SPODNJI": "SP",
    "SPODNJA": "SP",
    "SPODNJE": "SP",
    "ZGORNJI": "ZG",
    "ZGORNJA": "ZG",
    "ZGORNJE": "ZG",
}


# Some municipalities write "SOLSKA ULICA".
_WITHOUT_CARONS = str.maketrans("ČĆŠŽĐ", "CCSZD")


def street_key(street: str) -> str:
    """Comparable form of a street or, where a place has no streets, of the place itself."""
    words = re.sub(r"[\W_]+", " ", street.upper().translate(_WITHOUT_CARONS)).split()
    return " ".join(_SHORT.get(w, w) for w in words)


@dataclass(frozen=True)
class Place:
    """An address split into its parts. Recipients at the same place get the same location."""

    street: str  # a street_key
    number: int
    suffix: str = ""
    postcode: str | None = None


@dataclass(frozen=True)
class Correction:
    postcode: str
    street: str
    number: int


@cache
def corrections() -> dict[tuple[str, int], Correction]:
    """Renamed streets: (street, number) that UJP still uses -> address in the register."""
    with _CORRECTIONS.open(encoding="utf-8", newline="") as f:
        return {
            (street_key(r["street"]), int(r["number"])): Correction(
                r["postcode"], street_key(r["use_street"]), int(r["use_number"])
            )
            for r in csv.DictReader(f)
        }


def parse_address(address: str) -> Place | None:
    """None if there is no house number or the address is written in a foreign way."""
    m = _ADDRESS.match(" ".join(address.upper().split()))
    if m is None or not (street := street_key(m[1])):
        return None
    place = Place(street, int(m[2]), m[3], m[4])
    for reading in (street, f"{street} C", f"{street} UL"):
        c = corrections().get((reading, place.number))
        if c and place.postcode in (None, c.postcode):
            return Place(c.street, c.number, "", c.postcode)
    return place


@dataclass(frozen=True)
class KnownTown:
    name: str  # a name_key; the recipient's name starts with it
    street: str  # a street_key
    number: int
    postcode: str


def _bare(street: str) -> str:
    """ "KOLODVORSKA UL" and "UL JOSIPINE TURNOGRAJSKE" without the kind of the street."""
    return re.sub(r"^UL | (UL|C)$", "", street)


@cache
def known_towns() -> dict[tuple[str, int], list[KnownTown]]:
    """Large recipients whose street is in several towns, checked by hand in a public source."""
    towns: dict[tuple[str, int], list[KnownTown]] = {}
    with _KNOWN_TOWNS.open(encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            street, number = street_key(r["street"]), int(r["number"])
            towns.setdefault((_bare(street), number), []).append(
                KnownTown(
                    name_key(r["name"]), street, int(r["use_number"] or number), r["postcode"]
                )
            )
    return towns


def place_of(recipient: Recipient) -> Place | None:
    """The place in the recipient's address, with the town if it is known for this recipient."""
    place = parse_address(recipient.address)
    if place is None or place.postcode:
        return place
    name = name_key(recipient.name)
    for town in known_towns().get((_bare(place.street), place.number), ()):
        if name.startswith(town.name):
            return Place(town.street, town.number, place.suffix, town.postcode)
    return place


def written_street(address: str) -> str:
    """The street as UJP wrote it, for a question to a geocoder."""
    m = _ADDRESS.match(" ".join(address.upper().split()))
    return m[1] if m else address


def _readings(address: str, place: Place) -> list[list[str]]:
    """Streets this address may mean, best first. Those in one list are equally likely.

    "PRESERJE, GAJEVA ULICA" is in the register as "Gajeva ulica", and "PARMOVA" as "Parmova
    ulica". But "SLOVENSKA" may be "Slovenska ulica" in one town and "Slovenska cesta" in another.
    """
    written = written_street(address)
    parts = (written.split(",")[-1], written.split(" - ")[0])
    # After a correction the written street is not the one to look for.
    whole = [place.street, *(k for p in parts if (k := street_key(p)) and k in place.street)]
    whole = list(dict.fromkeys(whole))
    return [[r] for r in whole] + [[f"{r} UL", f"{r} C"] for r in whole]


def street_readings(address: str, place: Place) -> list[str]:
    """All streets this address may mean."""
    return list(dict.fromkeys(r for same in _readings(address, place) for r in same))


# --------------------------------------------------------------------------- results


@dataclass(frozen=True)
class RegisterPoint:
    street: str  # a street_key
    number: int
    suffix: str
    postcode: str
    post: str  # name of the post office, usually the town
    latitude: float
    longitude: float
    is_ambiguous: bool = False  # the same address exists twice in this postcode, far apart


@dataclass(frozen=True)
class Location:
    latitude: float
    longitude: float
    source: Source
    is_approximate: bool = False


@dataclass(frozen=True)
class Recipient:
    """A recipient as UJP writes it."""

    name: str
    address: str


@dataclass(frozen=True)
class Outcome:
    status: Status
    location: Location | None = None


@dataclass(frozen=True)
class RegisterLoad:
    sha256: str
    blob_path: str
    source_date: date
    row_count: int
    loaded_at: datetime


def match(
    recipient: Recipient,
    place: Place,
    points: Sequence[RegisterPoint],
    known_postcodes: Collection[str] = (),
) -> Outcome:
    """Find a recipient in the register.

    `points` are the register entries with the same number in one of the streets of
    `street_readings`. `known_postcodes` are those of the same recipient at the same street and
    number in older payments.

    A similar street name or another postcode is never accepted: in a test on the data of 2016
    such matches were often in another town.
    """
    seen: list[RegisterPoint] = []
    for streets in _readings(recipient.address, place):
        same = [p for p in points if p.street in streets and p.number == place.number]
        if place.postcode:
            same = [p for p in same if p.postcode == place.postcode]
        if not same:
            continue
        exact = [p for p in same if p.suffix == place.suffix]
        seen += exact or same
        found = _in_one_town(recipient.name, seen, known_postcodes)
        if found is None:
            continue
        # Without the exact house number, 12 stands for 12A.
        is_approximate = found.suffix != place.suffix or found.is_ambiguous
        return Outcome(
            Status.LOCATED,
            Location(found.latitude, found.longitude, Source.REGISTER, is_approximate),
        )
    # In several towns: Geoapify could only guess too.
    return Outcome(Status.NOT_FOUND if seen else Status.WAITING)


def _in_one_town(
    name: str, points: Sequence[RegisterPoint], known_postcodes: Collection[str]
) -> RegisterPoint | None:
    """The point, if it is clear in which town it is."""
    by_postcode: dict[str, RegisterPoint] = {}
    for p in sorted(points, key=lambda p: p.suffix):
        by_postcode.setdefault(p.postcode, p)
    if len(by_postcode) == 1:
        return next(iter(by_postcode.values()))
    known = [p for code, p in by_postcode.items() if code in known_postcodes]
    if len(known) == 1:
        return known[0]
    words = f" {street_key(name)} "
    named = [p for p in by_postcode.values() if f" {street_key(p.post.split(' - ')[0])} " in words]
    return named[0] if len(named) == 1 else None


# --------------------------------------------------------------------------- population


@dataclass(frozen=True)
class PopulationCount:
    sifra: str
    counted_on: date  # 1 January or 1 July
    residents: int
    area_km2: float


@dataclass(frozen=True)
class PopulationState:
    """The newest numbers in short."""

    counted_on: date
    municipalities: int
    residents: int
    loaded_at: datetime
