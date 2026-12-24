#!/bin/sh
# Bundles the isometric scenes and the heading signs for Core's pages. Needs Node; the result is committed so Core itself does not.
# After a change of the icons in topics.ts run first: node icons.mjs <a lucide-react folder>
set -eu
cd "$(dirname "$0")"
${ESBUILD:-npx --yes esbuild@0.28.0} core.ts --bundle --minify --format=iife --target=es2022 --charset=utf8 --alias:lucide-react=./lucide.ts \
  --banner:js="/* Built from scripts/iso by scripts/iso/build.sh. Do not edit. */" \
  --outfile=../../src/resana_core/web/static/iso.js
${ESBUILD:-npx --yes esbuild@0.28.0} reference.ts --bundle --minify --format=iife --target=es2022 --charset=utf8 --alias:lucide-react=./lucide.ts \
  --banner:js="/* Built from scripts/iso by scripts/iso/build.sh. Do not edit. */" \
  --outfile=../../src/resana_core/web/static/reference/art.js
