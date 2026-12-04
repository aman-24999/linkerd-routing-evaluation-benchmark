# Feasibility — linkerd/linkerd2-proxy PR #4604 (dependency_search + output prediction)

Verdict: **ELIGIBLE, selected.** No task built. Fallbacks (sccache #2904, woodpecker #7471) not investigated: not needed.

## Eligibility (guide §24.1)
| Filter | Result |
|---|---|
| Language | Rust (lowest family+language band, §22.4) |
| Licence / activity | Apache-2.0; pushed 2026-11-27 |
| Size | 79,629 non-test Rust lines at base (20K–200K) |
| Post-cutoff fix | squash-merged 2026-08-28 (`60dca355`), base `69fc5fdf8aa92cbb991989070318da10842cda1e` |
| Non-test source files | 3 (`linkerd/http/route/src/{lib.rs,http/match.rs,http/match/path.rs}`): meets the floor, below the 4+ preference |
| Look-alikes | twin `find` (inbound `policy/http.rs`, outbound `logical/policy/router.rs`, `tls/logical/router.rs`), gRPC twin `RouteMatch` Ord, 3 `max`/`reduce` reductions, 4 matcher kinds |
| Exclusion lists | EXCLUDE_ALL.txt / teresa_repos.txt unavailable; guide §24.3 lists it as already checked (not present) |
| Toolchain / sanitize | sanitize.py handles `.rs` + `#[cfg(test)]`; hinting comments in `best()`/`find()` get stripped |

## Source-verified ground truth (executed, rust:1.90.0, `gt.rs` → `gt_output.txt`)
Base behaviour (fix behaviour in brackets):
- S1, one rule `[Exact /api, Prefix /api/]`, `GET /api` + ReplacePrefixMatch `/v2` → Prefix(4) wins (`Iterator::max` keeps the LAST tie) → 301 `http://svc.ns:8080/v2` [Exact → `Err(ReplacePrefix)` → 500].
- S1b, the same rule with the matches reversed → Exact(4) → 500 [500]. **The match order inside a rule flips 301↔500.**
- S2, separate rules, prefix first → PREFIX (`best` keeps the FIRST tie) [EXACT].
- S3, `GET` method rule vs `x-canary` header rule → HEADER (headers outrank method) [METHOD].
- S4, hostless `Exact /orders/42 + GET` vs `*.example.com` catch-all → WILDCARD both (derived `RouteMatch` Ord compares host first).
- S5, Regex `/items/\d+` route before Exact `/items/7` → REGEX (length-only `PathMatch` Ord) [EXACT].
- S6, Prefix `/old/` + ReplacePrefixMatch `/new`, `/old/a?b=1` → 301 `/new/a?b=1` (trailing slash trimmed to length 4).

Outcome chain (source-read): `http-route::find`/`best` → `RequestMatch`/`PathMatch`/`HostMatch` Ord, `match_length`, `summarize_match` → inbound `policy/http.rs` (`HttpRouteNotFound`, per-route `authorizations` → `HttpRouteUnauthorized`, `apply_http_filters`) → `filter/redirect.rs::path_and_query` → inbound `http/server.rs` `ServerRescue` → `app/core/src/errors/respond.rs` (404 / 403 / 500 `unexpected_error` / redirect). Host input: `proxy/http/src/normalize_uri.rs` takes the authority from `Host` for HTTP/1.x; `inbound/src/detect.rs` sets the `DefaultAuthority`. That is about 10 files across 4 crates.

## Design (not built)
- Start surface: an inbound request at a meshed pod's proxy. Stop condition: the response the proxy synthesizes, or the route whose policy forwards the request.
- The ticket describes the team's inbound Server, the HTTPRoutes in the order the proxy receives them, per-route authorizations and one prefix-rewrite redirect. It gives symptoms only: an unexpected 403 on an "authorized" path, a 500 next to a 301 on the same route, a canary request landing elsewhere. It names no mechanism. Exactly one confident false theory: the colleague blames the authorization matching (decoy `is_authorized`), which gets its own penalty.
- Questions: (1) the edges request → selection → response, with file + symbol + edge type; (2) cases V1–V10, each predicting route, status and exact `Location`, built from S1–S6 plus a no-route 404, an HTTP/1 request without `Host`, and a 403 from the selected route's authorization; (3) which outcomes change if the matches inside a rule are reordered; (4) whether the colleague's theory survives.
- Rubric: one criterion per edge, one per predicted value. Penalties: spec-precedence answers (exact > prefix, method > header), the authz decoy, the outbound/gRPC twins.

## Difficulty mechanism
The model has to compose more than 6 ordering rules spread across 4 crates, with opposite tie directions (`best` keeps the first, `Iterator::max` keeps the last), a derived field order (host before path), length-only comparison across path kinds, the prefix trailing-slash trim, header count outranking method, redirect validity that depends on the winning match's kind, authorization on the selected route, and the error → status mapping. Gateway API precedence priors actively mislead. There is no error string to grep, and the misleading comments are stripped.
