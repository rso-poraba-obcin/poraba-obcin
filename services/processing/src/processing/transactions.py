"""Categorise a parsed month and summarise it into the `transactions.month.replaced` event."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

from poraba_common.events import Category, CategoryTotal, RecipientTotal, TransactionsMonthReplaced
from processing.classification import Classifier
from processing.parsing import ParsedFile, Payment


@dataclass(frozen=True)
class CategorizedPayment:
    payment: Payment
    category: Category


def categorize(parsed: ParsedFile) -> list[CategorizedPayment]:
    classify = Classifier(parsed.payer_name)
    return [CategorizedPayment(p, classify(p)) for p in parsed.payments]


def summarize(
    obcina: str, period: str, source_sha256: str, items: list[CategorizedPayment]
) -> TransactionsMonthReplaced:
    counts: dict[Category, int] = dict.fromkeys(Category, 0)
    amounts: dict[Category, Decimal] = dict.fromkeys(Category, Decimal("0.00"))
    by_recipient: dict[tuple[str, str], list] = defaultdict(lambda: [0, Decimal("0.00")])
    for it in items:
        counts[it.category] += 1
        amounts[it.category] += it.payment.amount
        if it.category is Category.SPENDING:
            acc = by_recipient[(it.payment.recipient, it.payment.address)]
            acc[0] += 1
            acc[1] += it.payment.amount
    recipients = sorted(
        (
            RecipientTotal(name=name, address=address, count=c, amount=a)
            for (name, address), (c, a) in by_recipient.items()
        ),
        key=lambda r: (-r.amount, r.name),
    )
    return TransactionsMonthReplaced(
        obcina=obcina,
        period=period,
        source_sha256=source_sha256,
        payment_count=len(items),
        gross_amount=sum(amounts.values(), Decimal("0.00")),
        totals={c: CategoryTotal(count=counts[c], amount=amounts[c]) for c in Category},
        recipients=recipients,
    )
