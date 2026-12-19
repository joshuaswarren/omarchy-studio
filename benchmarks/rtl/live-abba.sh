#!/usr/bin/env bash
# Run benchmarks/rtl/live_abba.py on a host that does not have the package installed.
#
#   live-abba.sh OUTDIR [live_abba.py args...]
#
# `omarchy-studio on` copies its tuning files from /usr/lib/omarchy-studio/rt/, which only
# exists when the package is installed. This stages exactly those six files from the repo,
# runs the ladder with the repo's CLI, and always removes what it staged, so a measurement
# host needs no package and no plugin dependencies. If the payload dir already exists it is used
# as it is, and never removed, when all six files are byte-identical to the repo's (a package
# install or an earlier staging owns it); if any differs or is missing it refuses and touches nothing.
#
# Env: LIVE_ABBA_XRUNC (path to a built xrunc, required), LIVE_ABBA_SUDO (default "sudo -n"),
# OMARCHY_STUDIO_RT_DIR and LIVE_ABBA_PY (test overrides).
set -u
here=$(cd "$(dirname "$0")" && pwd)
pkg=$(cd "$here/../../packaging/omarchy-studio-base" && pwd)
rt=${OMARCHY_STUDIO_RT_DIR:-/usr/lib/omarchy-studio/rt}
sudo_cmd=${LIVE_ABBA_SUDO-sudo -n}
out=${1:?usage: live-abba.sh OUTDIR [live_abba.py args...]}
shift
xrunc=${LIVE_ABBA_XRUNC:?set LIVE_ABBA_XRUNC to a built benchmarks/rtl/xrunc}

pairs="rt-99-sysctl.conf:99-omarchy-studio-sysctl.conf
rt-99-audio-limits.conf:99-omarchy-studio-audio-limits.conf
rt-60-audio.rules:60-omarchy-studio-audio.rules
rt-rtirq.conf:rtirq.conf
rt-audio-rt.slice:audio-rt.slice
rt-studio-ai.slice:studio-ai.slice"

if [ -e "$rt" ]; then
  for pair in $pairs; do
    cmp -s "$pkg/${pair%%:*}" "$rt/${pair##*:}" || {
      echo "live-abba.sh: $rt exists and ${pair##*:} differs from the repo's or is missing; refusing" >&2
      exit 2
    }
  done
else
  parent_made=0
  [ -e "$(dirname "$rt")" ] || parent_made=1
  unstage() {
    $sudo_cmd rm -rf "$rt"
    [ "$parent_made" = 1 ] && $sudo_cmd rmdir "$(dirname "$rt")" 2>/dev/null
    return 0
  }
  trap unstage EXIT
  for pair in $pairs; do
    $sudo_cmd install -Dm644 "$pkg/${pair%%:*}" "$rt/${pair##*:}" || exit 3
  done
fi

# A cgroup kill sends SIGTERM to this shell and to the ladder at once. The ladder turns it into a
# clean teardown that still needs the payload, so this shell ignores TERM/HUP (the ladder installs
# its own handlers) and unstages (when it staged) only after the ladder has exited.
trap '' TERM HUP
"${LIVE_ABBA_PY:-$here/live_abba.py}" --cli "$pkg/omarchy-studio" --xrunc "$xrunc" --out "$out" "$@"
exit $?
