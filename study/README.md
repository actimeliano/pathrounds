# Study archive (eosinophil use case, October 2026)

- `index-v23.html` — the review page exactly as used in the study (version 23, Portuguese UI, Claude-artifact backend only). It is kept for reproducibility; use `web/index.html` for new work.
- `slides.csv` — the 49 public whole-slide images of the study manifest (University of Virginia Dataverse, CC0), with patient, split (development / calibration / test, fixed by patient before any image was opened) and dataset DOI. Calibration and test slides were never queued for review.

The study rounds were built with pre-release scripts; the `pathrounds` package re-implements the same sampling designs. Pathologist decisions will be released with the companion study.
