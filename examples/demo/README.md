# Demo

A tiny, runnable PathRounds site:

| folder | content |
|---|---|
| `demo/` | one crop round: 12 eosinophil crops and 4 yes/no items (2 with an editable line), one 8×8 sprite sheet + context sheet |
| `fdemo/` | two exhaustive fields (128 µm) with the model's detections for the second look |
| `tdemo/` | one ~1 mm tissue region (image downscaled to 1600 px) with model line proposals, an epithelium mask and keratinocyte nuclei |
| `thumbs/`, `preds/` | slide thumbnails and whole-slide model detections for the Slides tab |

Run it:

```bash
python server/pathrounds_server.py examples/demo          # REST backend, decisions in examples/demo/.pathrounds/
# http://127.0.0.1:8765/              (add ?backend=local to keep decisions in the browser, ?lang=en for English)
```

## Images and licence

All images are crops, fields and regions cut from two public whole-slide images of eosinophilic oesophagitis
published by the **University of Virginia** on the [UVA Dataverse](https://dataverse.lib.virginia.edu/) under
**CC0 1.0** (public domain dedication):

| slide | dataset DOI |
|---|---|
| E-09_3 | [10.18130/V3/RYHFBM](https://doi.org/10.18130/V3/RYHFBM) |
| E-122_2 | [10.18130/V3/L7FOWS](https://doi.org/10.18130/V3/L7FOWS) |

The crops, field coordinates and model outputs (detections, line proposals, masks) come from the eosinophil study in
which PathRounds was first used; the model outputs are shown only as a demonstration and are not validated results.
No decision of any reader is included.
