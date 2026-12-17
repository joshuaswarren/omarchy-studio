#!/bin/bash
# One command for the Track A benchmark pass: run the harnesses, evaluate
# each gate with gate.sh, and write a receipt that carries the commands,
# exit codes and verdicts. Run it on the studio host with the loopback
# cable fitted; it needs real hardware and takes about 15 minutes.
#
#   run.sh [--tag TAG] [--out DIR] [--stages a12,a23,a32]
#
#   a12  cyclictest.sh run     -> gate A1.2 on <tag>-stress.txt
#   a23  loopback.sh $MODE     -> gate A2.3 on <tag>-results.txt
#   a32  soak.sh run $SECS     -> gate A3.2 on <tag>-soak.txt
#
# A stage passes only when its harness exits 0 AND its gate prints PASS.
# A stage not selected is reported NOT RUN and never counts as a pass.
# Exit: 0 every selected stage passed, 1 a selected stage failed, 2 usage.
#
# Env: MODE=pw (loopback mode: pw|raw)  SOAK_SECS=600  SIZES (loopback buffers,
#      default 32 64 128). Test hooks: CYCLICTEST_SH LOOPBACK_SH SOAK_SH
#      GATE_SH ENV_SH replace the scripts they name.
set -u

here=$(cd "$(dirname "$0")" && pwd)
CYCLICTEST_SH=${CYCLICTEST_SH:-$here/cyclictest/cyclictest.sh}
LOOPBACK_SH=${LOOPBACK_SH:-$here/rtl/loopback.sh}
SOAK_SH=${SOAK_SH:-$here/soak/soak.sh}
GATE_SH=${GATE_SH:-$here/gate.sh}
ENV_SH=${ENV_SH:-$here/env.sh}
MODE=${MODE:-pw}
SOAK_SECS=${SOAK_SECS:-600}
export SIZES=${SIZES:-"32 64 128"}

tag=$(date +%F)-run
out=
stages=a12,a23,a32

usage() {
  printf 'usage: run.sh [--tag TAG] [--out DIR] [--stages a12,a23,a32]\n' >&2
  exit 2
}

while [ $# -gt 0 ]; do
  case $1 in
    --tag) [ $# -ge 2 ] || usage; tag=$2; shift 2 ;;
    --out) [ $# -ge 2 ] || usage; out=$2; shift 2 ;;
    --stages) [ $# -ge 2 ] || usage; stages=$2; shift 2 ;;
    *) usage ;;
  esac
done

case $tag in
  '' | *[!A-Za-z0-9._-]*) printf 'run.sh: tag must match [A-Za-z0-9._-]+\n' >&2; exit 2 ;;
esac
IFS=, read -r -a want <<< "$stages"
[ "${#want[@]}" -gt 0 ] || usage
for s in "${want[@]}"; do
  case $s in a12 | a23 | a32) ;; *) printf 'run.sh: unknown stage %s\n' "$s" >&2; exit 2 ;; esac
done

[ -n "$out" ] || out=$here/../receipts/$tag
mkdir -p "$out" || exit 2
out=$(cd "$out" && pwd)
receipt=$out/$tag-run.md

selected() { local s; for s in "${want[@]}"; do [ "$s" = "$1" ] && return 0; done; return 1; }

{
  printf '# Benchmark run %s\n\n' "$tag"
  printf 'Started: %s\n\n## Environment\n\n```\n' "$(date -u +%FT%TZ)"
  bash "$ENV_SH" 2>&1 || printf 'env.sh exited %s\n' "$?"
  printf '```\n\n## Stages\n\n'
} > "$receipt"

overall=0
summary=

# stage <id> <gate> <evidence-file> <harness command...>
stage() {
  local id=$1 gate=$2 evidence=$3 hrc grc verdict result
  shift 3
  if ! selected "$id"; then
    printf '### %s\n\nNOT RUN\n\n' "$gate" >> "$receipt"
    summary+="NOT RUN $gate"$'\n'
    return
  fi
  (cd "$out" && "$@") > "$out/$tag-$id-harness.log" 2>&1
  hrc=$?
  verdict=$(bash "$GATE_SH" "$gate" "$evidence" 2>&1)
  grc=$?
  if [ "$hrc" -eq 0 ] && [ "$grc" -eq 0 ]; then result=PASS; else result=FAIL; overall=1; fi
  {
    printf '### %s: %s\n\n' "$gate" "$result"
    printf -- '- harness: `%s` (exit %s, log `%s`)\n' "$*" "$hrc" "$tag-$id-harness.log"
    printf -- '- gate: `gate.sh %s %s` (exit %s)\n' "$gate" "$(basename "$evidence")" "$grc"
    printf '\n```\n%s\n```\n\n' "$verdict"
  } >> "$receipt"
  summary+="$result $gate (harness exit $hrc, gate exit $grc)"$'\n'
}

stage a12 A1.2 "$out/$tag-stress.txt" bash "$CYCLICTEST_SH" run "$tag"
stage a23 A2.3 "$out/$tag-results.txt" bash "$LOOPBACK_SH" "$MODE" "$tag"
soak_cmd() { bash "$SOAK_SH" run "$SOAK_SECS" "$tag" 2>&1 | tee "$tag-soak.txt"; return "${PIPESTATUS[0]}"; }
stage a32 A3.2 "$out/$tag-soak.txt" soak_cmd

if [ "$overall" -eq 0 ]; then final=PASS; else final=FAIL; fi
{
  printf '## Verdict\n\n```\n%s```\n\n%s: every selected stage %s.\n' \
    "$summary" "$final" "$([ "$overall" -eq 0 ] && echo passed || echo "must pass; at least one did not")"
  printf 'Finished: %s\n' "$(date -u +%FT%TZ)"
} >> "$receipt"

printf '%s' "$summary"
printf '%s receipt=%s\n' "$final" "$receipt"
exit "$overall"
