#!/bin/sh
set -eu

repo_root=$(CDPATH='' cd -- "$(dirname -- "$0")/../.." && pwd)
config=${AGENTOPS_WEB_CONFIG:-"$HOME/.config/agent-ops/web.json"}

if [ ! -r "$config" ]; then
    echo "Agent Ops web: config not found: $config" >&2
    exit 69
fi

cd "$repo_root"
exec sh ./scripts/agentops_bd.sh web serve --config "$config"
