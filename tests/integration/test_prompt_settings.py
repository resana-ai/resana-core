"""Only a declared optional reasoning capability may change short JSON prompts."""

import pytest
from harness import Core
from pydantic import ValidationError

from resana_core.ai import catalog
from resana_core.ai.config import AiLayerSettings

pytestmark = pytest.mark.integration


async def test_optional_reasoning_survives_a_replica_reload(core: Core) -> None:
    entries: list[object] = [
        {"mandatory": False, "supported_efforts": ["high", "none"]},
        {"mandatory": True, "supported_efforts": ["none"]},
        {"mandatory": False, "supported_efforts": ["high"]},
        {"mandatory": "false", "supported_efforts": ["none"]},
        {"mandatory": False, "supported_efforts": "none"},
        None,
        True,
        [],
        {},
    ]
    assert AiLayerSettings(ai_prompt_reasoning_tokens={"one": 0}).ai_prompt_reasoning_tokens == {
        "one": 0
    }
    with pytest.raises(ValidationError):
        AiLayerSettings(ai_prompt_reasoning_tokens={"one": -1})
    raw = {
        "data": [
            {
                "id": f"example/example-{index}:free",
                "reasoning": opt,
                "supported_parameters": ["response_format", "reasoning"],
            }
            for index, opt in enumerate(entries)
        ]
    }
    fresh = catalog.Catalog.from_payload(raw, source="seed")
    async with core.rt.sessionmaker() as session, session.begin():
        await catalog.persist(session, fresh)
        replica = await catalog.load(session)
        for view in (fresh, replica):
            assert {m.id for m in view.chat() if m.reasoning_off} == {"example/example-0:free"}
        # Do not leave the test catalog active for unrelated cases.
        await session.rollback()
