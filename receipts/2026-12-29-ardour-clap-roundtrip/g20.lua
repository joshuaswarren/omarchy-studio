-- G20: Ardour 9.10 round-trip of the prompt-generated promptgain CLAP.
-- The CLAP has no Ardour 9.10 plugin type, so it is loaded inside the
-- omarchy-clap-bridge LV2 (dlopen of the .clap itself); all audio still
-- goes through the CLAP's process().
local function log(x)
  print(x)
  io.stdout:flush()
end

local function main()
  local sdir, edir = arg[1], arg[2]
  assert(sdir and edir, "usage: g20.lua <session-dir> <export-dir>")
  local rate = 48000
  local s = create_session(sdir, "g20", rate)
  assert(s, "create_session failed")
  log("backend:" .. tostring(AudioEngine:current_backend_name()))
  log("ardour-lua-ok")

  -- stereo track: [SinGen tone] -> [omarchy-clap-bridge -> promptgain CLAP]
  local tl = Session:new_audio_track(2, 2, ARDOUR.RouteGroup(), 1, "Tone",
    ARDOUR.PresentationInfo.max_order, ARDOUR.TrackMode.Normal, true)
  assert(tl:size() == 1, "new_audio_track failed")
  local track = tl:front()

  local singen = ARDOUR.LuaAPI.new_luaproc(Session, "SinGen")
  assert(not singen:isnil(), "SinGen Lua DSP not found")
  assert(track:add_processor_by_index(singen, 0, nil, true) == 0, "SinGen insert failed")

  local bridge = ARDOUR.LuaAPI.new_plugin(Session,
    "https://github.com/joshuaswarren/omarchy-studio/lv2/clap-bridge",
    ARDOUR.PluginType.LV2, "")
  assert(bridge and not bridge:isnil(), "omarchy-clap-bridge LV2 (promptgain CLAP) not found/instantiated")
  assert(track:add_processor_by_index(bridge, 1, nil, true) == 0, "bridge insert failed")

  assert(ARDOUR.LuaAPI.set_processor_param(singen, 0, 1000), "SinGen frequency")
  assert(ARDOUR.LuaAPI.set_processor_param(singen, 1, 0), "SinGen gain 0 dBFS")

  Session:set_session_extents(Temporal.timepos_t(0), Temporal.timepos_t(2 * rate))
  Session:save_state("", false, false, false, false, false)
  log("block-size:" .. tostring(Session:get_block_size()))

  -- 1 s realtime roll through the CLAP on the Dummy engine clock
  Session:request_locate(0, false,
    ARDOUR.LocateTransportDisposition.RollIfAppropriate,
    ARDOUR.TransportRequestSource.TRS_UI)
  Session:request_roll(ARDOUR.TransportRequestSource.TRS_UI)
  ARDOUR.LuaAPI.wait_for_process_callback(math.ceil(rate / Session:get_block_size()), 60000)
  log("dsp-load-pct:" .. tostring(AudioEngine:get_dsp_load()))
  log("processed-samples:" .. tostring(AudioEngine:processed_samples()))
  log("xruns-after-realtime-roll:" .. tostring(Session:get_xrun_count()))
  Session:request_stop(false, false, ARDOUR.TransportRequestSource.TRS_UI)

  -- isolate the export window: reset the counter, export, read it back
  Session:reset_xrun_count()
  log("xruns-reset-before-export:0")

  local e = Session:simple_export()
  assert(e:set_preset("75969a1c-3133-4694-864b-a1fa50e43348"), "WAV export preset not found")
  e:set_folder(edir)
  e:set_name("g20-roundtrip")
  e:set_range(0, 2 * rate)
  assert(e:check_outputs(), "export: master bus has no outputs")
  log("freewheeling-before-export:" .. tostring(AudioEngine:freewheeling()))
  assert(e:run_export(), "export failed")
  log("freewheeling-after-export:" .. tostring(AudioEngine:freewheeling()))
  log("xruns-after-export:" .. tostring(Session:get_xrun_count()))

  e = nil; bridge = nil; singen = nil; track = nil; tl = nil
  collectgarbage()
  close_session()
  log("G20-ARDOUR-OK")
end

local ok, err = xpcall(main, debug.traceback)
if not ok then
  log("LUA-ERROR:" .. tostring(err))
  pcall(function() close_session() end)
end
io.stdout:flush()
