# Gamification

**Status: planned — next phase.** Nothing in 0.1.0 implements it.

Gamification components are to be designed and tested in the next phase, with more pathologists. Any component will
have to respect the constraints the harness already follows:

* no model score, item kind or other reader's answer is shown before a decision (no anchoring);
* nothing that rewards speed over care on the items used for estimation (audit, fields, adjudication);
* feedback only where it cannot bias the reference, e.g. after a round is closed or on dedicated training items;
* opt-in per study, configured in `manifest.json`, with the same data schema.

Proposals are welcome as issues; please describe the component, what it measures or rewards, and how it avoids
biasing the reference.

## Power simulation

`docs/supplement/power.py` and `power2.py` reproduce the sample-size simulation for the planned crossover study (accuracy on silent gold items, gamified vs plain page). Run with `python docs/supplement/power.py`.
