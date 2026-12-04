"""End-to-end with a real model and real data. Costs about 1 cent per test.

    pytest -m llm

Needs OPENROUTER_API_KEY in .env. Asserts the conclusions that should hold,
not the exact wording, which varies between runs.
"""

import pytest

from pv_agents import config
from pv_agents.agents.base import AgentContext, Case
from pv_agents.agents.graph import assess
from pv_agents.agents.toolbox import Toolbox
from pv_agents.agents.trace import RunTrace
from pv_agents.llm import get_model

pytestmark = [
    pytest.mark.llm,
    pytest.mark.skipif(not config.openrouter_api_key(), reason="OPENROUTER_API_KEY not set"),
]


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
async def test_confounded_negative_control_is_not_a_signal():
    """Atorvastatin meets the FAERS screening rule only because of co-reported SGLT2 inhibitors."""
    trace = RunTrace("atorvastatin", "Fournier's gangrene", max_cost_usd=0.10)
    case = Case(drug="atorvastatin", event="Fournier's gangrene", synonyms=["necrotizing fasciitis"])
    async with Toolbox() as toolbox:
        ctx = AgentContext(toolbox, trace, lambda agent: get_model("writer" if agent == "writer" else "specialist"))
        result = await assess(case, ctx)

    assert result.errors == {}
    assert result.facts["faers"]["main"]["meets_screening_rule"] is True
    assert result.facts["faers"]["confounding"] in {"likely", "possible"}
    assert result.assessment.classification in {"no_signal", "insufficient_evidence"}
    assert result.assessment.label_status == "not_listed"
    assert trace.cost_usd < 0.10
