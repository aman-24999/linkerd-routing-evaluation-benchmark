# Catalog inbound route policy: findings for V01–V17

**Pipeline findings (inbound HTTP server to outcome)**

1. `set_authority` (`linkerd/http/override-authority/src/lib.rs`), called from `NormalizeUri::call` (`linkerd/proxy/http/src/normalize_uri.rs`), is a data write: origin-form HTTP/1.x requests receive an absolute URI with scheme `http` and the authority from the `Host` header; lacking `Host`, the authority is the server default authority, the original destination address `10.42.3.17:8080` (`impl Param<DefaultAuthority> for Http`, `linkerd/app/inbound/src/detect.rs`). Host matching and the redirect `Location` both use this URI.
2. `HttpPolicyService::call` → `HttpPolicyService::authorize` (`linkerd/app/inbound/src/policy/http.rs`), a call, does route selection, then authorization, then filters, and only last the rate limit (`check_rate_limit`); a failing step returns before later steps run.
3. `find` and `best` (`linkerd/http/route/src/lib.rs`), a call: `find` scores each route as `RouteMatch { host, route }`, whose derived ordering compares host match before request match. Routes listing hosts are skipped unless a host matches; a matching host gives `Some(..)`, outranking every hostless route (`None`) regardless of paths. Within a rule, `Iterator::max` picks the best match and returns the **last** of equal maxima; across a route's rules and across routes, `best` keeps the **first** of equal candidates (`m0 >= m1`).
4. `MatchHost::summarize_match` (`linkerd/http/route/src/http/match/host.rs`), a data read of the URI authority: `*.internal.example` suffix-matches `catalog.internal.example`; the address `10.42.3.17` matches nothing.
5. `MatchRequest::match_request` and `impl Ord for RequestMatch` (`linkerd/http/route/src/http/match.rs`), a call: a match applies only when method, path, headers and query parameters all match; ranking is by path match, then header-match count, then query parameters, then method, so on an equal path a header match beats a method match.
6. `MatchPath::match_length` and `impl Ord for PathMatch` (`linkerd/http/route/src/http/match/path.rs`), a call: path matches compare **by length alone**, regardless of kind. Exact scores the path length; regex must cover the full path and scores the path length; prefix trims trailing `/` from prefix and path, must end on a segment boundary, and scores the trimmed prefix length. Hence `/catalog/` scores 8 and ties `exact /catalog`; `/promo/` ties `exact /promo` at 6; `/items/` ties `exact /items` at 6; `/reports/` ties `/reports` at 8; `regex /sku/[0-9]+` ties `exact /sku/1001` at 9.
7. `is_authorized` (`linkerd/app/inbound/src/policy.rs`), a data read of the **selected** route's authorizations only — listings on other routes do not help. The list is the route's own authorizations then the server's (`mk_authorizations` in `linkerd/proxy/server-policy/src/authz.rs`, called from `try_route` in `linkerd/proxy/server-policy/src/http.rs`); the server's list is `scrape` plus an implicit localhost entry (`impl TryFrom<api::Server> for ServerPolicy` in `linkerd/proxy/server-policy/src/lib.rs`). Prometheus is thus admitted on every route, `web-clients`/`ops-clients` only where listed. No match → `HttpRouteNotFound`; not authorized → `HttpRouteUnauthorized`; both precede any filter.
8. `apply_http_filters` (`linkerd/app/inbound/src/policy/http.rs`) → `RedirectRequest::apply` / `path_and_query` (`linkerd/http/route/src/http/filter/redirect.rs`), a call plus a data read of the winning `RouteMatch`: "replace the matched prefix" works only if the winner is a prefix match — it drops that many characters of the original path, adds `/` if the remainder lacks a leading one, and keeps the query; an exact or regex winner fails with `InvalidRedirect::ReplacePrefix`. Status defaults to 301; scheme and authority come from the normalized URI. A redirect returns before `check_rate_limit` and consumes none of the client's rate-limit allowance.
9. `HttpPolicyService::check_rate_limit` (`linkerd/app/inbound/src/policy/http.rs`) → `LocalRateLimit::check` (`linkerd/proxy/server-policy/src/local_rate_limit.rs`), a call: only requests about to be forwarded count against 1 request per second per identity.
10. `ServerRescue::rescue` (`linkerd/app/inbound/src/http/server.rs`) with `SyntheticHttpResponse` (`linkerd/app/core/src/errors/respond.rs`), a call: route not found → 404, unauthorized → 403, invalid redirect → 500 (`unexpected_error`), redirect → its status plus `Location`, rate limited → 429.

**Case findings (host `catalog.shop.svc.cluster.local:8080` unless noted)**

11. V01: **301**, `Location: http://catalog.shop.svc.cluster.local:8080/shop` — in `catalog-move` exact 8 ties prefix `/catalog/` 8, `max` keeps the later prefix match, and stripping 8 characters leaves "".
12. V02: **500** — prefix `/promo/` 6 ties exact `/promo` 6, the later exact match wins, so prefix replacement is invalid.
13. V03: **301**, `Location: http://catalog.shop.svc.cluster.local:8080/deals/` — only the prefix matches (length 6); the remainder `/` is appended.
14. V04: **301**, `Location: http://catalog.shop.svc.cluster.local:8080/shop/spring/?page=2` — prefix 8; remainder `/spring/` and the query survive.
15. V05: **forwarded** via `items` / `items-browse`, application gets `/items` — prefix `/items/` 6 ties exact `/items` 6 across rules, the first rule wins, no redirect.
16. V06: **403** — `reports-debug` (one header match) beats `reports-read` (method) at equal path length 8; web is not authorized on it.
17. V07: **forwarded** via `reports-debug` / `reports-trace`, application gets `/reports/q3` — same selection; ops is authorized.
18. V08: **404** — `reports-get` needs GET, `reports-trace` needs the header, nothing else matches.
19. V09: **403** — `/reports/` trims to `/reports`, matching `/reports` with the header, so `reports-debug` wins again.
20. V10: **403** — regex 9 ties exact 9, `sku-pattern` came first, and its authorizations exclude ops.
21. V11: **forwarded** via `sku-pattern` / `sku-any`, application gets `/sku/1001` — same selection; Prometheus admitted by the server's `scrape` authorization.
22. V12: **500** — Prometheus is authorized on `storefront-redirects` through `scrape`, then hits V02's invalid prefix redirect.
23. V13: **forwarded** via `edge-internal` / `edge-all`, application gets `/reports/q3` — the host suffix match outranks all hostless routes; the gateway is authorized.
24. V14: **403** — no Host, so the authority is `10.42.3.17:8080` and `edge-internal` does not apply; `reports-debug` wins and does not authorize the gateway.
25. V15: 1st **forwarded** via `items` / `items-browse` (`/items/`), 2nd **429** — both go through `items-browse`; the second exceeds 1 request per second for ops.
26. V16: 1st **301**, `Location: http://catalog.shop.svc.cluster.local:8080/shop/`, 2nd **forwarded** via `items` / `items-browse` (`/items/a`) — the redirect returns before the rate check, leaving the allowance unused.
27. V17: 1st **forwarded** via `sku-pattern` / `sku-any` (`/sku/77`), 2nd **429** — the second also selects `sku-pattern`, where web is authorized, and exceeds the per-identity limit.

**Counterfactual findings**

28. (a) Reversed matches change only V01, V02 and V12: V01 → **500** (exact now last); V02 → **301** to `http://catalog.shop.svc.cluster.local:8080/deals`; V12 → **301** to that same `Location`. V03, V04 and V16 redirect as before, since only one prefix match applies to them.
29. (b) Putting `sku-pinned` first changes only V10, V11 and V17's second request: V10 → **forwarded** via `sku-pinned` / `sku-1001`; V11 → still forwarded, now via `sku-pinned` / `sku-1001` (admitted by `scrape`); V17 2nd → **403**, because web is not authorized on `sku-pinned` and authorization fails before the rate limit is checked.

**SRE finding**

30. The theory fails. V01 (`/catalog`, no trailing slash) redirects and V02 (`/promo`) fails; each rule has an exact and a prefix match tied on length, differing only in order, and within a rule the later equal match wins. When exact wins, `path_and_query` (`linkerd/http/route/src/http/filter/redirect.rs`) refuses prefix replacement (`InvalidRedirect::ReplacePrefix`) and `ServerRescue` returns 500. The proposed rewrite changes nothing: both prefixes (`/catalog/`, `/promo/`) already end in a slash, and the trailing slash is trimmed before length comparison. Which match wins inside the rule is what decides.
