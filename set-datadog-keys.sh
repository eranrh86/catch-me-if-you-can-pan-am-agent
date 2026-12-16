#!/bin/bash
# Store the Datadog API + application keys that AI Guard needs, then restart the app.
# Keys are typed at hidden prompts: never echoed, never in shell history. Safe to re-run.
set -euo pipefail
[ -t 0 ] || { echo "Run this in a Terminal window: it needs to prompt you for the keys."; exit 1; }
trap 'echo "Failed: the secret was NOT saved (line $LINENO)."' ERR
unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN
export AWS_PROFILE="${AWS_PROFILE:-eranrh}"
aws sts get-caller-identity >/dev/null 2>&1 || { echo "AWS login expired: run  aws sso login --sso-session datadog-sso"; exit 1; }

read -rsp "Datadog API key: " DD_API_KEY; echo
read -rsp "Datadog application key: " DD_APP_KEY; echo
[ ${#DD_API_KEY} -ge 32 ] || { echo "That API key looks too short (${#DD_API_KEY} characters)."; exit 1; }
[ ${#DD_APP_KEY} -ge 32 ] || { echo "That application key looks too short (${#DD_APP_KEY} characters)."; exit 1; }

kubectl -n pan-am-agent create secret generic pan-am-agent-datadog \
  --from-literal=DD_API_KEY="$DD_API_KEY" --from-literal=DD_APP_KEY="$DD_APP_KEY" --from-literal=DD_AI_GUARD_ENABLED=true \
  --dry-run=client -o yaml | kubectl apply -f - >/dev/null
unset DD_API_KEY DD_APP_KEY
echo "Saved secret pan-am-agent/pan-am-agent-datadog. Restarting the app..."
kubectl -n pan-am-agent rollout restart deploy/pan-am-agent >/dev/null
kubectl -n pan-am-agent rollout status deploy/pan-am-agent --timeout=180s
