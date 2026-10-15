# Data schema

PathRounds keeps three kinds of data apart:

| Where | What | Who sees it |
|---|---|---|
| **Site folder** (`manifest.json` + round folders) | what the page shows: crops, fields, regions, slide thumbnails, the model's detections for the second look | every reader |
| **Decision store** (Claude artifact database, browser storage, or the server's SQLite file) | what readers decided | readers and the study owner |
| **Private folder** (`<round>-full.json`) | how items were chosen: strata, inclusion probabilities, model scores, item kinds | the study owner only; never published |

Coordinates are always **level-0 slide pixels**. Physical sizes come from the slide's `mpp` (micrometres per pixel).

## 1. `manifest.json`

```jsonc
{
  "schemaVersion": 1,
  "id": "my-study",                 // namespace for browser storage keys (letters, digits, dashes)
  "title": {"pt": "Revisão", "en": "Review"},   // any text field may be a string or {lang: text}
  "subtitle": "Public slides",
  "credit": "Images: ...",          // shown in the footer
  "slidesNote": "...",              // appended to the note on the Slides tab
  "lang": "pt",                     // default UI language: pt | en (URL ?lang= wins)
  "webFonts": true,                 // false = no request to Google Fonts
  "storage": {
    "backend": "auto",              // auto | claude | local | rest   (URL ?backend= wins)
    "rest": {"base": "api/", "pollMs": 5000}
  },
  "strings": {"en": {"lab_eos": "Eosinophil"}},          // override any UI string (see web/index.html, PATHROUNDS_STRINGS)
  "questions": {                                          // yes/no question texts, per item kind
    "mitosis": {"text": {"en": "Is this a mitotic figure?"}, "hint": "..."},
    "line:surf": {"text": "Does the blue line follow the surface?"}
  },
  "crop": 288, "grid": 8, "mpp": 0.2304, "cropUm": 66.4,
  "rounds":       [{"id": "r1", "file": "r1/items.json", "n": 640, "sheets": 10, "created": "2026-10-13",
                    "generator": "rank-strata", "label": {"en": "first sample"}, "note": "free text"}],
  "fieldRounds":  [{"id": "f1", "file": "f1/fields.json", "n": 48, "um": 128.0, "created": "2026-10-14"}],
  "tissueRounds": [{"id": "t1", "file": "t1/items.json", "n": 24, "sizeUm": 1000, "created": "2026-10-14"}],
  "slides": [{"id": "S-01", "patient": "P-01", "w": 34560, "h": 34560, "mpp": 0.2304,
              "thumb": "thumbs/S-01.jpg", "tw": 1000, "th": 1000,          // optional overview
              "tissueMm2": 2.88, "candidates": 3160, "preds": "preds/S-01.json"}]
}
```

Crop rounds are reviewed **in manifest order**: the page always opens the first undecided item of the first round
that has one. The generators insert new rounds first by default (`--position first`).

## 2. Round files

### Crop and yes/no rounds: `<round>/items.json` + sprite sheets

```jsonc
[{"id": "S01-1234-5678", "s": "S-01", "x": 1234, "y": 5678, "k": 0, "i": 17}, ...]
```

| key | meaning |
|---|---|
| `id` | unique across the whole study (audit rounds: `<slide without dashes>-<x>-<y>`; other rounds prefix the round id) |
| `s`, `x`, `y` | slide and centre of the crop |
| `k`, `i` | sheet number and tile index (row-major) in `sNN.jpg` / `cNN.jpg` |
| `sc` | optional zoom-out factor (2 = the crop covers twice the field); used by line and lamina-propria questions |
| `q` | optional: makes it a yes/no item; `kerat`, `rbc`, `lp`, `line` are built in, any other key takes its text from `manifest.questions` |
| `lk` | line kind for `q: "line"`: `surf` (surface), `bm` (base / basement membrane), `bz` (top of the basal zone) |
| `line` | for `q: "line"`: the proposed polyline `[[x, y], ...]`, drawn by the page over the crop so it can be redrawn in place |

`sNN.jpg` holds `grid × grid` crops of `crop` px (default 8 × 8 × 288 px); `cNN.jpg` the same items with twice the
field of view, shown by **More context**.

### Exhaustive fields: `<round>/fields.json`

```jsonc
[{"id": "f1-S01-12788-17792", "s": "S-01", "x0": 12788, "y0": 17792, "w": 556, "h": 556,
  "img": "f1/f1-S01-12788-17792.jpg", "model": [[12890, 18092, 0.94], ...]}]
```
`model` lists the model's detections `[x, y, score]` inside the field; they are shown only in the second look.

### Tissue regions: `<round>/items.json`

```jsonc
[{"id": "t1-S01-14665-25924", "s": "S-01", "x0": 14665, "y0": 25924, "w": 4340, "h": 4340, "ds": 2,
  "img": "t1/t1-S01-14665-25924.jpg", "why": "peak", "model": [[x, y], ...],
  "prop": {"lines": [{"k": "surf", "p": [[x, y], ...]}], "dots": [[x, y, "rbc"], ...]}}]
```
Optional companions: `<round>/epi/<id>.png` (epithelium mask, white = epithelium, used by *Snap to edges*) and
`<round>/kerat/<id>.json` (`[[x, y], ...]` keratinocyte nuclei shown by *Model keratinocytes*).

### Slide overview: `preds/<slide>.json`

```jsonc
{"points": [[x, y, score], ...], "peak": {"x": 98121, "y": 18082, "count": 97}, "radiusUm": 276.4, "hpfMm2": 0.24,
 "peak03": {"x": 98200, "y": 18053, "count": 104}}
```

## 3. Decision store

Three collections; **one document per round and reader**, id `<round>~<reader id>`:

```jsonc
// collection "labels", document "r1~ana"
{"by": "ana", "round": "r1", "updated": 1792059511759,
 "items": {"S01-1234-5678": {"l": "not", "t": 1792059511702, "ms": 1180, "ctx": 0, "sub": "rbc"}}}
```

* `by` is the reader id: the viewer's opaque Claude user id in the Claude backend, the slug of the typed reader name
  (`"A. Silva"` → `a-silva`) in the local and REST backends. Every backend queries `where("by", "==", <reader id>)`, so a
  reader only ever loads their own documents.
* Writes are `set` for a new document and `update` afterwards. `update` merges **recursively** into nested objects
  (so each click adds one entry under `items`) and replaces arrays and scalars; it fails on a missing document. All three
  backends implement exactly these semantics.
* A decision is never deleted: *Undo* writes `{"l": "undone"}` with a newer `t`. The latest `t` per item wins.

### `labels` items (crop and yes/no rounds)

| key | meaning |
|---|---|
| `l` | `eos` eosinophil · `not` not · `gran_cell` granular cell without nucleus · `gran_free` dispersed granules · `fewgran` too few granules to decide · `unsure` other doubt / don't know · `yes` · `no` · `fix` line redrawn · `kind` right place, other kind of line · `undone` withdrawn |
| `t` | client time of the decision (ms since epoch) |
| `ms` | time from the item appearing to the decision (ms) |
| `ctx` | 1 when the context view was open |
| `sub`, `note` | after `not`: `squam`, `bridge`, `rbc`, `stroma`, `inflam`, `muscle` or `other` (+ free-text `note`) |
| `q`, `lk` | copied from the item for yes/no rounds |
| `fix` | for `l: "fix"`: the reader's line `[[x, y], ...]` in slide pixels |
| `kind` | for `l: "kind"`: `surf`, `bm`, `bz` or `none` (there should be no line) |

### `fields` items

`{"st": "blind" | "done" | "skip", "pts0": [[x, y], ...], "pts": [[x, y], ...], "t", "ms0", "ms1"}` — `pts0` are the
blind marks, `pts` the marks after the second look, `ms0` / `ms1` the time of each view.

### `tissue` items

`{"st": "done" | "skip", "lines": [{"k": "surf" | "bm" | "bz", "p": [[x, y], ...], "glued"?: 1}], "dots": [[x, y, kind]],
"pap": [[x, y]], "g": {"disG", "disS", "disZ", "sea", "lpf"}, "note", "acc", "t", "ms"}` — `kind` ∈ `epi`, `lp`,
`muscle`, `rbc`, `squam`, `other`; `g` holds the grades (dilated intercellular spaces grade / extent / size,
surface epithelial alteration, lamina propria fibrosis; `null` = not given, `"na"` = not assessable); `acc` = 1
when the model proposals were accepted.

### Export format (local backend, server `/api/export`)

```jsonc
{"format": "pathrounds-export", "version": 1, "exported": "2026-10-15T09:30:00Z", "backend": "local",
 "reader": "ana", "manifest": "my-study",
 "docs": {"labels": {"r1~ana": {...}}, "fields": {...}, "tissue": {...}}}
```
Importing merges per item (newest `t` wins). `pathrounds flatten` reads this format, the server's SQLite file, and a
folder dump `<dir>/<collection>/<doc id>.json` (what reading the Claude artifact database collection by collection
gives you; each file is the body or `{"id", "data"}`).

### Browser storage keys

| key | content |
|---|---|
| `pathrounds.<manifest id>.store.v1` | the local backend's documents |
| `pathrounds.<manifest id>.<backend>.<reader>.labels` / `.fields` / `.tissue` | unsent writes and last known records (offline cache) |
| `pathrounds.reader` | `{"name", "id"}` of the reader on this device |
| `pathrounds.<manifest id>.lang` / `.view` / `.slideMode` / `.token` | preferences, REST token |

## 4. REST API (`server/pathrounds_server.py`)

| method and path | |
|---|---|
| `GET /api/health` | `{"service": "pathrounds", "version", "auth"}` — the page probes it to auto-select the REST backend |
| `GET /api/docs/<collection>?by=<reader>&since=<ms>` | `{"docs": [{"id", "data", "updated"}], "now"}` |
| `GET /api/docs/<collection>/<id>` | `{"id", "data", "updated"}` or 404 |
| `PUT /api/docs/<collection>/<id>` | replace / create; body = document |
| `PATCH /api/docs/<collection>/<id>` | recursive merge; 404 when missing |
| `GET /api/changes?since=<ms>[&collection=][&by=]` | documents changed after `since` |
| `GET /api/export` | every document, export format above |

`updated` and `now` are server stamps in milliseconds, strictly increasing; poll with `since=<previous now>`. Collection
names match `[A-Za-z0-9_-]{1,64}`, document ids `[A-Za-z0-9_.~-]{1,200}`, bodies are JSON objects up to 4 MiB. With
`--token`, every API call except `/api/health` needs `Authorization: Bearer <token>`. Every write is appended to the
`writes` table (time, operation, body, client address), which is never rewritten.

## 5. Private rows (`<private>/<round>-full.json`)

```jsonc
{"round": "r2", "created": "...", "generator": "audit+al", "params": {...},
 "rows": [{"id": "S01-1234-5678", "s": "S-01", "x": 1234, "y": 5678, "k": 0, "i": 3,
           "part": "audit", "stratum": "a90", "h": "S-01/a90", "N_h": 412, "n_h": 6, "pi": 0.01456,
           "p": 0.9731, "u": 0.0122, "prior": 0.4}]}
```

* `part`: `audit` (has an inclusion probability) or `al` (active learning, chosen on purpose: never use for estimates).
* `h`: the design stratum (sampling is done per slide); `N_h` units in the frame, `n_h` drawn, `pi = n_h / N_h`.
* adjudication rows carry `kind` (`fp` model-only, `fn` reader-only, `tp` / `tn` concordant controls) and `field`;
  field rows carry `stratum` (`zero` / `some` / `many`), `N_h`, `n_h`, `pi`, `model_count`.
