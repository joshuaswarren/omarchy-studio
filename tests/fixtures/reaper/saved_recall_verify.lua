-- Verify one saved prompt-built CLAP project after reopening it in a new
-- headless REAPER process. The project is passed to REAPER before this script.
-- Environment:
--   STATUS        result log written by this script
--   EXPECTED_TSV  index/name/value/min/max rows captured before saving
--   RENDER_DIR    directory for post-save.wav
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

local function configure_render(render_dir, pattern)
  reaper.GetSetProjectInfo(0, "RENDER_SETTINGS", 0, true)
  reaper.GetSetProjectInfo(0, "RENDER_BOUNDSFLAG", 0, true)
  reaper.GetSetProjectInfo(0, "RENDER_STARTPOS", 0, true)
  reaper.GetSetProjectInfo(0, "RENDER_ENDPOS", 1, true)
  reaper.GetSetProjectInfo(0, "RENDER_CHANNELS", 2, true)
  reaper.GetSetProjectInfo(0, "RENDER_SRATE", 48000, true)
  reaper.GetSetProjectInfo(0, "RENDER_TAILFLAG", 0, true)
  reaper.GetSetProjectInfo(0, "RENDER_ADDTOPROJ", 0, true)
  assert(reaper.GetSetProjectInfo_String(0, "RENDER_FILE", render_dir, true))
  assert(reaper.GetSetProjectInfo_String(0, "RENDER_PATTERN", pattern, true))
end

local function read_expected(path)
  local rows = {}
  for line in io.lines(path) do
    local index, name, value, lo, hi = string.match(line, "^(%d+)\t(.+)\t(.+)\t(.+)\t(.+)$")
    assert(index, "malformed expected parameter row: " .. line)
    rows[#rows + 1] = {
      index = tonumber(index),
      name = name,
      value = tonumber(value),
      lo = tonumber(lo),
      hi = tonumber(hi),
    }
  end
  assert(#rows > 0, "no expected parameter rows in " .. path)
  return rows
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
      w("VERIFY_FAIL timed out waiting for render %s", path)
      quit()
    else
      reaper.defer(poll)
    end
  end
  reaper.defer(poll)
end

local function main()
  local tol = tonumber(os.getenv("PARAM_TOL") or "1e-5")
  local expected = read_expected(assert(os.getenv("EXPECTED_TSV"), "EXPECTED_TSV missing"))
  local render_dir = assert(os.getenv("RENDER_DIR"), "RENDER_DIR missing")
  local post_wav = render_dir .. "/post-save.wav"
  local tr = reaper.GetTrack(0, 0)
  assert(tr, "reopened project has no track 1")
  assert(reaper.TrackFX_GetCount(tr) == 1,
    string.format("reopened project has %d track FX, expected exactly 1", reaper.TrackFX_GetCount(tr)))
  local fx = 0

  -- State restoration is normally complete by the first defer tick, but wait
  -- long enough for a host that queues restored CLAP state through the audio thread.
  local started = reaper.time_precise()
  local function check_params_body()
    if reaper.time_precise() - started < 0.75 then
      reaper.defer(check_params)
      return
    end
    local count = reaper.TrackFX_GetNumParams(tr, fx)
    assert(count == #expected,
      string.format("parameter count changed after reopen: got %d expected %d", count, #expected))
    for row = 1, #expected do
      local e = expected[row]
      local _, name = reaper.TrackFX_GetParamName(tr, fx, e.index)
      local value, lo, hi = reaper.TrackFX_GetParam(tr, fx, e.index)
      assert(name == e.name,
        string.format("parameter %d name changed: got %q expected %q", e.index, name, e.name))
      assert(math.abs(value - e.value) <= tol,
        string.format("parameter %d %s differs after reopen: got %.12g expected %.12g tolerance %.3g",
          e.index, name, value, e.value, tol))
      assert(math.abs(lo - e.lo) <= tol and math.abs(hi - e.hi) <= tol,
        string.format("parameter %d %s range changed after reopen", e.index, name))
      w("RECALLED_PARAM index=%d name=%s value=%.12g expected=%.12g tolerance=%.3g",
        e.index, name, value, e.value, tol)
    end
    w("PARAMETERS_MATCH count=%d tolerance=%.3g", count, tol)

    configure_render(render_dir, "post-save")
    w("RENDER_POSTSAVE_START path=%s", post_wav)
    reaper.Main_OnCommand(41824, 0) -- render using current settings, auto-close
    wait_for_wav(post_wav, 10, function(size)
      w("RENDER_POSTSAVE_DONE path=%s bytes=%d", post_wav, size)
      w("VERIFY_DONE")
      quit()
    end)
  end
  function check_params()
    local ok_deferred, err_deferred = xpcall(check_params_body, debug.traceback)
    if not ok_deferred then
      w("VERIFY_FAIL %s", tostring(err_deferred))
      quit()
    end
  end
  reaper.defer(check_params)
end

local ok, err = xpcall(main, debug.traceback)
if not ok then
  w("VERIFY_FAIL %s", tostring(err))
  quit()
end
