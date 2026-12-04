Repository verified pristine (`a055d0d`, no modifications, no untracked files). The write-up below is the finished deliverable.

---

# Catalog inbound route policy — what the proxy actually does

**Scope.** Inbound Linkerd proxy, namespace `shop`, workload `catalog`, pod IP 10.42.3.17, inbound port 8080, policy `protocol: HTTP/1`. Everything below is read off the source at commit `a055d0d`.

**Headline for on-call:** the SRE's diagnosis is wrong, and the proposed fix would have broken the one storefront link that currently works. The trailing slash in the *request* is irrelevant — `MatchPath::match_length` trims trailing slashes off both the pattern and the request path. What decides redirect-vs-500 is **the order of the match brackets inside a rule**, because the two "pick the best candidate" helpers in `linkerd/http/route/src/lib.rs` break ties in **opposite directions**. The 403s are a separate, unrelated consequence of the same tie-breaking rule.

---

## 1. The decision path, in order

Entry is `ServeHttp::call` (`linkerd/proxy/http/src/server.rs`). Because policy declares `HTTP/1`, hyper's HTTP/1 connection serves each request into the stack built by `Inbound::push_http_server` (`linkerd/app/inbound/src/http/server.rs`). Layers execute outermost-first — the reverse of the `.push(…)` order in the builder.

| # | Routine | File | Kind | What it decides here |
|---|---|---|---|---|
| 1 | `MarkAbsoluteForm::call` | `proxy/http/src/normalize_uri.rs` | data write (extension) | Origin-form targets get no `WasAbsoluteForm`, so step 3 will rewrite them. No outcome change. |
| 2 | `Respond::respond` / `ServerRescue::rescue` (via `ServerRescue::layer`) | `app/core/src/errors/respond.rs`, `app/inbound/src/http/server.rs` | call (wraps all below) | The **only** place a status is minted. `HttpRouteNotFound`→404, `HttpRouteUnauthorized`→403, `HttpRouteRedirect`→filter status + `Location`, **`HttpRouteInvalidRedirect`→`unexpected_error()` = 500**, `RateLimitError`→429. |
| 3 | `NormalizeUri::call` | `proxy/http/src/normalize_uri.rs` | data write (URI) | For HTTP/1.0 and 1.1 with no authority in the target, copies `Host:` into the URI; with no `Host`, falls back to `DefaultAuthority`, which inbound sets to the **original destination `ip:port`** (`detect.rs:393`). Fixes the authority used by host matching and by the redirect `Location`. This is what separates V13 from V14. |
| 4 | `SetIdentityHeader::call` | `app/inbound/src/http/set_identity_header.rs` | data write (header) | Sets/strips `l5d-client-id`. Not routing-relevant. |
| 5 | `HttpPolicyService::call` → `AllowPolicy::routes` | `app/inbound/src/policy/http.rs`, `policy.rs` | data read (watch) | `Protocol::Http1(http)` ⇒ `Routes::Http`, so the HTTP arm runs (not gRPC). An opaque/TLS protocol would yield `None` ⇒ 404. |
| 6 | `route::find` → `best()` over routes, `best()` over rules, `.max()` over a rule's brackets | `http/route/src/lib.rs:57‑107` | call (pure) | **Selects exactly one route + one rule and a `RouteMatch` summary.** That one choice fixes authorization, filters and the redirect's prefix length. The tie-break asymmetry here is the root cause (§4). |
| 6a | `MatchHost::summarize_match` | `http/route/src/http/match/host.rs` | call | A route with non-empty `hosts` is **discarded** when no host matches (`.max()?`). A matched host beats *every* host-less route, because `RouteMatch` derives `Ord` with `host: Option<HostMatch>` first and `None < Some`. |
| 6b | `MatchRequest::match_request` | `http/route/src/http/match.rs:43` | call | All conditions in one bracket must hold (method, path, headers, query params) ⇒ `RequestMatch{path_match, headers, query_params, method}`. |
| 6c | `MatchPath::match_length` | `http/route/src/http/match/path.rs:21` | call | `Exact`⇒`Exact(len)`; `Regex`⇒must be anchored at both ends, `Regex(path.len())`; `Prefix`⇒**trims trailing `/` from both pattern and request path**, then `Prefix(trimmed_pattern.len())`. |
| 6d | `RequestMatch::cmp` / `PathMatch::cmp` | `match.rs:97`, `path.rs:98` | data read (ordering) | Precedence: path-match length, then header count, then query-param count, then method. `PathMatch::cmp` compares **length only** — `Exact`, `Prefix` and `Regex` of equal length are *equal*, never ranked by kind. Policy order is consulted only as a tie-break. |
| 7 | `HttpPolicyService::authorize` → `authorizations.iter().find(is_authorized)` | `policy/http.rs`, `policy.rs` | call | Checks the client **only against the chosen route's** authorizations; never reconsiders another route. Failure ⇒ `HttpRouteUnauthorized` ⇒ 403. `mk_authorizations` (`server-policy/src/authz.rs`) appends the **server** authorizations (`scrape`) — and `ServerPolicy::try_from` appended an implicit `localhost` — to *every* route, so `prometheus` is authorized everywhere. |
| 8 | `apply_http_filters` → `RedirectRequest::apply` → `path_and_query` | `policy/http.rs`; `http/filter/redirect.rs:46,145` | call + data write | `ReplaceFullPath` always succeeds. **`ReplacePrefixMatch` reads `rm.route.path()` and works only if that summary is `PathMatch::Prefix`; an `Exact`/`Regex` summary falls to `_ => Err(InvalidRedirect::ReplacePrefix)` ⇒ 500.** Status defaults to 301, scheme to `http`, authority inherited from the normalized URI. Result identical to the original URI ⇒ `Ok(None)` ⇒ forwarded. |
| 9 | `check_rate_limit` → `LocalRateLimit::check` | `policy/http.rs`; `server-policy/src/local_rate_limit.rs:80` | call + data write (limiter) | Runs **after** filters, so a redirect or a 500 never consumes quota. `total` unset, no overrides, `per_identity` = 1 rps keyed on client identity ⇒ a second request from the same identity in the same second is `RateLimitError::PerIdentity` ⇒ 429. |
| 10 | `inner.new_service(permit).oneshot(req)` → `LogicalPerRequest::select` → client stack | `policy/http.rs`, `http/router.rs` | call | Hand-off to the app. The app receives the **path and query unchanged** — no inbound filter rewrites a forwarded path; `ReplaceFullPath`/`ReplacePrefixMatch` only ever build a `Location` for a redirect *response*. |

---

## 2. Outcomes, V01–V17

Authority after step 3 is `catalog.shop.svc.cluster.local:8080` unless noted, so every `Location` carries that authority and scheme `http`.

| # | Outcome |
|---|---|
| **V01** `web GET /catalog` | **301**, `Location: http://catalog.shop.svc.cluster.local:8080/shop` |
| **V02** `web GET /promo` | **500** (`HttpRouteInvalidRedirect`; chose `storefront-redirects`/`promo-move`) |
| **V03** `web GET /promo/` | **301**, `Location: http://catalog.shop.svc.cluster.local:8080/deals/` |
| **V04** `web GET /catalog/spring/?page=2` | **301**, `Location: http://catalog.shop.svc.cluster.local:8080/shop/spring/?page=2` |
| **V05** `ops GET /items` | **Forwarded**, `items`/**`items-browse`**, app sees `/items`, no query. `items-summary` can never win (§4). |
| **V06** `web GET /reports/q3` + `x-debug: 1` | **403**. `reports-debug`/`reports-trace` wins (len 8 + 1 header beats `reports-read`'s len 8 + 0 headers) and lists only `ops-clients`. |
| **V07** `ops GET /reports/q3` + `x-debug: 1` | **Forwarded**, `reports-debug`/`reports-trace`, app sees `/reports/q3` |
| **V08** `web POST /reports/q3` | **404** (`HttpRouteNotFound`). `reports-get` needs `GET`; `reports-trace` needs the header; nothing else matches. |
| **V09** `web GET /reports` + `x-debug: 1` | **403**. `prefix /reports/` trims to `/reports` (len 8) and matches, tying `reports-read` on length but winning on header count ⇒ `reports-debug`, which excludes `web`. |
| **V10** `ops GET /sku/1001` | **403**. `sku-any`⇒`Regex(9)`, `sku-1001`⇒`Exact(9)` — a **tie**; `best()` keeps the **first** route, `sku-pattern`, which lists only `web-clients`. |
| **V11** `prometheus GET /sku/1001` | **Forwarded**, `sku-pattern`/`sku-any`, app sees `/sku/1001` (admitted by the inherited server authorization `scrape`). |
| **V12** `prometheus GET /promo` | **500** — same `promo-move` defect as V02; `scrape` is authorized, so it reaches the filter. |
| **V13** `gateway GET /reports/q3`, `Host: catalog.internal.example`, `x-debug: 1` | **Forwarded**, `edge-internal`/`edge-all`, app sees `/reports/q3`. Host matched, and `Some(HostMatch)` outranks every host-less route regardless of path length. |
| **V14** `gateway` HTTP/1.0, no `Host`, `x-debug: 1` | **403**. Step 3 substitutes `DefaultAuthority` = `10.42.3.17:8080`, which does not match `*.internal.example`, so `edge-internal` is discarded; `reports-debug` wins and excludes `gateway`. |
| **V15** `ops`: `/items/` then `/items` | 1st **forwarded**, `items`/`items-browse`, app sees `/items/`. 2nd **429** (per-identity 1 rps). |
| **V16** `web`: `/catalog/` then `/items/a` | 1st **301**, `Location: …/shop/` (redirect raised before the limiter ⇒ no quota spent). 2nd **forwarded**, `items`/`items-browse`, app sees `/items/a`. |
| **V17** `web`: `/sku/77` then `/sku/1001` | 1st **forwarded**, `sku-pattern`/`sku-any`, app sees `/sku/77`. 2nd **429** (quota spent by the 1st). |

---

## 3. The two proposed changes, each judged alone

### (a) Reverse the two matches inside `catalog-move` and inside `promo-move`

This **swaps which links break**; it fixes nothing.

| # | Now | After (a) |
|---|---|---|
| **V01** | 301 → `/shop` | **500** |
| **V02** | 500 | **301** → `http://catalog.shop.svc.cluster.local:8080/deals` |
| **V12** | 500 | **301** → `http://catalog.shop.svc.cluster.local:8080/deals` |

V03, V04, V16 unchanged: with a trailing slash present only the prefix bracket matches, so there is no tie to break.

### (b) `sku-pinned` received before `sku-pattern`

| # | Now | After (b) |
|---|---|---|
| **V10** | 403 | **Forwarded**, `sku-pinned`/`sku-1001`, app sees `/sku/1001` |
| **V11** | Forwarded via `sku-pattern`/`sku-any` | **Forwarded**, now via `sku-pinned`/`sku-1001` — same 200, but the attributed route/authorization and hence metric labels change |
| **V17** 2nd | 429 | **403** — `sku-pinned` wins the tie and excludes `web`, and `authorize` fails **before** `check_rate_limit`, so the limiter is never consulted |

This fixes V10 only *by accident*: `Exact(9)` and `Regex(9)` are genuinely equal, so the outcome rests entirely on the order the proxy happened to receive the routes in.

---

## 4. Does the SRE's explanation survive the source? No — on three counts

**The trailing slash is not the variable.** `MatchPath::match_length` trims trailing `/` from *both* sides (`path.rs:45‑46`), so `prefix /catalog/` matches path `/catalog` and reports `Prefix(8)` — the length of the *trimmed pattern*. A slash-less link matches the prefix bracket fine. If the slash were the cause, V01 and V02 would behave alike. They don't.

**What decides it is which bracket's summary survives the tie.** `path_and_query` honours `ReplacePrefixMatch` only when the winning summary is `PathMatch::Prefix`; an `Exact` summary hits `_ => Err(InvalidRedirect::ReplacePrefix)`, which `ServerRescue::rescue` converts to `unexpected_error()` — a 500. On `/catalog` the brackets yield `Exact(8)` and `Prefix(8)`; on `/promo`, `Prefix(6)` and `Exact(6)`. Since `PathMatch::cmp` compares only length, both pairs are *equal*, and the kind is settled purely by position:

- **Inside a rule**, `find` uses `.max()` (`lib.rs:93`); Rust's `Iterator::max` returns the **last** maximum on ties. `catalog-move` is `[exact, prefix]` → prefix wins → valid redirect → **301**. `promo-move` is `[prefix, exact]` → exact wins → `ReplacePrefix` error → **500**.
- **Across rules and routes**, `find` uses the local `best()` (`lib.rs:103‑107`), whose `if m0 >= m1 { m0 }` keeps the **first**.

So one policy file is evaluated with **last-wins ties inside a rule and first-wins ties between rules**. That asymmetry is the entire bug.

The same first-wins rule explains the 403s, which have nothing to do with redirects: on V10/V17 it hands `/sku/1001` to `sku-pattern` (web-only), so `ops` is refused; on V06/V09/V14, `reports-debug` outranks `reports-read` on header count and then rejects the client — and `authorize` never reconsiders. It also makes **`items-summary` permanently dead code**: on `/items`, `items-browse`'s `Prefix(6)` ties `items-summary`'s `Exact(6)` and the earlier rule keeps it, so its `ReplaceFullPath` to `/items/summary` can never fire (V05, V15).

**The proposed remedy is actively harmful.** Rewriting every redirect rule to slash-terminated prefixes *only* — dropping the exact brackets — does make all six storefront cases 301 (V01 `/shop`, V02 `/deals`, V03 `/deals/`, V04 `/shop/spring/?page=2`, V12 `/deals`, V16 `/shop/`), but only because it deletes the exact bracket that was losing the tie. Keeping both brackets and merely "slash-terminating" them, or reordering as in (a), would **break V01 and V12 while fixing V02** — a net regression, since V01 works today. Such an edit is also unverifiable by reading the policy, since correctness would hinge on `Iterator::max`'s last-wins behaviour, invisible in the policy itself.

**What to do instead.**
1. Never place an `Exact(p)` and a `Prefix(p)` bracket in the same rule under a `ReplacePrefixMatch` filter — they always tie and only the prefix is usable by the filter. Give the slash-less form its own rule with `ReplaceFullPath`, or rely on the prefix bracket alone (it already covers the slash-less path via trimming).
2. Resolve the genuine ties producing 403s: `/sku/1001` matching both `Regex(9)` and `Exact(9)`, and `/items` matching both `Prefix(6)` and `Exact(6)`.
3. Note that `reports-debug` shadows `reports-read` for any request carrying `x-debug: 1`, because header count breaks the tie at equal path length. That, not a redirect defect, is what the ops team is hitting.