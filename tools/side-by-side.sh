#!/bin/sh
# Runs each argument as a shell command, all at the same time, then says how many passed and shows
# the output of each that failed. Exits with the highest status, so a killed command shows as one.
set -u
logs=$(mktemp -d)
trap 'rm -rf "$logs"' EXIT

count=0
for command in "$@"; do
    count=$((count + 1))
    (sh -c "$command" > "$logs/$count.out" 2>&1; echo $? > "$logs/$count.status") &
done
wait

number=0 passed=0 highest=0
for command in "$@"; do
    number=$((number + 1))
    status=$(cat "$logs/$number.status")
    if [ "$status" -eq 0 ]; then
        passed=$((passed + 1))
        continue
    fi
    [ "$status" -gt "$highest" ] && highest=$status
    { printf '\nfailed: %s\n' "$command"; cat "$logs/$number.out"; } >> "$logs/failures"
done

echo "$passed of $count passed"
[ "$highest" -eq 0 ] || cat "$logs/failures"
exit "$highest"
