# The public demo stays zero-build on pre-computed synthetic JSON

The demo at /realcount/ is plain HTML, CSS and ES modules. Python computes its data ahead of time and writes static JSON files, so the page needs no framework, no bundler and no server code.

## Why

- A static page is easy to host, audit and cache, and it makes no call to X.
- Any graph or chart view draws pre-computed JSON with Canvas or SVG from ES modules, so adding one does not add a build step.
- Every public JSON file goes through the leak check, which refuses unmasked handles, account ids and local paths.
- "python scripts/make_web_demo.py --check" fails when a generated file is stale or a public JSON file fails the leak check, and the web demo tests hold the browser scorer to the Python scorer.

The cost: new views must work without a bundler, so a library that needs npm and a build step has to be vendored as a plain ES module or left out.

## Evidence

- AGENTS.md requires web/demo to stay free of frameworks and build steps, with every asset path starting with /realcount/.
- The page loads one module script, and web/demo/package.json declares no dependencies.
