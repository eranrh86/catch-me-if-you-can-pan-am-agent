#!/bin/bash
# Create the demo monitors in datadog/monitors.json (validated against the Datadog API). Safe to re-run:
# a monitor that already exists (same name, ignoring the "[Pan Am ...]" prefix) gets its message and query updated. Keys are typed at hidden prompts, never echoed.
set -euo pipefail
[ -t 0 ] || { echo "Run this in a Terminal window: it needs to prompt you for the keys."; exit 1; }
cd "$(dirname "$0")"
SITE="${DD_SITE:-datadoghq.com}"

read -rsp "Datadog API key: " DD_API_KEY; echo
read -rsp "Datadog application key: " DD_APP_KEY; echo
export DD_API_KEY DD_APP_KEY SITE

python3 - <<'EOF'
import json, os, urllib.parse, urllib.request
site, headers = os.environ["SITE"], {"Content-Type": "application/json", "DD-API-KEY": os.environ["DD_API_KEY"],
                                     "DD-APPLICATION-KEY": os.environ["DD_APP_KEY"]}
def call(method, path, body=None):
    req = urllib.request.Request(f"https://api.{site}{path}", json.dumps(body).encode() if body else None, headers, method=method)
    return json.load(urllib.request.urlopen(req, timeout=20))
def key(name):
    return name.split("] ", 1)[-1]
existing = {key(m["name"]): m for m in call("GET", "/api/v1/monitor?" + urllib.parse.urlencode({"monitor_tags": "demo:catch-me-if-you-can"}))}
for m in json.load(open("monitors.json")):
    if key(m["name"]) in existing:
        live = existing[key(m["name"])]
        if live["message"] != m["message"] or live["query"] != m["query"]:
            call("PUT", f"/api/v1/monitor/{live['id']}", {"message": m["message"], "query": m["query"]})
            print("updated", live["name"], f"https://app.{site}/monitors/{live['id']}")
        else:
            print("exists ", live["name"])
        continue
    created = call("POST", "/api/v1/monitor", m)
    print("created", m["name"], f"https://app.{site}/monitors/{created['id']}")
EOF
