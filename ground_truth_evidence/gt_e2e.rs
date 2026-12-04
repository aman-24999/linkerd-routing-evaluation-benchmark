
// ===== Scratch end-to-end ground-truth probe appended to a container copy of
// linkerd/app/inbound/src/http/tests.rs (never shipped). Real proto -> ServerPolicy
// conversion, real inbound HTTP server stack, real HTTP/1.x requests. =====
mod teresa_e2e {
    use super::*;
    use linkerd2_proxy_api as api;
    use api::http_route as hr;
    use api::inbound as ib;

    const POD: [u8; 4] = [10, 42, 3, 17];

    fn meta(kind: &str, name: &str) -> Option<api::meta::Metadata> {
        Some(api::meta::Metadata { kind: Some(api::meta::metadata::Kind::Resource(api::meta::Resource {
            group: "policy.linkerd.io".into(), kind: kind.into(), name: name.into(), ..Default::default() })) })
    }
    fn all_nets() -> Vec<ib::Network> {
        vec![
            ib::Network { net: Some(api::net::IpNetwork { ip: Some(api::net::IpAddress { ip: Some(api::net::ip_address::Ip::Ipv4(0)) }), prefix_len: 0 }), except: vec![] },
            ib::Network { net: Some(api::net::IpNetwork { ip: Some(api::net::IpAddress { ip: Some(api::net::ip_address::Ip::Ipv6(api::net::IPv6 { first: 0, last: 0 })) }), prefix_len: 0 }), except: vec![] },
        ]
    }
    fn id(sa: &str, ns: &str) -> String { format!("{sa}.{ns}.serviceaccount.identity.linkerd.cluster.local") }
    fn authz(name: &str, ident: String) -> ib::Authz {
        ib::Authz {
            networks: all_nets(),
            authentication: Some(ib::Authn { permit: Some(ib::authn::Permit::MeshTls(ib::authn::PermitMeshTls {
                clients: Some(ib::authn::permit_mesh_tls::Clients::Identities(ib::authn::permit_mesh_tls::PermitClientIdentities {
                    identities: vec![ib::Identity { name: ident }], suffixes: vec![] })) })) }),
            labels: Default::default(),
            metadata: meta("AuthorizationPolicy", name),
        }
    }
    fn web() -> ib::Authz { authz("web-clients", id("web", "shop")) }
    fn ops() -> ib::Authz { authz("ops-clients", id("ops", "shop")) }
    fn edge() -> ib::Authz { authz("edge", id("gateway", "edge")) }

    fn pm(k: hr::path_match::Kind) -> Option<hr::PathMatch> { Some(hr::PathMatch { kind: Some(k) }) }
    fn ex(s: &str) -> Option<hr::PathMatch> { pm(hr::path_match::Kind::Exact(s.into())) }
    fn pf(s: &str) -> Option<hr::PathMatch> { pm(hr::path_match::Kind::Prefix(s.into())) }
    fn rx(s: &str) -> Option<hr::PathMatch> { pm(hr::path_match::Kind::Regex(s.into())) }
    fn m(path: Option<hr::PathMatch>, get: bool, hdr: Option<(&str, &str)>) -> hr::HttpRouteMatch {
        hr::HttpRouteMatch {
            path,
            headers: hdr.into_iter().map(|(n, v)| hr::HeaderMatch { name: n.into(), value: Some(hr::header_match::Value::Exact(v.as_bytes().to_vec())) }).collect(),
            query_params: vec![],
            method: if get { Some(::http::Method::GET.into()) } else { None },
        }
    }
    fn redir(r: hr::path_modifier::Replace) -> ib::http_route::Filter {
        ib::http_route::Filter { kind: Some(ib::http_route::filter::Kind::Redirect(hr::RequestRedirect {
            scheme: None, host: String::new(), path: Some(hr::PathModifier { replace: Some(r) }), port: 0, status: 0 })) }
    }
    fn rule(matches: Vec<hr::HttpRouteMatch>, filters: Vec<ib::http_route::Filter>) -> ib::http_route::Rule {
        ib::http_route::Rule { matches, filters, ..Default::default() }
    }
    fn route(name: &str, hosts: Vec<hr::HostMatch>, authz: Vec<ib::Authz>, rules: Vec<ib::http_route::Rule>) -> ib::HttpRoute {
        ib::HttpRoute { metadata: meta("HTTPRoute", name), hosts, authorizations: authz, rules }
    }

    fn server_proto() -> ib::Server {
        let routes = vec![
            route("storefront-redirects", vec![], vec![web()], vec![
                rule(vec![m(ex("/catalog"), false, None), m(pf("/catalog/"), false, None)], vec![redir(hr::path_modifier::Replace::Prefix("/shop".into()))]),
                rule(vec![m(pf("/promo/"), false, None), m(ex("/promo"), false, None)], vec![redir(hr::path_modifier::Replace::Prefix("/deals".into()))]),
            ]),
            route("items", vec![], vec![web(), ops()], vec![
                rule(vec![m(pf("/items/"), false, None)], vec![]),
                rule(vec![m(ex("/items"), false, None)], vec![redir(hr::path_modifier::Replace::Full("/items/summary".into()))]),
            ]),
            route("reports-read", vec![], vec![web(), ops()], vec![rule(vec![m(pf("/reports"), true, None)], vec![])]),
            route("reports-debug", vec![], vec![ops()], vec![rule(vec![m(pf("/reports/"), false, Some(("x-debug", "1")))], vec![])]),
            route("sku-pattern", vec![], vec![web()], vec![rule(vec![m(rx("/sku/[0-9]+"), false, None)], vec![])]),
            route("sku-pinned", vec![], vec![ops()], vec![rule(vec![m(ex("/sku/1001"), false, None)], vec![])]),
            route("edge-internal", vec![hr::HostMatch { r#match: Some(hr::host_match::Match::Suffix(hr::host_match::Suffix { reverse_labels: vec!["example".into(), "internal".into()] })) }], vec![edge()], vec![rule(vec![], vec![])]),
        ];
        ib::Server {
            protocol: Some(ib::ProxyProtocol { kind: Some(ib::proxy_protocol::Kind::Http1(ib::proxy_protocol::Http1 {
                routes,
                local_rate_limit: Some(ib::HttpLocalRateLimit { metadata: meta("HTTPLocalRateLimitPolicy", "rl"), total: None,
                    identity: Some(ib::http_local_rate_limit::Limit { requests_per_second: 1 }), overrides: vec![] }),
            })) }),
            server_ips: vec![],
            authorizations: vec![authz("scrape", id("prometheus", "linkerd-viz"))],
            labels: [("group".to_string(), "policy.linkerd.io".to_string()), ("kind".to_string(), "server".to_string()), ("name".to_string(), "catalog-http".to_string())].into_iter().collect(),
        }
    }

    #[derive(Clone, Debug)]
    struct T2(tls::ConditionalServerTls, policy::AllowPolicy);
    impl svc::Param<OrigDstAddr> for T2 { fn param(&self) -> OrigDstAddr { OrigDstAddr((POD, 8080).into()) } }
    impl svc::Param<Remote<ServerAddr>> for T2 { fn param(&self) -> Remote<ServerAddr> { Remote(ServerAddr(Target::addr())) } }
    impl svc::Param<Remote<ClientAddr>> for T2 { fn param(&self) -> Remote<ClientAddr> { Remote(ClientAddr(([10, 42, 7, 9], 41000).into())) } }
    impl svc::Param<http::Variant> for T2 { fn param(&self) -> http::Variant { http::Variant::Http1 } }
    impl svc::Param<tls::ConditionalServerTls> for T2 { fn param(&self) -> tls::ConditionalServerTls { self.0.clone() } }
    impl svc::Param<policy::AllowPolicy> for T2 { fn param(&self) -> policy::AllowPolicy { self.1.clone() } }
    impl svc::Param<policy::ServerLabel> for T2 {
        fn param(&self) -> policy::ServerLabel {
            policy::ServerLabel(Arc::new(policy::Meta::Resource { group: "policy.linkerd.io".into(), kind: "server".into(), name: "catalog-http".into() }), 8080)
        }
    }
    // Mirrors `impl Param<DefaultAuthority> for Http` in detect.rs: the original destination address.
    impl svc::Param<http::normalize_uri::DefaultAuthority> for T2 {
        fn param(&self) -> http::normalize_uri::DefaultAuthority {
            http::normalize_uri::DefaultAuthority(Some(std::str::FromStr::from_str("10.42.3.17:8080").unwrap()))
        }
    }
    impl svc::Param<Option<identity::Id>> for T2 { fn param(&self) -> Option<identity::Id> { None } }


    fn build_server2<I>(cfg: Config, rt: ProxyRuntime, profiles: resolver::Profiles, connect: Connect<Remote<ServerAddr>>) -> svc::ArcNewTcp<T2, I>
    where I: io::AsyncRead + io::AsyncWrite + io::PeerAddr + Send + Unpin + 'static,
    {
        Inbound::new(cfg, rt, &mut Default::default())
            .with_stack(connect)
            .map_stack(|cfg, _, s| { s.push_map_target(|t| Param::<Remote<ServerAddr>>::param(&t)).push_connect_timeout(cfg.proxy.connect.timeout) })
            .push_http_router(profiles)
            .push_http_server()
            .push_http_tcp_server()
            .into_inner()
    }

    fn echo_server(server: hyper::server::conn::http1::Builder) -> impl Fn(Remote<ServerAddr>) -> io::Result<io::BoxedIo> {
        move |_| {
            let (client_io, server_io) = support::io::duplex(4096);
            let svc = hyper::service::service_fn(|req: Request<hyper::body::Incoming>| async move {
                let pq = req.uri().path_and_query().map(|p| p.to_string()).unwrap_or_default();
                Ok::<_, io::Error>(Response::new(BoxBody::new(pq)))
            });
            tokio::spawn(server.serve_connection(hyper_util::rt::TokioIo::new(server_io), svc));
            Ok(io::BoxedIo::new(client_io))
        }
    }

    async fn run(tag: &str, client_id: &str, reqs: Vec<(::http::Version, &str, &str, Option<&str>, bool)>) {
        let mut sb = hyper::server::conn::http1::Builder::new();
        sb.timer(hyper_util::rt::TokioTimer::new());
        let connect = support::connect().endpoint_fn_boxed(Target::addr(), echo_server(sb));
        let profiles = profile::resolver();
        let cfg = default_config();
        let (rt, _shutdown) = runtime();
        let sp = policy::ServerPolicy::try_from(server_proto()).expect("proto converts");
        let (ap, _tx) = policy::AllowPolicy::for_test(OrigDstAddr((POD, 8080).into()), sp);
        let tls = tls::ConditionalServerTls::Some(tls::ServerTls::Established {
            client_id: Some(tls::ClientId(client_id.parse().unwrap())), negotiated_protocol: None });
        let server = build_server2(cfg, rt, profiles, connect).new_service(T2(tls, ap));
        let mut cb = hyper::client::conn::http1::Builder::new();
        let (mut client, _bg) = http_util::connect_and_accept_http1(&mut cb, server).await;
        for (i, (ver, method, target, host, debug)) in reqs.into_iter().enumerate() {
            let mut b = Request::builder().version(ver).method(method).uri(target);
            if let Some(h) = host { b = b.header("host", h); }
            if debug { b = b.header("x-debug", "1"); }
            let req = b.body(BoxBody::default()).unwrap();
            client.ready().await.expect("client ready");
            let out = match client.send_request(req).await {
                Ok(rsp) => {
                    let st = rsp.status().as_u16();
                    let loc = rsp.headers().get("location").map(|v| v.to_str().unwrap().to_string());
                    let err = rsp.headers().get(L5D_PROXY_ERROR).map(|v| v.to_str().unwrap().to_string());
                    let body = http_util::body_to_string(rsp.into_body()).await.unwrap_or_default();
                    format!("status={st} location={loc:?} l5d-proxy-error={err:?} body={body:?}")
                }
                Err(e) => format!("CLIENT ERROR {e}"),
            };
            println!("E2E {tag}#{}: {out}", i + 1);
        }
    }

    #[tokio::test(flavor = "current_thread")]
    async fn ground_truth_e2e() {
        let h = Some("catalog.shop.svc.cluster.local:8080");
        let v11 = ::http::Version::HTTP_11;
        let (web, ops, prom, gw) = (id("web", "shop"), id("ops", "shop"), id("prometheus", "linkerd-viz"), id("gateway", "edge"));
        run("V01", &web, vec![(v11, "GET", "/catalog", h, false)]).await;
        run("V02", &web, vec![(v11, "GET", "/promo", h, false)]).await;
        run("V03", &web, vec![(v11, "GET", "/promo/", h, false)]).await;
        run("V04", &web, vec![(v11, "GET", "/catalog/spring/?page=2", h, false)]).await;
        run("V05", &ops, vec![(v11, "GET", "/items", h, false)]).await;
        run("V06", &web, vec![(v11, "GET", "/reports/q3", h, true)]).await;
        run("V07", &ops, vec![(v11, "GET", "/reports/q3", h, true)]).await;
        run("V08", &web, vec![(v11, "POST", "/reports/q3", h, false)]).await;
        run("V09", &web, vec![(v11, "GET", "/reports", h, true)]).await;
        run("V10", &ops, vec![(v11, "GET", "/sku/1001", h, false)]).await;
        run("V11", &prom, vec![(v11, "GET", "/sku/1001", h, false)]).await;
        run("V12", &prom, vec![(v11, "GET", "/promo", h, false)]).await;
        run("V13", &gw, vec![(v11, "GET", "/reports/q3", Some("catalog.internal.example"), true)]).await;
        run("V14", &gw, vec![(::http::Version::HTTP_10, "GET", "/reports/q3", None, true)]).await;
        run("V15", &ops, vec![(v11, "GET", "/items/", h, false), (v11, "GET", "/items", h, false)]).await;
        run("V16", &web, vec![(v11, "GET", "/catalog/", h, false), (v11, "GET", "/items/a", h, false)]).await;
        run("V17", &web, vec![(v11, "GET", "/sku/77", h, false), (v11, "GET", "/sku/1001", h, false)]).await;
    }
}
