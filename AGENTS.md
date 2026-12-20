# AGENTS.md

RealCount is a Python package (realcount/) plus a static web demo (web/demo/). Read README.md first. See GLOSSARY.md for domain terms and docs/adr/ for architecture decisions.

## Rules

- realcount/signals.py is the only scorer. web/demo/realcount/js/scoring.js and audit.js are ports held to it by tests/fixtures/scoring-parity.json. Change the Python first, run python scripts/make_web_demo.py, then make the JS pass web/demo/tests.
- The runner (realcount/runner.py) never calls X. Keep writes behind a frozen, owner-approved list.
- Never commit follower exports, scored rows, target lists, journals, real handles, account ids or local paths. Public JSON (including web/demo/realcount/data/graph.json) goes through realcount.export.assert_public.
- Keep web/demo free of frameworks and build steps. Every asset path starts with /realcount/.

## Checks

    pip install -e ".[dev,ui]" && pytest
    python scripts/make_web_demo.py --check
    cd web/demo && npm test && npm run ds:validate
    gitleaks git --redact
