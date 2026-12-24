"""Which recipients are builders: construction is where election years show.

UJP gives only a name, and the way it writes names changed: until 2025 `VG5 D.O.O.`, since then
`VG5, GRADNJA, INŽENIRING IN SVETOVANJE, D.O.O.` Looking only for words like "gradnja" would find
a third of the money in 2017 and two thirds in 2026, a rise that never happened. So a company
counts as a builder if

1. its name says so (`WORDS`), or
2. its short name is in data/builders.txt, learnt from the bank accounts by
   scripts/build_builders.py.

Utilities, public companies and banks never count, also when they build or were assigned the
claim of a builder.
"""

from __future__ import annotations

import hashlib
import re
from functools import cache
from pathlib import Path

WORDS = re.compile(
    r"\b(?:GRADB\w*|GRADN\w*|GRADITELJ\w*|\w*ASFALT\w*|ZIDARS\w*|KROVSTV\w*|KROVSK\w*|TESARS\w*"
    r"|NIZKOGRAD\w*|VISOKOGRAD\w*|CESTNO PODJETJE)\b"
)
OTHERS = re.compile(
    r"\bGRADBEN(?:IM|EGA|I) MATERIAL|\b(?:FINAN\w*|FAKTOR\w*|FACTOR\w*|BANK\w*|AGENCIJ\w*"
    r"|LEASING|LIZING|KOMUNALN[OA]|KOMUNALA|JAVN\w*|STANOVANJSK\w*|OBČIN\w*|ŠOL\w*|FAKULTET\w*"
    r"|ZBORNIC\w*|DRUŠTV\w*|MUZEJ|INŠTITUT|INSTITUT|ZAVOD)\b"
)
COMPANY = re.compile(
    r"\bD ?\. ?O ?\. ?O\b|\bD ?\. ?D\b|\bDOO\b|\bD ?\. ?N ?\. ?O\b|\bK ?\. ?D\b|\bGMBH\b|\bAG\b"
)
_FILE = Path(__file__).parent / "data" / "builders.txt"


def short_name(name: str) -> str:
    """`TRGOGRAD, D.O.O., LITIJA` -> `TRGOGRAD`"""
    first = COMPANY.split(name.split(",")[0])[0]
    return " ".join(re.sub(r"[^\w ]", " ", first).split())


def says_builder(name: str) -> bool:
    return bool(WORDS.search(name)) and not OTHERS.search(name)


@cache
def known_builders() -> frozenset[str]:
    lines = _FILE.read_text(encoding="utf-8").splitlines()
    return frozenset(line for line in lines if line and not line.startswith("#"))


def is_builder(name: str) -> bool:
    if OTHERS.search(name):
        return False
    if WORDS.search(name):
        return True
    return bool(COMPANY.search(name)) and short_name(name) in known_builders()


@cache
def rule_version() -> str:
    """Changes with the rule or the list; months counted with another one are counted again."""
    rule = [WORDS.pattern, OTHERS.pattern, COMPANY.pattern, *sorted(known_builders())]
    return hashlib.sha256("\n".join(rule).encode()).hexdigest()[:16]
