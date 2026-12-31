-- workflow_session.lua — record a two-voice podcast call into REAPER, mix it, and
-- render it, all headless, so tools/pipe-audio/workflow_e2e.sh can verify every
-- step of docs/music-podcast-workflow.md against a real REAPER on PipeWire-JACK.
--
-- The harness starts REAPER with this script as the action argument and a private
-- PipeWire graph. Environment:
--   WF_LOG     log path; the harness waits for READY, wires the graph, touches
--              WF_GO, and waits for DONE
--   WF_SECS    seconds to record (default 6)
--   WF_PROJECT where to save the .RPP (absolute)
--   WF_RENDER  render output WAV (absolute; RENDER_FILE dir + mixdown.wav)
-- The session: track "Guest" on mono input 1, track "Host" on mono input 2, both
-- armed with software monitoring; record; then mix (Guest hard left -3 dB, Host
-- hard right +3 dB) and render the master mix as 24-bit WAV. Every step is logged
-- so the receipt can quote it; nothing here touches hardware or the user config.
-- Command-line-invoked ReaScripts run once through the main body: all waiting is
-- a defer state machine, never a blocking loop.

local function log(fmt, ...)
  local f = io.open(os.getenv("WF_LOG") or "workflow_session.log", "a")
  f:write(string.format(fmt .. "\n", ...))
  f:close()
end

local secs = tonumber(os.getenv("WF_SECS")) or 6
local project = os.getenv("WF_PROJECT")
local render = os.getenv("WF_RENDER")
local go = os.getenv("WF_GO")

log("workflow_session %s", reaper.GetAppVersion())
for _, k in ipairs({"MODE", "IDENT_IN", "IDENT_OUT", "BSIZE", "SRATE", "BPS"}) do
  local ok, v = reaper.GetAudioDeviceInfo(k)
  log("device %s %s %s", k, tostring(ok), tostring(v))
end

-- The call: one mono track per voice, straight off inputs 1/2, armed and monitored.
reaper.InsertTrackAtIndex(0, false)
reaper.InsertTrackAtIndex(1, false)
local guest_tr = reaper.GetTrack(0, 0)
local host_tr = reaper.GetTrack(0, 1)
reaper.GetSetMediaTrackInfo_String(guest_tr, "P_NAME", "Guest", true)
reaper.GetSetMediaTrackInfo_String(host_tr, "P_NAME", "Host", true)
reaper.SetMediaTrackInfo_Value(guest_tr, "I_RECINPUT", 0)   -- mono input 1
reaper.SetMediaTrackInfo_Value(host_tr, "I_RECINPUT", 1)    -- mono input 2
reaper.SetMediaTrackInfo_Value(guest_tr, "I_RECMON", 1)     -- monitor while recording
reaper.SetMediaTrackInfo_Value(host_tr, "I_RECMON", 1)
reaper.SetMediaTrackInfo_Value(guest_tr, "I_RECARM", 1)
reaper.SetMediaTrackInfo_Value(host_tr, "I_RECARM", 1)
reaper.SetMediaTrackInfo_Value(reaper.GetMasterTrack(0), "D_VOL", 1.0)

local state = "wait_go"
local t0 = reaper.time_precise()
local next_line = t0
local size, stable = 0, 0

local function file_exists(path)
  local f = io.open(path, "r")
  if f then f:close() return true end
  return false
end

local function tick()
  if state == "wait_go" then
    if reaper.time_precise() - t0 > 120 then
      log("FAIL no handshake after 120s")
      state = "done"
      return
    end
    if go and file_exists(go) then
      log("GO")
      -- Without a record path REAPER prompts instead of recording (headless: a modal
      -- that may never resolve). rtl.lua sets RECORD_PATH for the same reason.
      local media = os.getenv("WF_MEDIA") or "/tmp"
      reaper.GetSetProjectInfo_String(0, "RECORD_PATH", media, true)
      reaper.SetEditCurPos(0, false, false)
      reaper.Main_OnCommand(1013, 0) -- Transport: Record
      log("RECORD_START path=%s playstate=%d", media, reaper.GetPlayState())
      t0 = reaper.time_precise()
      state = "recording"
    end
  elseif state == "recording" then
    local now = reaper.time_precise()
    if now >= next_line then
      log("t=%.1f playstate=%d guest_peak=%.3f", now - t0, reaper.GetPlayState(),
          reaper.Track_GetPeakInfo(guest_tr, 0))
      next_line = next_line + 1
    end
    if reaper.GetPlayState() == 0 or now - t0 >= secs then
      if reaper.GetPlayState() ~= 0 then
        reaper.Main_OnCommand(1016, 0) -- Transport: Stop
      end
      log("RECORDED wall=%.2f items=%d guest_items=%d host_items=%d",
          reaper.time_precise() - t0,
          reaper.CountTrackMediaItems(guest_tr) + reaper.CountTrackMediaItems(host_tr),
          reaper.CountTrackMediaItems(guest_tr), reaper.CountTrackMediaItems(host_tr))

      -- The mix: guest hard left, 3 dB down; host hard right, 3 dB up. Verified
      -- against the render by per-channel level and spectrum, not by trusting these.
      reaper.SetMediaTrackInfo_Value(guest_tr, "D_PAN", -1.0)
      reaper.SetMediaTrackInfo_Value(guest_tr, "D_VOL", 10 ^ (-3 / 20))
      reaper.SetMediaTrackInfo_Value(host_tr, "D_PAN", 1.0)
      reaper.SetMediaTrackInfo_Value(host_tr, "D_VOL", 10 ^ (3 / 20))
      log("MIXED guest pan=-1.0 vol=%.6f host pan=1.0 vol=%.6f", 10 ^ (-3 / 20), 10 ^ (3 / 20))

      if project and #project > 0 then
        reaper.Main_SaveProjectEx(0, project, 0)
        log("SAVED %s", project)
      end

      -- The export: master mix, entire project, 48 kHz stereo 24-bit WAV (the same
      -- RENDER_CFG base64 tests/test_clap_host_matrix.sh renders), auto-closing dialog.
      reaper.GetSetProjectInfo(0, "RENDER_SETTINGS", 0, true) -- master mix
      reaper.GetSetProjectInfo(0, "RENDER_BOUNDSFLAG", 1, true) -- entire project
      reaper.GetSetProjectInfo(0, "RENDER_SRATE", 48000, true)
      reaper.GetSetProjectInfo(0, "RENDER_CHANNELS", 2, true)
      local dir = render:match("^(.*/)[^/]+$")
      reaper.GetSetProjectInfo_String(0, "RENDER_FILE", dir, true)
      reaper.GetSetProjectInfo_String(0, "RENDER_PATTERN", "mixdown", true)
      reaper.GetSetProjectInfo_String(0, "RENDER_FORMAT", "ZXZhdxgAAQ==", true)
      log("RENDER_CFG %s -> %smixdown.wav", "ZXZhdxgAAQ==", dir)
      reaper.Main_OnCommand(41824, 0) -- Render using the most recent settings (auto-close)
      t0 = reaper.time_precise()
      state = "rendering"
    end
  elseif state == "rendering" then
    if reaper.time_precise() - t0 > 120 then
      log("FAIL no render after 120s")
      state = "done"
      return
    end
    local f = io.open(render, "rb")
    if f then
      local s = f:seek("end")
      f:close()
      if s > 44 and s == size then
        stable = stable + 1
        if stable >= 6 then
          log("RENDERED %s bytes=%d", render, s)
          log("DONE")
          state = "done"
          return
        end
      else
        stable = 0
        size = s
      end
    end
  end
end

-- Every step is inside pcall so a failed API call lands in the log instead of
-- silently killing the deferred loop.
local function tick_safe()
  local ok, err = pcall(tick)
  if not ok then
    log("LUA_ERROR %s", tostring(err))
    return
  end
  if state ~= "done" then
    reaper.defer(tick_safe)
  end
end

log("READY") -- harness wires PodcastBus monitor -> in1/in2 and out1/2 -> MonitorBus here
reaper.defer(tick_safe)
