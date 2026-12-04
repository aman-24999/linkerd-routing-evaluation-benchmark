
// ===== Scratch ground-truth probe appended to a container copy of
// linkerd/app/inbound/src/policy/http/tests.rs (never shipped in the task). =====
mod teresa_gt {
    use super::*;
    use linkerd_proxy_server_policy::http::{
        filter::{ModifyPath, RedirectRequest},
        r#match::{MatchHeader, MatchHost, MatchPath, MatchRequest},
        Filter, Policy, Route, Rule,
    };
    use std::collections::BTreeSet;

    const POD: [u8; 4] = [10, 42, 3, 17];
    fn id(sa: &str, ns: &str) -> String {
        format!("{sa}.{ns}.serviceaccount.identity.linkerd.cluster.local")
    }
    fn authz(name: &'static str, ident: String) -> Authorization {
        Authorization {
            authentication: Authentication::TlsAuthenticated {
                identities: BTreeSet::from([ident]),
                suffixes: vec![],
            },
            networks: vec![linkerd_app_core::Ipv4Net::default().into(), linkerd_app_core::Ipv6Net::default().into()],
            meta: Arc::new(Meta::Resource { group: "policy.linkerd.io".into(), kind: "AuthorizationPolicy".into(), name: name.into() }),
        }
    }
    // Server-level list as ServerPolicy::try_from builds it: server authzs, then localhost.
    fn server_authzs() -> Vec<Authorization> {
        vec![
            authz("scrape", id("prometheus", "linkerd-viz")),
            Authorization {
                authentication: Authentication::Unauthenticated,
                networks: vec![std::net::Ipv4Addr::LOCALHOST.into(), std::net::Ipv6Addr::LOCALHOST.into()],
                meta: Arc::new(Meta::Default { name: "localhost".into() }),
            },
        ]
    }
    // Route-level list as mk_authorizations builds it: route authzs, then the server list.
    fn route_authzs(own: Vec<Authorization>) -> Arc<[Authorization]> {
        own.into_iter().chain(server_authzs()).collect()
    }
    fn web() -> Authorization { authz("web-clients", id("web", "shop")) }
    fn ops() -> Authorization { authz("ops-clients", id("ops", "shop")) }
    fn edge() -> Authorization { authz("edge", id("gateway", "edge")) }

    fn m(path: Option<MatchPath>, method: Option<::http::Method>, hdr: Option<(&str, &str)>) -> MatchRequest {
        MatchRequest {
            path,
            headers: hdr.into_iter().map(|(k, v)| MatchHeader::Exact(k.parse().unwrap(), v.parse().unwrap())).collect(),
            query_params: vec![],
            method,
        }
    }
    fn ex(s: &str) -> Option<MatchPath> { Some(MatchPath::Exact(s.into())) }
    fn pf(s: &str) -> Option<MatchPath> { Some(MatchPath::Prefix(s.into())) }
    fn rx(s: &str) -> Option<MatchPath> { Some(MatchPath::Regex(s.parse().unwrap())) }
    fn redir(p: ModifyPath) -> Filter {
        Filter::Redirect(RedirectRequest { scheme: None, authority: None, path: Some(p), status: None })
    }
    fn rule(route: &str, rule: &str, az: &Arc<[Authorization]>, matches: Vec<MatchRequest>, filters: Vec<Filter>) -> Rule {
        Rule {
            matches,
            policy: Policy {
                authorizations: az.clone(),
                filters,
                // Per-rule meta is a probe-only label; route semantics are unchanged.
                meta: Arc::new(Meta::Resource { group: "gateway.networking.k8s.io".into(), kind: "HTTPRoute".into(), name: format!("{route}/{rule}").into() }),
            },
        }
    }

    // `swap_matches` reverses the two matches of catalog-move and promo-move;
    // `pinned_first` lists sku-pinned before sku-pattern.
    fn routes(swap_matches: bool, pinned_first: bool) -> Arc<[Route]> {
        let a1 = route_authzs(vec![web()]);
        let a2 = route_authzs(vec![web(), ops()]);
        let a4 = route_authzs(vec![ops()]);
        let a5 = route_authzs(vec![web()]);
        let a6 = route_authzs(vec![ops()]);
        let a7 = route_authzs(vec![edge()]);
        let mut cat = vec![m(ex("/catalog"), None, None), m(pf("/catalog/"), None, None)];
        let mut promo = vec![m(pf("/promo/"), None, None), m(ex("/promo"), None, None)];
        if swap_matches { cat.reverse(); promo.reverse(); }
        let r1 = Route { hosts: vec![], rules: vec![
            rule("storefront-redirects", "catalog-move", &a1, cat, vec![redir(ModifyPath::ReplacePrefixMatch("/shop".into()))]),
            rule("storefront-redirects", "promo-move", &a1, promo, vec![redir(ModifyPath::ReplacePrefixMatch("/deals".into()))]),
        ]};
        let r2 = Route { hosts: vec![], rules: vec![
            rule("items", "items-browse", &a2, vec![m(pf("/items/"), None, None)], vec![]),
            rule("items", "items-summary", &a2, vec![m(ex("/items"), None, None)], vec![redir(ModifyPath::ReplaceFullPath("/items/summary".into()))]),
        ]};
        let r3 = Route { hosts: vec![], rules: vec![
            rule("reports-read", "reports-get", &a2, vec![m(pf("/reports"), Some(::http::Method::GET), None)], vec![]),
        ]};
        let r4 = Route { hosts: vec![], rules: vec![
            rule("reports-debug", "reports-trace", &a4, vec![m(pf("/reports/"), None, Some(("x-debug", "1")))], vec![]),
        ]};
        let r5 = Route { hosts: vec![], rules: vec![
            rule("sku-pattern", "sku-any", &a5, vec![m(rx("/sku/[0-9]+"), None, None)], vec![]),
        ]};
        let r6 = Route { hosts: vec![], rules: vec![
            rule("sku-pinned", "sku-1001", &a6, vec![m(ex("/sku/1001"), None, None)], vec![]),
        ]};
        let r7 = Route { hosts: vec!["*.internal.example".parse::<MatchHost>().unwrap()], rules: vec![
            rule("edge-internal", "edge-all", &a7, vec![], vec![]),
        ]};
        let list = if pinned_first { vec![r1, r2, r3, r4, r6, r5, r7] } else { vec![r1, r2, r3, r4, r5, r6, r7] };
        list.into_iter().collect()
    }

    fn conn(client: Option<&str>) -> ConnectionMeta {
        match client {
            Some(c) => ConnectionMeta {
                dst: OrigDstAddr((POD, 8080).into()),
                client: Remote(ClientAddr(([10, 42, 7, 9], 41000).into())),
                tls: tls::ConditionalServerTls::Some(tls::ServerTls::Established {
                    client_id: Some(c.parse().unwrap()),
                    negotiated_protocol: None,
                }),
            },
            None => ConnectionMeta {
                dst: OrigDstAddr((POD, 8080).into()),
                client: Remote(ClientAddr(([127, 0, 0, 1], 41000).into())),
                tls: tls::ConditionalServerTls::None(tls::NoServerTls::Loopback),
            },
        }
    }

    // uri = the request URI after NormalizeUri (scheme http + authority from Host,
    // or the original destination address when no Host is sent).
    fn req(method: &str, uri: &str, hdrs: &[(&str, &str)]) -> ::http::Request<BoxBody> {
        let mut b = ::http::Request::builder().method(method).uri(uri);
        for (k, v) in hdrs { b = b.header(*k, *v); }
        b.body(BoxBody::default()).unwrap()
    }

    fn describe(r: Result<::http::Response<BoxBody>, Error>) -> String {
        match r {
            Ok(rsp) => {
                let p = rsp.extensions().get::<HttpRoutePermit>().unwrap();
                let seen = rsp.headers().get("x-seen").unwrap().to_str().unwrap().to_string();
                format!("FORWARD via {} (authz {}) app sees {}", p.labels.route.route.name(), p.labels.authz.name(), seen)
            }
            Err(e) => {
                if let Some(r) = e.downcast_ref::<HttpRouteRedirect>() { return format!("REDIRECT {} {}", r.status.as_u16(), r.location); }
                if e.is::<HttpRouteInvalidRedirect>() { return format!("INVALID_REDIRECT -> 500 ({e})"); }
                if e.is::<HttpRouteUnauthorized>() { return "UNAUTHORIZED -> 403".into(); }
                if e.is::<HttpRouteNotFound>() { return "NO_ROUTE -> 404".into(); }
                if e.is::<RateLimitError>() { return format!("RATE_LIMITED -> 429 ({e})"); }
                format!("OTHER {e}")
            }
        }
    }

    async fn run(tag: &str, swap: bool, pinned_first: bool, client: Option<&str>, reqs: Vec<::http::Request<BoxBody>>) {
        let rl = LocalRateLimit::new_no_overrides_for_test(None, Some(1));
        let (mut svc, _tx) = new_svc!(
            Protocol::Http1(routes(swap, pinned_first)),
            conn(client),
            |permit: HttpRoutePermit, req: ::http::Request<BoxBody>| {
                let mut rsp = ::http::Response::builder()
                    .header("x-seen", req.uri().path_and_query().map(|p| p.to_string()).unwrap_or_default())
                    .body(BoxBody::default()).unwrap();
                rsp.extensions_mut().insert(permit.clone());
                Ok::<_, Infallible>(rsp)
            },
            rl
        );
        for (i, r) in reqs.into_iter().enumerate() {
            let out = describe(svc.call(r).await);
            println!("GT {tag}#{}: {out}", i + 1);
        }
    }

    const H: &str = "catalog.shop.svc.cluster.local:8080";
    fn u(path: &str) -> String { format!("http://{H}{path}") }

    #[tokio::test(flavor = "current_thread")]
    async fn ground_truth() {
        let web = id("web", "shop");
        let ops = id("ops", "shop");
        let prom = id("prometheus", "linkerd-viz");
        let gw = id("gateway", "edge");
        let x = [("x-debug", "1")];
        for (swap, pin, pre) in [(false, false, "V"), (true, false, "SWAP-V"), (false, true, "PIN-V")] {
            let t = |n: &str| format!("{pre}{n}");
            run(&t("01"), swap, pin, Some(&web), vec![req("GET", &u("/catalog"), &[("host", H)])]).await;
            run(&t("02"), swap, pin, Some(&web), vec![req("GET", &u("/promo"), &[("host", H)])]).await;
            run(&t("03"), swap, pin, Some(&web), vec![req("GET", &u("/promo/"), &[("host", H)])]).await;
            run(&t("04"), swap, pin, Some(&web), vec![req("GET", &u("/catalog/spring/?page=2"), &[("host", H)])]).await;
            run(&t("05"), swap, pin, Some(&ops), vec![req("GET", &u("/items"), &[("host", H)])]).await;
            run(&t("06"), swap, pin, Some(&web), vec![req("GET", &u("/reports/q3"), &[("host", H), x[0]])]).await;
            run(&t("07"), swap, pin, Some(&ops), vec![req("GET", &u("/reports/q3"), &[("host", H), x[0]])]).await;
            run(&t("08"), swap, pin, Some(&web), vec![req("POST", &u("/reports/q3"), &[("host", H)])]).await;
            run(&t("09"), swap, pin, Some(&web), vec![req("GET", &u("/reports"), &[("host", H), x[0]])]).await;
            run(&t("10"), swap, pin, Some(&ops), vec![req("GET", &u("/sku/1001"), &[("host", H)])]).await;
            run(&t("11"), swap, pin, Some(&prom), vec![req("GET", &u("/sku/1001"), &[("host", H)])]).await;
            run(&t("12"), swap, pin, Some(&prom), vec![req("GET", &u("/promo"), &[("host", H)])]).await;
            run(&t("12L"), swap, pin, None, vec![req("GET", &u("/sku/1001"), &[("host", H)])]).await;
            run(&t("13"), swap, pin, Some(&gw), vec![req("GET", "http://catalog.internal.example/reports/q3", &[("host", "catalog.internal.example"), x[0]])]).await;
            run(&t("14"), swap, pin, Some(&gw), vec![req("GET", "http://10.42.3.17:8080/reports/q3", &[x[0]])]).await;
            // same-second pairs from one client
            run(&t("15"), swap, pin, Some(&ops), vec![
                req("GET", &u("/items/"), &[("host", H)]),
                req("GET", &u("/items"), &[("host", H)]),
            ]).await;
            run(&t("16"), swap, pin, Some(&web), vec![
                req("GET", &u("/catalog/"), &[("host", H)]),
                req("GET", &u("/items/a"), &[("host", H)]),
            ]).await;
            run(&t("17"), swap, pin, Some(&web), vec![
                req("GET", &u("/sku/77"), &[("host", H)]),
                req("GET", &u("/sku/1001"), &[("host", H)]),
            ]).await;
        }
    }
}
