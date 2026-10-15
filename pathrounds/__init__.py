"""PathRounds: build pathologist review rounds (crops, fields, yes/no items) and turn the decisions into
honest estimates.

Modules
-------
sampling      stratified audit with inclusion probabilities, active-learning picks, rank strata
estimators    Horvitz-Thompson / ratio estimators of precision and recall, stratified bootstrap CIs
adjudication  adjudication rounds from field discordances; adjudicated reference
fields        exhaustive-field series (tissue mask, tiling, strata by model detections)
yesno         yes/no rounds, points along lines and line clipping for editable line items
tissue        ~1 mm tissue regions for line drawing and grading
sprites       8x8 sprite sheets of 288 px crops plus a 2x context sheet
flatten       database exports (Claude db dump, local export, server) -> JSON lines
rules         five-button labels -> counted / not counted under a neutral, lax or strict rule
site          manifest.json and round files (public) vs private rows
slides        slide readers (OpenSlide when installed, plain images otherwise)
"""

__version__ = "0.1.0"
