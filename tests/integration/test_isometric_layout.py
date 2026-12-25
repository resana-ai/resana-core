"""Exercise the live projected SVG and its real controls in both reading directions."""

import os
from pathlib import Path

import pytest
from harness import Core
from playwright.async_api import async_playwright, expect
from test_agent_runtime import _copilot_person

pytestmark = [
    pytest.mark.browser,
    pytest.mark.skipif(not os.getenv("CORE_TEST_CHROMIUM"), reason="needs Chromium"),
]

# A CSS-only scale on the SVG would leave each active link behind.
_MEASURE = """figure => {
  const rect = el => el.getBoundingClientRect();
  const inside = r => r.left >= -1 && r.right <= innerWidth+1;
  const stage = figure.querySelector('.art-sheet,.model');
  const scene = rect(stage.querySelector('svg.iso-scene'));
  const surface = rect(stage);
  const pins = Array.from(stage.querySelectorAll('[data-pin]')).map(rect);
  const broken = [];
  const control=figure.querySelector('.art-zoom,.scene-expand');
  for (const target of [...stage.querySelectorAll('[data-pin]'),control]) {
    const r=rect(target);
    if (r.width < 43.99 || r.height < 43.99) broken.push(['small',target.className,Math.round(r.width),Math.round(r.height)]);
    const name=target.getAttribute('aria-label')||target.innerText;
    if (!name?.replace('+','').trim()) broken.push(['unnamed',target.className]);
  }
  if (!inside(scene)) broken.push(['scene',scene.left,scene.right]);
  if (Math.abs(scene.width - surface.width) > 1) broken.push(['projection',scene.width,surface.width]);
  if (document.documentElement.scrollWidth > innerWidth + 1) broken.push(['page',document.documentElement.scrollWidth]);
  if (!pins.length) broken.push(['missing pins']);
  if (innerWidth <= 480 && figure.closest('.manual-intro')) {
    const actions=figure.previousElementSibling?.querySelector('.row');
    if (!actions) broken.push(['missing actions']);
    else {
      const spacing=Math.min(...pins.map(p=>p.top))-rect(actions).bottom;
      if (spacing < 12) broken.push(['pin touches actions',spacing]);
    }
  }
  pins.forEach((p,i) => {
    if (!inside(p) || p.width < 1) broken.push(['pin',i,p.left,p.right]);
    for (const earlier of pins.slice(0,i)) {
      const dx = Math.min(p.right,earlier.right) - Math.max(p.left,earlier.left);
      const dy = Math.min(p.bottom,earlier.bottom) - Math.max(p.top,earlier.top);
      if (dx > 2 && dy > 2) broken.push(['collision',i,dx,dy]);
    }
  });
  return { broken, width: scene.width, figure: rect(figure).width };
}"""


async def test_diagrams_enlarge_with_pins_and_zoom_returns_to_page(core: Core) -> None:
    owner = await _copilot_person(core, "Atlas Studio")
    assert owner.org_id
    errors: list[str] = []
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        ctx = await browser.new_context(
            color_scheme="dark", reduced_motion="reduce", has_touch=True
        )
        await ctx.add_cookies(
            [
                {"name": k, "value": v, "url": core.base_url}
                for k, v in owner.browser.cookies.items()
            ]
        )
        page = await ctx.new_page()
        page.set_default_timeout(6000)
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        for key, url, selector in (
            ("home", "/products", ".scene-figure"),
            ("guide", "/guide", ".art-map"),
            ("desk", f"/orgs/{owner.org_id}", ".scene-figure"),
            ("security", "/account/security", ".art-map"),
        ):
            for lang in ("fa", "en"):
                response = await page.goto(f"{core.base_url}{url}?lang={lang}", timeout=30000)
                assert response
                assert response.ok
                await page.evaluate("document.fonts.ready")
                await expect(page.locator("html")).to_have_attribute("lang", lang)
                if key == "desk":
                    label = "۱ عضو" if lang == "fa" else "1 member"
                    await expect(page.locator(".org-eyebrow")).to_contain_text(label)
                    total = "۰ درخواست" if lang == "fa" else "0 applications"
                    await expect(page.locator(".desk-brief")).to_contain_text(total)
                diagram = page.locator(selector).first
                await expect(diagram).to_be_visible()
                for width in (320, 375, 768, 1024, 1440):
                    await page.set_viewport_size({"width": width, "height": 900})
                    await diagram.scroll_into_view_if_needed()
                    await expect(diagram.locator("svg.iso-scene[data-live]")).to_be_visible()
                    await page.evaluate(
                        "new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))"
                    )
                    result = await diagram.evaluate(_MEASURE)
                    if result["broken"]:
                        errors.append(f"{key} {lang} {width}: {result['broken']}")
                    if (
                        selector == ".scene-figure"
                        and width in {320, 1440}
                        and result["width"] <= result["figure"] + 1
                    ):
                        errors.append(f"{key} {lang} {width} did not grow: {result}")
                    if width in (375, 1440):
                        if output := os.getenv("CAPTURE_WORKSPACE"):
                            await page.evaluate("document.activeElement?.blur();scrollTo(0,0)")
                            await page.mouse.move(0, 0)
                            await page.screenshot(
                                path=Path(output) / f"27-art-{key}-{lang}-{width}.png",
                                animations="disabled",
                            )
                        zoom = diagram.locator(".art-zoom,.scene-expand")
                        if width == 375:
                            await zoom.tap()
                        else:
                            await zoom.focus()
                            await zoom.press("Enter")
                        expanded = page.locator(".art-map dialog[open],.scene-figure.expanded")
                        await expect(expanded).to_have_count(1)
                        await page.keyboard.press("Escape")
                        await expect(expanded).to_have_count(0)
                        await expect(zoom).to_be_focused()
        await browser.close()
    assert not errors, errors


async def test_diagram_links_are_reachable_without_script(core: Core) -> None:
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        ctx = await browser.new_context(
            color_scheme="dark", java_script_enabled=False, has_touch=True
        )
        page = await ctx.new_page()
        for lang in ("en", "fa"):
            for width in (320, 375, 1440):
                await page.set_viewport_size({"width": width, "height": 890})
                for path, selector, count in (
                    ("/products", ".scene-figure", 4),
                    ("/guide", ".art-map", 3),
                ):
                    await page.goto(f"{core.base_url}{path}?lang={lang}")
                    figure = page.locator(selector).first
                    assert await figure.is_visible()
                    assert not await figure.locator(".art-zoom,.scene-expand").is_visible()
                    anchors = figure.locator("a[data-pin]")
                    await expect(anchors).to_have_count(count)
                    seen = []
                    for anchor in await anchors.all():
                        await expect(anchor).to_be_visible()
                        assert (await anchor.inner_text()).strip().strip("+").strip()
                        assert await anchor.get_attribute("href")
                        box = await anchor.bounding_box()
                        assert box is not None
                        assert box["x"] >= -1
                        assert box["x"] + box["width"] <= width + 1
                        assert box["height"] >= 44
                        for old in seen:
                            dx = min(box["x"] + box["width"], old["x"] + old["width"]) - max(
                                box["x"], old["x"]
                            )
                            dy = min(box["y"] + box["height"], old["y"] + old["height"]) - max(
                                box["y"], old["y"]
                            )
                            assert min(dx, dy) <= 1
                        seen.append(box)
                    href = await anchors.first.get_attribute("href")
                    await anchors.first.tap()
                    assert href
                    await page.wait_for_url(
                        lambda url, expected=href: expected in url, timeout=5000
                    )
        await browser.close()
