"""Store and pick financial facts. A fact without currency, unit, period or source cannot be built."""

import hashlib
import re
from collections import defaultdict
from collections.abc import Iterable
from decimal import Decimal

from pymongo import ReplaceOne
from pymongo.asynchronous.database import AsyncDatabase

from finsight.schemas import FinancialFact, now

AUTHORITY = {"filing": 3, "edgar": 2, "yahoo": 1}
UNIQUE = ("company_id", "metric", "period", "basis", "currency", "source", "source_ref")
# Cash outflows that some sources print without a minus sign.
OUTFLOWS = {"capex", "income_taxes_paid"}


def make_fact(*, value: Decimal, reported_value: Decimal | None = None, reported_unit: str | None = None,
              **fields) -> FinancialFact:
    if fields["metric"] in OUTFLOWS:
        value = -abs(value)
    key = "|".join(str(fields[k]) for k in UNIQUE)
    return FinancialFact(id=hashlib.sha1(key.encode()).hexdigest()[:12], value=value,
                         reported_value=value if reported_value is None else reported_value,
                         reported_unit=reported_unit or fields["unit"], retrieved_at=now(), **fields)


async def save_facts(db: AsyncDatabase, facts: Iterable[FinancialFact]) -> None:
    ops = [ReplaceOne({k: getattr(f, k) for k in UNIQUE}, {"_id": f.id, **f.model_dump(mode="json")}, upsert=True)
           for f in facts]
    if ops:
        await db.facts.bulk_write(ops, ordered=False)


async def load_facts(db: AsyncDatabase, **query) -> list[FinancialFact]:
    return [FinancialFact(**{k: v for k, v in doc.items() if k != "_id"})
            async for doc in db.facts.find({"stale": False, **query})]


def _document_year(f: FinancialFact) -> tuple[str, str]:
    year = re.search(r"fy(\d{4})", f.source_ref)
    return (year.group(1) if year else "", f.source_ref)


def groups(facts: Iterable[FinancialFact]) -> list[list[FinancialFact]]:
    """Split into sets that may be combined (one company, currency, basis and source), the best first.

    Best means: covers the most periods, then comes from the most authoritative source. When one
    source gives a figure twice, for example the original and a later restatement, the newer document wins.
    """
    sets: dict[tuple, dict[tuple[str, str], FinancialFact]] = defaultdict(dict)
    for f in sorted(facts, key=_document_year):
        sets[f.company_id, f.currency, f.unit, f.basis, f.source][f.metric, f.period] = f

    def rank(group: dict[tuple[str, str], FinancialFact]) -> tuple:
        any_fact = next(iter(group.values()))
        years = {p for m, p in group if m in ("revenue", "operating_cash_flow")}
        return (len(years), AUTHORITY[any_fact.source], any_fact.currency == "INR", len(group))
    return [list(g.values()) for g in sorted(sets.values(), key=rank, reverse=True)]
