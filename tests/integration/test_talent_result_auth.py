"""Formatting a result confers no user or organization rights."""

from typing import Any

import pytest
from harness import Core, authorize, new_org, service, sign_up

from resana_core.ai.router import ChatRequest, ModelRouter
from resana_core.errors import ProblemError

pytestmark = pytest.mark.integration
REFINE = "/platform/v1/ai/refine"
DRAFT = "/platform/v1/ai/openai/free/v1/chat/completions"
MASIR = {
    "product": "masir",
    "surface": "week.reflection",
    "locale": "fa",
    "text": "این هفته پایتون تمیرن کردم.",
    "action": "fix",
    "facts": {"done": []},
}
JOOYA = {
    "model": "fast",
    "messages": [
        {"role": "system", "content": "Write a note."},
        {"role": "user", "content": "Developer."},
    ],
    "response_format": {"type": "json_object", "name": "jooya_letter"},
    "max_tokens": 2200,
}


async def test_only_the_selected_product_and_workspace_receive_the_result_format(
    core: Core, monkeypatch: pytest.MonkeyPatch
) -> None:
    observed: list[ChatRequest] = []

    async def observe(request: ChatRequest, **kwargs: Any) -> Any:
        observed.append(request)
        raise ProblemError(503, "offline", "No provider in this test")

    # Stop before transmission, preserving the real user, organization and product checks.
    monkeypatch.setattr(core.rt.ai.gateway, "chat", observe)
    monkeypatch.setattr(ModelRouter, "configured", property(lambda _: True))
    monkeypatch.setattr(
        core.rt.llm.settings, "ai_talent_schema_tools", ["recursive/flint-v1.1:free"]
    )
    owner = await sign_up(core, "Draft Owner")
    org = await new_org(core, owner, "Notes")
    outsider = await sign_up(core, "Outside Learner", client_id="masir-web")
    learner = await authorize(core, owner.browser, "masir-web")
    applicant = await authorize(core, owner.browser, "jooya-web")
    masir = {**owner.auth(), "Authorization": f"Bearer {learner}"}
    jooya = {**owner.auth(), "Authorization": f"Bearer {applicant}"}
    for url, data, sender in ((REFINE, MASIR, masir), (DRAFT, JOOYA, jooya)):
        observed.clear()
        assert (await core.http.post(url, json=data)).status_code == 401
        result = await core.http.post(url, json=data, headers=sender)
        if url == REFINE:
            assert result.status_code == 200
            assert result.json()["status"] == "busy"
        else:
            assert result.status_code == 503
        (chat,) = observed
        assert chat.org_id == org
        assert core.rt.llm._talent_schema(chat)
        for attempt in range(2):
            blocked = await core.http.post(url, json=data, headers=outsider.auth(org))
            assert blocked.status_code == 404, attempt
        assert len(observed) == 1
    observed.clear()
    bot = await service(core, "masir-api", org)
    assert (await core.http.post(REFINE, json=MASIR, headers=bot)).status_code == 403
    assert not observed
    for change in (
        {"surface": "week.other"},
        {"product": "jooya"},
        {"facts": {"done": ["Lesson"]}},
        {"instruction": "new task"},
        {"text": "x" * 321},
        {"action": "expand"},
    ):
        await core.http.post(REFINE, json={**MASIR, **change}, headers=masir)
    await core.http.post(REFINE, json=MASIR, headers=jooya)
    await core.http.post(DRAFT, json=JOOYA, headers=owner.auth())
    assert len(observed) == 8
    assert all(not core.rt.llm._talent_schema(chat) for chat in observed)
