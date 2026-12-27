-- Omarchy Studio REAPER round-trip latency driver, for a headless REAPER.
--
-- Builds the probe track (record input = device input pair 1/2, monitor on, armed,
-- JS: omarchy_rtl_probe), starts the transport half a second after the script
-- begins (commands issued during REAPER's own startup are dropped), then logs the
-- probe's counters once a second until RTL_SECS have passed and writes a DONE
-- line. It never quits REAPER: the caller stops the process after DONE (the
-- project is dirty, so quitting would prompt).
--
-- Environment: RTL_LOG (output path), RTL_SECS (run length, default 8),
-- RTL_SRATE (project sample rate, default: the device's), RTL_PLAY (1 = play,
-- default 1), RTL_RECORD (1 = record instead of play; RTL_RECORD_PATH keeps the
-- files off the project), RTL_PERFFLAGS (optional I_PERFFLAGS for the probe track).

local log = assert(io.open(os.getenv("RTL_LOG") or "/tmp/omarchy-rtl.log", "w"))
local function w(fmt, ...) log:write(string.format(fmt, ...), "\n"); log:flush() end
local secs = tonumber(os.getenv("RTL_SECS") or "8")

w("reaper %s", reaper.GetAppVersion())
for _, k in ipairs({"MODE", "IDENT_IN", "IDENT_OUT", "BSIZE", "SRATE", "BPS"}) do
  local ok, v = reaper.GetAudioDeviceInfo(k)
  w("device %s %s %s", k, tostring(ok), tostring(v))
end
local _, bsize = reaper.GetAudioDeviceInfo("BSIZE")
local _, dsrate = reaper.GetAudioDeviceInfo("SRATE")
-- A project whose rate differs from the device makes REAPER prompt before the
-- transport starts, so match the project to the device (RTL_SRATE overrides).
local srate = tonumber(os.getenv("RTL_SRATE") or "") or tonumber(dsrate) or 48000
reaper.GetSetProjectInfo(0, "PROJECT_SRATE", srate, true)
reaper.GetSetProjectInfo(0, "PROJECT_SRATE_USE", 1, true)
w("project_srate %d use %d", reaper.GetSetProjectInfo(0, "PROJECT_SRATE", 0, false),
  reaper.GetSetProjectInfo(0, "PROJECT_SRATE_USE", 0, false))

reaper.InsertTrackAtIndex(0, false)
local tr = reaper.GetTrack(0, 0)
reaper.GetSetMediaTrackInfo_String(tr, "P_NAME", "RTL probe", true)
reaper.SetMediaTrackInfo_Value(tr, "I_RECINPUT", 1024) -- stereo input 1/2
reaper.SetMediaTrackInfo_Value(tr, "I_RECMON", 1) -- monitor input through the FX chain
reaper.SetMediaTrackInfo_Value(tr, "I_RECARM", 1)
local pf = tonumber(os.getenv("RTL_PERFFLAGS") or "")
if pf then reaper.SetMediaTrackInfo_Value(tr, "I_PERFFLAGS", pf) end
local fx = reaper.TrackFX_AddByName(tr, "JS: omarchy_rtl_probe", false, -1)
assert(fx >= 0, "JS: omarchy_rtl_probe is not in the Effects directory")
w("perfflags %d track_channels %d", reaper.GetMediaTrackInfo_Value(tr, "I_PERFFLAGS"),
  reaper.GetMediaTrackInfo_Value(tr, "I_NCHAN"))
-- The harness wires the loop only after this line, so the device and the project are
-- in their final state and the transport is about to run.
w("READY")

local play = os.getenv("RTL_PLAY") ~= "0"
local record = os.getenv("RTL_RECORD") == "1"
local transport_started = false
local function start_transport()
  if not play then return end
  reaper.SetEditCurPos(0, false, false)
  if record then
    reaper.GetSetProjectInfo_String(0, "RECORD_PATH", os.getenv("RTL_RECORD_PATH") or "/tmp", true)
    reaper.Main_OnCommand(1013, 0) -- Transport: Record
  else
    reaper.Main_OnCommand(1007, 0) -- Transport: Play
  end
end

-- slider5..11 of the JSFX (0-based FX parameter indices 4..10): last, min, max,
-- hits, miss, sent, inpeak. For JSFX, TrackFX_GetParam returns the slider's
-- actual value in its declared range (checked against
-- TrackFX_GetFormattedParamValue on a live instance).
local function counters()
  local v = {}
  for i = 1, 7 do
    local val, lo = reaper.TrackFX_GetParam(tr, fx, i + 3)
    assert(lo == 0, "unexpected JSFX parameter range")
    v[i] = val
  end
  return math.floor(v[1] + 0.5), math.floor(v[2] + 0.5), math.floor(v[3] + 0.5),
    math.floor(v[4] + 0.5), math.floor(v[5] + 0.5), math.floor(v[6] + 0.5), v[7]
end
local function line()
  local last, lo, hi, hits, miss, sent, inpeak = counters()
  return string.format("last=%d min=%d max=%d hits=%d miss=%d sent=%d inpeak=%.3f", last, lo, hi, hits,
    miss, sent, inpeak)
end

local t0 = reaper.time_precise()
local next_line = t0
local function loop()
  local now = reaper.time_precise()
  if not transport_started and now - t0 >= 0.5 then
    start_transport()
    transport_started = true
  end
  if now >= next_line then
    w("t=%.1f %s playstate=%d track_peak=%.3f master_peak=%.3f", now - t0, line(), reaper.GetPlayState(),
      reaper.Track_GetPeakInfo(tr, 0), reaper.Track_GetPeakInfo(reaper.GetMasterTrack(0), 0))
    next_line = next_line + 1
  end
  if now - t0 < secs then
    reaper.defer(loop)
  else
    w("RESULT bsize=%d srate=%d %s", bsize, srate, line())
    -- What REAPER tells the project the device costs (what it compensates recordings
    -- and playback with), next to the probe's measured round trip above. The ReaScript
    -- binding returns exactly two values, input and output latency in samples.
    local rin, rout = reaper.GetInputOutputLatency()
    w("reported input_samples=%s output_samples=%s output_seconds=%s n=%d", tostring(rin), tostring(rout),
      tostring(reaper.GetOutputLatency()), select("#", reaper.GetInputOutputLatency()))
    w("DONE")
    log:close()
  end
end
reaper.defer(loop)
