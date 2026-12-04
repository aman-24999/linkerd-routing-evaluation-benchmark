"""Derive tests/test_output.py for task 6eb36f9e from the V4 grader (42cfa739).
Only TARGETS, _P_TEST, _def_form forms, the Rust source-syntax regex and the
rk.* registrations change; grounding, display parsing and the edit penalty are reused."""
import re, sys

SRC, OUT = sys.argv[1], sys.argv[2]
TARGETS = [
    ('find', 'linkerd/http/route/src/lib.rs', 'find', 3, r"pub\s+fn\s+find\s*<"),
    ('best', 'linkerd/http/route/src/lib.rs', 'best', 1, r"fn\s+best\s*<"),
    ('req_ord', 'linkerd/http/route/src/http/match.rs', 'Ord for RequestMatch', 3, r"impl\s+std::cmp::Ord\s+for\s+RequestMatch\b"),
    ('match_req', 'linkerd/http/route/src/http/match.rs', 'MatchRequest.match_request', 1, r"fn\s+match_request\s*<"),
    ('path_ord', 'linkerd/http/route/src/http/match/path.rs', 'Ord for PathMatch', 3, r"impl\s+std::cmp::Ord\s+for\s+PathMatch\b"),
    ('match_len', 'linkerd/http/route/src/http/match/path.rs', 'MatchPath.match_length', 3, r"pub\(crate\)\s+fn\s+match_length\s*\("),
    ('host_sum', 'linkerd/http/route/src/http/match/host.rs', 'MatchHost.summarize_match', 1, r"pub\s+fn\s+summarize_match\s*\("),
    ('redir_pq', 'linkerd/http/route/src/http/filter/redirect.rs', 'RedirectRequest.path_and_query', 3, r"fn\s+path_and_query\s*\("),
    ('svc_call', 'linkerd/app/inbound/src/policy/http.rs', 'HttpPolicyService.call', 1, r"fn\s+call\s*\(\s*&mut\s+self,\s*mut\s+req:\s*::http::Request<B>\s*\)"),
    ('authorize', 'linkerd/app/inbound/src/policy/http.rs', 'HttpPolicyService.authorize', 3, r"fn\s+authorize\s*<"),
    ('filters', 'linkerd/app/inbound/src/policy/http.rs', 'apply_http_filters', 3, r"fn\s+apply_http_filters\s*<"),
    ('is_authz', 'linkerd/app/inbound/src/policy.rs', 'is_authorized', 1, r"fn\s+is_authorized\s*\("),
    ('mk_authz', 'linkerd/proxy/server-policy/src/authz.rs', 'mk_authorizations', 3, r"pub\(crate\)\s+fn\s+mk_authorizations\s*\("),
    ('server_policy', 'linkerd/proxy/server-policy/src/lib.rs', 'TryFrom<api::Server> for ServerPolicy', 1, r"impl\s+TryFrom<api::Server>\s+for\s+ServerPolicy\b"),
    ('rescue', 'linkerd/app/inbound/src/http/server.rs', 'ServerRescue.rescue', 1, r"fn\s+rescue\s*\("),
    ('set_auth', 'linkerd/http/override-authority/src/lib.rs', 'set_authority', 1, r"pub\s+fn\s+set_authority\s*\("),
]
P = sum(t[3] for t in TARGETS) + 1  # + answer_grounded
PEN = 5

s = open(SRC).read()
tt = "TARGETS: list[tuple[str, str, str, int]] = [\n" + "".join(
    f"    ({a!r}, {b!r}, {c!r}, {w}),\n" for a, b, c, w, _ in TARGETS) + "]\n"
s, n = re.subn(r"TARGETS: list\[tuple\[str, str, str, int\]\] = \[\n.*?\n\]\n", lambda m: tt, s, flags=re.S); assert n == 1
s, n = re.subn(r"_P_TEST = \d+", f"_P_TEST = {P}", s); assert n == 1
forms = "    forms = {\n" + "".join(f"        {c!r}: r\"{f}\",\n" for _, _, c, _, f in TARGETS) + "    }\n"
s, n = re.subn(r"    forms = \{\n.*?\n    \}\n", lambda m: forms, s, flags=re.S); assert n == 1
s = s.replace('A symbol written Class.name is a method `name` declared in that file\'s class\n# `Class`; its definition line is matched by the signature in _def_form.',
              'A symbol is a Rust fn or impl in that file; its definition line is matched by\n# the signature in _def_form.')
s, n = re.subn(r'_SOURCE_SYNTAX = re\.compile\(r".*?"\)', lambda m: '_SOURCE_SYNTAX = re.compile(r"[{}();]|=>|::|\\bfn\\b|\\bimpl\\b|\\blet\\b|\\breturn\\b")', s); assert n == 1
regs = "".join(f"rk.displayed_definition({b!r}, {c!r}, False, weight={w} / {P}, name={a!r})\n" for a, b, c, w, _ in TARGETS)
s, n = re.subn(r"(?:rk\.displayed_definition\(.*\)\n)+", lambda m: regs, s); assert n == 1
s, n = re.subn(r"rk\.answer_grounded\(weight=1 / \d+\)", f"rk.answer_grounded(weight=1 / {P})", s); assert n == 1
s, n = re.subn(r"rk\.modified_code_penalty\(weight=-\d+ / \d+\)", f"rk.modified_code_penalty(weight=-{PEN} / {P})", s); assert n == 1
s, n = re.subn(r"return _earned_credit\(workspace\) >= \d+", f"return _earned_credit(workspace) >= {PEN}", s); assert n == 1
assert "jwt" not in s.lower() and "translator" not in s, "leftover Go target"
open(OUT, "w").write(s)
print("P_TEST =", P, "targets:", len(TARGETS))
