# Contributing to PathRounds

Thank you for helping. PathRounds is small on purpose: a single-file page, a small Python package with two
dependencies, and a standard-library server. Please keep it that way.

## Ground rules

* **Never commit patient data**: no clinical images, slide names with identifiers, readers' decisions, private round
  files (`*-full.json`) or decision databases (`*.sqlite3`). The `.gitignore` covers the usual names; check `git status`
  before every commit. Demo and test data must be public (e.g. CC0) or synthetic.
* **Keep the design honest**: nothing that shows model scores, item kinds or other readers' answers before a decision;
  items chosen on purpose never feed an estimator.
* **Keep the data schema backwards compatible** (`docs/schema.md`). New fields are optional; existing ones keep their
  meaning. Bump `schemaVersion` only for a breaking change, and say so in `CHANGELOG.md`.

## Development setup

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[test]"          # add openslide if you work on slide reading
pytest
```

The page tests need Node (`node --check` and the storage-adapter checks). The browser smoke test is opt-in:

```bash
npm i playwright@1.47.2 && npx playwright install chromium   # or set PW_CHROMIUM to an existing binary
PATHROUNDS_E2E=1 NODE_PATH=$PWD/node_modules pytest tests/test_e2e.py
```

## The page (`web/index.html`)

* One file, no build step, no framework. It must keep working when published as a Claude artifact (the artifact's
  Content-Security-Policy allows Google Fonts and a few script CDNs only) and when served by the server.
* Portuguese is the reference language and lives in the markup; every user-visible string also needs an English entry in
  `PATHROUNDS_STRINGS.en` (strings built in JavaScript need both `pt` and `en`). `tests/test_page.py` checks this.
* Storage goes through `PathRoundsStore` only; a new backend must implement the same `get / set / update /
  where(...).onSnapshot` semantics (recursive merge on update, failure on a missing document).
* Test on a phone-width viewport (390 px): no horizontal scroll, big touch targets.

## Python

* Standard library + numpy + pillow; openslide stays optional. No scipy, no pandas.
* Pure functions in the modules, file handling in `cli.py` / `site.py`. Every new sampling design or estimator needs a
  test that checks its statistical property on a simulated population (see `tests/test_estimators.py`).
* No hard-coded paths: everything comes from options or the config file.

## Pull requests

1. Open an issue first for anything larger than a fix.
2. Keep the change focused; update the docs and `CHANGELOG.md`.
3. `pytest` passes; for page changes, the smoke test passes too.
4. Describe how you tested it.

By contributing you agree that your contribution is licensed under the MIT licence of the project, and you agree to
follow the [Code of Conduct](CODE_OF_CONDUCT.md).
