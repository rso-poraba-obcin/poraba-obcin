"""Rule-based payment categories (first pass, deliberately simple).

Rules were derived from all 1.1 M payments of 2016 and are applied in this order:

1. tax      recipient is a tax transit account: "PDP - ..." (state budget, ZPIZ, ZZZS,
            municipal tax accounts) or FURS "... PREHODNI PODRAČUN ..."
2. salary   recipient is "FIZIČNA OSEBA" and the purpose is a wage purpose
            (IZPLAČILO PLAČ, PLAČE, PLAČILNA LISTA, PLAČILO BONUSA, BONUS PLAČILO)
3. own      the municipality pays itself: purpose DEPOZIT or "PRENOS SREDSTEV MED RAČUNI
            STRANKE", or the recipient is the payer's own name, optionally followed by a
            separator and a sub-account ("-PRORAČUN", " - REŽIJSKI OBRAT", ", KS LIMBUŠ").
            "OBČINA RIBNICA NA POHORJU" is therefore NOT matched for payer "OBČINA RIBNICA".
            Also transfers to the treasury of the state, where municipalities keep spare money
            and repay short loans. Recognised by the account, because its name is written in
            many ways. Interest paid there is a cost and stays spending.
4. spending everything else

Known simplifications: payments to the municipality's own institutes (kindergartens,
public funds) count as spending; loan repayments (except to the treasury) and interest count
as spending.

After a change of the rules run scripts/reprocess.ps1, on every cluster.
"""

from __future__ import annotations

import re

from poraba_common.events import Category
from processing.parsing import Payment

PRIVATE_PERSON = "FIZIČNA OSEBA"
SALARY_PURPOSES = frozenset(
    {"IZPLAČILO PLAČ", "PLAČE", "PLAČILNA LISTA", "PLAČILO BONUSA", "BONUS PLAČILO"}
)
OWN_PURPOSES = frozenset({"DEPOZIT", "PRENOS SREDSTEV MED RAČUNI STRANKE"})
TREASURY_ACCOUNT = "SI56011007777000059"  # single treasury account of the state (EZR)
_TAX_RECIPIENT = re.compile(r"^PDP\s*-|PREHODNI PODRAČUN")


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text.upper()).strip()


class Classifier:
    """Categorises the payments of one payer (one municipality)."""

    def __init__(self, payer_name: str) -> None:
        payer = normalize(payer_name)
        self._own = (
            re.compile(rf"^{re.escape(payer)}(?:\s*[-,]|\s+(?:KS|PRORAČUN)\b|$)") if payer else None
        )

    def __call__(self, p: Payment) -> Category:
        recipient, purpose = normalize(p.recipient), normalize(p.purpose)
        if _TAX_RECIPIENT.search(recipient):
            return Category.TAX
        if recipient == PRIVATE_PERSON and purpose in SALARY_PURPOSES:
            return Category.SALARY
        if purpose in OWN_PURPOSES or (self._own and self._own.match(recipient)):
            return Category.OWN
        if re.sub(r"\s", "", p.account) == TREASURY_ACCOUNT and "OBREST" not in purpose:
            return Category.OWN
        return Category.SPENDING
