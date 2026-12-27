# Table for receipts from reaper_rtl.sh results. Input lines:
#   <client> buf=N run=R secs=S quantum=Q bsize=B srate=SR | status | rtl_last=.. rtl_min=.. rtl_max=.. hits=.. miss=.. | xruns=X xrunc=Y pw_err=E links=L
# Prints one markdown row per client and quantum: the RTL of each short run, the 60 s
# run, its milliseconds, the xrun counts of the 60 s run (the client's own JACK callback,
# and the separate xrunc client), the summed pw-top ERR increases, and a status that is
# "ok" only when every run of the row was ok (otherwise each flag with its count).
function val(key,   m) { if (match($0, key "=[0-9A-Z]+")) return substr($0, RSTART + length(key) + 1, RLENGTH - length(key) - 1); return "NA" }
function ms(samples, rate) { return sprintf("%.2f", samples * 1000 / rate) }
/^(vloop|reaper) buf=/ {
  client = $1
  b = val("buf") + 0
  match($0, /run=[a-z0-9]+/); run = substr($0, RSTART + 4, RLENGTH - 4)
  bsize = val("bsize"); srate = val("srate"); last = val("rtl_last")
  xr = val("xruns"); xrc = val("xrunc"); pe = val("pw_err")
  match($0, /\| [a-zA-Z_,]+ \|/); st = substr($0, RSTART + 2, RLENGTH - 4)
  key = client SUBSEP b
  if (!(key in seen)) { seen[key] = 1; order[++n] = key }
  nflag = split(st, flags, ",")
  for (i = 1; i <= nflag; i++) if (flags[i] != "" && flags[i] != "ok") bad[key, flags[i]]++
  if (run == "x60") { x60[key] = last; xr60[key] = xr; xrc60[key] = xrc; pe60[key] = pe }
  else short[key] = (key in short && short[key] != "" ? short[key] " / " : "") last
  if (srate != "NA") rate[key] = srate
  bs[key] = bsize
}
END {
  print "| Client | Quantum | BSIZE seen by the client | RTL short runs (samples) | RTL 60 s (samples) | RTL 60 s (ms) | Xruns in 60 s: own callback / xrunc | pw-top ERR increases in 60 s | Status |"
  print "| :--- | ---: | ---: | :--- | ---: | ---: | ---: | ---: | :--- |"
  for (i = 1; i <= n; i++) {
    k = order[i]
    if (done[k]++) continue
    split(k, p, SUBSEP)
    r = (k in rate) && rate[k] != "NA" ? rate[k] + 0 : 48000
    status = "ok"
    split("NO_READY WIRE_FAILED NO_READING UNSTABLE MISSES LINKS XRUNC_FAILED", known, " ")
    for (k2 = 1; k2 <= 7; k2++) {
      f = known[k2]
      if (bad[p[1] SUBSEP p[2], f]) status = (status == "ok" ? "" : status " ") f " x" bad[p[1] SUBSEP p[2], f]
    }
    printf "| %s | %d | %s | %s | %s | %s | %s / %s | %s | %s |\n", p[1], p[2], bs[k], (k in short ? short[k] : "-"), \
      (k in x60 ? x60[k] : "-"), (k in x60 && x60[k] != "NA" ? ms(x60[k], r) : "-"), \
      (k in xr60 ? xr60[k] : "-"), (k in xrc60 ? xrc60[k] : "-"), (k in pe60 ? pe60[k] : "-"), status
  }
}
