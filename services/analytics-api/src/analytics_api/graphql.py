"""GraphQL for the comparison of municipalities (requirement 17).

The page shows the same fields of a municipality and of those similar to it, each with its
largest recipients. With REST that would be one request for the list and two for every row; here
it is one nested query, and the page alone decides which fields it needs. Everything else of the
API stays REST, where answers are cached by their address.

    query { municipality(sifra: "061", year: 2025) {
        naziv residents totals { spending }
        similar(limit: 5) { naziv totals { spending } recipients(limit: 3) { name amount } }
    } }

Loaders collect what all rows need, so the number of rows does not change the number of SQL
queries.
"""

from __future__ import annotations

from typing import Annotated

import strawberry
from fastapi import Request
from graphql import GraphQLError
from strawberry.dataloader import DataLoader
from strawberry.extensions import (
    MaskErrors,
    MaxAliasesLimiter,
    MaxTokensLimiter,
    QueryDepthLimiter,
)
from strawberry.fastapi import BaseContext, GraphQLRouter

from analytics_api.adapters.population import GrpcPopulation
from analytics_api.adapters.repository import SqlAnalytics
from analytics_api.comparison import similar_to
from analytics_api.domain import RecipientSpending
from analytics_api.domain import Totals as TotalsData
from poraba_common.logs import get_logger
from poraba_common.reference import Municipalities
from poraba_common.reference import Municipality as Reference

log = get_logger(__name__)

MAX_SIMILAR = 20
MAX_RECIPIENTS = 10


class Context(BaseContext):
    """What one request has loaded so far."""

    def __init__(
        self, repo: SqlAnalytics, registry: Municipalities, population: GrpcPopulation
    ) -> None:
        super().__init__()
        self.repo, self.registry, self.population = repo, registry, population
        self.totals: DataLoader[int, dict[str, TotalsData]] = DataLoader(self._totals)
        self.recipients: DataLoader[tuple[str, int], list[RecipientSpending]] = DataLoader(
            self._recipients
        )

    async def _totals(self, years: list[int]) -> list[dict[str, TotalsData]]:
        """All municipalities of a year at once: that is one small query."""
        return [{m.obcina: m.totals for m in await self.repo.municipalities(y)} for y in years]

    async def _recipients(self, keys: list[tuple[str, int]]) -> list[list[RecipientSpending]]:
        found = {}
        for year in {year for _, year in keys}:
            codes = [sifra for sifra, y in keys if y == year]
            rows = await self.repo.top_recipients(codes, year, MAX_RECIPIENTS)
            found |= {(sifra, year): r for sifra, r in rows.items()}
        return [found[key] for key in keys]


async def _context(request: Request) -> Context:
    state = request.app.state
    return Context(state.analytics, state.municipalities, state.population)


Info = strawberry.Info[Context, None]


@strawberry.type(description="Sums of one year in EUR")
class Totals:
    months: int = strawberry.field(description="Months with data")
    payments: int = strawberry.field(description="Number of payments, all categories")
    gross: float = strawberry.field(description="All payments")
    spending: float = strawberry.field(description="Without salaries, taxes and own transfers")
    construction: float = strawberry.field(description="The part of spending paid to builders")
    salary: float
    tax: float
    own: float = strawberry.field(description="Transfers to own accounts")


@strawberry.type(description="Somebody the municipality paid")
class Recipient:
    name: str = strawberry.field(description="As written by UJP")
    amount: float = strawberry.field(description="EUR in the year")
    share: float = strawberry.field(description="Of the municipality's spending, 0..1")


@strawberry.type(description="A municipality in the year of the query")
class Municipality:
    _of: strawberry.Private[Reference]
    year: int

    @strawberry.field(description="SURS code")
    def sifra(self) -> str:
        return self._of.sifra

    @strawberry.field(description="Name")
    def naziv(self) -> str:
        return self._of.naziv

    @strawberry.field(description="People living there; null if not known (source: SURS)")
    def residents(self, info: Info) -> int | None:
        found = info.context.population.of_year(self.year).get(self._of.sifra)
        return found.residents if found else None

    @strawberry.field(description="Residents per square kilometre")
    def density(self, info: Info) -> float | None:
        found = info.context.population.of_year(self.year).get(self._of.sifra)
        return round(found.density, 1) if found else None

    @strawberry.field(description="null without data for the year")
    async def totals(self, info: Info) -> Totals | None:
        t = (await info.context.totals.load(self.year)).get(self._of.sifra)
        if t is None:
            return None
        return Totals(
            months=t.months,
            payments=t.payments,
            gross=float(t.gross),
            spending=float(t.spending),
            construction=float(t.construction),
            salary=float(t.salary),
            tax=float(t.tax),
            own=float(t.own),
        )

    @strawberry.field(description=f"Largest recipients of spending, at most {MAX_RECIPIENTS}")
    async def recipients(self, info: Info, limit: int = 3) -> list[Recipient]:
        rows = await info.context.recipients.load((self._of.sifra, self.year))
        totals = (await info.context.totals.load(self.year)).get(self._of.sifra)
        spending = totals.spending if totals else 0
        return [
            Recipient(
                name=r.name,
                amount=float(r.amount),
                share=round(float(r.amount / spending), 4) if spending else 0.0,
            )
            for r in rows[: _limit(limit, MAX_RECIPIENTS)]
        ]

    @strawberry.field(
        description="Closest in population and density, closest first. null if the population "
        "is not known at the moment."
    )
    def similar(self, info: Info, limit: int = 5) -> list[Municipality] | None:
        population = info.context.population.of_year(self.year)
        if self._of.sifra not in population:
            return None
        codes = similar_to(self._of.sifra, population, _limit(limit, MAX_SIMILAR))
        found = [info.context.registry.get(code) for code in codes]
        return [Municipality(_of=m, year=self.year) for m in found if m]


def _limit(asked: int, most: int) -> int:
    if not 1 <= asked <= most:
        raise GraphQLError(f"limit must be between 1 and {most}")
    return asked


@strawberry.type
class Query:
    @strawberry.field(description="One municipality; null if the code is unknown")
    async def municipality(
        self,
        info: Info,
        sifra: Annotated[str, strawberry.argument(description="SURS code, e.g. 061")],
        year: Annotated[int, strawberry.argument(description="Calendar year")],
    ) -> Municipality | None:
        found = info.context.registry.get(sifra)
        return Municipality(_of=found, year=year) if found else None


def _is_unexpected(error: GraphQLError) -> bool:
    """Errors we did not raise ourselves say nothing to the client and everything to the log."""
    original = error.original_error
    if original is None or isinstance(original, GraphQLError):
        return False
    log.error("graphql.failed", path=error.path, exc_info=original)
    return True


schema = strawberry.Schema(
    query=Query,
    extensions=[
        # Anyone can send a query, so its size has limits. The page needs depth 3.
        lambda: QueryDepthLimiter(max_depth=5),
        lambda: MaxTokensLimiter(max_token_count=500),
        lambda: MaxAliasesLimiter(max_alias_count=10),
        lambda: MaskErrors(should_mask_error=_is_unexpected),
    ],
)

# Under /api/, so the gateway and nginx already route it. GET shows GraphiQL to try queries out.
router = GraphQLRouter(
    schema, path="/api/graphql", context_getter=_context, include_in_schema=False
)
