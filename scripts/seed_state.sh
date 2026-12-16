#!/usr/bin/env bash
# One-off: seed the `data` branch with an existing trend.db and its archive/ JSON files.
# Usage: scripts/seed_state.sh path/to/trend.db   (run from the repo root; pushes to origin data)
# Refuses if origin already has a `data` branch, unless FORCE=1.
set -euo pipefail

db="${1:?usage: scripts/seed_state.sh path/to/trend.db}"
[ -f "$db" ] || { echo "not found: $db" >&2; exit 1; }
remote="$(git remote get-url origin)"

rc=0
git ls-remote --exit-code --heads origin data >/dev/null || rc=$?
if [ "$rc" -eq 0 ] && [ "${FORCE:-}" != "1" ]; then
  echo "origin already has a data branch; rerun with FORCE=1 to overwrite it" >&2
  exit 1
elif [ "$rc" -ne 0 ] && [ "$rc" -ne 2 ]; then
  echo "git ls-remote failed ($rc)" >&2
  exit 1
fi

tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

python3 -m trend.export --db "$db" --out "$tmp/archive" --all
gzip -9 -c "$db" > "$tmp/trend.db.gz"
cd "$tmp"
git init -q
git checkout -q -b data
git add -A
git -c user.name="seed" -c user.email="seed@localhost" commit -q -m "state seed"
git push -f "$remote" HEAD:data
echo "seeded origin/data from $db"
