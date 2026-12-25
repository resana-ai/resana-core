"""The extended drafting budget uses an explicit free-only path, including the org boundary."""

from typing import Any

import pytest
from harness import Core, new_org, sign_up

from resana_core.ai.router import AiUnavailableError, ChatRequest

pytestmark = pytest.mark.integration
PATH = "/platform/v1/ai/openai/free/v1/chat/completions"
BODY = {
    "model": "smart",
    "messages": [{"role": "user", "content": "Help draft a letter."}],
    "max_tokens": 4000,
}


async def test_free_chat_is_a_distinct_text_only_route(
    core: Core, monkeypatch: pytest.MonkeyPatch
) -> None:
    called = []

    async def observe(request: ChatRequest) -> Any:
        called.append(request)
        raise AiUnavailableError("test catalog has no free providers")

    monkeypatch.setattr(core.rt.ai.gateway.router, "chat", observe)
    person = await sign_up(core, "Letter writer")
    org = await new_org(core, person, "Writer team")
    other = await sign_up(core, "Other team")
    headers = person.auth()
    assert (await core.http.post(PATH, json=BODY)).status_code == 401
    for wrong in (
        {"stream": True},
        {"model": "vision"},
        {"route": "smart", "model": "fast"},
        {"model": "vendor/paid"},
        {"max_tokens": 4097},
        {"max_completion_tokens": 99999},
        {"tools": [{"type": "function"}]},
        {"messages": []},
        {"messages": [{"role": "user", "content": [{"type": "image_url"}]}]},
        {"messages": [{"role": "tool", "content": "apply"}]},
        {"messages": [{"role": "user", "content": "okay", "audio": {"id": "test"}}]},
        {"provider": {"data_collection": "allow"}},
        {"prompt_id": "prompts/other/write"},
    ):
        response = await core.http.post(PATH, json={**BODY, **wrong}, headers=headers)
        assert response.status_code == 422, wrong
    assert not called
    rejected = await core.http.post(PATH, json={**BODY, "org_id": org}, headers=other.auth())
    assert (
        rejected.status_code == 404
    )  # org_scope keeps non-membership indistinguishable from unknown orgs
    assert not called
    response = await core.http.post(PATH, json={**BODY, "org_id": org}, headers=headers)
    assert response.status_code == 503
    (request,) = called
    assert request.org_id == org
    assert request.free_only is True
    assert request.max_tokens == 4000
    assert not request.cache
    assert request.model is None
    assert request.route == "smart"
