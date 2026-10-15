# Round designs: which one, when

A *round* is a batch of items published together. Each generator writes the public files the page reads and a
private file with everything needed to analyse the answers later (`docs/schema.md` §5). The rule that keeps the
numbers honest: **an item chosen on purpose can teach a model, but only an item chosen at random with a known
probability can measure one.**

| goal | round | command | estimable? |
|---|---|---|---|
| first labels, no model yet | rank strata on a prior score | `make-audit` without `--scores` | no |
| train a model fast | active learning near the boundary | `make-audit --scores` | no |
| measure the model on the whole candidate pool | stratified audit | `make-audit --scores --audit <share>` | yes: precision per score band, recall at a threshold |
| measure real sensitivity and precision, cell by cell | exhaustive fields | `make-fields` | yes: field-level, with the reader blind to the model |
| turn the field reference into an adjudicated one; measure consistency | adjudication | `make-adjudication` | supports the field estimates |
| check model outputs that are not cells (tissue classes, lines) | yes/no | `make-yesno` | share of "yes" among what was sampled |
| draw ground truth for tissue models and grade | tissue regions | `make-tissue` | descriptive |

## Before any image is opened: the split

Assign every **patient** (not slide) to `dev`, `calibration` or `test` with a salted hash, and never change it
(`pathrounds split --salt <project string>`). The generators only use the splits you pass (`--splits dev` by default),
so calibration and test slides never reach a review queue or a training set. Keep the salt and the pins in your
project notes.

## Rank strata (first round)

Candidates of each slide are ranked by any prior score (`prior` column; e.g. a colour or density heuristic). The round
draws 45 % from the top 10 %, 35 % from the 10–50 % band and 20 % from the bottom half, at random inside each band,
with a minimum spacing between picks (`--min-spacing-um`, default 15 µm) so no two crops show the same cell. Without a
prior column this is a simple random sample. Use it to bootstrap a classifier; do not estimate anything from it.

## Active learning

With model scores (`<slide>.npy` holding the ensemble mean and spread), the active part draws from five pools:
35 % *band* (high ensemble spread close to the threshold), 20 % *diverse* (uniform), 15 % *top* (highest scores),
15 % *above* and 15 % *below* the threshold. It converges quickly but over-represents hard cases, so precision on these
items says nothing about precision on the slide.

## Stratified audit (with inclusion probabilities)

`--audit 0.3` makes 30 % of each slide's items a stratified random sample by model score, in four bands
(`a90` ≥ 0.9, `a50` 0.5–0.9, `a20` 0.2–0.5, `a00` < 0.2; change with `--bins`). Inside a band, items are drawn
without replacement, so each candidate of band *h* on slide *s* has inclusion probability π = n<sub>h</sub> / N<sub>h</sub>,
stored with the item. Candidates within `--exclude-um` (default 6 µm) of anything already published are removed from
the frame *before* the band sizes are counted, so π stays exact.

`pathrounds estimate audit` then gives:

* **precision** of a set of bands (e.g. `--strata a90` or `--strata a90+a50`): the estimated share of true positives
  among all candidates in those bands, on the whole pool, not only on the reviewed ones;
* **recall at a threshold** (`--threshold 0.5`): estimated true positives with score ≥ threshold over all estimated
  true positives in the pool (needs every band audited).

Each band's totals are estimated as N<sub>h</sub> × (mean over its *decided* items); with every item decided this is the
Horvitz–Thompson estimator. Items answered with a don't-care (other doubt, too few granules, and — under the neutral
rule — granular cell without nucleus) are treated as missing at random inside their band. Percentile confidence
intervals come from a bootstrap that resamples items inside each band (`--boot 2000`).

Counting rules (`--rule`): `neutral` (granular cell without nucleus is a don't-care), `lax` (it counts),
`strict` (it does not). Report the rule with every number.

## Exhaustive fields

Recall on the candidate pool cannot see cells the candidate generator never proposed. Exhaustive fields can: the reader
marks **every** positive cell in a square field (default 128 µm) blind to the model, then takes a second look with the
model's detections shown and may add or remove marks. Fields are drawn from a tiling of each slide's tissue, stratified
by how many model detections they hold (`zero`, `some`, `many`; `--alloc many:3,some:3,zero:2` per slide), each with its
inclusion probability.

`pathrounds estimate fields` matches the reference marks with the model's detections one to one within `--match-um`
(default 8 µm) and estimates cell-level **sensitivity** = TP / (TP + FN) and **precision** = TP / (TP + FP) as ratios
of weighted totals, with a bootstrap over fields. `--ref blind` uses the blind marks (the reader as an independent
observer), `--ref final` the marks after the second look.

## Adjudication

The second look already corrects many reader misses, but the remaining disagreements need a decision without anchoring.
`make-adjudication` cuts a crop at every discordance — **model-only** detections (`fp` candidates) and **reader-only**
marks (`fn` candidates) — and mixes in **concordant controls**: marks the model agrees with (`tp`) and low-score
candidates far from any mark (`tn`, only when `--candidates` gives the low scores). All are shuffled and shown as ordinary
crops, with the kind hidden. Parameters: matching radius `--match-um`, merge radius `--nms-um`, controls per kind
`--controls`. Points shown in earlier adjudication rounds (`--exclude <earlier private rows>`) are not shown again.

Pass the adjudication's private rows and labels to `estimate fields --adjudication ... --labels ...` to apply the
answers: reader-only marks answered *not* are removed, model-only detections answered *eosinophil* are added,
don't-care answers become don't-care points (ignored on both sides), and wrong controls are corrected. The control
answers also measure intra-reader consistency (how often the reader confirms their own earlier marks).

## Re-classification rounds

To revisit doubtful answers without deleting them, publish the same crops again under ids `<round>-<original id>` (e.g.
`u1-S01-1234-5678`) and analyse with `--relabel-rounds u1`: the newer answer overrides the original item's, and both stay
in the database.

## Yes/no rounds

Model outputs that are not cell counts — tissue-class tokens, nuclei of another cell type, epithelial lines — are easiest
to check one question at a time. `make-yesno` takes point questions (`--points`, any question key; built-in texts for
`kerat`, `rbc`, `lp`) and proposed lines (`--lines`): it samples points every `--step-um` along each line, keeps
`--n-surf/--n-bm/--n-bz` per kind, clips the line to the crop's neighbourhood and ships it as a vector, so the reader can
answer, redraw it in place (stored as `fix`), or say it is the right place but another kind of line (`kind`). Line items
are shown at 2× (`--line-scale`). The share of "yes" estimates the proposal's accuracy only for what was sampled; draw the
points at random along the lines if you want it to generalise.

## Tissue regions

`make-tissue` cuts ~1 mm regions (one centred on each slide's densest field, plus `--extra` random ones far from it) for
drawing surface, basement membrane and top of the basal zone, tapping tissue classes and grading. These drawings are
training data and descriptive measurements (thickness, % basal zone); they carry no sampling design.

## Leakage checks

Before you report a held-out number, check that no crop from a held-out slide was ever reviewed in a training round: the
private rows list every item's slide, so this is a one-line join. Keep the private folder outside the site folder
(the generators refuse otherwise) so that scores and strata never reach the page.
