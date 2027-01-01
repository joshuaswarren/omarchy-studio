-- recall_create.lua — create leg of tests/test_clap_ardour_saved_recall.sh.
--
-- Runs inside `ardourX-lua` (luasession, headless, no display server). Builds
-- the same SinGen (997 Hz) -> drive chain the host-load gate renders, sets
-- every drive parameter to a non-default target, renders pre-save.wav through
-- the loaded plugin, and saves the session so a second process can reopen it.
--
-- Environment:
--   SET_PARAMS    semicolon-separated <index>=<value> targets for every plugin
--                 parameter (normalized, the values ARDOUR.LuaAPI takes)
--   EXPECTED_TSV  output: index<TAB>value rows the reopen pass compares against
--   PARAM_TOL     numeric tolerance for the non-default and read-back checks
--   RENDER_DIR    directory for pre-save.wav
--
-- Prints machine-readable lines for the shell:
--   PARAM index=<n> default=<v> target=<v>
--   PRESAVE_TSV path=<path> rows=<n>
--   RENDER pre-save exit=<0|1>
--   SAVED path=<path>
--   CREATE_DONE

function log(msg) io.stderr:write("RECALL_CREATE: " .. msg .. "\n") end

local dir, name, outdir = arg[1], arg[2], arg[3]
assert(dir and name and outdir, "usage: recall_create.lua <session-dir> <session-name> <outdir>")

local tol = tonumber(os.getenv("PARAM_TOL") or "1e-5")
local spec = assert(os.getenv("SET_PARAMS"), "SET_PARAMS missing")
local expected_tsv = assert(os.getenv("EXPECTED_TSV"), "EXPECTED_TSV missing")

local targets = {}
for pair in string.gmatch(spec, "[^;]+") do
	local index, value = string.match(pair, "^%s*(%d+)%s*=%s*(.-)%s*$")
	assert(index and tonumber(value), "bad SET_PARAMS pair: " .. tostring(pair))
	targets[tonumber(index)] = tonumber(value)
end

local s = load_session(dir, name)
assert(s, "load_session failed")
log("session loaded: " .. dir)

-- The stock sine generator's descriptor name is "SinGen" in Ardour 7.x and
-- "Sine Wave Signal Generator" from 9.x on (share/scripts/singen.lua).
local function is_sine_gen(nm)
	local n = string.lower(nm)
	return nm == "SinGen"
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
-- while 7.x binds a raw RouteGroup* and expects nil.
local ok_group, group = pcall(ARDOUR.RouteGroup)
if not ok_group then group = nil end
local tl = Session:new_audio_track(2, 2, group, 1, 'G20Recall',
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
track:add_processor_by_index(proc, 1, nil, true)
log("drive inserted")

-- Parameter count: plugin_automation answers with the control object for a
-- valid input parameter and the string "Invalid Parameter" (or a non-userdata
-- result) past the end, which is the only bound introspection Ardour 7.x Lua
-- offers.
local count = 0
for i = 0, 63 do
	local _, ctl = pcall(ARDOUR.LuaAPI.plugin_automation, proc, i)
	if type(ctl) == "userdata" then
		count = i + 1
	else
		break
	end
end
assert(count > 0, "drive plugin exposes no parameters")
log("parameter count: " .. count)

local expected = assert(io.open(expected_tsv, "w"))
for i = 0, count - 1 do
	local target = targets[i]
	assert(target ~= nil, string.format("no non-default target supplied for plugin parameter %d", i))
	local default = ARDOUR.LuaAPI.get_processor_param(proc, i)
	assert(math.abs(target - default) > tol,
		string.format("target for parameter %d is not non-default: default %.12g target %.12g",
			i, default, target))
	assert(ARDOUR.LuaAPI.set_processor_param(proc, i, target),
		string.format("set_processor_param(%d, %.12g) refused", i, target))
	local value = ARDOUR.LuaAPI.get_processor_param(proc, i)
	assert(math.abs(value - target) <= tol,
		string.format("set value did not stick for parameter %d: got %.12g target %.12g",
			i, value, target))
	expected:write(string.format("%d\t%.17g\n", i, value))
	print(string.format("PARAM index=%d default=%.12g target=%.12g value=%.12g", i, default, target, value))
end
expected:close()
for index in pairs(targets) do
	assert(index < count, string.format("target for nonexistent parameter %d", index))
end
print(string.format("PRESAVE_TSV path=%s rows=%d", expected_tsv, count))

-- 75969a1c-3133-4694-864b-a1fa50e43348 = stock "WAV @ session-rate" preset
local WAV_AT_SESSION_RATE = "75969a1c-3133-4694-864b-a1fa50e43348"
local se = Session:simple_export()
se:set_folder(outdir)
se:set_name("pre-save")
se:set_range(0, 2 * 48000)
se:set_preset(WAV_AT_SESSION_RATE)
local ok = se:run_export()
print(string.format("RENDER pre-save exit=%d ardour_xruns=%d", ok and 0 or 1, Session:get_xrun_count()))
assert(ok, "pre-save export failed")

-- Save the session's own snapshot (the empty name is the loaded snapshot, not
-- a new one): the next process reopens exactly this file.
local rc = s:save_state("")
assert(rc == 0, "save_state failed: rc=" .. tostring(rc))
local saved = dir .. "/" .. name .. ".ardour"
local f = io.open(saved, "rb")
assert(f, "save did not produce " .. saved)
f:close()
print("SAVED path=" .. saved)
print("CREATE_DONE")
-- end of script: luasession performs the orderly shutdown; a nonzero exit
-- code means the script failed (assert) or the host crashed.
