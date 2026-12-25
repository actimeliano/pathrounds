# PathRounds

**A pathologist-in-the-loop review harness built as a Claude artifact.** One self-contained HTML page where a
pathologist reviews crops, marks every cell in a field, checks model proposals and draws tissue lines; a small Python
package that builds those review rounds with known sampling designs and turns the decisions into honest estimates;
and a one-file server to run the same page inside a hospital network.

PathRounds was first used for an eosinophil-detection study on public whole-slide images of eosinophilic
oesophagitis. The review page was built and iterated with Claude by a pathologist and published as a Claude
artifact. This repository is that harness, cleaned up for reuse.

| | |
|---|---|
| ![Crop review](docs/img/review-desktop.png) | ![Phone, English UI](docs/img/review-phone-en.png) |
| ![Editable line question](docs/img/yesno-line.png) | ![Exhaustive field, second look](docs/img/fields-second-look.png) |
| ![Tissue region](docs/img/tissue.png) | ![Slide overview](docs/img/slides.png) |

*Screenshots of the demo (public CC0 slides). Replace them with your own in `docs/img/`.*

## What is in the box

| path | what |
|---|---|
| `web/index.html` | the review page: one file, no build step, Portuguese UI with an English option |
| `pathrounds/` | Python package and `pathrounds` CLI (numpy + pillow; openslide optional) |
| `server/pathrounds_server.py` | self-hosting backend: Python standard library only (http.server + sqlite3) |
| `examples/demo/` | a runnable demo: 16 crops, 2 fields and 1 tissue region from public slides |
| `docs/` | data schema, round designs, gamification (planned) |
| `tests/` | pytest suite and a Playwright smoke test of the page |

## Review modes

The page has four tabs; a tab appears only when the manifest has rounds of that kind.

* **Rever / Review — crops.** One crop at a time, a ring marking the cell to decide. Five decisions: *eosinophil* (1),
  *not* (2), *granular cell without nucleus* (3), *dispersed granules* (4), *too few granules to decide* (5), plus
  *other doubt* (6). After *not*, an optional question asks what it is (granular squamous cell, bridge / cell border,
  erythrocytes, fibrillar stroma, other inflammatory cell, smooth muscle, other + free text). *More context* (C) shows a
  field twice as large, *Ring* (R) toggles the ring, *Undo* (Z) withdraws the last decision. Model scores are never shown.
* **Yes/no items** share the same stream: "is this a keratinocyte?", "erythrocytes?", "lamina propria?", or "does this
  line follow the surface / the base / the top of the basal zone?". Lines are drawn as vectors over the crop; the reader
  answers yes / no / don't know, redraws the right line in place (D, Enter saves), or says it is the right place but
  another kind of line (3 surface, 4 base, 5 top of basal zone, 7 no line should be here). Other questions can be
  defined in the manifest.
* **Campos / Fields — exhaustive fields.** Tap every positive cell in a high-power field, blind to the model; then a
  second look shows the model's detections (dashed = model only) and marks can be added or removed.
* **Tecido / Tissue — regions of ~1 mm.** Draw surface, base of the epithelium and top of the basal zone; tap tissue
  classes; mark papilla tips; grade spongiosis (EoEHSS grade and extent, small/large spaces), surface alteration and
  lamina propria fibrosis. Thickness and % basal zone are measured live. Model proposals appear dashed and can be
  accepted; *Snap to edges* glues a finished line to the nearest epithelial edge within 15 µm.
* **Lâminas / Slides — overview.** Slide thumbnails with the model's detections or the review points; tap a point to
  re-open that item.

The label set, the review-mode texts and the tissue grades are those of the eosinophil study. All texts can be
overridden per language in `manifest.json` (`strings`, `questions`); the label *codes* are fixed in 0.1.0.

## Quick start

```bash
git clone https://github.com/actimeliano/pathrounds && cd pathrounds
pip install -e .            # or: pip install -e ".[openslide,test]"
python server/pathrounds_server.py examples/demo
# open http://127.0.0.1:8765/  — type a reader name and start
```

### Storage backends

The page talks to its storage through one adapter with three backends. Choose with `?backend=` in the URL, or
`"storage": {"backend": ...}` in the manifest; `auto` (default) picks the Claude runtime when present, else a PathRounds
server answering `api/health`, else this browser.

| backend | where decisions live | reader identity | use it for |
|---|---|---|---|
| `claude` | the Claude artifact's database (`window.claude.use("db")`) | the viewer's opaque Claude user id (`use("user")`) | public or de-identified images, readers who have claude.ai accounts in your organisation |
| `local` | this browser's `localStorage`; **Export decisions (JSON)** / **Import** | a reader name typed once on the device | offline work, a single tablet, quick pilots |
| `rest` | SQLite on your server (`server/pathrounds_server.py`), polled every few seconds | a reader name typed once on the device | clinical images inside the institution |

**Self-hosted (`rest`).** `python server/pathrounds_server.py /path/to/site --host 0.0.0.0 --port 8080 --db /var/lib/pathrounds/decisions.sqlite3`.
The server serves `web/index.html` at `/`, the site folder's files beside it, and the API under `/api/`. Export
everything with `curl http://host:8080/api/export > decisions.json`. Optional shared token: `--token <secret>` (or
`PATHROUNDS_TOKEN`), then open the page once as `http://host:8080/?token=<secret>`.

**Browser only (`local`).** Open any served copy with `?backend=local` (e.g. `http://127.0.0.1:8765/?backend=local`
with the server above), or put `index.html` next to `manifest.json` and use any static server:
`mkdir /tmp/pr && cp -r examples/demo/. web/index.html /tmp/pr/ && python -m http.server 8000 -d /tmp/pr`, then open
`http://127.0.0.1:8000/?backend=local`. Opening the file straight from disk does not work (browsers block `fetch` on
`file://`). Decisions stay in that browser; use **Export decisions (JSON)** regularly — clearing site data deletes them.

**Claude artifact (`claude`).** Publish `web/index.html` as the artifact page with the site folder's files
(`manifest.json`, round folders, `thumbs/`, `preds/`) as supporting files at the same relative paths, declaring the
`db` and `user` capabilities. With Claude Code, for example: *"publish web/index.html as an artifact with the files of
examples/demo as supporting files, declaring the db and user capabilities"*. The artifact is private until you share
it; each reader's decisions go to their own documents (`<round>~<user id>`), so several pathologists can use the same
page without any setup. Read the decisions back with Claude (the artifact database, collection by collection) and
flatten them with `pathrounds flatten`.

URL options: `?backend=claude|local|rest`, `?lang=pt|en`, `?reader=<name>` (sets the reader on this device),
`?api=<path>` (REST base, same origin only), `?token=<secret>`.

### Building rounds

```bash
# a catalogue of slides: {"slides": [{"id", "patient", "split", "path", "mpp"}]}
pathrounds split --catalog data/slides.json --salt my-project-2026 --write

pathrounds make-audit  --config pathrounds.yaml --round r1 --n 640                       # no model yet
pathrounds make-audit  --config pathrounds.yaml --round r2 --scores models/m1 --audit 0.3  # audit + active learning
pathrounds make-fields --config pathrounds.yaml --round f1 --preds preds/                  # exhaustive fields
pathrounds flatten export-ana.json --out flat/                                             # decisions -> JSON lines
pathrounds make-adjudication --config pathrounds.yaml --round d1 --fields site/f1/fields.json --decisions flat/fields.jsonl
pathrounds estimate audit  --private-rows private/r2-full.json --labels flat/labels.jsonl --strata a90 --threshold 0.5
pathrounds estimate fields --private-rows private/f1-full.json --fields site/f1/fields.json \
                           --decisions flat/fields.jsonl --site site --threshold 0.9
```

`pathrounds.yaml` (see `examples/pathrounds.example.yaml`) names the folders: `site` (published), `private` (never
inside `site`), `catalog`, `slides_dir`, `candidates`, `scores`, `preds`. Inputs are plain files: candidates per slide
(`<slide>.npz|.csv|.json` with `x`, `y` and optional `prior`, `p`, `u`), model scores per slide (`<slide>.npy`, mean and
spread), detections per slide (`<slide>.json` with `points: [[x, y, score]]`). Slides are read with OpenSlide when it is
installed, or as ordinary images. Training a model is out of scope: any classifier that writes scores per candidate
will do. See [`docs/rounds.md`](docs/rounds.md) for the designs and when to use each.

## Data schema

Decisions are stored in three collections — `labels`, `fields`, `tissue` — with one document per round and reader,
`<round>~<reader id>`, holding `{by, round, updated, items: {<item id>: record}}`. A crop decision is
`{l, t, ms, ctx, sub?, note?, q?, lk?, fix?, kind?}`: label, time, milliseconds to decide, context view open, optional
"not" subtype and note, question and line kind for yes/no items, redrawn line, other line kind. Nothing is ever
deleted: *undo* writes `l: "undone"` and the latest record wins. Full description, including the manifest, round files,
export format, REST API and private rows: [`docs/schema.md`](docs/schema.md).

## Privacy and security

* **Claude-hosted mode: only de-identified or public images.** The page, its images and the decisions are stored on
  Anthropic-operated infrastructure. Claude artifacts are not available to organisations with HIPAA, Zero Data
  Retention (or customer-managed encryption keys) enabled
  ([Claude Code docs: artifacts, availability](https://code.claude.com/docs/en/artifacts#availability)), so **clinical
  images should use the self-hosted mode.**
* **Self-hosted mode: images never leave your network.** The server has **no authentication by default**: anyone who
  can reach the port can read and write every reader's decisions. It binds to `127.0.0.1` unless told otherwise. To
  share it, put it behind the institution's reverse proxy or VPN with TLS and single sign-on; `--token` adds a shared
  secret for the API only (not for the images) and is not a substitute. The server serves only web, image and JSON files
  from the site folder, never dot-files or its database, sends a Content-Security-Policy that stops the page from
  talking to any other origin, and logs every write (time, body, client address) in an append-only table. Back up the
  SQLite file.
* **Local mode:** decisions exist only in that browser profile until exported.
* **The page itself** loads two web fonts from Google Fonts unless the manifest says `"webFonts": false`; no other
  external request is made. Reader names are stored with every decision: use initials or codes if names are sensitive.
* **Private rows** (`<round>-full.json`: scores, strata, inclusion probabilities, item kinds) must never be published;
  the generators refuse a private folder inside the site folder.
* **Slides:** keep patient identifiers out of slide ids, file names and thumbnails before publishing anything.

## Tests

```bash
pip install -e ".[test]"
pytest                                   # Python package, server, page syntax and storage adapters (Node)
# browser smoke test of the demo (local and rest backends), opt-in:
npm i playwright@1.47.2                  # in any folder; then point NODE_PATH at its node_modules
PATHROUNDS_E2E=1 NODE_PATH=$PWD/node_modules pytest tests/test_e2e.py
```

## Citing

If you use PathRounds, please cite it (see [`CITATION.cff`](CITATION.cff)):

> Ramos Pereira De Melo D. *PathRounds: a pathologist-in-the-loop review harness built as a Claude artifact.* Version 0.1.0, 2026. Zenodo. doi:[10.5281/zenodo.23396611](https://doi.org/10.5281/zenodo.23396611)

[![DOI](https://zenodo.org/badge/DOI/10.5281/zenodo.23396611.svg)](https://doi.org/10.5281/zenodo.23396611)

The preprint that describes it has its own DOI: *PathRounds: building cell-level reference standards with one or several
pathologists from a single Claude artifact.* Zenodo, 2026. doi:[10.5281/zenodo.23396883](https://doi.org/10.5281/zenodo.23396883)

## Acknowledgements

The demo images are crops of public whole-slide images of eosinophilic oesophagitis from the University of Virginia
Dataverse, released under CC0 (doi:10.18130/V3/RYHFBM, doi:10.18130/V3/L7FOWS). The page was built with Claude.

## Licence

MIT — see [`LICENSE`](LICENSE). Copyright 2026 Daniel Ramos Pereira De Melo.
