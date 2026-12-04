#!/usr/bin/env bash
# usage: run_gate.sh <oracle|empty|edit|nocreds>
set -uo pipefail
CASE=$1
T=<HOST>/6eb36f9e-3a22-4674-8a7b-f0e991bb82cc
W=/tmp/teresa-scout/lkchk/$CASE
rm -rf "$W" && mkdir -p "$W/logs/agent" "$W/logs/artifacts" "$W/logs/verifier" "$W/tests_det"
cp "$T/tests/test.sh" "$T/tests/test_output.py" "$W/tests_det/" && cp /tmp/teresa-scout/val/reward_det_only.toml "$W/tests_det/reward.toml"
chmod -R a+rwX "$W"

case $CASE in
  oracle|nocreds) AGENT='bash /solution/solve.sh >/dev/null' ;;
  empty) AGENT='true' ;;
  answer_only) AGENT='python3 -c "import json;json.dump({\"steps\":[{\"step_id\":1,\"source\":\"agent\",\"message\":open(\"/solution/answer.md\").read()}]},open(\"/logs/agent/trajectory.json\",\"w\"))"' ;;
  edit) AGENT='bash /solution/solve.sh >/dev/null && echo "// x" >> linkerd/http/route/src/lib.rs' ;;
esac
COLLECT='git -C /workspace/linkerd__linkerd2-proxy add -A && git -C /workspace/linkerd__linkerd2-proxy diff --cached > /logs/artifacts/agent.patch'
docker run --rm --network none -v "$T/solution:/solution:ro" -v "$W/logs:/logs" teresa-lk-env \
  bash -c "$AGENT && $COLLECT" || echo "agent step exit $?"
echo "patch_bytes=$(wc -c < "$W/logs/artifacts/agent.patch")"

if [ "$CASE" = nocreds ]; then
  docker run --rm --network none -v "$W/logs:/logs" -v "$W/tests_det:/tests:ro" teresa-lk-tests bash /tests/test.sh
  echo "test.sh exit=$? reward_json_exists=$([ -f "$W/logs/verifier/reward.json" ] && echo yes || echo no)"
  exit 0
fi
docker run --rm --network none -e JUDGE_MODEL=unused -e JUDGE_API_KEY=unused -e JUDGE_BASE_URL=http://unused \
  -v "$W/logs:/logs" -v "$W/tests_det:/tests:ro" teresa-lk-tests bash /tests/test.sh >"$W/verifier.log" 2>&1
echo "test.sh exit=$?"
cat "$W/logs/verifier/reward.json" 2>/dev/null; echo
python3 -I - "$W/logs/verifier" <<'EOF'
import json, sys, pathlib
p = pathlib.Path(sys.argv[1]) / "reward-details.json"
if p.is_file():
    d = json.loads(p.read_text())
    def walk(x):
        if isinstance(x, dict):
            if "name" in x and ("score" in x or "value" in x):
                print("  ", x.get("name"), x.get("score", x.get("value")))
            for v in x.values(): walk(v)
        elif isinstance(x, list):
            for v in x: walk(v)
    walk(d)
EOF
