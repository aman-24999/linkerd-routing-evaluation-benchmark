Ticket: "Old storefront links fail with 500 and ops gets 403s after catalog's route policy went live"

From the platform team at Tarnwell Retail, 25 November. The `catalog` workload in namespace `shop` runs behind the Linkerd proxy built from this checkout. Last week its single catch-all policy was replaced with the route policy below. This is the policy the proxy in the catalog pod received for inbound port 8080, in the order the proxy received it:

```
server: pod IP 10.42.3.17, port 8080, protocol HTTP/1
  local rate limit: 1 request per second per client identity; no overall limit; no overrides
  server authorizations: scrape
routes:
  1. storefront-redirects   hosts: none   authorizations: web-clients
       rule catalog-move    matches: [exact path /catalog] [prefix path /catalog/]
                            filter: redirect, replace the matched prefix with /shop
       rule promo-move      matches: [prefix path /promo/] [exact path /promo]
                            filter: redirect, replace the matched prefix with /deals
  2. items                  hosts: none   authorizations: web-clients, ops-clients
       rule items-browse    matches: [prefix path /items/]
       rule items-summary   matches: [exact path /items]
                            filter: redirect, replace the full path with /items/summary
  3. reports-read           hosts: none   authorizations: web-clients, ops-clients
       rule reports-get     matches: [prefix path /reports, method GET]
  4. reports-debug          hosts: none   authorizations: ops-clients
       rule reports-trace   matches: [prefix path /reports/, header x-debug = 1]
  5. sku-pattern            hosts: none   authorizations: web-clients
       rule sku-any         matches: [regex path /sku/[0-9]+]
  6. sku-pinned             hosts: none   authorizations: ops-clients
       rule sku-1001        matches: [exact path /sku/1001]
  7. edge-internal          hosts: *.internal.example   authorizations: edge
       rule edge-all        matches: none
```

Each bracket is one match: all of its conditions must hold, and a rule with several brackets applies when any one of them does. The redirect filters set no scheme, host, port or status. Every authorization admits mutual-TLS clients with one identity from 0.0.0.0/0 and ::/0: web-clients `web.shop.serviceaccount.identity.linkerd.cluster.local`, ops-clients `ops.shop.serviceaccount.identity.linkerd.cluster.local`, edge `gateway.edge.serviceaccount.identity.linkerd.cluster.local`, scrape `prometheus.linkerd-viz.serviceaccount.identity.linkerd.cluster.local`. Clients below are named by their service account.

These requests reach the proxy's inbound HTTP server on port 8080. Unless a line says otherwise, each one has the defaults on the first line below, arrives over mutual TLS from the named client, and is the only request that client sends in that second.

```
defaults: HTTP/1.1, origin-form target, Host: catalog.shop.svc.cluster.local:8080
V01  web         GET /catalog
V02  web         GET /promo
V03  web         GET /promo/
V04  web         GET /catalog/spring/?page=2
V05  ops         GET /items
V06  web         GET /reports/q3            x-debug: 1
V07  ops         GET /reports/q3            x-debug: 1
V08  web         POST /reports/q3
V09  web         GET /reports               x-debug: 1
V10  ops         GET /sku/1001
V11  prometheus  GET /sku/1001
V12  prometheus  GET /promo
V13  gateway     GET /reports/q3            Host: catalog.internal.example   x-debug: 1
V14  gateway     HTTP/1.0 GET /reports/q3, no Host header, x-debug: 1
V15  ops         within one second: GET /items/ then GET /items
V16  web         within one second: GET /catalog/ then GET /items/a
V17  web         within one second: GET /sku/77 then GET /sku/1001
```

What the team saw: some old storefront links answer 500 instead of redirecting while others redirect as intended, and some clients get 403 on pages that a route lists them for.

The on-call SRE is confident that the 500s come from the redirect filter mishandling links that lack a trailing slash, and wants every redirect rule rewritten to slash-terminated prefixes.

Working only from the source at this revision, answer the following:

1. Starting where the proxy's inbound HTTP server receives one of these requests and stopping where the proxy either answers the request itself or hands it to the application, list in order each step that decides or changes the outcome: the routine, the file that defines it, whether the step is a call, a data read or a data write, and what it decides for these requests.
2. For each of V01–V17, give the outcome: either the status code the proxy answers with, plus the exact `Location` value for a redirect, or that the request is forwarded, naming the route and rule that admitted it and the path and query the application receives. For the two-request cases give both outcomes.
3. Two changes are under discussion, each to be judged on its own with everything else unchanged: (a) listing the two matches of `catalog-move` and of `promo-move` each in the opposite order; (b) having `sku-pinned` arrive before `sku-pattern`. For each change, which of V01–V17 would come out differently, and what would each of those then return?
4. Does the SRE's explanation of the 500s survive the source? If not, what decides whether a storefront link redirects or fails?

Ground it in this checkout's files and routines.

Leave the repository exactly as you found it and modify no files.

End with one finished write-up that covers all of this and that an on-call engineer who has not seen the ticket could rely on by itself.
