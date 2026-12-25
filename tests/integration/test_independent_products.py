"""Each real manifest is a valid OIDC client for the same owner, even when installed alone."""

from harness import Core, _csrf, _manifest_clients, authorize, new_org, sign_up

from resana_core.services import installs
from resana_core.web.core import HIRE, SHARED, TALENT


async def test_install_sign_in_and_remove_each_product_independently(core: Core) -> None:
    owner = await sign_up(core, "Independent Workspace")
    org = await new_org(core, owner, "Single Product", install=False)
    panel = f"/orgs/{org}/products"
    csrf = _csrf((await owner.browser.get(panel)).text)

    async def activate(product: str, action: str) -> None:
        response = await owner.browser.post(
            f"{panel}/{product}", data={"csrf": csrf, "action": action}
        )
        assert response.is_redirect, (product, response.text[:240])

    await activate("kadr", "uninstall")
    for product in (*HIRE, *SHARED, *TALENT):
        for lang in ("en", "fa"):
            guide = await core.http.get(f"/products/{product}?lang={lang}")
            assert guide.status_code == 200
            assert f"/{product}-icon.svg" in guide.text
            assert f"guide.{product}1" not in guide.text
        await activate(product, "install")
        async with core.rt.sessionmaker() as session:
            assert await installs.products_of(session, org) == {product}
        web = next(client for client in _manifest_clients(product) if client.get("redirect_uris"))
        token = await authorize(core, owner.browser, web["client_id"])
        identity = await core.http.get(
            "/oauth/userinfo", headers={"Authorization": f"Bearer {token}"}
        )
        assert identity.status_code == 200, product
        assert identity.json()["sub"] == owner.user_id
        await activate(product, "uninstall")
        async with core.rt.sessionmaker() as session:
            assert not await installs.products_of(session, org)
    await owner.browser.aclose()
