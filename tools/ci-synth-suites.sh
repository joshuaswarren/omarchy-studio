#!/usr/bin/env bash
# CI helper for .github/workflows/synth-pipeline.yml: the shell suites that
# skip without CLAP headers and cargo, each failing the job when it skips.
# Run as a non-root user — the studio CLI suite checks that unreadable files
# block writes, which root cannot observe.
set -eo pipefail
cd "$(dirname "$0")/.." || exit 1
logs=$(mktemp -d /tmp/synth-suites.XXXXXX)
trap 'rm -rf "$logs"' EXIT
for t in test_studio_cli.sh test_clap_render.sh test_clap_safety.sh \
         test_asan_sweep.sh test_clap_render_profile.sh test_drum1983.sh; do
  log="$logs/$t.log"
  bash "tests/$t" > "$log" 2>&1 || { grep -E '^FAIL|wanted|got' "$log" | head -40; exit 1; }
  grep -q SKIPPED "$log" && { echo "$t skipped: the toolchain it needs is gone"; exit 1; }
  tail -1 "$log"
done
