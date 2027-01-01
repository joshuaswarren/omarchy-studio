-- live.lua — realtime playback leg of tests/test_clap_ardour_host_load.sh.
--
-- Runs inside `ardourX-lua` (luasession) with Ardour's JACK backend on a
-- private PipeWire graph. Rolls the transport through the SinGen -> drive
-- chain, checks from inside the process that the .clap binary is mapped, and
-- stops when the shell touches the stop file:
--
--   LIVE_MAPS_CLAP <n>          mappings of drive.clap in /proc/self/maps
--   LIVE_ROLLED max_sample=<n> xruns=<n> rolling_after_stop=<bool>
--   LIVE_DONE
--
-- arg[1..3]: session dir, session name, stop-file path.

function log(msg) io.stderr:write("LIVE: " .. msg .. "\n") end

local dir, name, stopfile = arg[1], arg[2], arg[3]
assert(dir and name and stopfile, "usage: live.lua <session-dir> <session-name> <stopfile>")

local backend = AudioEngine:set_backend('JACK', 'ardour', '')
assert(backend, 'no JACK backend: ' .. tostring(AudioEngine:get_last_backend_error()))
log("JACK backend selected")

local s = load_session(dir, name)
assert(s, 'load_session failed')
log("session loaded")

-- The stock sine generator's descriptor name is "SinGen" in Ardour 7.x and
-- "Sine Wave Signal Generator" from 9.x on (share/scripts/singen.lua).
local function is_sine_gen(name)
	local n = string.lower(name)
	return name == "SinGen"
		or (string.find(n, "sine", 1, true) and string.find(n, "generator", 1, true))
end

local drive_uid, singen_id = nil, nil
for p in ARDOUR.LuaAPI.list_plugins():iter() do
	if p.type == ARDOUR.PluginType.VST3 and not drive_uid
		and string.find(string.lower(p.name), "drive") then
		drive_uid = p.unique_id
	end
	if p.type == ARDOUR.PluginType.Lua and is_sine_gen(p.name) then
		singen_id = p.unique_id
	end
end
assert(drive_uid and singen_id, "plugins missing")

-- Ardour 9.x binds new_audio_track's route_group as std::shared_ptr<RouteGroup>
-- (stock 9.x scripts pass ARDOUR.RouteGroup(); nil segfaults the binding),
-- while 7.x binds a raw RouteGroup* and expects nil.
local ok_group, group = pcall(ARDOUR.RouteGroup)
if not ok_group then group = nil end
local tl = Session:new_audio_track(2, 2, group, 1, 'G20Drive',
	ARDOUR.PresentationInfo.max_order, ARDOUR.TrackMode.Normal, true)
local track = tl:front()

log("track created")
local gen = ARDOUR.LuaAPI.new_plugin(Session, singen_id, ARDOUR.PluginType.Lua, "")
track:add_processor_by_index(gen, 0, nil, true)
ARDOUR.LuaAPI.set_processor_param(gen, 0, 997)
log("singen inserted")

local proc = ARDOUR.LuaAPI.new_plugin(Session, drive_uid, ARDOUR.PluginType.VST3, "")
log("drive instantiated")
track:add_processor_by_index(proc, 1, nil, true)
log("drive inserted")
ARDOUR.LuaAPI.set_processor_param(proc, 0, 0.9)
ARDOUR.LuaAPI.set_processor_param(proc, 1, 1.0)
log("chain live, rolling now")

Session:reset_xrun_count()
Session:request_roll(ARDOUR.TransportRequestSource.TRS_UI)

-- The shell starts the xrun counter alongside. While rolling, verify from
-- inside the process that the CLAP binary itself is mapped (the wrapper
-- loaded the gated plugin, not only the VST3 shim).
local maps_clap, max_sample = 0, 0
while not ARDOUR.LuaAPI.file_test(stopfile, ARDOUR.LuaAPI.FileTest.IsRegular) do
	ARDOUR.LuaAPI.usleep(250000)
	local maps = ARDOUR.LuaAPI.file_get_contents("/proc/self/maps")
	if maps then
		local cnt = 0
		for _ in string.gmatch(maps, "drive%.clap") do cnt = cnt + 1 end
		maps_clap = cnt
	end
	max_sample = math.max(max_sample, Session:transport_sample())
end
log("stop file seen, stopping transport")
Session:request_stop(false, false, ARDOUR.TransportRequestSource.TRS_UI)
ARDOUR.LuaAPI.usleep(500000)

print("LIVE_MAPS_CLAP " .. tostring(maps_clap))
print(string.format("LIVE_ROLLED max_sample=%d xruns=%d rolling_after_stop=%s",
	max_sample, Session:get_xrun_count(),
	tostring(Session:transport_rolling())))
print("LIVE_DONE")
