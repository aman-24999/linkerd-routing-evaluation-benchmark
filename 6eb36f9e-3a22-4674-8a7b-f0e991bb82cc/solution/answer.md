# Catalog inbound route policy: what the proxy does with V01–V17

## 1. The path from the inbound HTTP server to the outcome

1. **`set_authority`** (`linkerd/http/override-authority/src/lib.rs`), called by **`NormalizeUri::call`** (`linkerd/proxy/http/src/normalize_uri.rs`). Data write. An HTTP/1.x origin-form request gets an absolute URI: scheme `http`, and the authority taken from the `Host` header. Without a `Host` header, the authority is the server's default authority, the original destination address `10.42.3.17:8080` (`impl Param<DefaultAuthority> for Http` in `linkerd/app/inbound/src/detect.rs`). Host matching and the redirect `Location` both read this URI.
2. **`HttpPolicyService::call`** → **`HttpPolicyService::authorize`** (`linkerd/app/inbound/src/policy/http.rs`). Call. These pick a route, check authorization, apply filters and only then check the rate limit (`check_rate_limit`). A failure at any step returns before the later steps run.
3. **`find`** and **`best`** (`linkerd/http/route/src/lib.rs`). Call. `find` scores each route as a `RouteMatch { host, route }`, whose derived ordering compares the host match first and the request match second. A route that lists hosts is skipped unless one host matches. A route with a matching host has `Some(..)`, which outranks every route without hosts (`None`), whatever their paths. Inside a rule, the best of its matches is taken with `Iterator::max`, which returns the **last** of equal maxima. Across the rules of a route, and across routes, `best` keeps the **first** of equal candidates (`m0 >= m1`).
4. **`MatchHost::summarize_match`** (`linkerd/http/route/src/http/match/host.rs`). Data read of the URI authority. `*.internal.example` matches `catalog.internal.example` as a suffix match, and the address `10.42.3.17` matches nothing.
5. **`MatchRequest::match_request`** and **`impl Ord for RequestMatch`** (`linkerd/http/route/src/http/match.rs`). Call. A match applies only if its method, path, headers and query parameters all match. Candidates are then ordered by the path match, then by the number of header matches, then query parameters, then the method. A header match therefore outranks a method match on an equal path.
6. **`MatchPath::match_length`** and **`impl Ord for PathMatch`** (`linkerd/http/route/src/http/match/path.rs`). Call. Path matches are compared **by length only**, whatever their kind:
   - An exact match scores the path length.
   - A regex match must cover the whole path and scores the path length.
   - A prefix match trims trailing `/` from both the prefix and the path, must end on a segment boundary, and scores the trimmed prefix length. So `/catalog/` scores 8 and ties `exact /catalog`, `/promo/` ties `exact /promo` at 6, `/items/` ties `exact /items` at 6, `/reports/` ties `/reports` at 8, and `regex /sku/[0-9]+` ties `exact /sku/1001` at 9.
7. **`is_authorized`** (`linkerd/app/inbound/src/policy.rs`). Data read of the **selected** route's authorizations only. A listing on any other route does not help. That list is the route's own authorizations followed by the server's (`mk_authorizations` in `linkerd/proxy/server-policy/src/authz.rs`, called from `try_route` in `linkerd/proxy/server-policy/src/http.rs`). The server's list is `scrape` plus an implicit localhost entry (`impl TryFrom<api::Server> for ServerPolicy` in `linkerd/proxy/server-policy/src/lib.rs`). So prometheus is admitted on every route, and `web-clients`/`ops-clients` only where they are listed. No match: `HttpRouteNotFound`. Not authorized: `HttpRouteUnauthorized`. Both come before any filter.
8. **`apply_http_filters`** (`linkerd/app/inbound/src/policy/http.rs`) → **`RedirectRequest::apply`** / **`path_and_query`** (`linkerd/http/route/src/http/filter/redirect.rs`). Call plus a data read of the winning `RouteMatch`.
   - "Replace the matched prefix" works only when the winning match is a prefix match. It drops that many characters of the original path, adds a `/` if the remainder does not start with one, and keeps the query.
   - If the winning match is exact or regex, it fails with `InvalidRedirect::ReplacePrefix`.
   - The status defaults to 301, and the scheme and authority come from the normalized URI.
   - A redirect returns before `check_rate_limit`, so it uses none of the client's rate-limit allowance.
9. **`HttpPolicyService::check_rate_limit`** (`linkerd/app/inbound/src/policy/http.rs`) → **`LocalRateLimit::check`** (`linkerd/proxy/server-policy/src/local_rate_limit.rs`). Call. Only requests that are about to be forwarded count against the 1 request per second per identity.
10. **`ServerRescue::rescue`** (`linkerd/app/inbound/src/http/server.rs`) with **`SyntheticHttpResponse`** (`linkerd/app/core/src/errors/respond.rs`). Call. Route not found → 404, unauthorized → 403, invalid redirect → 500 (`unexpected_error`), redirect → its status plus `Location`, rate limited → 429.

## 2. Outcomes (host `catalog.shop.svc.cluster.local:8080` unless noted)

| Case | Outcome | Why |
|---|---|---|
| V01 | **301**, `Location: http://catalog.shop.svc.cluster.local:8080/shop` | Exact 8 ties prefix `/catalog/` 8 inside `catalog-move`, and `max` keeps the later prefix match. Removing 8 characters leaves "" |
| V02 | **500** | Prefix `/promo/` 6 ties exact `/promo` 6, and the later exact match wins, so prefix replacement is invalid |
| V03 | **301**, `Location: http://catalog.shop.svc.cluster.local:8080/deals/` | Only the prefix matches (length 6). The remainder `/` is appended |
| V04 | **301**, `Location: http://catalog.shop.svc.cluster.local:8080/shop/spring/?page=2` | Prefix 8. The remainder `/spring/` and the query are kept |
| V05 | **forwarded** via `items` / `items-browse`; the application receives `/items` | Prefix `/items/` 6 ties exact `/items` 6 across rules, and the first rule wins, so no redirect |
| V06 | **403** | `reports-debug` (one header match) beats `reports-read` (method) on equal path length 8. Web is not authorized there |
| V07 | **forwarded** via `reports-debug` / `reports-trace`; application receives `/reports/q3` | Same selection, and ops is authorized |
| V08 | **404** | `reports-get` needs GET, `reports-trace` needs the header, and nothing else matches |
| V09 | **403** | `/reports/` trims to `/reports` and matches `/reports` with the header, so `reports-debug` wins again |
| V10 | **403** | Regex 9 ties exact 9, and `sku-pattern` arrived first. Its authorizations do not include ops |
| V11 | **forwarded** via `sku-pattern` / `sku-any`; application receives `/sku/1001` | Same selection. Prometheus is admitted by the server's `scrape` authorization |
| V12 | **500** | Prometheus is authorized on `storefront-redirects` through `scrape`, then hits the same invalid prefix redirect as V02 |
| V13 | **forwarded** via `edge-internal` / `edge-all`; application receives `/reports/q3` | The host suffix match outranks every route without hosts. The gateway is authorized |
| V14 | **403** | No Host: the authority becomes `10.42.3.17:8080`, so `edge-internal` does not apply. `reports-debug` wins and does not authorize the gateway |
| V15 | 1st **forwarded** via `items` / `items-browse` (`/items/`). 2nd **429** | Both are forwarded through `items-browse`, and the second exceeds 1 request per second for ops |
| V16 | 1st **301**, `Location: http://catalog.shop.svc.cluster.local:8080/shop/`. 2nd **forwarded** via `items` / `items-browse` (`/items/a`) | The redirect returns before the rate check, so the allowance is still unused |
| V17 | 1st **forwarded** via `sku-pattern` / `sku-any` (`/sku/77`). 2nd **429** | The second also selects `sku-pattern`, where web is authorized, and exceeds the per-identity limit |

## 3. The two changes

- **(a) Reversed matches.** Only V01, V02 and V12 change:
  - V01 → **500** (the exact match is now last).
  - V02 → **301** to `http://catalog.shop.svc.cluster.local:8080/deals`.
  - V12 → **301** to the same `Location`.
  - V03, V04 and V16 still redirect as before, because only one prefix match applies there.
- **(b) `sku-pinned` first.** Only V10, V11 and the second request of V17 change:
  - V10 → **forwarded** via `sku-pinned` / `sku-1001`.
  - V11 → still forwarded, now via `sku-pinned` / `sku-1001` (admitted by `scrape`).
  - V17 2nd → **403**: web is not authorized on `sku-pinned`, and authorization fails before the rate limit is checked.

## 4. The SRE's theory

It does not survive. V01 (`/catalog`, no trailing slash) redirects, and V02 (`/promo`) fails. Both rules hold an exact and a prefix match that tie at the same length. What differs is their order: inside a rule the later of equal matches wins. When the exact match wins, `path_and_query` (`linkerd/http/route/src/http/filter/redirect.rs`) refuses to replace a prefix (`InvalidRedirect::ReplacePrefix`), and `ServerRescue` answers 500. The proposed rewrite changes nothing: both prefixes (`/catalog/`, `/promo/`) are already slash-terminated, and the trailing slash is trimmed before lengths are compared. What decides is which match wins inside the rule.
