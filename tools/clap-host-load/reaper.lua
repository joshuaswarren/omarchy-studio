-- reaper.lua — run by `reaper -nosplash -new reaper.lua`: a monitored stereo
-- track, and the prompt-to-CLAP plugin added to it on request.
--
-- HL_STATE is polled for "dry" (nothing inserted yet), "wet" (insert the CLAP)
-- and "quit"; every step is appended to HL_LOG.
local state, logfile = os.getenv("HL_STATE"), os.getenv("HL_LOG")
local function say(...)
  local f = assert(io.open(logfile, "a"))
  local row = {os.date("!%Y-%m-%dT%H:%M:%SZ")}
  for _, v in ipairs({...}) do row[#row + 1] = tostring(v) end
  f:write(table.concat(row, "\t"), "\n")
  f:close()
end

say("reaper", reaper.GetAppVersion())
for _, k in ipairs({"MODE", "IDENT_IN", "BSIZE", "SRATE"}) do
  local _, v = reaper.GetAudioDeviceInfo(k)
  say("device", k, v)
end

reaper.InsertTrackAtIndex(0, false)
local track = reaper.GetTrack(0, 0)
reaper.GetSetMediaTrackInfo_String(track, "P_NAME", "AAAMeasure", true)
reaper.SetMediaTrackInfo_Value(track, "I_RECINPUT", 1024) -- stereo pair, inputs 1/2
reaper.SetMediaTrackInfo_Value(track, "I_RECMON", 1)
reaper.SetMediaTrackInfo_Value(track, "I_RECARM", 1)
say("READY")

local last
local function loop()
  local f = io.open(state)
  local want = f and f:read("l")
  if f then f:close() end
  if want ~= last then
    if want == "wet" then
      local fx = reaper.TrackFX_AddByName(track, "CLAP: g20host", false, -1)
      local _, name = reaper.TrackFX_GetFXName(track, fx, "")
      local _, ident = reaper.TrackFX_GetNamedConfigParm(track, fx, "fx_ident")
      local _, kind = reaper.TrackFX_GetNamedConfigParm(track, fx, "fx_type")
      local _, pdc = reaper.TrackFX_GetNamedConfigParm(track, fx, "pdc")
      say("inserted", "fx=" .. fx, name, "type=" .. kind, "ident=" .. ident, "latency=" .. pdc)
    end
    say("STATE", want)
    last = want
  end
  if want == "quit" then
    reaper.Main_SaveProjectEx(0, os.getenv("HL_PROJECT"), 0)
    reaper.Main_OnCommand(40004, 0) -- File: Quit REAPER
    return
  end
  reaper.defer(loop)
end
loop()
