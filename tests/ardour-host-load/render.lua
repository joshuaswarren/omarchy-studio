-- render.lua — offline render leg of tests/test_clap_ardour_host_load.sh.
--
-- Runs inside `ardourX-lua` (luasession, headless, no display server). Builds
-- a SinGen (997 Hz) -> drive track, exports the same 2 s range twice through
-- the loaded plugin and prints machine-readable RESULT lines for the shell:
--
--   RENDER <tag> exit=<0|1> ardour_xruns=<n>
--   PARAM drive=<v> mix=<v>
--   RENDER_DONE
--
-- The dry leg is not a bypass: it keeps the plugin in the chain with its own
-- mix knob at 0, so both exports run through the same loaded plugin instance
-- and the difference is the drive DSP alone.
--
-- arg[1..3]: session dir, session name, export output dir.

function log(msg) io.stderr:write("RENDER: " .. msg .. "\n") end

local dir, name, outdir = arg[1], arg[2], arg[3]
assert(dir and name and outdir, "usage: render.lua <session-dir> <session-name> <outdir>")

local s = load_session(dir, name)
assert(s, 'load_session failed')
log("session loaded: " .. dir)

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
assert(drive_uid, "drive plugin not found in the Ardour plugin list")
assert(singen_id, "sine generator lua processor not found (Ardour stock scripts missing?)")
log("drive uid: " .. drive_uid)

-- Ardour 9.x binds new_audio_track's route_group as std::shared_ptr<RouteGroup>
-- (stock 9.x scripts pass ARDOUR.RouteGroup(); nil segfaults the binding),
-- while 7.x binds a raw RouteGroup* and expects nil (no RouteGroup constructor
-- is bound there, so the pcall fails and group stays nil).
local ok_group, group = pcall(ARDOUR.RouteGroup)
if not ok_group then group = nil end
local tl = Session:new_audio_track(2, 2, group, 1, 'G20Drive',
	ARDOUR.PresentationInfo.max_order, ARDOUR.TrackMode.Normal, true)
local track = tl:front()
assert(track and not track:isnil(), "track creation failed")

log("track created")
local gen = ARDOUR.LuaAPI.new_plugin(Session, singen_id, ARDOUR.PluginType.Lua, "")
assert(gen and not gen:isnil(), "SinGen insert failed")
track:add_processor_by_index(gen, 0, nil, true)
ARDOUR.LuaAPI.set_processor_param(gen, 0, 997) -- tone frequency in Hz
log("singen inserted")

local proc = ARDOUR.LuaAPI.new_plugin(Session, drive_uid, ARDOUR.PluginType.VST3, "")
assert(proc and not proc:isnil(), "drive insert failed")
log("drive instantiated")
track:add_processor_by_index(proc, 1, nil, true)
log("drive inserted")
ARDOUR.LuaAPI.set_processor_param(proc, 0, 0.9) -- drive knob (normalized)
ARDOUR.LuaAPI.set_processor_param(proc, 1, 1.0) -- mix knob: wet
log("chain inserted: SinGen -> drive")

-- 75969a1c-3133-4694-864b-a1fa50e43348 = stock "WAV @ session-rate" preset
local WAV_AT_SESSION_RATE = "75969a1c-3133-4694-864b-a1fa50e43348"
local frames = 2 * 48000

local function render(tag)
	local se = Session:simple_export()
	se:set_folder(outdir)
	se:set_name(tag)
	se:set_range(0, frames)
	se:set_preset(WAV_AT_SESSION_RATE)
	local ok = se:run_export()
	print(string.format("RENDER %s exit=%d ardour_xruns=%d", tag, ok and 0 or 1,
		Session:get_xrun_count()))
	assert(ok, "export failed: " .. tag)
end

render("wet")
ARDOUR.LuaAPI.set_processor_param(proc, 1, 0.0) -- mix knob: dry
log("mix knob now: " .. tostring(ARDOUR.LuaAPI.get_processor_param(proc, 1)))
render("dry")

print(string.format("PARAM drive=%s mix=%s",
	tostring(ARDOUR.LuaAPI.get_processor_param(proc, 0)),
	tostring(ARDOUR.LuaAPI.get_processor_param(proc, 1))))
print("RENDER_DONE")
-- end of script: luasession performs the orderly shutdown; a nonzero exit
-- code here means the script failed (assert) or the host crashed.
