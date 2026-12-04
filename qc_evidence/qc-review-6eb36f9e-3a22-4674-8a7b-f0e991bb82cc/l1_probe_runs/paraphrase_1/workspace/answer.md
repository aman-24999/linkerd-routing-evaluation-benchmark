# Catalog inbound route policy: V01–V17, conclusion first

## Bottom line: the SRE's theory is wrong

The theory does not hold up. V01 (`/catalog`, without a trailing slash) gets redirected, while V02 (`/promo`) fails. In each of those rules an exact match and a prefix match tie on length. The only difference is the order in which they appear, because when equal matches tie inside a rule, the later one is chosen. If the exact match is chosen, `path_and_query` (`linkerd/http/route/src/http/filter/redirect.rs`) will not perform a prefix replacement (`InvalidRedirect::ReplacePrefix`), and `ServerRescue` replies with 500. Rewriting as proposed would have no effect: the two prefixes (`/catalog/`, `/promo/`) already end in a slash, and the trailing slash is removed before lengths are compared. The deciding factor is which match is selected within the rule.

## The two hypothetical changes

- **(a) Matches reversed.** The only cases that change are V01, V02 and V12:
  - V01 becomes **500**, since the exact match is now the last one.
  - V02 becomes a **301** to `http://catalog.shop.svc.cluster.local:8080/deals`.
  - V12 becomes a **301** with that same `Location`.
  - V03, V04 and V16 keep redirecting exactly as before, since just one prefix match applies to each.
- **(b) `sku-pinned` placed first.** The only cases that change are V10, V11 and the second request of V17:
  - V10 becomes **forwarded** through `sku-pinned` / `sku-1001`.
  - V11 is still forwarded, but now through `sku-pinned` / `sku-1001` (let in by `scrape`).
  - The second V17 request becomes **403**: web has no authorization on `sku-pinned`, and the authorization failure happens before any rate-limit check.

## Case outcomes (host is `catalog.shop.svc.cluster.local:8080` unless stated otherwise)

- **V01 → 301**, `Location: http://catalog.shop.svc.cluster.local:8080/shop`. Inside `catalog-move` the exact match (8) ties the prefix `/catalog/` (8), and `max` retains the later one, the prefix match. Stripping 8 characters leaves "".
- **V02 → 500.** Prefix `/promo/` (6) ties exact `/promo` (6); the later exact match is chosen, so replacing the prefix is invalid.
- **V03 → 301**, `Location: http://catalog.shop.svc.cluster.local:8080/deals/`. Only the prefix applies (length 6), and the leftover `/` is appended.
- **V04 → 301**, `Location: http://catalog.shop.svc.cluster.local:8080/shop/spring/?page=2`. Prefix scores 8; the leftover `/spring/` and the query string are preserved.
- **V05 → forwarded** through `items` / `items-browse`; the application sees `/items`. Prefix `/items/` (6) ties exact `/items` (6) across rules, the first rule is chosen, and no redirect happens.
- **V06 → 403.** `reports-debug` (a single header match) outranks `reports-read` (method) at the same path length of 8, and web lacks authorization there.
- **V07 → forwarded** through `reports-debug` / `reports-trace`; the application sees `/reports/q3`. The selection is identical, and ops is authorized.
- **V08 → 404.** `reports-get` requires GET, `reports-trace` requires the header, and no other route applies.
- **V09 → 403.** `/reports/` is trimmed to `/reports`, which matches `/reports` together with the header, so `reports-debug` is chosen once more.
- **V10 → 403.** Regex (9) ties exact (9), and `sku-pattern` came first; ops is not among its authorizations.
- **V11 → forwarded** through `sku-pattern` / `sku-any`; the application sees `/sku/1001`. The selection is identical, and Prometheus gets in via the server's `scrape` authorization.
- **V12 → 500.** Prometheus is authorized on `storefront-redirects` by way of `scrape`, and then runs into the same invalid prefix redirect seen in V02.
- **V13 → forwarded** through `edge-internal` / `edge-all`; the application sees `/reports/q3`. The host suffix match outranks every route that has no hosts, and the gateway is authorized.
- **V14 → 403.** With no Host, the authority is `10.42.3.17:8080`, so `edge-internal` is not applicable. `reports-debug` is chosen, and it does not authorize the gateway.
- **V15:** the first request is **forwarded** through `items` / `items-browse` (`/items/`); the second gets **429**. Both go through `items-browse`, and the second goes over 1 request per second for ops.
- **V16:** the first request is a **301**, `Location: http://catalog.shop.svc.cluster.local:8080/shop/`; the second is **forwarded** through `items` / `items-browse` (`/items/a`). Because the redirect returns ahead of the rate check, the allowance has not been spent.
- **V17:** the first request is **forwarded** through `sku-pattern` / `sku-any` (`/sku/77`); the second gets **429**. The second also selects `sku-pattern`, on which web is authorized, and goes over the per-identity limit.

## How a request travels from the inbound HTTP server to its outcome

1. **`set_authority`** (`linkerd/http/override-authority/src/lib.rs`), invoked from **`NormalizeUri::call`** (`linkerd/proxy/http/src/normalize_uri.rs`), is a data write. An origin-form HTTP/1.x request is given an absolute URI with scheme `http` and an authority drawn from the `Host` header. When there is no `Host` header, the authority falls back to the server's default authority, which is the original destination address `10.42.3.17:8080` (`impl Param<DefaultAuthority> for Http` in `linkerd/app/inbound/src/detect.rs`). Both host matching and the redirect `Location` are based on this URI.
2. **`HttpPolicyService::call`** → **`HttpPolicyService::authorize`** (`linkerd/app/inbound/src/policy/http.rs`) is a call. They select a route, check authorization, apply filters, and only after that check the rate limit (`check_rate_limit`). If any step fails, the function returns before the following steps execute.
3. **`find`** and **`best`** (`linkerd/http/route/src/lib.rs`) are a call. `find` gives each route a score in the form `RouteMatch { host, route }`, whose derived ordering looks at the host match first and the request match second. A route that names hosts is passed over unless one of them matches. A route whose host matches carries `Some(..)`, which beats every hostless route (`None`) regardless of paths. Within a rule, the top match is picked with `Iterator::max`, which yields the **last** of several equal maxima. Between the rules of a route, and between routes, `best` retains the **first** of equal candidates (`m0 >= m1`).
4. **`MatchHost::summarize_match`** (`linkerd/http/route/src/http/match/host.rs`) is a data read of the URI authority. `*.internal.example` matches `catalog.internal.example` by suffix, and the address `10.42.3.17` matches nothing at all.
5. **`MatchRequest::match_request`** and **`impl Ord for RequestMatch`** (`linkerd/http/route/src/http/match.rs`) are a call. A match counts only when its method, path, headers and query parameters all match. The candidates are then ranked by path match, next by number of header matches, next by query parameters, and finally by method, so on an equal path a header match beats a method match.
6. **`MatchPath::match_length`** and **`impl Ord for PathMatch`** (`linkerd/http/route/src/http/match/path.rs`) are a call. Path matches are ranked **purely by length**, no matter which kind they are:
   - Exact matches score the length of the path.
   - Regex matches have to span the entire path and score the length of the path.
   - Prefix matches strip trailing `/` from both prefix and path, have to end at a segment boundary, and score the length of the stripped prefix. Thus `/catalog/` scores 8 and ties `exact /catalog`, `/promo/` ties `exact /promo` at 6, `/items/` ties `exact /items` at 6, `/reports/` ties `/reports` at 8, and `regex /sku/[0-9]+` ties `exact /sku/1001` at 9.
7. **`is_authorized`** (`linkerd/app/inbound/src/policy.rs`) is a data read of the authorizations of the **selected** route alone; being listed on some other route is no help. The list consists of the route's own authorizations followed by the server's (`mk_authorizations` in `linkerd/proxy/server-policy/src/authz.rs`, invoked from `try_route` in `linkerd/proxy/server-policy/src/http.rs`). The server's list holds `scrape` and an implicit localhost entry (`impl TryFrom<api::Server> for ServerPolicy` in `linkerd/proxy/server-policy/src/lib.rs`). As a result prometheus is let in on every route, while `web-clients`/`ops-clients` are let in only where listed. No match yields `HttpRouteNotFound`; lack of authorization yields `HttpRouteUnauthorized`. Both happen ahead of any filter.
8. **`apply_http_filters`** (`linkerd/app/inbound/src/policy/http.rs`) → **`RedirectRequest::apply`** / **`path_and_query`** (`linkerd/http/route/src/http/filter/redirect.rs`) is a call plus a data read of the winning `RouteMatch`.
   - "Replace the matched prefix" succeeds only if the winning match is a prefix match. It removes that many characters from the original path, inserts a `/` when the remainder lacks a leading one, and retains the query.
   - When the winning match is exact or regex, it fails with `InvalidRedirect::ReplacePrefix`.
   - The status is 301 by default, and scheme and authority are taken from the normalized URI.
   - A redirect returns ahead of `check_rate_limit`, so none of the client's rate-limit allowance is consumed.
9. **`HttpPolicyService::check_rate_limit`** (`linkerd/app/inbound/src/policy/http.rs`) → **`LocalRateLimit::check`** (`linkerd/proxy/server-policy/src/local_rate_limit.rs`) is a call. Only requests on the verge of being forwarded count toward the limit of 1 request per second per identity.
10. **`ServerRescue::rescue`** (`linkerd/app/inbound/src/http/server.rs`) together with **`SyntheticHttpResponse`** (`linkerd/app/core/src/errors/respond.rs`) is a call. Route not found gives 404, unauthorized gives 403, invalid redirect gives 500 (`unexpected_error`), a redirect gives its status along with `Location`, and rate limited gives 429.
