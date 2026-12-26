"""Only candidate routes on the exact configured HTTPS origins are accepted."""

import pytest

from resana_core.services.candidate_steps import matches


@pytest.mark.parametrize(
    ("product", "path"),
    [
        ("vaght", "l/" + "q" * 32),
        ("tavan", "t/" + "Q" * 32),
        ("sohbat", "r/iv_" + "9" * 16),
        ("tik", "c/" + "_" * 43),
    ],
)
def test_invites(product: str, path: str) -> None:
    base = "https://" + product + ".example.test"
    enabled = {product: base}
    for prefix in ["/", "/en/", "/fa/"]:
        assert matches(product, base + prefix + path, enabled)
    for destination in [
        base + "/b/" + "s" * 32,
        base + "/../" + path,
        base + "/" + path + "?return_to=https://invalid.test",
        base + "/" + path + "#stuff",
        base + "@invalid.test/" + path,
        base + ".invalid.test/" + path,
        base + "/" + path + "%2f",
        base + "/" + path[:-1],
        base + "/fa/" + path + "/extra",
        base + "/" + path + "\n",
        base.replace("https:", "http:") + "/" + path,
        base + "/r/pl_" + "9" * 16,
    ]:
        assert not matches(product, destination, enabled)
    assert not matches(product, base + "/" + path, {})
