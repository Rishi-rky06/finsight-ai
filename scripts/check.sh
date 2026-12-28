#!/usr/bin/env bash
# Every backend check, run side by side.  bash scripts/check.sh
cd "$(dirname "$0")/../backend" || exit 1
out=$(mktemp -d); fail=0
uv run ruff check . ../evaluation ../scripts >"$out/ruff" 2>&1 & a=$!
uv run mypy finsight finsight_mcp >"$out/mypy" 2>&1 & b=$!
uv run pytest -n 4 "$@" >"$out/pytest" 2>&1 & c=$!
wait $a || fail=1; wait $b || fail=1; wait $c || fail=1
for f in ruff mypy pytest; do echo "== $f"; tail -60 "$out/$f"; done
exit $fail
