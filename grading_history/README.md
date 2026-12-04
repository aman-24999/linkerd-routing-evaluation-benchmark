# Grading history: one trajectory (`run-01`), three gradings

The agent ran once (Harbor trial `xJtmuav`, job `opus5-6eb36f9e-r1`). Every record below grades **that same trajectory**. The graded final step is byte-identical in all three. Only the grading changed: the judge sample, or the rubric wording.

| Record | Directory | Rubric | Reward (test_output / judge) | How produced | R11 outcome |
|---|---|---|---|---|---|
| 1 | `record-1_original_grading_0.4586/` | `rubric_versions/judge.v1.toml` | 0.4586 (1.0 / 0.3233) | Verifier at inference time | 2 HIGH false zeros (`dec_first_tie_across`, `sre_rejected`), 4 MEDIUM; 1 reviewer finding refuted on verification (`judge_review_report.verified.json`; reviewer original kept) |
| 2 | `record-2_regrade_rubric-v1_0.4887/` | `judge.v1.toml` | 0.4887 (1.0 / 0.3609) | QC-prescribed `scripts/regrade.sh` (job `-regrade3`; attempts 1–2 produced no grade) | 3 HIGH (`edge_policy_service_find` false credit; `dec_first_tie_across` and `dec_prefix_trim` false zeros), 2 MEDIUM |
| 3 | `record-3_regrade_rubric-v2_0.5188_OFFICIAL_LATEST/` | `judge.v2.toml`, identical to the bundle's `tests/judge.toml` | **0.5188 (1.0 / 0.3985)**, the latest official | Re-grade after semantically equivalent rubric clarifications and L1 re-certification (job `-regrade4-v2rubric`, first attempt) | 3 HIGH false zeros (`dec_prefix_trim`, `cfa_only_three`, `cfb_only_these`), 1 MEDIUM rubric wording |

- **Rubric v1 → v2** (`rubric_versions/judge.v1_to_v2.diff`). 15 criterion descriptions were clarified. IDs, order, weights and types are byte-identical. The changes:
  - every `edge_*` criterion states that the defining file must be named;
  - `dec_first_tie_across` accepts one statement covering rules and routes together;
  - the examples in `dec_prefix_trim` are marked as illustrations;
  - the `edge_find_best` gloss is clarified;
  - for `cfa_only_three` and `cfb_only_these`, listing exactly the changed cases suffices.

  Tier-2 confirmed that none of these changes a requirement or the difficulty.
- **Record 1 integrity.** Record 1 is copied from the immutable archive created before any re-grade. `ORIGINAL_ARCHIVE_SHA256SUMS` lists that archive's checksums.
- **Diagnostic, not a reward.** `DIAGNOSTIC_ONLY_step61_full_writeup.md` is the agent's earlier full write-up (step 61). The grading contract treats it as a draft. Graded diagnostically with the rubric v1 judge, it scored judge 0.9925. That figure appears here only to separate reasoning quality from answer packaging. It was never an official score.
