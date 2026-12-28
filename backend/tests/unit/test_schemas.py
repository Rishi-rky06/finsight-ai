from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from finsight.config import Settings
from finsight.llm.provider import json_schema
from finsight.schemas import (
    AnalystOutput,
    Budget,
    CriticOutput,
    FinancialFact,
    ReportDraft,
    ResearchPlan,
    now,
)

COMPANIES = Path(__file__).resolve().parents[2] / "companies"


def walk(node):
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from walk(v)


@pytest.mark.parametrize("model", [ResearchPlan, AnalystOutput, CriticOutput, ReportDraft])
def test_llm_schemas_meet_groq_strict_mode(model):
    schema = json_schema(model)
    objects = [n for n in walk(schema) if n.get("type") == "object"]
    assert objects
    for node in objects:
        assert node["additionalProperties"] is False
        assert set(node["required"]) == set(node["properties"])
    assert not any("$ref" in n for n in walk(schema))


def fact(**kw):
    base = dict(id="x", company_id="infosys", metric="revenue", value=1, currency="INR", unit="crore", period="FY2023",
                basis="consolidated", source="filing", source_ref="d:1", retrieved_at=now(), reported_value=1,
                reported_unit="crore")
    return FinancialFact(**{**base, **kw})


@pytest.mark.parametrize("field", ["currency", "unit", "period", "source_ref"])
def test_fact_without_identity_is_refused(field):
    assert fact().currency == "INR"
    with pytest.raises(ValidationError):
        fact(**{field: ""})


def test_budget_stops_on_calls_tokens_and_time():
    assert Budget().calls_left == 8
    assert Budget(calls=8).calls_left == 0
    assert Budget(tokens=48_000).calls_left == 0
    assert Budget(seconds=601).calls_left == 0
    assert Budget.for_depth("quick").max_calls == 3


@pytest.mark.parametrize("company", ["infosys", "tcs", "wipro"])
def test_company_profiles(company):
    p = yaml.safe_load((COMPANIES / f"{company}.yaml").read_text("utf-8"))
    assert p["id"] == company and p["domains"] and (p["index_pages"] or len(p["known_links"]) >= 5)


def test_startup_needs_one_llm_key():
    with pytest.raises(RuntimeError, match="GEMINI_API_KEY"):
        Settings(_env_file=None, gemini_api_key=None, groq_api_key=None).require_llm()
    Settings(_env_file=None, groq_api_key="k").require_llm()
    with pytest.raises(ValidationError):
        Settings(_env_file=None, llm_primary="nonsense")
