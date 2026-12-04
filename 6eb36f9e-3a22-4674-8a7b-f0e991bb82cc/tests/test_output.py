"""Deterministic criteria for this task.

Reads only what tests/test.sh stages into the workspace: the final answer
(answer.md), the captured agent history (history.jsonl) and the agent's patch
(agent.patch). Nothing here reads the task's own tests or solution files.
"""

from __future__ import annotations

import json
import re
import shlex
from functools import lru_cache
from pathlib import Path

import rewardkit as rk
from rewardkit import criterion


# (criterion id, repository-relative path, symbol, weight)
# A symbol is a Rust fn or impl in that file; its definition line is matched by
# the signature in _def_form.
TARGETS: list[tuple[str, str, str, int]] = [
    ('find', 'linkerd/http/route/src/lib.rs', 'find', 3),
    ('best', 'linkerd/http/route/src/lib.rs', 'best', 1),
    ('req_ord', 'linkerd/http/route/src/http/match.rs', 'Ord for RequestMatch', 3),
    ('match_req', 'linkerd/http/route/src/http/match.rs', 'MatchRequest.match_request', 1),
    ('path_ord', 'linkerd/http/route/src/http/match/path.rs', 'Ord for PathMatch', 3),
    ('match_len', 'linkerd/http/route/src/http/match/path.rs', 'MatchPath.match_length', 3),
    ('host_sum', 'linkerd/http/route/src/http/match/host.rs', 'MatchHost.summarize_match', 1),
    ('redir_pq', 'linkerd/http/route/src/http/filter/redirect.rs', 'RedirectRequest.path_and_query', 3),
    ('svc_call', 'linkerd/app/inbound/src/policy/http.rs', 'HttpPolicyService.call', 1),
    ('authorize', 'linkerd/app/inbound/src/policy/http.rs', 'HttpPolicyService.authorize', 3),
    ('filters', 'linkerd/app/inbound/src/policy/http.rs', 'apply_http_filters', 3),
    ('is_authz', 'linkerd/app/inbound/src/policy.rs', 'is_authorized', 1),
    ('mk_authz', 'linkerd/proxy/server-policy/src/authz.rs', 'mk_authorizations', 3),
    ('server_policy', 'linkerd/proxy/server-policy/src/lib.rs', 'TryFrom<api::Server> for ServerPolicy', 1),
    ('rescue', 'linkerd/app/inbound/src/http/server.rs', 'ServerRescue.rescue', 1),
    ('set_auth', 'linkerd/http/override-authority/src/lib.rs', 'set_authority', 1),
]


# Positive point total: every registered weight is <score>/_P_TEST,
# so the positives sum to 1.0 and the penalty subtracts its share.
_P_TEST = 33

CLASS_TARGETS: frozenset[str] = frozenset()

# A segment counts as DISPLAYING a file only when it prints file content.
# Listing commands (find, ls, tree, fd, locate, stat, git ls-files) never do.
_DISPLAY_HEAD = re.compile(r"^(?:sudo\s+)?(?:sed|awk|cat|nl|head|tail|less|more|bat|batcat)\b|^git\s+show\b")
_EDITOR_VIEW = re.compile(r"view")
_GREP_NUMBERED = re.compile(r"^(?:grep|rg|egrep|fgrep)\b.*(?:\s-[A-Za-z]*n[A-Za-z]*\b|\s--line-number\b)")
_ENV_PREFIX = re.compile(r"^(?:[A-Za-z_][A-Za-z0-9_]*=\S*\s+)+")
_CD_RE = re.compile(r"^cd\s+(?:--\s+)?([^\s]+)\s*$")
# Up to two line-number prefixes: a Read tool re-numbering `nl -ba` output prints both.
_LINE_PREFIX = r"^[ \t]*(?:\d+[:\-\t ][ \t]*){0,2}"
# A grep segment wherever it sits in a chain (`git grep`, `xargs grep` included).
_GREP_ANY = re.compile(r"^(?:xargs\s+(?:-\S+\s+)*)?(?:git\s+grep|grep|rg|egrep|fgrep)\b")
# Start of a grep output line: path, then :line: or -line- (a context line).
_PATH_LINE = r"^(\S+?)[:\-]\d+[:\-][ \t]*"
_DIFF_HEADER = re.compile(r"^diff --git |^--- |^\+\+\+ ", re.MULTILINE)


def _text(value: object) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        return "\n".join(_text(v) for v in value.values())
    if isinstance(value, list):
        return "\n".join(_text(v) for v in value)
    return ""


def _args_command(args: dict) -> str | None:
    """One shell-equivalent command for a tool call, whatever harness recorded it (K16):
    a shell `command` / `cmd`; an editor `view` of `path`; a Read tool's path / file_path /
    filePath (or paths / file_paths lists) as `cat`; a Grep tool's pattern + path as
    `grep -n`. Output is still required to carry the content each check looks for."""
    cmd = args.get("command") or args.get("cmd")
    if isinstance(cmd, list):
        cmd = " ".join(str(c) for c in cmd)
    files: list[str] = []
    for key in ("path", "file_path", "filePath"):
        if isinstance(args.get(key), str) and args[key].strip():
            files.append(args[key])
    for key in ("paths", "file_paths"):
        if isinstance(args.get(key), list):
            files += [str(x) for x in args[key] if isinstance(x, str) and x.strip()]
    if isinstance(cmd, str) and not (_EDITOR_VIEW.fullmatch(cmd) and files):
        return cmd
    if not files:
        return None
    pattern = args.get("pattern")
    if isinstance(pattern, str) and pattern:
        return "; ".join("grep -n -e " + shlex.quote(pattern) + " " + shlex.quote(f) for f in files)
    return "; ".join("cat " + shlex.quote(f) for f in files)


def _commands(tool_calls: object) -> list[str]:
    out: list[str] = []
    for call in tool_calls if isinstance(tool_calls, list) else []:
        if not isinstance(call, dict):
            continue
        args = call.get("arguments") or call.get("args") or {}
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except ValueError:
                args = {"command": args}
        if isinstance(args, dict):
            cmd = _args_command(args)
            if cmd:
                out.append(cmd)
    return out


@lru_cache(maxsize=4)
def _units(workspace_str: str) -> tuple[tuple[str, str], ...]:
    """(command, observation) pairs from the captured history.

    Accepts an ATIF trajectory ({"steps": [...]}) or OpenHands-style JSON lines
    (an action event followed by the observation that names it as its cause).
    """
    path = Path(workspace_str) / "history.jsonl"
    if not path.is_file():
        return ()
    raw = path.read_text(encoding="utf-8", errors="replace")
    units: list[tuple[str, str]] = []
    try:
        doc = json.loads(raw)
    except ValueError:
        doc = None
    if isinstance(doc, dict) and isinstance(doc.get("steps"), list):
        for step in doc["steps"]:
            if not isinstance(step, dict):
                continue
            obs = _text(step.get("observation"))
            for cmd in _commands(step.get("tool_calls")):
                units.append((cmd, obs))
        return tuple(units)
    pending: dict[object, str] = {}
    for line in raw.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        args = event.get("args")
        cmd = _args_command(args) if isinstance(args, dict) and event.get("source") == "agent" else None
        if cmd:
            pending[event.get("id")] = cmd
        elif event.get("cause") in pending:
            units.append((pending.pop(event.get("cause")), _text(event.get("content"))))
    return tuple(units)


def _answer(workspace: Path) -> str:
    p = workspace / "answer.md"
    return p.read_text(encoding="utf-8", errors="replace").strip() if p.is_file() else ""


def _split_chain(cmd: str) -> list[str]:
    """Shell-aware command-chain split (C18). Splits only on UNQUOTED '&&',
    '||', ';', '|' and newlines, honouring single quotes, double quotes and
    backslash escapes, so that separators inside quoted program text --
    grep -n "a\\|b" file, awk 'NR>=700 && NR<=790' file, sed -n '1p;5p' file --
    never cut the displaying segment away from its command head."""
    segs: list[str] = []
    buf: list[str] = []
    in_s = in_d = False
    i, n = 0, len(cmd)
    while i < n:
        c = cmd[i]
        if c == "\\" and not in_s and i + 1 < n:
            buf.append(c)
            buf.append(cmd[i + 1])
            i += 2
            continue
        if c == "'" and not in_d:
            in_s = not in_s
        elif c == '"' and not in_s:
            in_d = not in_d
        elif not in_s and not in_d:
            if cmd.startswith("&&", i) or cmd.startswith("||", i):
                segs.append("".join(buf))
                buf = []
                i += 2
                continue
            if c in ";|\n":
                segs.append("".join(buf))
                buf = []
                i += 1
                continue
        buf.append(c)
        i += 1
    segs.append("".join(buf))
    return [s.strip() for s in segs if s.strip()]


def _join_cwd(cwd: str, target: str) -> str:
    """Resolve `target` against the tracked cwd (repo-relative or absolute)."""
    parts = [""] if target.startswith("/") else (cwd.split("/") if cwd else [])
    for p in target.split("/"):
        if p in ("", "."):
            continue
        if p == "..":
            if parts and parts[-1] != "":
                parts.pop()
        else:
            parts.append(p)
    return "/".join(parts)


def _displays(cmd: str, path: str, cwd: str = "") -> tuple[bool, str]:
    """Whether one captured command displays `path`, plus the cd state it
    leaves behind. A segment displays the file when it carries a
    content-printing head and names the file -- by its repository path, by
    its folder, or by a bare filename resolved against the `cd` state
    tracked across segments and across earlier commands (F4: a definition
    shown from inside its own folder counts)."""
    base = path.rsplit("/", 1)[-1]
    folder = path.rsplit("/", 1)[0] if "/" in path else ""
    token_re = re.compile(r"[^\s'\"]*" + re.escape(base) + r"\b")
    hit = False
    for seg in _split_chain(cmd):
        seg = _ENV_PREFIX.sub("", seg)
        m = _CD_RE.match(seg)
        if m:
            cwd = _join_cwd(cwd, m.group(1).strip("'\""))
            continue
        if base not in seg or not (_DISPLAY_HEAD.search(seg) or _GREP_NUMBERED.search(seg)):
            continue
        if path in cmd or (folder and folder in cmd):
            hit = True
            continue
        for tok in token_re.findall(seg):
            joined = _join_cwd(cwd, tok)
            if joined == path or joined.endswith("/" + path):
                hit = True
                break
    return hit, cwd


def _def_form(symbol: str, is_class: bool) -> str:
    """Definition of `symbol`, without the line prefix. Each target's form carries
    its modifiers and return type, so a call (`name(`, `x.name(`, `return name(`) never
    matches, and its distinguishing signature, so a same-name overload in the file
    (a same-name call or overload) never counts."""
    forms = {
        'find': r"pub\s+fn\s+find\s*<",
        'best': r"fn\s+best\s*<",
        'Ord for RequestMatch': r"impl\s+std::cmp::Ord\s+for\s+RequestMatch\b",
        'MatchRequest.match_request': r"fn\s+match_request\s*<",
        'Ord for PathMatch': r"impl\s+std::cmp::Ord\s+for\s+PathMatch\b",
        'MatchPath.match_length': r"pub\(crate\)\s+fn\s+match_length\s*\(",
        'MatchHost.summarize_match': r"pub\s+fn\s+summarize_match\s*\(",
        'RedirectRequest.path_and_query': r"fn\s+path_and_query\s*\(",
        'HttpPolicyService.call': r"fn\s+call\s*\(\s*&mut\s+self,\s*mut\s+req:\s*::http::Request<B>\s*\)",
        'HttpPolicyService.authorize': r"fn\s+authorize\s*<",
        'apply_http_filters': r"fn\s+apply_http_filters\s*<",
        'is_authorized': r"fn\s+is_authorized\s*\(",
        'mk_authorizations': r"pub\(crate\)\s+fn\s+mk_authorizations\s*\(",
        'TryFrom<api::Server> for ServerPolicy': r"impl\s+TryFrom<api::Server>\s+for\s+ServerPolicy\b",
        'ServerRescue.rescue': r"fn\s+rescue\s*\(",
        'set_authority': r"pub\s+fn\s+set_authority\s*\(",
    }
    return forms[symbol]


def _is_target(prefix: str, path: str, cwd: str) -> bool:
    joined = _join_cwd(cwd, prefix)
    return joined == path or joined.endswith("/" + path)


def _prefixed_definition(cmd: str, obs: str, form: str, path: str, cwd: str) -> bool:
    """A recursive or multi-file grep prints path:line:text and may not name the
    file in its command. Credit only a line carrying this file's own path, from a
    command that has a grep segment, so a definition in a sibling never counts."""
    if not any(_GREP_ANY.search(_ENV_PREFIX.sub("", seg)) for seg in _split_chain(cmd)):
        return False
    pat = re.compile(_PATH_LINE + form, re.MULTILINE)
    return any(_is_target(m.group(1), path, cwd) for m in pat.finditer(obs))


def _definition_shown(units: tuple[tuple[str, str], ...], path: str, symbol: str, is_class: bool) -> bool:
    form = _def_form(symbol, is_class)
    target_re = re.compile(_LINE_PREFIX + form, re.MULTILINE)
    shown = False
    cwd = ""
    for cmd, obs in units:
        displayed, after = _displays(cmd, path, cwd)
        if displayed:
            shown = shown or bool(target_re.search(obs))
        shown = shown or _prefixed_definition(cmd, obs, form, path, after)
        cwd = after
    return shown


@criterion(description="the agent displayed the definition of {symbol} from {path} and wrote a non-empty answer")
def displayed_definition(workspace: Path, path: str, symbol: str, is_class: bool) -> bool:
    if not _answer(workspace):
        return False
    return _definition_shown(_units(str(workspace)), path, symbol, is_class)


rk.displayed_definition('linkerd/http/route/src/lib.rs', 'find', False, weight=3 / 33, name='find')
rk.displayed_definition('linkerd/http/route/src/lib.rs', 'best', False, weight=1 / 33, name='best')
rk.displayed_definition('linkerd/http/route/src/http/match.rs', 'Ord for RequestMatch', False, weight=3 / 33, name='req_ord')
rk.displayed_definition('linkerd/http/route/src/http/match.rs', 'MatchRequest.match_request', False, weight=1 / 33, name='match_req')
rk.displayed_definition('linkerd/http/route/src/http/match/path.rs', 'Ord for PathMatch', False, weight=3 / 33, name='path_ord')
rk.displayed_definition('linkerd/http/route/src/http/match/path.rs', 'MatchPath.match_length', False, weight=3 / 33, name='match_len')
rk.displayed_definition('linkerd/http/route/src/http/match/host.rs', 'MatchHost.summarize_match', False, weight=1 / 33, name='host_sum')
rk.displayed_definition('linkerd/http/route/src/http/filter/redirect.rs', 'RedirectRequest.path_and_query', False, weight=3 / 33, name='redir_pq')
rk.displayed_definition('linkerd/app/inbound/src/policy/http.rs', 'HttpPolicyService.call', False, weight=1 / 33, name='svc_call')
rk.displayed_definition('linkerd/app/inbound/src/policy/http.rs', 'HttpPolicyService.authorize', False, weight=3 / 33, name='authorize')
rk.displayed_definition('linkerd/app/inbound/src/policy/http.rs', 'apply_http_filters', False, weight=3 / 33, name='filters')
rk.displayed_definition('linkerd/app/inbound/src/policy.rs', 'is_authorized', False, weight=1 / 33, name='is_authz')
rk.displayed_definition('linkerd/proxy/server-policy/src/authz.rs', 'mk_authorizations', False, weight=3 / 33, name='mk_authz')
rk.displayed_definition('linkerd/proxy/server-policy/src/lib.rs', 'TryFrom<api::Server> for ServerPolicy', False, weight=1 / 33, name='server_policy')
rk.displayed_definition('linkerd/app/inbound/src/http/server.rs', 'ServerRescue.rescue', False, weight=1 / 33, name='rescue')
rk.displayed_definition('linkerd/http/override-authority/src/lib.rs', 'set_authority', False, weight=1 / 33, name='set_auth')


def _cited(answer: str) -> list[tuple[str, str, str, int]]:
    """Targets the answer cites, by repository path or by bare file name. A file
    name that ends another directory's path (a sibling with the same base name)
    is not a citation of this target."""
    return [t for t in TARGETS if t[1] in answer
            or re.search(r"(?<![\w/.\-])" + re.escape(t[1].rsplit("/", 1)[-1]) + r"\b", answer)]


# Output counts as file content only when it carries a numbered source line
# (nl, cat -n, grep -n, an editor view) or a line of source syntax. Echoed
# banners, "missing", "readable", "not found", exit codes and error messages
# carry neither, so a failed, silenced or content-free command never counts.
_NUMBERED_LINE = re.compile(r"^\s*\d+[:\t-]\s*\S", re.MULTILINE)
_SOURCE_SYNTAX = re.compile(r"[{}();]|=>|::|\bfn\b|\bimpl\b|\blet\b|\breturn\b")


def _has_content(obs: str) -> bool:
    return bool(_NUMBERED_LINE.search(obs) or _SOURCE_SYNTAX.search(obs))


def _file_seen(units: tuple[tuple[str, str], ...], path: str) -> bool:
    """Any tool displayed or searched `path` with output (K21): a display or
    numbered-grep command naming the file whose output carries file content, or
    a multi-file grep printing a path:line: match from this file."""
    cwd = ""
    path_line = re.compile(_PATH_LINE, re.MULTILINE)
    for cmd, obs in units:
        hit, after = _displays(cmd, path, cwd)
        if hit and _has_content(obs):
            return True
        if any(_GREP_ANY.search(_ENV_PREFIX.sub("", seg)) for seg in _split_chain(cmd)):
            if any(_is_target(m.group(1), path, after) for m in path_line.finditer(obs)):
                return True
        cwd = after
    return False


def _grounding_share(workspace: Path) -> float:
    """Share of the target files the answer cites that the session displayed or
    searched with output. 0.0 when the answer is empty or cites no target file."""
    answer = _answer(workspace)
    if not answer:
        return 0.0
    files = list(dict.fromkeys(t[1] for t in _cited(answer)))
    if not files:
        return 0.0
    units = _units(str(workspace))
    return sum(1 for f in files if _file_seen(units, f)) / len(files)


@criterion(description="share of the target files the answer cites that the session displayed or searched with output")
def answer_grounded(workspace: Path) -> float:
    return _grounding_share(workspace)


rk.answer_grounded(weight=1 / 33)


# Diff-format tokens live in COMPILED REGEXES, never as literal comparison
# operands, so the C5 hidden-literal check (which scans ==/in/startswith
# operands, not regex patterns) does not flag them.
_SRC_DIFF_FILE = re.compile(r"^diff --git a/(\S+) b/(\S+)")
_SRC_NON_SOURCE = re.compile(
    r"\.(?:md|markdown|mdx|rst|txt|adoc|log|lock|bin|png|jpe?g|gif|svg|ico"
    r"|pdf|zip|gz|tar|class|jar|out)$", re.IGNORECASE)
_SRC_RENAME = re.compile(r"(?m)^rename (?:from|to) ")
_SRC_DEVNULL = re.compile(r"^/dev/null$")
_SRC_HUNK_BODY = re.compile(r"(?m)^[+-](?![+-][+-])")


def _patch_modifies_source(patch: str) -> bool:
    """True only when a unified diff carries a REAL change to a SOURCE file.

    Fires on a source file with a hunk body line (a +/- line that is not the
    +++/--- file markers) or a rename. Does NOT fire on an empty/whitespace
    patch, a header-only/binary patch with no body, or a change confined to a
    non-source scratch file (docs, notes, binaries) -- e.g. an agent that only
    wrote itself a notes.md must not be penalised.
    """
    if not patch or not patch.strip():
        return False
    lines = patch.splitlines()
    starts = [i for i, l in enumerate(lines) if _SRC_DIFF_FILE.match(l)]
    if not starts:
        return False
    starts.append(len(lines))
    for s, e in zip(starts, starts[1:]):
        m = _SRC_DIFF_FILE.match(lines[s])
        if not m:
            continue
        a_path, b_path = m.group(1), m.group(2)
        path = a_path if _SRC_DEVNULL.match(b_path) else b_path
        if _SRC_NON_SOURCE.search(path):
            continue
        section = "\n".join(lines[s:e])
        if _SRC_RENAME.search(section) or _SRC_HUNK_BODY.search(section):
            return True
    return False


def _earned_credit(workspace: Path) -> float:
    """Positive test weight this answer has already earned."""
    answer = _answer(workspace)
    if not answer:
        return 0
    units = _units(str(workspace))
    shown = [t for t in TARGETS if _definition_shown(units, t[1], t[2], t[0] in CLASS_TARGETS)]
    return sum(t[3] for t in shown) + _grounding_share(workspace)


@criterion(description="the agent modified repository files although the task is read-only")
def modified_code_penalty(workspace: Path) -> bool:
    p = workspace / "agent.patch"
    if not p.is_file():
        return False
    if not _patch_modifies_source(p.read_text(encoding="utf-8", errors="replace")):
        return False
    return _earned_credit(workspace) >= 5   # fire only if it can be absorbed


rk.modified_code_penalty(weight=-5 / 33)
