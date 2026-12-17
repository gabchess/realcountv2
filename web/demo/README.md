# RealCount web demo

Static demo served at /realcount/. Plain HTML, CSS and ES modules: no framework, no build, no login, no X call.

## Data

| File | What it holds |
| --- | --- |
| realcount/data/snapshot.json | Aggregate counts from the owner's own audit, written by realcount pipeline export web. |
| realcount/data/run.json | The removal run with masked handles, written by realcount pipeline export web. |
| realcount/data/rules.json | Scorer constants generated from realcount/signals.py. |
| realcount/data/sample-followers.csv | 240 synthetic followers for the upload. |

An uploaded file is scored in the browser by js/scoring.js and js/audit.js, ports of realcount/signals.py and realcount/audit.py. tests/parity.test.mjs checks them against tests/fixtures/scoring-parity.json, which Python writes.

## Run

    cd web/demo
    npm test                 # node --test, no dependencies
    python3 -m http.server 4173
    # open http://localhost:4173/realcount/

## Deploy

Its own static project with web/demo as the root directory. vercel.json serves the files as they are, sends / to /realcount/ and adds X-Robots-Tag noindex. The site rewrites /realcount/:path* to this project. The app shell carries a noindex meta tag and has no per-account routes.
