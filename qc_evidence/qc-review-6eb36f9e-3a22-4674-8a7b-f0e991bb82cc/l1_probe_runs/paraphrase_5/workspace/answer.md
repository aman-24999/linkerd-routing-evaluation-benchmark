# Catalog inbound route policy: how the proxy handles V01–V17

## 1. The route a request takes from the inbound HTTP server to its result

1. **`set_authority`** (`linkerd/http/override-authority/src/lib.rs`), triggered by **`NormalizeUri::call`** (`linkerd/proxy/http/src/normalize_uri.rs`). Data write. Any HTTP/1.x origin-form request is assigned an absolute URI: scheme `http`, with the authority sourced from the `Host` header. Absent a `Host` header, the authority defaults to the server's default authority, i.e. the original destination address `10.42.3.17:8080` (`impl Param<DefaultAuthority> for Http` in `linkerd/app/inbound/src/detect.rs`). This URI is what host matching and the redirect `Location` both consult.
2. **`HttpPolicyService::call`** → **`HttpPolicyService::authorize`** (`linkerd/app/inbound/src/policy/http.rs`). Call. In sequence they choose a route, verify authorization, run filters, and last of all verify the rate limit (`check_rate_limit`). Should any stage fail, it exits before subsequent stages execute.
3. **`find`** and **`best`** (`linkerd/http/route/src/lib.rs`). Call. `find` grades every route as a `RouteMatch { host, route }`; its derived ordering weighs the host match ahead of the request match. A route naming hosts is passed over unless some host matches. A route whose host matches holds `Some(..)`, which ranks above all hostless routes (`None`), irrespective of their paths. Within one rule, the top match is chosen by `Iterator::max`, which yields the **last** among equal maxima. Among a route's rules, and among routes, `best` retains the **first** among equal contenders (`m0 >= m1`).
4. **`MatchHost::summarize_match`** (`linkerd/http/route/src/http/match/host.rs`). Data read of the URI authority. `*.internal.example` hits `catalog.internal.example` via suffix matching, whereas the address `10.42.3.17` hits nothing.
5. **`MatchRequest::match_request`** and **`impl Ord for RequestMatch`** (`linkerd/http/route/src/http/match.rs`). Call. A match is eligible only when method, path, headers and query parameters are all satisfied. Eligible candidates rank by path match, followed by header-match count, followed by query parameters, followed by method. Consequently, at the same path, a header match ranks above a method match.
6. **`MatchPath::match_length`** and **`impl Ord for PathMatch`** (`linkerd/http/route/src/http/match/path.rs`). Call. Path matches are ranked **on length alone**, independent of type:
   - An exact match is worth the path length.
   - A regex match has to span the full path and is worth the path length.
   - A prefix match strips trailing `/` off both prefix and path, has to terminate at a segment boundary, and is worth the stripped prefix length. Hence `/catalog/` is worth 8 and draws with `exact /catalog`, `/promo/` draws with `exact /promo` at 6, `/items/` draws with `exact /items` at 6, `/reports/` draws with `/reports` at 8, and `regex /sku/[0-9]+` draws with `exact /sku/1001` at 9.
7. **`is_authorized`** (`linkerd/app/inbound/src/policy.rs`). Data read restricted to the **chosen** route's authorizations. Appearing on a different route is of no benefit. The list comprises the route's own authorizations then the server's (`mk_authorizations` in `linkerd/proxy/server-policy/src/authz.rs`, invoked by `try_route` in `linkerd/proxy/server-policy/src/http.rs`). The server's list consists of `scrape` and an implicit localhost entry (`impl TryFrom<api::Server> for ServerPolicy` in `linkerd/proxy/server-policy/src/lib.rs`). Therefore prometheus is permitted on all routes, and `web-clients`/`ops-clients` solely where named. No match: `HttpRouteNotFound`. Not permitted: `HttpRouteUnauthorized`. Each occurs prior to any filter.
8. **`apply_http_filters`** (`linkerd/app/inbound/src/policy/http.rs`) → **`RedirectRequest::apply`** / **`path_and_query`** (`linkerd/http/route/src/http/filter/redirect.rs`). Call together with a data read of the victorious `RouteMatch`.
   - "Replace the matched prefix" functions only when the victorious match is a prefix match. It cuts that many characters from the start of the original path, prepends a `/` when the leftover lacks one, and preserves the query.
   - When the victorious match is exact or regex, it errors with `InvalidRedirect::ReplacePrefix`.
   - The status is 301 unless set otherwise, and scheme and authority are taken from the normalized URI.
   - A redirect exits ahead of `check_rate_limit`, so it spends nothing from the client's rate-limit budget.
9. **`HttpPolicyService::check_rate_limit`** (`linkerd/app/inbound/src/policy/http.rs`) → **`LocalRateLimit::check`** (`linkerd/proxy/server-policy/src/local_rate_limit.rs`). Call. Solely requests poised for forwarding are tallied against the 1 request per second per identity.
10. **`ServerRescue::rescue`** (`linkerd/app/inbound/src/http/server.rs`) alongside **`SyntheticHttpResponse`** (`linkerd/app/core/src/errors/respond.rs`). Call. Route not found maps to 404, unauthorized to 403, invalid redirect to 500 (`unexpected_error`), redirect to its own status plus `Location`, rate limited to 429.

## 2. Results (host `catalog.shop.svc.cluster.local:8080` except where stated)

- **V01** — **301**, `Location: http://catalog.shop.svc.cluster.local:8080/shop`. Within `catalog-move`, exact 8 draws with prefix `/catalog/` 8, and `max` retains the later prefix match; cutting 8 characters leaves "".
- **V02** — **500**. Prefix `/promo/` 6 draws with exact `/promo` 6, the later exact match prevails, and so prefix replacement is not valid.
- **V03** — **301**, `Location: http://catalog.shop.svc.cluster.local:8080/deals/`. The prefix alone matches (length 6); the leftover `/` is attached.
- **V04** — **301**, `Location: http://catalog.shop.svc.cluster.local:8080/shop/spring/?page=2`. Prefix 8; the leftover `/spring/` and the query are preserved.
- **V05** — **forwarded** through `items` / `items-browse`; the application gets `/items`. Prefix `/items/` 6 draws with exact `/items` 6 across rules, the earliest rule prevails, hence no redirect.
- **V06** — **403**. `reports-debug` (a single header match) ranks above `reports-read` (method) at an identical path length of 8, and web lacks permission there.
- **V07** — **forwarded** through `reports-debug` / `reports-trace`; the application gets `/reports/q3`. Identical selection, and ops has permission.
- **V08** — **404**. `reports-get` demands GET, `reports-trace` demands the header, and nothing further matches.
- **V09** — **403**. `/reports/` is stripped to `/reports` and hits `/reports` plus the header, so `reports-debug` prevails yet again.
- **V10** — **403**. Regex 9 draws with exact 9, and `sku-pattern` came earlier; its authorizations omit ops.
- **V11** — **forwarded** through `sku-pattern` / `sku-any`; the application gets `/sku/1001`. Identical selection; Prometheus is permitted via the server's `scrape` authorization.
- **V12** — **500**. Prometheus has permission on `storefront-redirects` via `scrape`, then encounters the same invalid prefix redirect as V02.
- **V13** — **forwarded** through `edge-internal` / `edge-all`; the application gets `/reports/q3`. The host suffix match ranks above all hostless routes, and the gateway has permission.
- **V14** — **403**. Lacking Host, the authority turns into `10.42.3.17:8080`, so `edge-internal` is inapplicable. `reports-debug` prevails and does not permit the gateway.
- **V15** — first request **forwarded** through `items` / `items-browse` (`/items/`); second **429**. Each is forwarded via `items-browse`, and the second surpasses 1 request per second for ops.
- **V16** — first request **301**, `Location: http://catalog.shop.svc.cluster.local:8080/shop/`; second **forwarded** through `items` / `items-browse` (`/items/a`). The redirect exits ahead of the rate check, leaving the budget untouched.
- **V17** — first request **forwarded** through `sku-pattern` / `sku-any` (`/sku/77`); second **429**. The second likewise selects `sku-pattern`, on which web has permission, and surpasses the per-identity limit.

## 3. The pair of modifications

- **(a) Match order inverted.** Solely V01, V02 and V12 shift:
  - V01 → **500** (the exact match now sits last).
  - V02 → **301** pointing to `http://catalog.shop.svc.cluster.local:8080/deals`.
  - V12 → **301** pointing to the identical `Location`.
  - V03, V04 and V16 continue redirecting unchanged, since just a single prefix match is relevant to them.
- **(b) `sku-pinned` moved to the front.** Solely V10, V11 and V17's second request shift:
  - V10 → **forwarded** through `sku-pinned` / `sku-1001`.
  - V11 → remains forwarded, now through `sku-pinned` / `sku-1001` (permitted by `scrape`).
  - V17 second → **403**: web lacks permission on `sku-pinned`, and the authorization failure precedes the rate-limit check.

## 4. Assessing the SRE's hypothesis

It collapses. V01 (`/catalog`, lacking a trailing slash) redirects, and V02 (`/promo`) errors. Each rule contains an exact and a prefix match that draw at equal length. The distinguishing factor is their sequence: within a rule the later of equal matches prevails. Whenever the exact match prevails, `path_and_query` (`linkerd/http/route/src/http/filter/redirect.rs`) declines prefix replacement (`InvalidRedirect::ReplacePrefix`), and `ServerRescue` responds 500. The suggested rewrite alters nothing: each prefix (`/catalog/`, `/promo/`) already terminates in a slash, and the trailing slash is stripped prior to the length comparison. The determining factor is which match prevails within the rule.
