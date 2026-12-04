#!/usr/bin/env bash
set -euo pipefail
mkdir -p /logs/agent
cp /solution/answer.md /logs/agent/answer.md

python3 - <<'PYEOF'
import json, pathlib, subprocess

WORKDIR = '/workspace/linkerd__linkerd2-proxy'
COMMANDS = [
    "nl -ba linkerd/http/route/src/lib.rs",
    "nl -ba linkerd/http/route/src/http/match.rs",
    "nl -ba linkerd/http/route/src/http/match/path.rs",
    "sed -n '45,110p' linkerd/http/route/src/http/match/host.rs",
    "sed -n '40,200p' linkerd/http/route/src/http/filter/redirect.rs",
    "sed -n '150,400p' linkerd/app/inbound/src/policy/http.rs",
    "sed -n '170,215p' linkerd/app/inbound/src/policy.rs",
    "sed -n '75,92p' linkerd/proxy/server-policy/src/authz.rs",
    "sed -n '75,105p' linkerd/proxy/server-policy/src/http.rs",
    "sed -n '105,200p' linkerd/proxy/server-policy/src/lib.rs",
    "sed -n '75,100p' linkerd/proxy/server-policy/src/local_rate_limit.rs",
    "sed -n '178,215p' linkerd/app/inbound/src/http/server.rs",
    "sed -n '100,135p' linkerd/proxy/http/src/normalize_uri.rs",
    "sed -n '25,50p' linkerd/http/override-authority/src/lib.rs",
    "sed -n '385,400p' linkerd/app/inbound/src/detect.rs",
    "sed -n '70,180p' linkerd/app/core/src/errors/respond.rs",
]

steps = []
for i, cmd in enumerate(COMMANDS, start=1):
    proc = subprocess.run(['bash', '-c', cmd], cwd=WORKDIR, capture_output=True, text=True)
    steps.append({
        'step_id': i,
        'source': 'agent',
        'message': '',
        'tool_calls': [{'tool_call_id': 'call_%d' % i, 'function_name': 'bash', 'arguments': {'command': cmd}}],
        'observation': {'results': [{'source_call_id': 'call_%d' % i, 'content': proc.stdout}]},
    })

answer = pathlib.Path('/solution/answer.md').read_text(encoding='utf-8')
steps.append({'step_id': len(steps) + 1, 'source': 'agent', 'message': answer})
pathlib.Path('/logs/agent/trajectory.json').write_text(
    json.dumps({'schema_version': 'ATIF-v1.2', 'steps': steps}, indent=1), encoding='utf-8')
PYEOF
