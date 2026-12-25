"""OpenSandbox acceptance check for the seventeen products on the same Core.

Place this file under resana-core-temp/tests/integration in a disposable copy and run pytest
there using the environment from docs/runbooks/hire-shared.md. The test uses synthetic accounts.
This exercises the Core service and clients. No other product processes are required.
"""

from harness import Core, _manifest_clients, authorize, new_org, service, sign_up

from resana_core.web.core import HIRE, SHARED, TALENT


async def test_shared_workspace_and_isolation(core: Core) -> None:
    owner = await sign_up(core, "Shared Workspace Owner")
    org = await new_org(core, owner, "Shared Workspace")
    products = {*HIRE, *SHARED, *TALENT}
    root = f"/platform/v1/orgs/{org}/products"
    overview = await core.http.get(root, headers=owner.auth(org))
    assert products <= {item["product"] for item in overview.json()["items"]}
    headers_by_product = {}
    for product in sorted(products):
        clients = _manifest_clients(product)
        web = next(c for c in clients if c["redirect_uris"])
        access = await authorize(core, owner.browser, web["client_id"])
        me = await core.http.get("/oauth/userinfo", headers={"Authorization": f"Bearer {access}"})
        assert me.status_code == 200, product
        assert me.json()["sub"] == owner.user_id, product
        api = next(c for c in clients if "client_credentials" in c["grant_types"])
        headers = await service(core, api["client_id"], org)
        can_list = any(scope in api["scopes"] for scope in ("core.orgs:read", "core.orgs:write"))
        endpoint = root if can_list else "/platform/v1/products?status=active"
        headers_by_product[product] = (headers, endpoint)
        listing = await core.http.get(endpoint, headers=headers)
        assert listing.status_code == 200, (product, listing.text[:160])
        key = "product" if can_list else "id"
        assert products <= {item[key] for item in listing.json()["items"]}
        if not can_list:
            denied = await core.http.get(root, headers=headers)
            assert denied.status_code == 403
    for product, (headers, endpoint) in headers_by_product.items():
        removed = await core.http.delete(f"{root}/{product}", headers=owner.auth(org))
        assert removed.status_code == 204, product
        denied = await core.http.get(endpoint, headers=headers)
        assert denied.status_code == 403, product
        assert denied.json()["code"] == "CORE_ORG_NOT_INSTALLED", product
    await owner.browser.aclose()
