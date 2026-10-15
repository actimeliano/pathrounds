# Changelog

All notable changes are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and
versions follow [Semantic Versioning](https://semver.org/).

## [0.1.0] — 2026-10-15 — initial release candidate

First public version of the harness used in the eosinophil study (review page v23, 13–15 October 2026), cleaned for
reuse.

### Page (`web/index.html`)
- Review modes: crop review (five labels + other doubt, "not" subtypes, ring, context ×2, undo), yes/no items with
  editable vector lines, exhaustive fields (blind marking then second look), tissue regions (lines, taps, grades,
  live measurements, model proposals, snap to edges), slide overview.
- Storage adapter with three backends — `claude` (artifact runtime), `local` (browser storage with JSON export /
  import), `rest` (self-hosted server, polled) — chosen by `?backend=`, the manifest, or automatically.
- Reader-name prompt for the local and REST backends.
- English UI next to the Portuguese one (`lang` in the manifest, `?lang=`, or the PT/EN link); every string can be
  overridden per language in the manifest; yes/no question texts configurable (`questions`).
- Study-specific texts removed from the interface (model summary in the subtitle, hard-coded round names, slide notes).
- Fixes: sprite size follows `grid`; tissue masks and nuclei are looked up in the region's own round folder; document
  ids are built with the connected reader id; a round file that fails to load no longer stops the page.

### Python package (`pathrounds`)
- Sampling: stratified audit with inclusion probabilities, active-learning pools, rank strata, field strata.
- Estimators: Horvitz–Thompson totals, ratio estimators of precision / recall / cell-level sensitivity with
  nonresponse adjustment inside strata, stratified bootstrap CIs.
- Builders: adjudication rounds (model-only, reader-only, concordant controls), exhaustive fields, yes/no rounds with
  line clipping, tissue regions; 8×8 sprite sheets of 288 px crops with a 2× context sheet.
- Flatteners for directory dumps, JSON exports and the server database; counting rules `neutral` / `lax` / `strict`;
  relabel rounds; patient-level split by salted hash.
- CLI `pathrounds` (make-audit, make-fields, make-adjudication, make-yesno, make-tissue, flatten, estimate, split) with
  JSON/YAML configuration and no hard-coded paths.

### Server (`server/pathrounds_server.py`)
- Standard-library server: page + round files + REST API on SQLite, append-only write log, optional shared token,
  Content-Security-Policy, localhost by default.

### Demo and tests
- `examples/demo`: 16 crops, 2 fields and 1 tissue region from public CC0 slides (University of Virginia Dataverse).
- pytest suite (sampling probabilities, estimator unbiasedness, adjudication, flatteners, rules, server round-trip,
  page syntax and storage semantics) and a Playwright smoke test.
