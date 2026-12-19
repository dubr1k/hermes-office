#!/bin/sh
set -eu
mkdir -p desktop
cp node_modules/pdfjs-dist/build/pdf.worker.min.mjs worker.txt
cp node_modules/pdfjs-dist/LICENSE PDFJS-LICENSE
cp PDFJS-LICENSE desktop/PDFJS-LICENSE
node_modules/.bin/esbuild office.jsx --bundle --loader:.txt=text --minify --external:react --external:@hermes/plugin-sdk --format=esm --outfile=desktop/plugin.js
node_modules/.bin/esbuild harness.jsx --bundle --format=esm --outfile=qa.js
