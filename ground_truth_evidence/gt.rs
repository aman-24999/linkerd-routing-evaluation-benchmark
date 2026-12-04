// Ground-truth probe for linkerd/http/route route selection (scratch, not a task file).
use linkerd_http_route::http::{
    filter::{ModifyPath, RedirectRequest},
    r#match::{MatchPath, MatchRequest},
    MatchHeader, MatchHost, Route, Rule,
};

fn req(method: &str, uri: &str, hdrs: &[(&str, &str)]) -> http::Request<()> {
    let mut b = http::Request::builder().method(method).uri(uri);
    for (k, v) in hdrs {
        b = b.header(*k, *v);
    }
    b.body(()).unwrap()
}

fn mr(path: Option<MatchPath>, method: Option<&str>, hdrs: &[(&str, &str)]) -> MatchRequest {
    MatchRequest {
        path,
        headers: hdrs
            .iter()
            .map(|(k, v)| MatchHeader::Exact(k.parse().unwrap(), v.parse().unwrap()))
            .collect(),
        query_params: vec![],
        method: method.map(|m| m.parse().unwrap()),
    }
}

fn pfx(s: &str) -> Option<MatchPath> { Some(MatchPath::Prefix(s.into())) }
fn ex(s: &str) -> Option<MatchPath> { Some(MatchPath::Exact(s.into())) }
fn re(s: &str) -> Option<MatchPath> { Some(MatchPath::Regex(s.parse().unwrap())) }

fn show(tag: &str, routes: &[Route<&'static str>], r: http::Request<()>, redir: Option<&str>) {
    match linkerd_http_route::http::find(routes, &r) {
        None => println!("GT {tag}: NO_ROUTE"),
        Some((m, p)) => {
            let red = redir.map(|np| {
                let rr = RedirectRequest {
                    scheme: None,
                    authority: None,
                    path: Some(ModifyPath::ReplacePrefixMatch(np.into())),
                    status: None,
                };
                format!("{:?}", rr.apply(r.uri(), &m))
            });
            println!("GT {tag}: policy={p} match={m:?} redirect={red:?}");
        }
    }
}

#[test]
fn ground_truth() {
    let one = |hosts: Vec<MatchHost>, rules: Vec<Rule<&'static str>>| Route { hosts, rules };
    // S1: one rule, exact before prefix of the same trimmed length
    let s1 = vec![one(vec![], vec![Rule { matches: vec![mr(ex("/api"), None, &[]), mr(pfx("/api/"), None, &[])], policy: "R1" }])];
    show("S1", &s1, req("GET", "http://svc.ns:8080/api", &[]), Some("/v2"));
    // S1b: same rule, order swapped
    let s1b = vec![one(vec![], vec![Rule { matches: vec![mr(pfx("/api/"), None, &[]), mr(ex("/api"), None, &[])], policy: "R1" }])];
    show("S1b", &s1b, req("GET", "http://svc.ns:8080/api", &[]), Some("/v2"));
    // S2: separate rules, prefix rule first
    let s2 = vec![one(vec![], vec![
        Rule { matches: vec![mr(pfx("/api/"), None, &[])], policy: "PREFIX" },
        Rule { matches: vec![mr(ex("/api"), None, &[])], policy: "EXACT" },
    ])];
    show("S2", &s2, req("GET", "http://svc.ns:8080/api", &[]), None);
    // S3: method vs header
    let s3 = vec![one(vec![], vec![
        Rule { matches: vec![mr(pfx("/"), Some("GET"), &[])], policy: "METHOD" },
        Rule { matches: vec![mr(pfx("/"), None, &[("x-canary", "1")])], policy: "HEADER" },
    ])];
    show("S3", &s3, req("GET", "http://svc.ns:8080/orders", &[("x-canary", "1")]), None);
    // S4: hostless long exact path vs wildcard-host catch-all
    let s4 = vec![
        one(vec![], vec![Rule { matches: vec![mr(ex("/orders/42"), Some("GET"), &[])], policy: "HOSTLESS" }]),
        one(vec!["*.example.com".parse().unwrap()], vec![Rule { matches: vec![], policy: "WILDCARD" }]),
    ];
    show("S4", &s4, req("GET", "http://a.example.com/orders/42", &[]), None);
    // S5: regex vs exact, same length, separate routes
    let s5 = vec![
        one(vec![], vec![Rule { matches: vec![mr(re(r"/items/\d+"), None, &[])], policy: "REGEX" }]),
        one(vec![], vec![Rule { matches: vec![mr(ex("/items/7"), None, &[])], policy: "EXACT" }]),
    ];
    show("S5", &s5, req("GET", "http://svc.ns/items/7", &[]), None);
    // S6: prefix redirect with trailing-slash trimming and query
    let s6 = vec![one(vec![], vec![Rule { matches: vec![mr(pfx("/old/"), None, &[])], policy: "R6" }])];
    show("S6", &s6, req("GET", "http://svc.ns:8080/old/a?b=1", &[]), Some("/new"));
}
