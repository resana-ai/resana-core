# Build the Resana README artwork

The product art comes from the same [isometric geometry](../iso/devices.ts) and [walkthroughs](../product-guides.yaml) as the live guides. Each introduction has one animated workflow, a motion-safe still, a service diagram and an offline architecture explorer. Core adds the platform map.

[Core example](../../docs/architecture/explore.html) · [Platform map](../../docs/images/ecosystem.svg) · [Chart inventory](../chart-settings.json) · [Screenshots and manuals](../../docs/product-guides.md)

## Rebuild a single diagram

Each checkout carries the renderer, system data, explorer and its local mark. Follow the product's `docs/architecture/render.md` from the repository root. The [Core example](../../docs/architecture/render.md) also covers the platform diagram. No connection to a cluster or running application is needed.

The editable data in `docs/architecture/system.json` describes the nine components and eight paths in one example. An arrow is a logical relationship. A dashed line is conditional. The deployment table is separate because a logical component and a Helm workload need not correspond one to one.

## Set up the suite renderer

Use a disposable environment. The examples below start in Core with the other repositories next to it. Keep the checked-out folder names used by [the guide builder](../product_guides.py). With only the Core checkout, select `core` as the product when rendering its art.

The release images were rendered with Python 3.14.11, Graphviz 2.42.4, Liberation Sans, Gifsicle 1.96, Node 22.19.0 and esbuild 0.28.2. The [requirements](requirements.txt) pin the Python libraries. Both `neato` and `gifsicle` must be on the path. Graphviz and font versions can affect the rendered pixels.

```bash
set -eu
build=$(mktemp -d)
python3 -m venv "$build/venv"
. "$build/venv/bin/activate"
python -m pip install -r scripts/readme_art/requirements.txt
npm install --prefix "$build/node" --no-audit --no-fund esbuild@0.28.2
export PATH="$build/node/node_modules/.bin:$PATH"
node --version
esbuild --version
neato -V
gifsicle --version
```

## Draw a workflow

Choose three devices from [the native set](../iso/devices.ts). Keep the device order, the three chapter IDs and the short labels in [journeys.json](journeys.json) consistent. The renderer moves the solids and connecting paths independently. The numbered markers use the bundled Sora typeface. Product names and captions stay in the README so readers can select them or follow a link to the right feature.

```bash
python scripts/readme_art/journey.py "$build/art" core --preview
python scripts/readme_art/journey.py "$build/art" core
python scripts/readme_art/prepare.py "$build/art" core
```

Open the still and the three preview frames at the final reading width. Check all three steps and their legibility against light and dark page colors. Every frame must leave the outer canvas transparent, clear the previous pose and keep the moving parts inside the frame. Inspect the full six-second loop too. Each of the 75 frames lasts 80 ms. The static PNG shows all steps together. The README uses a `picture` source for reduced motion.

## Refresh all products

Run these commands only when the suite checkout is complete. The chart inventory contains public workload settings. The compiler checks the service inventory before writing anything.

```bash
python scripts/chart_profiles.py .. --check
python scripts/readme_art/journey.py "$build/art"
python scripts/readme_art/prepare.py "$build/art"
```

If a chart changed, inspect its diff, render it with Helm using the [deployment guide](../../docs/guide/en/deployment.md), then refresh the public projection with `python scripts/chart_profiles.py ..`. Review each controller's minimum, maximum, enabled state and per-replica requests against the rendered manifests. Keep the product-specific paths in [systems.json](systems.json) aligned with each service's real boundaries.

For each product, the generator creates an isolated output directory under `$build/art`. After review, copy the image files to the product's `docs/images/` and the complete `architecture/` directory to `docs/architecture/`. Keep the six English screenshots separate from the generated art. Capture the home page, signed-in workspace, two more product views, assistant guide and manual. Keep their labels in sync with the examples in [reader-openings.json](../reader-openings.json). Rebuild the Markdown with `python scripts/repository_guides.py .. --suite`. Use `--check` alongside `--suite` to check for drift.

## Check the published result

1. Read the product README with motion enabled and reduced. Open the animated GIF and still image links independently.
2. Open `docs/architecture/explore.html` in a browser. Select a component, follow one incoming and one outgoing connection, use Back, and repeat on a narrow screen using the component grid. Test the full SVG with keyboard focus.
3. Change a replica count, inspect both totals, check the scaling ceiling where available, and restore the original values. No requests leave the browser.
4. Review every referenced screenshot at normal size. Check menus, locale switches, document samples and names. Use only English copy and English captures in README files. Keep the localized manuals available separately.
5. Run the inventory over an export containing only the intended checkouts and their assets. Compare digests to a previously reviewed list. New or changed bytes require visual review.

```bash
python scripts/readme_art/check_readmes.py . --inventory "$build/candidate.json"
python scripts/readme_art/check_readmes.py . --reviewed "$REVIEWED_INVENTORY"
```

The inventory checks source text, inline links, SVG text and file digests. A hash can identify a previously reviewed image. It cannot determine the language of new pixels.
