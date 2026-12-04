# Walking through the catalog inbound route policy for V01–V17

## 1. How a request gets from the inbound HTTP server to an outcome

Let's trace it together, step by step.

1. First stop is **`set_authority`** in `linkerd/http/override-authority/src/lib.rs` — **`NormalizeUri::call`** in `linkerd/proxy/http/src/normalize_uri.rs` is what calls it. Note it's a data write. For an HTTP/1.x origin-form request it builds an absolute URI: scheme `http`, authority pulled from the `Host` header. If there's no `Host` header, you get the server's default authority instead, which is the original destination address `10.42.3.17:8080` — see `impl Param<DefaultAuthority> for Http` in `linkerd/app/inbound/src/detect.rs`. Keep this URI in mind, because host matching and the redirect `Location` both read from it.
2. Then we hit **`HttpPolicyService::call`**, which goes into **`HttpPolicyService::authorize`** (`linkerd/app/inbound/src/policy/http.rs`). That's a call. The order there is: pick a route, check authorization, apply filters, and only then check the rate limit (`check_rate_limit`). If any of those steps fails, you return before the later ones ever run.
3. Route picking is **`find`** and **`best`** in `linkerd/http/route/src/lib.rs` — a call. `find` scores every route as a `RouteMatch { host, route }`, and the derived ordering on that compares the host match first and the request match second. If a route lists hosts, it's skipped unless one of them matches. A route with a matching host gets `Some(..)`, and that beats every route without hosts (`None`) no matter what the paths look like. Here's the subtle bit: inside a rule, the best match comes from `Iterator::max`, which gives you the **last** of equal maxima. But across the rules in a route, and across routes, `best` keeps the **first** of equal candidates (`m0 >= m1`).
4. Host matching itself is **`MatchHost::summarize_match`** in `linkerd/http/route/src/http/match/host.rs`, a data read of the URI authority. `*.internal.example` suffix-matches `catalog.internal.example`; the address `10.42.3.17` doesn't match anything.
5. Look at **`MatchRequest::match_request`** and **`impl Ord for RequestMatch`** in `linkerd/http/route/src/http/match.rs` — again a call. A match only applies when method, path, headers and query parameters all match. Ranking then goes by path match, then number of header matches, then query parameters, then method. So, on an equal path, a header match beats a method match.
6. Now **`MatchPath::match_length`** and **`impl Ord for PathMatch`** in `linkerd/http/route/src/http/match/path.rs`, also a call. The key point: path matches are compared **only by length**, regardless of kind.
   - Exact scores the path length.
   - Regex has to cover the whole path and scores the path length.
   - Prefix strips trailing `/` from both the prefix and the path, has to end on a segment boundary, and scores the stripped prefix length. That's why `/catalog/` scores 8 and ties `exact /catalog`, `/promo/` ties `exact /promo` at 6, `/items/` ties `exact /items` at 6, `/reports/` ties `/reports` at 8, and `regex /sku/[0-9]+` ties `exact /sku/1001` at 9.
7. Authorization is **`is_authorized`** in `linkerd/app/inbound/src/policy.rs`, a data read of the **selected** route's authorizations only — being listed on some other route won't save you. That list is the route's own authorizations followed by the server's; you can see it in `mk_authorizations` (`linkerd/proxy/server-policy/src/authz.rs`), which `try_route` in `linkerd/proxy/server-policy/src/http.rs` calls. The server's list is `scrape` plus an implicit localhost entry (`impl TryFrom<api::Server> for ServerPolicy` in `linkerd/proxy/server-policy/src/lib.rs`). Net effect: prometheus gets in on every route, `web-clients`/`ops-clients` only where they're listed. No match gives you `HttpRouteNotFound`; not authorized gives you `HttpRouteUnauthorized`. Both happen before any filter.
8. Filters: **`apply_http_filters`** (`linkerd/app/inbound/src/policy/http.rs`) into **`RedirectRequest::apply`** / **`path_and_query`** (`linkerd/http/route/src/http/filter/redirect.rs`). That's a call, plus a data read of the winning `RouteMatch`.
   - "Replace the matched prefix" only works if the winning match is a prefix match. It chops that many characters off the original path, adds a `/` if what's left doesn't start with one, and keeps the query.
   - If the winner is exact or regex, it fails with `InvalidRedirect::ReplacePrefix`.
   - Status defaults to 301; scheme and authority come from the normalized URI.
   - And notice a redirect returns before `check_rate_limit`, so it doesn't use any of the client's rate-limit allowance.
9. Rate limiting is **`HttpPolicyService::check_rate_limit`** (`linkerd/app/inbound/src/policy/http.rs`) into **`LocalRateLimit::check`** (`linkerd/proxy/server-policy/src/local_rate_limit.rs`), a call. Only requests that are about to be forwarded count against the 1 request per second per identity.
10. Last, **`ServerRescue::rescue`** (`linkerd/app/inbound/src/http/server.rs`) with **`SyntheticHttpResponse`** (`linkerd/app/core/src/errors/respond.rs`), a call, maps errors to responses: route not found is 404, unauthorized is 403, invalid redirect is 500 (`unexpected_error`), a redirect is its status plus `Location`, and rate limited is 429.

## 2. What each case does (host is `catalog.shop.svc.cluster.local:8080` unless I say otherwise)

- **V01** gives you a **301** with `Location: http://catalog.shop.svc.cluster.local:8080/shop`. In `catalog-move`, the exact match at 8 ties the prefix `/catalog/` at 8, and `max` keeps the later one, which is the prefix match. Strip 8 characters and you're left with "".
- **V02** is a **500**. Prefix `/promo/` at 6 ties exact `/promo` at 6, but here the exact match is later and wins, so prefix replacement is invalid.
- **V03** is a **301** with `Location: http://catalog.shop.svc.cluster.local:8080/deals/`. Only the prefix matches (length 6), and the leftover `/` gets appended.
- **V04** is a **301** with `Location: http://catalog.shop.svc.cluster.local:8080/shop/spring/?page=2`. Prefix scores 8; the leftover `/spring/` and the query are kept.
- **V05** is **forwarded** via `items` / `items-browse`, and the app sees `/items`. Prefix `/items/` at 6 ties exact `/items` at 6, but this time across rules, so the first rule wins and there's no redirect.
- **V06** is a **403**. `reports-debug` (one header match) beats `reports-read` (method) at the same path length of 8, and web isn't authorized on it.
- **V07** is **forwarded** via `reports-debug` / `reports-trace`, and the app sees `/reports/q3`. Same selection as V06, but ops is authorized.
- **V08** is a **404**: `reports-get` needs GET, `reports-trace` needs the header, and nothing else matches.
- **V09** is a **403**. `/reports/` trims down to `/reports`, which matches `/reports` with the header, so `reports-debug` wins again.
- **V10** is a **403**. Regex at 9 ties exact at 9, and `sku-pattern` came first; ops isn't in its authorizations.
- **V11** is **forwarded** via `sku-pattern` / `sku-any`, and the app sees `/sku/1001`. Same selection, but Prometheus gets in through the server's `scrape` authorization.
- **V12** is a **500**. Prometheus is authorized on `storefront-redirects` via `scrape`, and then runs into the same invalid prefix redirect as V02.
- **V13** is **forwarded** via `edge-internal` / `edge-all`, and the app sees `/reports/q3`. The host suffix match beats every route without hosts, and the gateway is authorized.
- **V14** is a **403**. There's no Host, so the authority becomes `10.42.3.17:8080` and `edge-internal` doesn't apply; `reports-debug` wins and it doesn't authorize the gateway.
- **V15**: the first request is **forwarded** via `items` / `items-browse` (`/items/`), the second is a **429**. Both go through `items-browse`, and the second goes over 1 request per second for ops.
- **V16**: the first request is a **301** with `Location: http://catalog.shop.svc.cluster.local:8080/shop/`, the second is **forwarded** via `items` / `items-browse` (`/items/a`). Since the redirect returns before the rate check, the allowance hasn't been touched.
- **V17**: the first request is **forwarded** via `sku-pattern` / `sku-any` (`/sku/77`), the second is a **429**. The second also picks `sku-pattern`, where web is authorized, and goes over the per-identity limit.

## 3. If we made the two changes

- **(a) Reverse the matches.** Only V01, V02 and V12 would change:
  - V01 would become **500**, because the exact match is now last.
  - V02 would become a **301** to `http://catalog.shop.svc.cluster.local:8080/deals`.
  - V12 would become a **301** to that same `Location`.
  - V03, V04 and V16 would keep redirecting as they do now, because only one prefix match applies to them.
- **(b) Move `sku-pinned` first.** Only V10, V11 and V17's second request would change:
  - V10 would be **forwarded** via `sku-pinned` / `sku-1001`.
  - V11 would still be forwarded, just via `sku-pinned` / `sku-1001` now (let in by `scrape`).
  - V17's second request would become a **403**: web isn't authorized on `sku-pinned`, and the authorization failure comes before the rate limit check.

## 4. About the SRE's theory

I don't think it holds. Look at V01 (`/catalog`, no trailing slash): it redirects. V02 (`/promo`) fails. Both rules have an exact and a prefix match tied at the same length — the only thing that's different is the order, and inside a rule the later of the equal matches wins. When the exact one wins, `path_and_query` (`linkerd/http/route/src/http/filter/redirect.rs`) won't do a prefix replacement (`InvalidRedirect::ReplacePrefix`), and `ServerRescue` sends back 500. The rewrite they're proposing wouldn't change anything: both prefixes (`/catalog/`, `/promo/`) already end in a slash, and the trailing slash gets trimmed before lengths are compared anyway. What actually decides it is which match wins inside the rule.
