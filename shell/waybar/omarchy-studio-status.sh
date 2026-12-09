#!/bin/bash
# Omarchy Studio Waybar status (issue #3): quantum, sample rate, xrun count
# and the ear meter reading, as one Waybar custom-module JSON line.
#
# Inputs (defaults in parentheses, overridable for headless tests):
#   --settings-file F  pw-metadata -n settings output (pipe: pw-metadata -n settings)
#   --top-file F       pw-top -b -n 2 output          (pipe: pw-top -b -n 2)
#   --meter-file F     the ear feed's last meter line (optional; the serve
#                      mode's JSON as written, one line per window)
#   --state-file F     the previous run's state file (xrun deltas need the
#                      last ERR total; the script stores it here)
#
# Output: one JSON object per invocation:
#   {"text": "512@48k 0x", "tooltip": "...", "class": "ok|xrun|offline"}
# class=xrun when the ERR delta is nonzero, offline when PipeWire is
# unreachable or the inputs are empty.
set -u

settings_file=/dev/null
top_file=/dev/null
meter_file=/dev/null
state_file=/tmp/omarchy-studio-waybar-state

while [ $# -gt 0 ]; do
  case "$1" in
    --settings-file) settings_file=$2; shift 2;;
    --top-file) top_file=$2; shift 2;;
    --meter-file) meter_file=$2; shift 2;;
    --state-file) state_file=$2; shift 2;;
    *) printf 'unknown argument %s\n' "$1" >&2; exit 2;;
  esac
done

# pw-metadata -n settings prints `key = value` lines for the clock params;
# the forced quantum/rate ride clock.force-quantum / clock.force-rate and the
# running values ride clock.quantum / clock.rate.
read_param() { # $1=file $2=key: prints the value or nothing
  [ -f "$1" ] || return 0
  sed -n "s/^[[:space:]]*$2 = \\([^ ]*\\).*$/\\1/p" "$1" | tail -1
}

quantum=$(read_param "$settings_file" clock.force-quantum)
[ -n "$quantum" ] && [ "$quantum" != 0 ] || quantum=$(read_param "$settings_file" clock.quantum)
rate=$(read_param "$settings_file" clock.force-rate)
[ -n "$rate" ] && [ "$rate" != 0 ] || rate=$(read_param "$settings_file" clock.rate)

if [ -z "$quantum" ] || [ -z "$rate" ]; then
  printf '{"text": "no pipewire", "tooltip": "PipeWire settings unavailable", "class": "offline"}\n'
  exit 0
fi

# pw-top -b -n 2 prints snapshots whose ERR column (column 9, 1-based after
# S ID) is cumulative per node; the header rows shift columns, so only
# rows with a numeric node ID count. The xrun count for the interval is
# the cumulative total minus the stored previous run's total.
err_total() {
  # pw-top -b -n 2 prints two snapshots of the same nodes: the LAST value
  # per node ID is the current cumulative ERR (summing every row would
  # double-count the overlap).
  awk 'NF >= 10 && $2 ~ /^[0-9]+$/ { last[$2] = $9 } END { for (id in last) total += last[id]; print total + 0 }' "$1"
}
prev_total=0
[ -f "$state_file" ] && prev_total=$(cat "$state_file" 2>/dev/null || echo 0)
cur_total=$(err_total "$top_file")
xruns=$((cur_total - prev_total))
printf '%s\n' "$cur_total" > "$state_file"

meter_text=""
meter_class=""
if [ -s "$meter_file" ]; then
  # The ear feed's last JSON line: pull momentary_lufs and true_peak_dbtp.
  last_meter=$(tail -1 "$meter_file")
  mlufs=$(printf '%s' "$last_meter" | grep -oE '"momentary_lufs": *-?[0-9.]+' | grep -oE -- '-?[0-9.]+$')
  mtp=$(printf '%s' "$last_meter" | grep -oE '"true_peak_dbtp": *(-?[0-9.]+|null)' | grep -oE -- '(-?[0-9.]+|null)$')
  if [ -n "$mlufs" ]; then
    meter_text=" ${mlufs} LUFS"
    [ "$mtp" = null ] && mtp="-inf"
    meter_text=" ${mlufs} LUFS ${mtp} dBTP"
    meter_class=", \"meter\": {\"lufs\": ${mlufs}, \"dbtp\": ${mtp}}"
  fi
fi

class=ok
[ "$xruns" -gt 0 ] 2>/dev/null && class=xrun
# Waybar audio convention: the rate in k (48000 -> 48k, 44100 -> 44.1k).
rate_k=$((rate / 1000))
rate_frac=$((rate % 1000))
if [ "$rate_frac" -eq 0 ]; then rate_text="${rate_k}k"; else rate_text="${rate_k}.$((rate_frac / 100))k"; fi
text="${quantum}@${rate_text} ${xruns}x${meter_text}"
tooltip="quantum ${quantum} samples, rate ${rate} Hz
xruns this interval: ${xruns} (cumulative ${cur_total})"
[ -n "$meter_text" ] && tooltip="${tooltip}
ear: ${meter_text}"
tooltip=${tooltip//$'\n'/\\n}
printf '{"text": "%s", "tooltip": "%s", "class": "%s"%s}\n' \
  "$text" "$tooltip" "$class" "$meter_class"
