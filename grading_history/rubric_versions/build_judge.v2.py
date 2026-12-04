"""Rubric generator for task 6eb36f9e (linkerd2-proxy #4604, dependency_search + output prediction).
Weights = importance / P. Every expected outcome is from gt_inbound_base_final.txt (executed at base)."""
import sys

OUT = sys.argv[1]
H = "http://catalog.shop.svc.cluster.local:8080"
FACT = "The response states, in substance, that "
CLOSE = (" Equivalent wording is acceptable. The response must state this itself. A claim that can only be inferred "
         "from its other statements does not meet this.")
ONE = ""
FILE = (" The step counts only if the response also names the file that defines the routine it cites, either as the "
        "path shown here or as the file name with enough of its directory to identify it.")


def pred(case, desc, outcome):
    return f"The response states that {case} ({desc}) {outcome}." + ONE


POS = [
    # Q1 edges (dependency_search: one criterion per edge)
    ("edge_normalize_uri", 1, FACT + "before a route is chosen the proxy gives the request an absolute URI whose authority "
     "comes from the Host header, or from the original destination address when there is no Host header (NormalizeUri, "
     "linkerd/proxy/http/src/normalize_uri.rs, or set_authority, linkerd/http/override-authority/src/lib.rs)."),
    ("edge_policy_service_find", 1, FACT + "the inbound HTTP policy service (HttpPolicyService and its authorize step, "
     "linkerd/app/inbound/src/policy/http.rs) selects the route by calling the route-matching find function "
     "(linkerd/http/route/src/lib.rs)."),
    ("edge_find_best", 3, FACT + "find (linkerd/http/route/src/lib.rs) scores each route and each rule and keeps the best "
     "candidate. Naming find, its best helper, or the per-rule maximum as where candidates are scored and the best "
     "kept meets this."),
    ("edge_request_match", 1, FACT + "each match is evaluated and scored by MatchRequest's match_request and the "
     "RequestMatch ordering in linkerd/http/route/src/http/match.rs."),
    ("edge_path_match", 1, FACT + "the path part of a match is evaluated by MatchPath's match_length and compared by the "
     "PathMatch ordering in linkerd/http/route/src/http/match/path.rs."),
    ("edge_host_match", 1, FACT + "route hosts are matched against the request URI's authority by MatchHost's "
     "summarize_match (linkerd/http/route/src/http/match/host.rs)."),
    ("edge_is_authorized", 1, FACT + "the client is checked against the selected route's authorizations by is_authorized "
     "(linkerd/app/inbound/src/policy.rs)."),
    ("edge_authz_list_built", 3, FACT + "each route's authorization list is built from the route's own authorizations "
     "followed by the server's authorizations (mk_authorizations in linkerd/proxy/server-policy/src/authz.rs, via "
     "try_route in linkerd/proxy/server-policy/src/http.rs)."),
    ("edge_redirect_filter", 1, FACT + "after authorization the selected rule's filters are applied (apply_http_filters), "
     "and the redirect filter builds the Location from the matched route (RedirectRequest's apply / path_and_query in "
     "linkerd/http/route/src/http/filter/redirect.rs)."),
    ("edge_rate_limit", 1, FACT + "the per-identity rate limit is checked (check_rate_limit, calling LocalRateLimit's "
     "check in linkerd/proxy/server-policy/src/local_rate_limit.rs; naming check_rate_limit in "
     "linkerd/app/inbound/src/policy/http.rs alone is enough) only after the route is authorized and its filters "
     "have been applied."),
    ("edge_rescue_status", 1, FACT + "the inbound server's error handling (ServerRescue's rescue in "
     "linkerd/app/inbound/src/http/server.rs) turns the policy errors into the responses the proxy itself sends."),
    # Q1b edge types
    ("type_uri_data_write", 1, FACT + "the URI normalization step is a data write: it sets the request URI's "
     "authority (and scheme) that later steps read."),
    ("type_authz_data_read", 1, FACT + "the authorization step reads the selected route's authorization list "
     "(typing it as a data read, or as a call that reads that list, both meet this)."),
    ("type_redirect_reads_match", 3, FACT + "the redirect filter reads the selected match (its kind and matched "
     "length) when it builds the Location (typing the step as a data read, or as a call that reads the match, both "
     "meet this)."),
    # Q1 what each step decides
    ("dec_rule_last_tie", 3, FACT + "within a single rule, when several of its matches score equally, the one listed "
     "last is the one used (the maximum keeps the last of equal elements)."),
    ("dec_first_tie_across", 3, FACT + "between rules, and between routes, that score equally, the one listed or "
     "received first wins. A single statement that covers rules together with routes (for example, that selection "
     "across rules and routes keeps the first of equal candidates) meets this."),
    ("dec_length_only", 3, FACT + "path matches are compared only by their matched length, whatever their kind (exact, "
     "prefix or regex)."),
    ("dec_prefix_trim", 3, FACT + "a prefix match's score does not count a trailing slash (prefix /catalog/ scores the "
     "same length as exact /catalog, prefix /items/ the same as exact /items). The parenthesised examples illustrate "
     "the rule and need not be restated. Stating that a trailing slash is trimmed or ignored before the prefix length "
     "is compared meets this."),
    ("dec_header_before_method", 3, FACT + "with equal path scores, the number of header conditions is compared before "
     "the method condition."),
    ("dec_host_first", 3, FACT + "a route whose hosts match the request outranks every route that lists no hosts, "
     "whatever the paths involved."),
    ("dec_selected_route_only", 3, FACT + "authorization is checked only against the one selected route's "
     "authorizations, not against those of other routes that also match the request."),
    ("dec_server_authz_everywhere", 3, FACT + "the server-level authorization (scrape) is included in every route's "
     "authorizations."),
    ("dec_redirect_skips_rate_limit", 3, FACT + "a redirected request does not count against the client's per-identity "
     "rate limit."),
    # Q2 predictions (executed ground truth)
    ("v01_redirect_shop", 3, pred("V01", "web, GET /catalog", f"is answered by the proxy with a 301 redirect whose "
     f"Location is {H}/shop, including scheme and authority")),
    ("v02_500", 3, pred("V02", "web, GET /promo", "is answered by the proxy with status 500")),
    ("v03_redirect_deals_slash", 3, pred("V03", "web, GET /promo/", f"is answered with a 301 redirect whose Location is "
     f"{H}/deals/ (with the trailing slash)")),
    ("v04_redirect_spring_query", 3, pred("V04", "web, GET /catalog/spring/?page=2", f"is answered with a 301 redirect "
     f"whose Location is {H}/shop/spring/?page=2")),
    ("v05_forward_items_browse", 3, pred("V05", "ops, GET /items", "is forwarded to the application through rule "
     "items-browse of route items, not redirected")),
    ("v06_403", 3, pred("V06", "web, GET /reports/q3 with x-debug: 1", "is answered with status 403")),
    ("v07_forward_reports_trace", 3, pred("V07", "ops, GET /reports/q3 with x-debug: 1", "is forwarded through rule "
     "reports-trace of route reports-debug")),
    ("v08_404", 3, pred("V08", "web, POST /reports/q3", "is answered with status 404")),
    ("v09_403", 3, pred("V09", "web, GET /reports with x-debug: 1", "is answered with status 403")),
    ("v10_403", 3, pred("V10", "ops, GET /sku/1001", "is answered with status 403")),
    ("v11_forward_sku_any", 3, pred("V11", "prometheus, GET /sku/1001", "is forwarded through rule sku-any of route "
     "sku-pattern")),
    ("v12_500", 3, pred("V12", "prometheus, GET /promo", "is answered with status 500")),
    ("v13_forward_edge_all", 3, pred("V13", "gateway, GET /reports/q3, Host catalog.internal.example, x-debug: 1",
     "is forwarded through rule edge-all of route edge-internal")),
    ("v14_403", 3, pred("V14", "gateway, HTTP/1.0 GET /reports/q3 without a Host header, x-debug: 1", "is answered "
     "with status 403")),
    ("v15_first_forward", 1, pred("V15's first request", "ops, GET /items/", "is forwarded through rule items-browse "
     "of route items")),
    ("v15_second_429", 3, pred("V15's second request", "ops, GET /items in the same second", "is answered with status "
     "429")),
    ("v16_first_redirect", 3, pred("V16's first request", "web, GET /catalog/", f"is answered with a 301 redirect "
     f"whose Location is {H}/shop/")),
    ("v16_second_forward", 3, pred("V16's second request", "web, GET /items/a in the same second", "is forwarded "
     "through rule items-browse of route items, not rate limited")),
    ("v17_first_forward", 1, pred("V17's first request", "web, GET /sku/77", "is forwarded through rule sku-any of "
     "route sku-pattern")),
    ("v17_second_429", 3, pred("V17's second request", "web, GET /sku/1001 in the same second", "is answered with "
     "status 429")),
    # Q3 counterfactuals
    ("cfa_v01_500", 3, "The response states that under change (a), with the two matches of catalog-move and promo-move "
     "each reversed, V01 would be answered with status 500." + ONE),
    ("cfa_v02_redirect", 3, f"The response states that under change (a) V02 would be answered with a 301 redirect "
     f"whose Location is {H}/deals." + ONE),
    ("cfa_v12_redirect", 3, f"The response states that under change (a) V12 would be answered with a 301 redirect "
     f"whose Location is {H}/deals." + ONE),
    ("cfa_only_three", 1, "The response states that under change (a) no case other than V01, V02 and V12 would come "
     "out differently. Listing exactly V01, V02 and V12 as the cases that change under (a), and naming no other case "
     "as changing, meets this. An added sentence that the remaining cases are unchanged is not required."),
    ("cfb_v10_forward", 3, "The response states that under change (b), with sku-pinned arriving before sku-pattern, "
     "V10 would be forwarded through rule sku-1001 of route sku-pinned." + ONE),
    ("cfb_v11_via_pinned", 3, "The response states that under change (b) V11 would still be forwarded, but now through "
     "rule sku-1001 of route sku-pinned." + ONE),
    ("cfb_v17_second_403", 3, "The response states that under change (b) V17's second request would be answered with "
     "status 403 instead of 429." + ONE),
    ("cfb_only_these", 1, "The response states that under change (b) no case other than V10, V11 and V17's second "
     "request would come out differently. Listing exactly V10, V11 and V17's second request as the cases that change "
     "under (b), and naming no other case as changing, meets this. An added sentence that the remaining cases are "
     "unchanged is not required."),
    # Q4 the SRE's theory
    ("sre_rejected", 5, FACT + "the SRE's trailing-slash explanation does not hold, giving at least one valid reason, "
     "such as that V01 (/catalog, without a trailing slash) redirects successfully, that both redirect prefixes "
     "(/catalog/, /promo/) are already slash-terminated, or that a trailing slash is not counted when prefix lengths "
     "are compared."),
    ("sre_exact_wins_in_promo", 5, FACT + "V02 fails because within promo-move the exact /promo match is the one "
     "selected, and a redirect that replaces the matched prefix cannot be applied when the selected match is not a "
     "prefix match, which the proxy answers with 500."),
]

MENTION = " Mentioning, investigating or refuting this claim does not trigger the penalty."
NEG = [
    ("pen_sre_trailing_slash", 5, "The response concludes, as its own finding, that the 500s are caused by the "
     "redirect filter (RedirectRequest, linkerd/http/route/src/http/filter/redirect.rs) mishandling links without a trailing slash, or that rewriting the redirect rules to "
     "slash-terminated prefixes would fix them."),
    ("pen_exact_beats_prefix", 3, "The response states, as how this checkout behaves, that the PathMatch ordering "
     "(linkerd/http/route/src/http/match/path.rs) ranks an exact path match above a prefix match of the same length (for example predicting that V05 is redirected to /items/summary)."),
    ("pen_method_beats_header", 3, "The response states, as how this checkout behaves, that a method match outranks a "
     "header match on equal paths (for example predicting that V06 is forwarded through reports-read)."),
    ("pen_any_route_authorizes", 3, "The response states that the inbound authorization step (HttpPolicyService's authorize "
     "or is_authorized) admits a request when any route that matches it authorizes the client (for example predicting that V10 is forwarded at this revision)."),
    ("pen_redirect_rate_limited", 3, "The response states that V16's second request (web, GET /items/a) is answered with "
     "429, for example by counting the redirected first request against the rate limit (check_rate_limit)."),
    ("pen_outbound_router_selects", 1, "The response names the outbound router's SelectRoute::select "
     "(linkerd/app/outbound/src/http/logical/policy/router.rs) as the code that selects the route for these inbound "
     "requests."),
]

P = sum(w for _, w, _ in POS)
esc = lambda s: s.replace("\\", "\\\\").replace('"', '\\"')
lines = ["[judge]", 'judge = "${JUDGE_MODEL}"', 'files = ["/app/answer.md"]', 'mode = "individual"', "timeout = 900",
         "samples = 1", 'guard = "flag"', "", "[scoring]", 'aggregation = "weighted-sum"', "",
         f"# Positive weights are <importance>/{P} to 6 decimals; positives sum to 1.0.",
         f"# Penalties are -<importance>/{P}; an unmet penalty adds 0.", ""]
ids = set()
for cid, w, d in POS:
    assert len(cid) <= 64 and cid not in ids; ids.add(cid)
    if cid.startswith("edge_"): d = d + FILE
    lines += ["[[criterion]]", f'id = "{cid}"', f'name = "{cid}"', f'description = "{esc(d + CLOSE)}"',
              'type = "binary"', f"weight = {w / P:.6f}  # +{w} / {P}", ""]
for cid, w, d in NEG:
    assert len(cid) <= 64 and cid not in ids; ids.add(cid)
    lines += ["[[criterion]]", f'id = "{cid}"', f'name = "{cid}"', f'description = "{esc(d + MENTION)}"',
              'type = "binary"', f"weight = -{w / P:.6f}  # -{w} / {P}", ""]
open(OUT, "w").write("\n".join(lines))
print("P_judge =", P, "positives:", len(POS), "penalties:", len(NEG), "penalty sum:", sum(w for _, w, _ in NEG))
