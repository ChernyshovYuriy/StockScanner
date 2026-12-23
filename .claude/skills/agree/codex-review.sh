#!/usr/bin/env bash
# Asks Codex, read-only, to review a plan (or, with --diff, the uncommitted code against it).
# Usage: codex-review.sh [--diff] <plan.md> <review.json> [session id of an earlier round]
set -euo pipefail

subject="the plan"
if [ "${1:-}" = "--diff" ]; then
  subject="the uncommitted changes (git diff HEAD, and untracked files) to the files the plan names, ignoring other uncommitted work, against the plan"
  shift
fi
plan=$1
out=$2
session=${3:-}

here=$(cd "$(dirname "$0")" && pwd)
cd "$here/../../.."
[ -f "$plan" ] || { echo "no such plan: $plan" >&2; exit 2; }
[ ! -e "$out" ] || { echo "already exists: $out" >&2; exit 2; }

prompt="You are the independent reviewer of a change to this Python paper-trading and research project. Review $subject in $plan. Follow CLAUDE.md and AGENTS.md.
Check the claims against the code. Look for wrong assumptions, broken existing behavior, lost data, look-ahead in backtests, services colliding on a database, missing tests, and simpler ways.
Put in objections only what must be fixed before going on; everything else goes in suggestions. Answer 'agree' only when there are no objections.
Read only files of this repository. Do not open .env, data/, cache/, logs/, out/, home folders or credentials, nor saved RBC reports or real-account holdings anywhere. Do not change any file."

events=$(mktemp)
trap 'rm -f "$events"' EXIT
options=(--json --output-schema "$here/review-schema.json" -o "$out" -c 'sandbox_mode="read-only"' -c 'approval_policy="never"')
if [ -n "$session" ]; then
  codex exec resume "${options[@]}" "$session" "$prompt" </dev/null >"$events" || { tail -5 "$events" >&2; exit 1; }
else
  codex exec "${options[@]}" "$prompt" </dev/null >"$events" || { tail -5 "$events" >&2; exit 1; }
fi

python3 - "$out" "$events" <<'PY'
import json, sys
review = json.load(open(sys.argv[1]))
if (review["verdict"] == "agree") == bool(review["objections"]):
    sys.exit("the verdict does not match the objections: not an agreement")
for line in open(sys.argv[2]):
    event = json.loads(line)
    if event.get("type") == "thread.started":
        print("session", event["thread_id"])
print(json.dumps(review, indent=2, ensure_ascii=False))
PY
