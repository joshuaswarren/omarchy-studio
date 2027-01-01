-- ardour.lua — run by ardour9-lua: a monitored stereo track with the
-- prompt-to-CLAP plugin on it, and the native-CLAP question asked first.
--
--   ardour9-lua ardour.lua SESSION_DIR STATE_FILE
--
-- Ardour has no CLAP plugin type, so the .clap is reached through the VST3 shim
-- build.sh installs. STATE_FILE is polled for "dry" (nothing inserted yet), "wet"
-- (insert the plugin) and "quit"; each change is acknowledged on stdout. The dry
-- pass has to come first: "bypass" is accepted too, but Ardour 9.11 deactivates a
-- VST3 from its process thread, and a faust2clap plugin aborts the host for that.
local dir, state = arg[1], arg[2]
local function say(...)
  print(os.date("!%Y-%m-%dT%H:%M:%SZ"), ...)
  io.stdout:flush()
end

-- LuaBridge does not enumerate its namespaces, so ask for each name by hand.
local types = {}
for _, name in ipairs({"AudioUnit", "CLAP", "LADSPA", "LV2", "LXVST", "Lua", "MacVST", "VST3", "Windows_VST"}) do
  local ok, v = pcall(function() return ARDOUR.PluginType[name] end)
  if ok and v ~= nil then types[#types + 1] = name end
  say("plugin_type", name, tostring(ok and v))
end
say("plugin_types", table.concat(types, ","))

-- A wrong name yields a nil shared pointer and create_session then falls back to
-- the dummy engine without a word, so check it.
local backend = AudioEngine:set_backend("JACK/Pipewire", "ardour", "")
assert(not backend:isnil(), "no JACK/Pipewire backend")
local s = create_session(dir, "hostload", 48000)
assert(s, "create_session failed")

local vst3
for p in ARDOUR.LuaAPI.list_plugins():iter() do
  if p.name:lower():find("g20host") or p.unique_id:lower():find("g20host") then
    say("discovered", "name=" .. p.name, "type=" .. tostring(p.type), "path=" .. tostring(p.path), "id=" .. p.unique_id)
    if p.type == ARDOUR.PluginType.VST3 then vst3 = p end
  end
end

-- Native attempt: every plugin type Ardour knows, by CLAP id and by name.
for _, name in ipairs(types) do
  for _, id in ipairs({"org.faust.g20host", os.getenv("HOME") .. "/.clap/g20host.clap"}) do
    local ok, proc = pcall(ARDOUR.LuaAPI.new_plugin, s, id, ARDOUR.PluginType[name], "")
    say("native_attempt", name, id, (ok and proc and not proc:isnil()) and "LOADED" or "refused")
  end
end
assert(vst3, "the VST3 shim was not discovered")

ARDOUR.config():set_monitoring_model(ARDOUR.MonitorModel.SoftwareMonitoring)
local track = s:new_audio_track(2, 2, ARDOUR.RouteGroup(), 1, "AAAMeasure", ARDOUR.PresentationInfo.max_order, ARDOUR.TrackMode.Normal, true):front()
track:rec_enable_control():set_value(1, PBD.GroupControlDisposition.NoGroup)
track:monitoring_control():set_value(ARDOUR.MonitorChoice.MonitorInput, PBD.GroupControlDisposition.NoGroup)

local proc
local function insert_plugin()
  proc = ARDOUR.LuaAPI.new_plugin(s, vst3.unique_id, ARDOUR.PluginType.VST3, "")
  assert(proc and not proc:isnil(), "new_plugin failed")
  assert(track:add_processor_by_index(proc, 0, nil, true) == 0, "add_processor failed")
  say("inserted", proc:display_name(), "active=" .. tostring(proc:active()),
    "latency=" .. proc:to_insert():signal_latency())
end
say("READY")

local last
while true do
  local f = io.open(state)
  local want = f and f:read("l")
  if f then f:close() end
  if want ~= last then
    if want == "wet" and not proc then insert_plugin() elseif want == "bypass" then proc:deactivate() end
    ARDOUR.LuaAPI.usleep(300000)
    say("STATE", want)
    last = want
  end
  if want == "quit" then break end
  ARDOUR.LuaAPI.usleep(100000)
end
s:save_state("")
close_session()
quit()
