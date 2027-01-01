-- Create one saved-project recall fixture in headless REAPER.
-- Environment:
--   STATUS        result log written by this script
--   FXNAME        REAPER fx name, for example "CLAP: drive-effect"
--   SET_PARAMS    semicolon-separated name=value targets for every plugin param
--   INPUT_WAV     stereo WAV inserted on the track
--   SAVE_RPP      project path to save after the pre-save render
--   RENDER_DIR    directory for pre-save.wav
--   EXPECTED_TSV  captured index/name/value/min/max rows used by the recall pass
--   PARAM_TOL     numeric parameter tolerance (default 1e-5)

local status = assert(io.open(assert(os.getenv("STATUS"), "STATUS missing"), "w"))
local function w(fmt, ...)
  status:write(string.format(fmt, ...), "\n")
  status:flush()
end
local function quit()
  status:close()
  reaper.Main_OnCommand(40004, 0) -- File: Quit REAPER
end

local function parse_targets(spec)
  local out = {}
  for pair in string.gmatch(spec or "", "[^;]+") do
    local name, value = string.match(pair, "^%s*([^=]+)%s*=%s*(.-)%s*$")
    assert(name and tonumber(value), "bad SET_PARAMS pair: " .. tostring(pair))
    out[name] = tonumber(value)
  end
  return out
end

local function host_param(name)
  -- REAPER appends these wrapper controls after the plugin's own CLAP params.
  return name == "Bypass" or name == "Wet" or name == "Delta"
end

local function configure_render(render_dir, pattern)
  reaper.GetSetProjectInfo(0, "RENDER_SETTINGS", 0, true)      -- master mix
  reaper.GetSetProjectInfo(0, "RENDER_BOUNDSFLAG", 0, true)    -- custom range
  reaper.GetSetProjectInfo(0, "RENDER_STARTPOS", 0, true)
  reaper.GetSetProjectInfo(0, "RENDER_ENDPOS", 1, true)
  reaper.GetSetProjectInfo(0, "RENDER_CHANNELS", 2, true)
  reaper.GetSetProjectInfo(0, "RENDER_SRATE", 48000, true)
  reaper.GetSetProjectInfo(0, "RENDER_TAILFLAG", 0, true)
  reaper.GetSetProjectInfo(0, "RENDER_ADDTOPROJ", 0, true)
  assert(reaper.GetSetProjectInfo_String(0, "RENDER_FILE", render_dir, true))
  assert(reaper.GetSetProjectInfo_String(0, "RENDER_PATTERN", pattern, true))
end

local function wait_for_wav(path, seconds, done)
  local started = reaper.time_precise()
  local last_size = -1
  local unchanged_since = nil
  local function poll()
    local now = reaper.time_precise()
    local f = io.open(path, "rb")
    local size = nil
    if f then
      size = f:seek("end")
      f:close()
    end
    if size and size > 44 then
      if size ~= last_size then
        last_size = size
        unchanged_since = now
      elseif now - unchanged_since >= 0.5 then
        -- A finished render is not being written to: the file size has been
        -- constant for half a second of wall-clock time, not just one tick.
        done(size)
        return
      end
    else
      last_size = -1
      unchanged_since = nil
    end
    if now - started > seconds then
      error("timed out waiting for render " .. path)
    else
      reaper.defer(poll)
    end
  end
  reaper.defer(poll)
end

local function main()
  local tol = tonumber(os.getenv("PARAM_TOL") or "1e-5")
  local targets = parse_targets(assert(os.getenv("SET_PARAMS"), "SET_PARAMS missing"))
  local fxname = assert(os.getenv("FXNAME"), "FXNAME missing")
  local input_wav = assert(os.getenv("INPUT_WAV"), "INPUT_WAV missing")
  local save_rpp = assert(os.getenv("SAVE_RPP"), "SAVE_RPP missing")
  local render_dir = assert(os.getenv("RENDER_DIR"), "RENDER_DIR missing")
  local expected_tsv = assert(os.getenv("EXPECTED_TSV"), "EXPECTED_TSV missing")
  local pre_wav = render_dir .. "/pre-save.wav"

  reaper.GetSetProjectInfo(0, "PROJECT_SRATE", 48000, true)
  reaper.GetSetProjectInfo(0, "PROJECT_SRATE_USE", 1, true)
  reaper.InsertTrackAtIndex(0, false)
  local tr = reaper.GetTrack(0, 0)
  assert(tr, "could not insert track")

  local item = reaper.AddMediaItemToTrack(tr)
  local take = reaper.AddTakeToMediaItem(item)
  local source = reaper.PCM_Source_CreateFromFile(input_wav)
  assert(item and take and source, "could not create media item")
  assert(reaper.SetMediaItemTake_Source(take, source))
  reaper.SetMediaItemInfo_Value(item, "D_POSITION", 0)
  reaper.SetMediaItemInfo_Value(item, "D_LENGTH", 1)

  local fx = reaper.TrackFX_AddByName(tr, fxname, false, -1)
  assert(fx >= 0, "could not insert " .. fxname)
  w("INSERTED fixture=%s index=%d", fxname, fx)

  local count = reaper.TrackFX_GetNumParams(tr, fx)
  local initial = {}
  for i = 0, count - 1 do
    local _, name = reaper.TrackFX_GetParamName(tr, fx, i)
    local value, lo, hi = reaper.TrackFX_GetParam(tr, fx, i)
    initial[i] = {name = name, value = value, lo = lo, hi = hi}
    if not host_param(name) then
      local target = targets[name]
      assert(target ~= nil, string.format("no non-default target supplied for plugin parameter %q", name))
      assert(math.abs(target - value) > tol,
        string.format("target for %s is not non-default: initial %.12g target %.12g", name, value, target))
      reaper.TrackFX_SetParam(tr, fx, i, target)
      w("SET index=%d name=%s default=%.12g target=%.12g", i, name, value, target)
    end
  end

  -- CLAP parameter changes are delivered on the audio thread. Give the dummy
  -- audio device time to flush them before capturing the project state.
  local started = reaper.time_precise()
  local function after_param_flush_body()
    if reaper.time_precise() - started < 0.75 then
      reaper.defer(after_param_flush)
      return
    end

    local expected = assert(io.open(expected_tsv, "w"))
    for i = 0, count - 1 do
      local _, name = reaper.TrackFX_GetParamName(tr, fx, i)
      local value, lo, hi = reaper.TrackFX_GetParam(tr, fx, i)
      assert(name == initial[i].name, "parameter order changed before save at index " .. i)
      if not host_param(name) then
        assert(math.abs(value - targets[name]) <= tol,
          string.format("set value did not stick for %s: got %.12g target %.12g", name, value, targets[name]))
      end
      expected:write(string.format("%d\t%s\t%.17g\t%.17g\t%.17g\n", i, name, value, lo, hi))
      w("PRESAVE_PARAM index=%d name=%s value=%.12g min=%.12g max=%.12g", i, name, value, lo, hi)
    end
    expected:close()

    configure_render(render_dir, "pre-save")
    w("RENDER_PRESAVE_START path=%s", pre_wav)
    reaper.Main_OnCommand(41824, 0) -- render using current settings, auto-close
    wait_for_wav(pre_wav, 10, function(size)
      w("RENDER_PRESAVE_DONE path=%s bytes=%d", pre_wav, size)
      reaper.Main_SaveProjectEx(0, save_rpp, 0)
      local saved = io.open(save_rpp, "rb")
      assert(saved, "save did not produce " .. save_rpp)
      saved:close()
      w("SAVED path=%s", save_rpp)
      w("CREATE_DONE")
      quit()
    end)
  end
  function after_param_flush()
    local ok_deferred, err_deferred = xpcall(after_param_flush_body, debug.traceback)
    if not ok_deferred then
      w("CREATE_FAIL %s", tostring(err_deferred))
      quit()
    end
  end
  reaper.defer(after_param_flush)
end

local ok, err = xpcall(main, debug.traceback)
if not ok then
  w("CREATE_FAIL %s", tostring(err))
  quit()
end
