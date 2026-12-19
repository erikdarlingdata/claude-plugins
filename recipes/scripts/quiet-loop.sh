#!/bin/bash
# Runs a one-shot watcher again while it reports "nothing yet", so a quiet watcher
# costs the session no turn. Exits with the watcher's own output and exit code on the
# first real event or error, or with exit 3 and "LOOP_CAP" after MAX_HOURS (default 12).
#
# Usage: quiet-loop.sh <quiet-rule> -- <watcher command...>
#   rc3      exit code 3 means nothing yet
#   timeout  exit code 0 with a last output line of TIMEOUT means nothing yet
# A {SINCE} argument becomes the UTC start of the previous round minus 5 minutes.
# Rounds shorter than MIN_ROUND_SECONDS (default 60) wait out the rest, so a watcher
# that returns at once does not spin.
rule="$1"; shift
[ "$1" = "--" ] && shift
case "$rule" in rc3|timeout) ;; *) echo "quiet-loop: unknown rule '$rule'" >&2; exit 2 ;; esac
[ $# -gt 0 ] || { echo "quiet-loop: no watcher command" >&2; exit 2; }

utc_minus() {  # minutes -> ISO UTC; BSD date, then GNU date
  date -u -v-"$1"M +%Y-%m-%dT%H:%M:%SZ 2>/dev/null || date -u -d "-$1 min" +%Y-%m-%dT%H:%M:%SZ
}

max=${MAX_SECONDS:-$(( ${MAX_HOURS:-12} * 3600 ))}
min_round=${MIN_ROUND_SECONDS:-60}
start=$(date +%s)
since=$(utc_minus 15)
out=$(mktemp "${TMPDIR:-/tmp}/quietloop.XXXXXX")
trap 'rm -f "$out"' EXIT

while :; do
  round_start=$(date +%s)
  round=$(utc_minus 5)
  args=()
  for a in "$@"; do args+=("${a//\{SINCE\}/$since}"); done
  "${args[@]}" > "$out" 2>&1
  rc=$?
  quiet=0
  case "$rule" in
    rc3) [ $rc -eq 3 ] && quiet=1 ;;
    timeout) [ $rc -eq 0 ] && [ "$(grep -v '^[[:space:]]*$' "$out" | tail -1)" = "TIMEOUT" ] && quiet=1 ;;
  esac
  if [ $quiet -eq 0 ]; then
    cat "$out"
    exit $rc
  fi
  since="$round"
  now=$(date +%s)
  if [ $(( now - start )) -ge "$max" ]; then
    tail -2 "$out"
    echo "LOOP_CAP after $(( (now - start) / 60 )) min, last round quiet"
    exit 3
  fi
  left=$(( min_round - (now - round_start) ))
  [ $left -gt 0 ] && sleep "$left"
done
