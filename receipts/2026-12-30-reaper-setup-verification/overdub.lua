-- Overdub placement: play a click item through the loop, record its return on a
-- second track, and report where REAPER put the recorded click on the timeline.
local env = os.getenv
local logp, wav, go, media = env("OD_LOG"), env("OD_WAV"), env("OD_GO"), env("OD_MEDIA")
local function w(fmt, ...)
  local f = io.open(logp, "a"); f:write(fmt:format(...) .. "\n"); f:close()
end
local SR = 48000

local function onset(item) -- timeline sample of the first sample above 0.1
  local take = reaper.GetActiveTake(item)
  local acc = reaper.CreateTakeAudioAccessor(take)
  local len = math.floor(reaper.GetMediaItemInfo_Value(item, "D_LENGTH") * SR)
  local buf, blk, found = reaper.new_array(4096), 4096, nil
  for s = 0, len - 1, blk do
    buf.clear()
    reaper.GetAudioAccessorSamples(acc, SR, 1, s / SR, blk, buf)
    for i = 1, blk do
      if math.abs(buf[i]) > 0.1 then found = s + i - 1; break end
    end
    if found then break end
  end
  reaper.DestroyAudioAccessor(acc)
  if not found then return nil end
  return reaper.GetMediaItemInfo_Value(item, "D_POSITION") * SR + found
end

reaper.GetSetProjectInfo(0, "PROJECT_SRATE", SR, true)
reaper.GetSetProjectInfo(0, "PROJECT_SRATE_USE", 1, true)
reaper.GetSetProjectInfo_String(0, "RECORD_PATH", media, true)
reaper.InsertTrackAtIndex(0, false)
reaper.InsertTrackAtIndex(1, false)
local src, rec = reaper.GetTrack(0, 0), reaper.GetTrack(0, 1)
reaper.SetOnlyTrackSelected(src)
reaper.SetEditCurPos(0, false, false)
reaper.InsertMedia(wav, 0)
reaper.SetMediaTrackInfo_Value(rec, "I_RECINPUT", 0) -- mono input 1
reaper.SetMediaTrackInfo_Value(rec, "I_RECMON", 0)   -- not monitored: no feedback
reaper.SetMediaTrackInfo_Value(rec, "B_MAINSEND", 0)
reaper.SetMediaTrackInfo_Value(rec, "I_RECARM", 1)
reaper.SetEditCurPos(0, false, false)
local _, mode = reaper.GetAudioDeviceInfo("MODE", "")
local _, bs = reaper.GetAudioDeviceInfo("BSIZE", "")
local il, ol = reaper.GetInputOutputLatency()
w("device=%s bsize=%s reported_in=%s reported_out=%s", mode, bs, tostring(il), tostring(ol))
w("READY")

local state, t0 = "wait", reaper.time_precise()
local function tick()
  local now = reaper.time_precise()
  if state == "wait" then
    local f = io.open(go, "r")
    if f then f:close(); state, t0 = "settle", now end
  elseif state == "settle" and now - t0 > 1 then
    reaper.Main_OnCommand(1013, 0) -- Transport: Record
    state, t0 = "rec", now
  elseif state == "rec" and now - t0 > 4 then
    reaper.Main_OnCommand(1016, 0) -- Transport: Stop (keeps the take)
    state, t0 = "stopped", now
  elseif state == "stopped" and now - t0 > 2 then
    local a, item = onset(reaper.GetTrackMediaItem(src, 0)), reaper.GetTrackMediaItem(rec, 0)
    local b = item and onset(item)
    if a and b then
      w("RESULT source=%.1f recorded=%.1f late_by=%.1f samples", a, b, b - a)
    else
      w("RESULT none source=%s item=%s", tostring(a), tostring(item))
    end
    w("DONE")
    return
  end
  reaper.defer(tick)
end
reaper.defer(tick)
