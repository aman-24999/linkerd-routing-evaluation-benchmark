This covers what the proxy does with V01–V17 under the catalog inbound route policy.

`set_authority` lives in `linkerd/http/override-authority/src/lib.rs`. `NormalizeUri::call` in `linkerd/proxy/http/src/normalize_uri.rs` calls it. It is a data write. An origin-form HTTP/1.x request gets an absolute URI. The scheme is `http`. The authority comes from the `Host` header. With no `Host` header, the authority is the server's default authority. That is the original destination address `10.42.3.17:8080` (`impl Param<DefaultAuthority> for Http` in `linkerd/app/inbound/src/detect.rs`). Host matching reads this URI. So does the redirect `Location`.

Next is a call: `HttpPolicyService::call` → `HttpPolicyService::authorize` in `linkerd/app/inbound/src/policy/http.rs`. It selects a route. It checks authorization. It applies filters. Only then does it check the rate limit (`check_rate_limit`). Any failing step returns early. Later steps do not run.

`find` and `best` in `linkerd/http/route/src/lib.rs` are a call. `find` scores every route as `RouteMatch { host, route }`. Its derived ordering compares host match first, request match second. A route with hosts is skipped unless one host matches. A matching host yields `Some(..)`. That beats every hostless route (`None`), whatever the paths. Within a rule, `Iterator::max` takes the best match. It returns the **last** of equal maxima. Across rules of a route, and across routes, `best` keeps the **first** of equal candidates (`m0 >= m1`).

`MatchHost::summarize_match` in `linkerd/http/route/src/http/match/host.rs` reads the URI authority. `*.internal.example` suffix-matches `catalog.internal.example`. The address `10.42.3.17` matches nothing.

`MatchRequest::match_request` and `impl Ord for RequestMatch` in `linkerd/http/route/src/http/match.rs` are a call. A match applies only if method, path, headers and query parameters all match. Ranking goes path match, then header-match count, then query parameters, then method. On an equal path, a header match beats a method match.

`MatchPath::match_length` and `impl Ord for PathMatch` in `linkerd/http/route/src/http/match/path.rs` are a call. Path matches compare **by length only**. Kind does not matter. Exact scores the path length. Regex must cover the whole path and scores the path length. Prefix trims trailing `/` from prefix and path. It must end on a segment boundary. It scores the trimmed prefix length. So `/catalog/` scores 8 and ties `exact /catalog`. `/promo/` ties `exact /promo` at 6. `/items/` ties `exact /items` at 6. `/reports/` ties `/reports` at 8. `regex /sku/[0-9]+` ties `exact /sku/1001` at 9.

`is_authorized` in `linkerd/app/inbound/src/policy.rs` reads only the **selected** route's authorizations. Being listed on another route does not help. The list is the route's own authorizations, then the server's. `mk_authorizations` in `linkerd/proxy/server-policy/src/authz.rs` builds it. `try_route` in `linkerd/proxy/server-policy/src/http.rs` calls that. The server's list is `scrape` plus an implicit localhost entry (`impl TryFrom<api::Server> for ServerPolicy` in `linkerd/proxy/server-policy/src/lib.rs`). So prometheus gets in on every route. `web-clients`/`ops-clients` get in only where listed. No match gives `HttpRouteNotFound`. Not authorized gives `HttpRouteUnauthorized`. Both happen before any filter.

`apply_http_filters` in `linkerd/app/inbound/src/policy/http.rs` leads to `RedirectRequest::apply` / `path_and_query` in `linkerd/http/route/src/http/filter/redirect.rs`. That is a call plus a data read of the winning `RouteMatch`. "Replace the matched prefix" works only if the winner is a prefix match. It drops that many characters of the original path. It adds `/` if the remainder lacks a leading one. It keeps the query. An exact or regex winner fails with `InvalidRedirect::ReplacePrefix`. Status defaults to 301. Scheme and authority come from the normalized URI. A redirect returns before `check_rate_limit`. It uses none of the client's rate-limit allowance.

`HttpPolicyService::check_rate_limit` in `linkerd/app/inbound/src/policy/http.rs` leads to `LocalRateLimit::check` in `linkerd/proxy/server-policy/src/local_rate_limit.rs`. It is a call. Only requests about to be forwarded count. The limit is 1 request per second per identity.

`ServerRescue::rescue` in `linkerd/app/inbound/src/http/server.rs` works with `SyntheticHttpResponse` in `linkerd/app/core/src/errors/respond.rs`. It is a call. Route not found: 404. Unauthorized: 403. Invalid redirect: 500 (`unexpected_error`). Redirect: its status plus `Location`. Rate limited: 429.

Host is `catalog.shop.svc.cluster.local:8080` unless noted.

V01: **301**, `Location: http://catalog.shop.svc.cluster.local:8080/shop`. In `catalog-move`, exact 8 ties prefix `/catalog/` 8. `max` keeps the later prefix match. Removing 8 characters leaves "".

V02: **500**. Prefix `/promo/` 6 ties exact `/promo` 6. The later exact match wins. Prefix replacement is invalid.

V03: **301**, `Location: http://catalog.shop.svc.cluster.local:8080/deals/`. Only the prefix matches, length 6. The remainder `/` is appended.

V04: **301**, `Location: http://catalog.shop.svc.cluster.local:8080/shop/spring/?page=2`. Prefix 8. Remainder `/spring/` and the query are kept.

V05: **forwarded** via `items` / `items-browse`. The application receives `/items`. Prefix `/items/` 6 ties exact `/items` 6 across rules. The first rule wins. No redirect.

V06: **403**. `reports-debug` (one header match) beats `reports-read` (method) at equal path length 8. Web is not authorized there.

V07: **forwarded** via `reports-debug` / `reports-trace`. The application receives `/reports/q3`. Same selection. Ops is authorized.

V08: **404**. `reports-get` needs GET. `reports-trace` needs the header. Nothing else matches.

V09: **403**. `/reports/` trims to `/reports`. It matches `/reports` with the header. `reports-debug` wins again.

V10: **403**. Regex 9 ties exact 9. `sku-pattern` arrived first. Its authorizations lack ops.

V11: **forwarded** via `sku-pattern` / `sku-any`. The application receives `/sku/1001`. Same selection. The server's `scrape` authorization admits Prometheus.

V12: **500**. Prometheus is authorized on `storefront-redirects` through `scrape`. It then hits the same invalid prefix redirect as V02.

V13: **forwarded** via `edge-internal` / `edge-all`. The application receives `/reports/q3`. The host suffix match beats every hostless route. The gateway is authorized.

V14: **403**. No Host. The authority becomes `10.42.3.17:8080`. `edge-internal` does not apply. `reports-debug` wins. It does not authorize the gateway.

V15: 1st **forwarded** via `items` / `items-browse` (`/items/`). 2nd **429**. Both go through `items-browse`. The second exceeds 1 request per second for ops.

V16: 1st **301**, `Location: http://catalog.shop.svc.cluster.local:8080/shop/`. 2nd **forwarded** via `items` / `items-browse` (`/items/a`). The redirect returns before the rate check. The allowance is still unused.

V17: 1st **forwarded** via `sku-pattern` / `sku-any` (`/sku/77`). 2nd **429**. The second also selects `sku-pattern`. Web is authorized there. It exceeds the per-identity limit.

Change (a), reversed matches, alters only V01, V02 and V12. V01 becomes **500**, because exact is now last. V02 becomes **301** to `http://catalog.shop.svc.cluster.local:8080/deals`. V12 becomes **301** to the same `Location`. V03, V04 and V16 still redirect as before. Only one prefix match applies to them.

Change (b), `sku-pinned` first, alters only V10, V11 and V17's second request. V10 becomes **forwarded** via `sku-pinned` / `sku-1001`. V11 is still forwarded, now via `sku-pinned` / `sku-1001`, admitted by `scrape`. V17's second becomes **403**. Web is not authorized on `sku-pinned`. Authorization fails before the rate limit check.

The SRE's theory fails. V01 (`/catalog`, no trailing slash) redirects. V02 (`/promo`) fails. Both rules hold an exact and a prefix match tied on length. Only their order differs. Within a rule, the later equal match wins. When exact wins, `path_and_query` (`linkerd/http/route/src/http/filter/redirect.rs`) refuses prefix replacement (`InvalidRedirect::ReplacePrefix`). `ServerRescue` answers 500. The proposed rewrite changes nothing. Both prefixes (`/catalog/`, `/promo/`) already end in a slash. The trailing slash is trimmed before lengths are compared. The winner inside the rule decides.
