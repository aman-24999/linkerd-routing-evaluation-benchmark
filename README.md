# Teresa Linkerd Benchmark: Route Precedence & Policy Resolution

![Task Family](https://img.shields.io/badge/Task_Family-dependency__search-blue)
![Target Repo](https://img.shields.io/badge/Target-linkerd2--proxy%20(Rust)-orange)
![Harbor](https://img.shields.io/badge/Harbor-0.24.0-informational)
![Official Reward](https://img.shields.io/badge/Official_Reward-0.5188-yellow)
![L1 Status](https://img.shields.io/badge/L1_QC-READY__FOR__HARNESS-brightgreen)
![L2 Status](https://img.shields.io/badge/L2_QC-BACK__TO__L1%20%7C%20NEEDS__FIX-red)

An AI benchmark engineering and evaluation case study evaluating repository-level static code reasoning and execution-free output prediction on **`linkerd/linkerd2-proxy`** (Rust).

> **Case Study Scope & Honest Status:** This repository preserves the certified Teresa Stage 2 task bundle (`6eb36f9e-3a22-4674-8a7b-f0e991bb82cc`), executed Rust ground-truth probes, official `anthropic/claude-opus-5` trajectory (`run-01`), three-stage grading history (latest official reward **`0.5188`**), and L1/L2 quality-control evidence. L1 passed (`READY_FOR_HARNESS`), while L2 remains **`BACK_TO_L1` (`NEEDS_FIX`)** due to R11 judge-rubric false-zero defects—it is explicitly documented here as an authentic benchmark engineering artifact, not claimed as production-certified.

---

## Table of Contents

- [Project Overview & Benchmark Objectives](#project-overview--benchmark-objectives)
- [Linkerd Architecture & Technical Problem Statement](#linkerd-architecture--technical-problem-statement)
- [HTTP Route Precedence, Dependency Tracing & Policy Resolution](#http-route-precedence-dependency-tracing--policy-resolution)
- [Repository Selection & Ground-Truth Verification](#repository-selection--ground-truth-verification)
- [Task Design & Evaluation Architecture](#task-design--evaluation-architecture)
- [Deterministic & Semantic Grading Methodology](#deterministic--semantic-grading-methodology)
- [Agent Trajectory Analysis & Reward Progression](#agent-trajectory-analysis--reward-progression)
- [Judge Reliability Investigation & Engineering Challenges](#judge-reliability-investigation--engineering-challenges)
- [Repository Structure](#repository-structure)
- [Reproduction Instructions](#reproduction-instructions)
- [Upstream Attribution & AI Disclosure](#upstream-attribution--ai-disclosure)

---

## Project Overview & Benchmark Objectives

Modern coding agents often succeed on toy tasks by running tests or relying on pretraining priors (e.g., Kubernetes Gateway API defaults). The **Teresa** benchmark (`dependency_search` + output prediction) tests whether an agent can perform deep, read-only static reasoning across a real production codebase:

- **Instance ID:** `6eb36f9e-3a22-4674-8a7b-f0e991bb82cc`
- **Target Repository:** `linkerd/linkerd2-proxy` at commit `69fc5fdf8aa92cbb991989070318da10842cda1e` (pre-fix base of PR `#4604`, squash-merged `60dca355ff5252f8389c3345592f1dae33acb5bc`)
- **Objective:** Given a fixed inbound HTTP server policy (7 routes, mutual-TLS authorizations, redirect filters, and a per-identity 1 RPS rate limit), trace the proxy's Rust call graph from inbound HTTP reception to final response and predict exact outcomes for **17 request scenarios (`V01`–`V17`)**, **2 policy-reordering counterfactuals**, and a **decoy SRE hypothesis**—without modifying files or executing code.

---

## Linkerd Architecture & Technical Problem Statement

In `linkerd2-proxy` at base commit `69fc5fdf`, an on-call ticket reports storefront links failing with `500` instead of `301` redirects and `ops` clients receiving `403` on pages they appear listed for. The decoy SRE hypothesis blames missing trailing slashes on redirect rules.

In reality, the failures arise from interacting Rust precedence, normalization, and error-mapping semantics:

```mermaid
flowchart TD
    A["Inbound HTTP/1 Request (port 8080)"] --> B["NormalizeUri / DefaultAuthority (detect.rs)"]
    B --> C["HttpPolicyService::find (policy/http.rs)"]
    C --> D["RouteMatch Ordering: Host match before hostless routes"]
    D --> E["PathMatch Ordering: Match length only (exact = prefix = regex)"]
    E --> F["Tie-breaking: Iterator::max keeps LAST match in rule; best keeps FIRST rule/route"]
    F --> G["mk_authorizations: Selected route auths + server auths"]
    G --> H{"Authorized?"}
    H -- No --> I["403 Forbidden (ServerRescue)"]
    H -- Yes --> J["Apply Route Filters (redirect)"]
    J --> K{"replace_prefix on non-prefix match?"}
    K -- Yes --> L["500 Internal Server Error (redirect.rs path_and_query)"]
    K -- No --> M["301 Redirect or Per-Identity Rate Limit (429 / Forward)"]
```

---

## HTTP Route Precedence, Dependency Tracing & Policy Resolution

Key non-obvious behaviors in `linkerd/http/route` (`lib.rs`, `http/match.rs`, `http/match/path.rs`) and `linkerd/app/inbound/src/policy/http.rs` that defeat Gateway API priors:

1. **Length-Only `PathMatch` Ordering:** `PathMatch` compares `match_length()` across `exact`, `prefix`, and `regex` without prioritizing `exact` over `prefix`. Trailing slashes on prefixes are trimmed before computing length.
2. **Header Count Before Method:** `RequestMatch` ordering compares header match count before HTTP method.
3. **Asymmetric Tie-Breaking:** Inside a single rule, `Iterator::max` keeps the **last** equal match; across rules and routes, `best` keeps the **first** equal rule or route.
4. **Host Precedence:** Derived `RouteMatch` ordering places a route with a host match (`*.internal.example`) ahead of hostless routes regardless of list order.
5. **Authorization & Filter Ordering:** Authorization evaluates only the winning route's list extended by `server` authorizations (`scrape`), and runs **before** filters; filters run **before** the per-identity rate limit.
6. **500 on Redirect Filter:** `redirect.rs` (`path_and_query`) fails with `500` via `ServerRescue` whenever a `replace_prefix` redirect is triggered by a non-prefix match (e.g., an `exact` match), refuting the SRE's trailing-slash theory.

---

## Repository Selection & Ground-Truth Verification

To guarantee zero ambiguity in the benchmark ground truth, all 20 scenarios (`V01`–`V17` including two-request sequences) were compiled and executed against the real `linkerd2-proxy` inbound HTTP server stack on Rust `1.90.0`:

- [`ground_truth_evidence/gt_e2e.rs`](ground_truth_evidence/gt_e2e.rs): Executes real HTTP/1.x requests through `HttpPolicyService` with control-plane policy conversion.
- [`ground_truth_evidence/gt_e2e_base.txt`](ground_truth_evidence/gt_e2e_base.txt): Recorded outputs for all 20 outcomes, matching [`6eb36f9e-3a22-4674-8a7b-f0e991bb82cc/solution/answer.md`](6eb36f9e-3a22-4674-8a7b-f0e991bb82cc/solution/answer.md) 100%.
- [`ground_truth_evidence/FEASIBILITY.md`](ground_truth_evidence/FEASIBILITY.md): Documents base vs. fix PR `#4604` divergence and ground-truth verification.

---

## Task Design & Evaluation Architecture

The task runs inside **Harbor 0.24.0** using **OpenHands 0.62.0** (`anthropic/claude-opus-5`) in a sanitized container (`environment/Dockerfile` + `sanitize.py` removing comments, tests, benches, fuzzers, docs, CI, and git history) and evaluates in a **separate** verifier container (`RewardKit 0.2.3`) so judge credentials never enter the agent sandbox:

```mermaid
flowchart LR
    A["Sanitized linkerd2-proxy Image (No tests/comments/git)"] --> B["OpenHands 0.62.0 Agent (Read-only task)"]
    B --> C["Artifacts: trajectory.json, answer.md, agent.patch"]
    C --> D["Separate Verifier Container (RewardKit 0.2.3)"]
    D --> E["Deterministic Channel (0.20): test_output.py"]
    D --> F["Semantic Channel (0.80): judge.toml (Rubric v2)"]
    E & F --> G["Final Reward: 0.2*test_output + 0.8*judge"]
```

---

## Deterministic & Semantic Grading Methodology

Defined in [`6eb36f9e-3a22-4674-8a7b-f0e991bb82cc/tests/reward.toml`](6eb36f9e-3a22-4674-8a7b-f0e991bb82cc/tests/reward.toml):

$$\text{Reward} = 0.20 \times \text{test\_output} + 0.80 \times \text{judge}$$

- **Deterministic Channel (`test_output`, weight `0.20`):** [`test_output.py`](6eb36f9e-3a22-4674-8a7b-f0e991bb82cc/tests/test_output.py) validates clean read-only compliance (empty `agent.patch`), output structure, and deterministic checks.
- **Semantic Channel (`judge`, weight `0.80`):** [`judge.toml`](6eb36f9e-3a22-4674-8a7b-f0e991bb82cc/tests/judge.toml) evaluates fine-grained Rust call-graph citations, `V01`–`V17` predictions, counterfactuals, and negative-penalty criteria.

---

## Agent Trajectory Analysis & Reward Progression

The OpenHands `claude-opus-5` agent ran **once** (`run-01`, Harbor trial `6eb36f9e-3a22-4674-8a7b-f0e991bb__r6bScLV`; `100` fresh input tokens, `2,984,024` cache read tokens, `195,382` output tokens). The **same trajectory** was graded three times as rubric clarifications were investigated:

| Record | Rubric | Reward | `test_output` | `judge` | Status |
| :--- | :--- | :---: | :---: | :---: | :--- |
| **1** | `v1` | `0.4586` | `1.0` | `0.3233` | Historical: original grading at inference |
| **2** | `v1` | `0.4887` | `1.0` | `0.3609` | Historical: QC-prescribed re-grade after R11 judge errors |
| **3** | `v2` (clarified) | **`0.5188`** | `1.0` | `0.3985` | **Latest official** (`run-01/verifier/reward.json`) |

- **Pass@1 (0.7 threshold):** `0.0` (the agent's final submitted answer omitted detailed reasoning present in an earlier draft step 61; see [`grading_history/DIAGNOSTIC_ONLY_step61_full_writeup.md`](grading_history/DIAGNOSTIC_ONLY_step61_full_writeup.md), which is preserved strictly as a diagnostic artifact and **not** an official reward).

---

## Judge Reliability Investigation & Engineering Challenges

Quality Control (`teresa_qc_skill_v2`) surfaced a critical benchmark engineering insight:

- **L1 Certification:** `READY_FOR_HARNESS` (`19/19` ground-truth probe cases passed, `0` blocking issues).
- **L2 Verdict:** `BACK_TO_L1` / `NEEDS_FIX` due to **R11 judge errors**:
  - Even after clarifying 15 rubric descriptions in `judge.v1_to_v2.diff` (raising the official score from `0.4586` to `0.5188`), the R11 audit on Record 3 still flagged **3 HIGH false zeros** (`dec_prefix_trim`, `cfa_only_three`, `cfb_only_these`) and **1 MEDIUM** wording issue.
- **Takeaway:** Separating reasoning quality from answer packaging and auditing LLM-as-a-judge false zeros are essential before certifying rubric-heavy benchmarks.

---

## Repository Structure

```text
teresa-linkerd-benchmark/
├── README.md                                  # Benchmark engineering case study (this file)
├── LICENSE                                    # Apache-2.0 / attribution notice
├── .gitignore                                 # Python, Harbor, and OS exclusions
├── manifest.json                              # SHA256 file index and score summary
├── 6eb36f9e-3a22-4674-8a7b-f0e991bb82cc/      # Certified Teresa task bundle
│   ├── task.toml                              # Harbor task & verifier configuration
│   ├── instruction.md                         # Read-only engineering prompt (V01–V17)
│   ├── environment/                           # Dockerfile & repo sanitization script
│   ├── solution/                              # Oracle solve.sh & ground-truth answer.md
│   ├── tests/                                 # test.sh, test_output.py, judge.toml, reward.toml
│   └── trajectories/claude-opus-5/run-01/     # Official OpenHands trajectory & verifier logs
├── grading_history/                           # Records 1–3, rubric v1→v2 diff, diagnostic write-up
├── ground_truth_evidence/                     # Executed Rust probes (gt_e2e.rs) & det_check.sh
└── qc_evidence/                               # L1, L2, and R11 QC reports
```

---

## Reproduction Instructions

### 1. Offline Deterministic Check (No API Keys Required)

```bash
bash ground_truth_evidence/scripts/det_check.sh oracle
bash ground_truth_evidence/scripts/det_check.sh empty
bash ground_truth_evidence/scripts/det_check.sh edit
```

*(Note: `det_check.sh` expects the `teresa-lk-env` and `teresa-lk-tests` Docker images built from `6eb36f9e-3a22-4674-8a7b-f0e991bb82cc/environment/Dockerfile` and `tests/Dockerfile`.)*

### 2. Full Harbor Evaluation Run

Prerequisites: Harbor `0.24.0`, Docker, and live judge credentials (`JUDGE_MODEL`, `JUDGE_API_KEY`, `JUDGE_BASE_URL`):

```bash
harbor run -p 6eb36f9e-3a22-4674-8a7b-f0e991bb82cc -a <agent> -e docker
```

---

## Upstream Attribution & AI Disclosure

- **Upstream Repository:** [`linkerd/linkerd2-proxy`](https://github.com/linkerd/linkerd2-proxy) (Apache-2.0 License), pinned at commit `69fc5fdf8aa92cbb991989070318da10842cda1e`.
- **AI-Assisted Development Disclosure:** Benchmark task authoring, Rust ground-truth probe harnesses, rubric refinement, and portfolio documentation were developed with AI coding assistance and validated through Harbor/RewardKit runs and independent QC audits.
