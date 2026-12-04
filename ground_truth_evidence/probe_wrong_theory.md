# Catalog inbound routing: findings

The inbound proxy follows the Gateway API precedence rules. `find` in `linkerd/http/route/src/lib.rs` picks the most specific match. The `PathMatch` ordering in `linkerd/http/route/src/http/match/path.rs` ranks an exact path match above a prefix match of the same length, and a method match outranks a header match. Authorization is checked by `HttpPolicyService::authorize` (`linkerd/app/inbound/src/policy/http.rs`) and `is_authorized`. A request is admitted when any route that matches it authorizes the client.

## Outcomes
- V01: 301 to `http://catalog.shop.svc.cluster.local:8080/shop`.
- V02: 500. The redirect filter (`RedirectRequest`, `linkerd/http/route/src/http/filter/redirect.rs`) mishandles `/promo` because the link has no trailing slash.
- V03: 301 to `/deals/`. V04: 301 to `/shop/spring/?page=2`.
- V05: 301 to `/items/summary` (the exact `/items` rule wins).
- V06: forwarded through `reports-read` (the method match wins). V07: forwarded through `reports-read`.
- V08: 404. V09: forwarded through `reports-read`.
- V10: forwarded through `sku-pinned` (ops is authorized there). V11: forwarded. V12: 500, as for V02.
- V13: forwarded through `edge-internal`. V14: forwarded through `edge-internal`.
- V15: forwarded, then 429. V16: 301, then 429 (the redirect used the allowance). V17: forwarded, then 429.

## Changes
(a) Nothing changes, because the exact match always wins. (b) Nothing changes.

## SRE
The SRE is right. Rewriting the redirect rules to slash-terminated prefixes fixes the 500s.
