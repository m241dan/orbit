#!/bin/sh
# Times the hot paths' benchmarks against the baseline kept in the directory given, `.benchmarks`
# if none is: a mean more than 10% slower fails. The first run there saves the baseline; delete
# its benchmarks.json to have the next run save another. Unspread, as pytest-benchmark doesn't time
# under xdist.
set -eu
kept=${1:-.benchmarks}
baseline=$kept/benchmarks.json
mkdir -p "$kept"

time_benchmarks() {
    uv run pytest benchmarks -n 0 --benchmark-only "$@"
}

if [ -f "$baseline" ]; then
    time_benchmarks "--benchmark-compare=$baseline" --benchmark-compare-fail=mean:10%
else
    time_benchmarks "--benchmark-json=$baseline.new"
    mv "$baseline.new" "$baseline"
    echo "Saved the baseline that later runs are compared with."
fi
