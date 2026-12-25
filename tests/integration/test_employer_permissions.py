"""The five employer apps can manage account details but never publish a profile."""

import pytest
from harness import Core, authorize, profile_auth, sign_up

from resana_core.scopes import PREFIX

pytestmark = pytest.mark.integration


async def test_an_employer_login_cannot_publish_or_remove_my_network_profile(core: Core) -> None:
    person = await sign_up(core, "Profile editor")
    network = f"{PREFIX}/me/network-profile"
    own = await profile_auth(core, person.browser)
    data = {"headline": "My portfolio", "skills": ["Data analysis"], "discoverable": True}
    created = await core.http.put(network, json=data, headers=own)
    assert created.status_code == 200
    for name in ("kadr-web", "fori", "vaght-web", "moaref", "pazira", "pazira-portal"):
        token = await authorize(core, person.browser, name, "openid profile core.me:write")
        headers = {"Authorization": f"Bearer {token}"}
        assert (await core.http.get(f"{PREFIX}/me", headers=headers)).status_code == 200
        preference = await core.http.put(
            f"{PREFIX}/me/notice-settings",
            headers=headers,
            json={"digest": "off", "digest_at": "10:24"},
        )
        assert preference.status_code == 200
        assert preference.json()["digest_at"] == "10:24"
        for method in ("DELETE", "PUT"):
            refused = await core.http.request(
                method,
                network,
                headers=headers,
                json={**data, "headline": "Changed by employer app"} if method == "PUT" else None,
            )
            assert refused.status_code == 403, (name, refused.status_code)
            assert "core.network_profile:write" in refused.headers["www-authenticate"]
        same = await core.http.get(network, headers=own)
        assert same.json()["headline"] == data["headline"]
    assert (await core.http.delete(network, headers=own)).status_code == 204
    assert (await core.http.get(network, headers=own)).status_code == 404
