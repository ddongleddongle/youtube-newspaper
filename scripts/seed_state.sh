#!/usr/bin/env bash
# One-off: seed the `data` branch with an existing trend.db and its archive/ JSON files.
# Usage: scripts/seed_state.sh path/to/trend.db   (run from the repo root; pushes to origin data)
set -euo pipefail

db="${1:?usage: scripts/seed_state.sh path/to/trend.db}"
[ -f "$db" ] || { echo "not found: $db" >&2; exit 1; }
repo="$(pwd)"
remote="$(git remote get-url origin)"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

cp "$db" "$tmp/trend.db"
python -m trend.export --db "$tmp/trend.db" --out "$tmp/archive" --all
cd "$tmp"
git init -q
git checkout -q -b data
git add -A
git -c user.name="seed" -c user.email="seed@localhost" commit -q -m "state seed"
git push -f "$remote" HEAD:data
echo "seeded origin/data from $db"
