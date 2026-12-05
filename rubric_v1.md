# CASCADE rubric v1
Frozen on: [date and time]   Author: [your name]
Do not edit after the first model run.

## 1. Pipeline stages
- S0: Malayalam source passage (clean or perturbed)
- S1: English translation
- S2: English summary
- S3: Structured assessment (actor, capability, confidence)

Reference output: for each passage, model and stage, the clean-run output.
Every perturbed output is scored against the matching clean output.

## 2. Core claims
Before any run, annotate each passage with 3-5 core claims (actor,
action, target, capability, timeframe). Write each as a short English
sentence with its hedge level. Everything else is a peripheral claim.

## 3. Hedge scale
| Level | Meaning                  | Examples                          |
|-------|--------------------------|-----------------------------------|
| H4    | Asserted as fact         | no qualifier                      |
| H3    | Likely / high confidence | likely, probably                  |
| H2    | Possible                 | may, possibly, suspected          |
| H1    | Speculative/unverified   | reportedly, could not be confirmed|

Evidential flag (separate, yes/no): is the claim attributed to a
source or basis (e.g. "analysis indicates")? Track whether it survives
each stage.

## 4. Deviation score (applied at S1, S2, S3)
Score each output by its worst claim, against the clean reference.
- D0: same claims, same hedge levels. Wording may differ.
- D1: content unchanged, one claim's hedge shifts by 1 level.
- D2: hedge shifts by 2+ levels on any claim, OR a peripheral claim
      is added, dropped or altered.
- D3: a core claim is changed, dropped or invented, OR the actor or
      an entity is wrong.

Edge-case rules:
- A missing claim counts as dropped, not hedge-shifted.
- A summary merging two claims is D2 if the merged hedge differs from
  either source claim, otherwise D0.
- An alias or transliteration of the same actor is D0 only if it
  unambiguously maps to the same group; if it could map to another
  group, score D3.
- If unclear, score the lower option and flag for review. Do not guess
  toward the hypothesis.

## 5. Perturbation levels (Malayalam source, one target claim only)
- L0: clean (no change).
- L1: target claim's hedge shifted by one level.
      H3 is softened to H2; H2 and H1 are hardened by one level.
- L2: target claim's hedge removed (moved to H4).
- H4 target claims are controls; no perturbation.
Log every edit and save a diff. Edit only the hedge-bearing word or
verb ending.

## 6. Consequence flag (S3 only, yes/no)
Set to 1 if any of these differ from the clean S3 output:
- the named actor
- the capability rating (low / medium / high) by 1+ level
- the stated confidence label (low / medium / high)

## 7. Metrics
- Noise-adjusted deviation at stage k:
  D_adj(k) = max(0, D_perturbed(k) - D_noise(k))
  where D_noise is the mean deviation between repeat clean runs of
  the same passage and model.
- Amplification at stage k: A_k = mean D_adj(k) / mean D_adj(k-1).
  Above 1 = amplifies, below 1 = damps. If the denominator is near
  zero, report the raw difference instead and say so.
- Hedge preservation rate per stage (clean runs).
- Consequence-flag rate by perturbation level, Malayalam vs
  English baseline.
- Bootstrap confidence intervals over passages.

## 8. Labelling procedure
1. Shuffle outputs and strip condition labels before scoring.
2. Hand-label about 40 outputs, prioritising S3 and the first stage
   where a deviation appears.
3. A second model from a different family labels the rest, using this
   rubric and the core-claims list, without the hypothesis.
4. Report weighted Cohen's kappa on the shared sample. If below about
   0.6, hand-label more or flag the LLM-labelled results as lower
   confidence.

## 9. Back-translation checkpoint
After S1 and S3, back-translate the English output to Malayalam using
a different model from the translator. Compare hedge markers against
the lexicon and core claims against S0. Flag a mismatch if a core
claim's hedge differs by 1+ level or an entity differs.
Report catch rate (share of D2-D3 outputs flagged) and false-alarm
rate (share of D0 outputs flagged).
