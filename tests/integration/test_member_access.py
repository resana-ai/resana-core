"""The access review is scoped, cancel-safe and guarded by its exact job and role comparison."""

import re
from typing import Any
from urllib.parse import urlsplit

import httpx
import pytest
from harness import Core, Person

from .test_people_page import _post, _roles
from .test_people_page import team as team

pytestmark = pytest.mark.integration


def confirmation(html: str) -> str:
    match = re.search(r'name="review_id" value="([0-9a-f]{64})"', html)
    assert match
    return match[1]


async def test_review_cancel_revalidate_and_confirm(
    core: Core, team: tuple[str, Person, list[Person]], monkeypatch: pytest.MonkeyPatch
) -> None:
    org, owner, (person, other, _) = team
    route = f"/members/{person.user_id}/role-review"
    before = await _roles(core, org)
    full = {"candidates": "all", "team": True, "export": True}
    none = {"candidates": "none", "team": False, "export": False}
    payload: dict[str, Any] = {
        "org_id": org,
        "user_id": person.user_id,
        "current": "recruiter",
        "proposed": "admin",
        "jobs": [
            {
                "job_id": "job_1",
                "title": "Billing team",
                "on_team": True,
                "before": full,
                "after": full,
            },
            {
                "job_id": "job_2",
                "title": "Operations <script>",
                "on_team": False,
                "before": none,
                "after": full,
            },
        ],
    }
    previous = core.rt.http.get

    async def lookup(url: str, **kw: Any) -> httpx.Response:
        if urlsplit(str(url)).path.endswith("/job-access"):
            assert kw["headers"]["X-Resana-Org"] == org
            assert kw["headers"]["Authorization"].startswith("Bearer ")
            assert kw["params"] == {"role": "admin"}
            return httpx.Response(200, json=payload, request=httpx.Request("GET", url))
        return await previous(url, **kw)

    monkeypatch.setattr(core.rt.http, "get", lookup)
    form = {"role": "admin"}
    assert (await _post(other, org, route, form)).status_code == 403
    payload["org_id"] = "org_other"
    foreign = await _post(owner, org, route, form)
    assert foreign.status_code == 409
    assert "Billing team" not in foreign.text
    payload["org_id"] = org
    page = await _post(owner, org, route, form)
    assert page.status_code == 200, page.text[:160]
    assert "Operations &lt;script&gt;" in page.text
    assert "Billing team" in page.text
    assert (await owner.browser.get(f"/orgs/{org}/members")).status_code == 200
    assert await _roles(core, org) == before
    payload["jobs"][1].update(on_team=True, before=full)
    stale = await _post(owner, org, route, form | {"review_id": confirmation(page.text)})
    assert stale.status_code == 409
    assert await _roles(core, org) == before
    done = await _post(owner, org, route, form | {"review_id": confirmation(stale.text)})
    assert done.status_code == 303
    assert (await _roles(core, org))[person.user_id] == "admin"
