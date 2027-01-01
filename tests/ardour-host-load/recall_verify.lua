-- recall_verify.lua — reopen leg of tests/test_clap_ardour_saved_recall.sh.
--
-- Runs inside a NEW `ardourX-lua` process against a session another process
-- saved. Walks the reopened track's processors until it finds the drive VST3,
-- compares every parameter against the pre-save TSV within PARAM_TOL, and only
-- then renders post-save.wav through the restored plugin.
--
-- Environment:
--   EXPECTED_TSV  index<TAB>value rows captured before the save
--   PARAM_TOL     numeric parameter tolerance (default 1e-5)
--   RENDER_DIR    directory for post-save.wav and defaults.wav
--   RENDER        1 (default) to render, 0 to only check the recalled values
--   DEFAULTS      semicolon-separated <index>=<normalized value> rows with the
--                 DSP's declared init values; renders defaults.wav right after
--                 post-save.wav so the shell can prove the restored state is
--                 distinguishable from the plugin defaults
--
-- Prints machine-readable lines for the shell:
--   RECALLED_PARAM index=<n> value=<v> expected=<v> tolerance=<v>
--   PARAMETERS_MATCH count=<n> tolerance=<v>
--   RENDER post-save exit=<0|1>
--   RENDER defaults exit=<0|1>
--   VERIFY_DONE
-- A parameter mismatch prints VERIFY_FAIL and exits non-zero (luasession
-- prints the lua error and returns 1).

function log(msg) io.stderr:write("RECALL_VERIFY: " .. msg .. "\n") end

local dir, snapshot = arg[1], arg[2]
local outdir = arg[3]
assert(dir and snapshot, "usage: recall_verify.lua <session-dir> <snapshot> [outdir]")

local tol = tonumber(os.getenv("PARAM_TOL") or "1e-5")
local expected_tsv = assert(os.getenv("EXPECTED_TSV"), "EXPECTED_TSV missing")
local render = (os.getenv("RENDER") or "1") ~= "0"

local function fail(fmt, ...)
	local msg = string.format(fmt, ...)
	print("VERIFY_FAIL " .. msg)
	io.stdout:flush()
	error(msg, 0)
end

local rows = {}
for line in io.lines(expected_tsv) do
	local index, value = string.match(line, "^(%d+)\t(.+)$")
	assert(index, "malformed expected parameter row: " .. line)
	rows[#rows + 1] = { index = tonumber(index), value = tonumber(value) }
end
if #rows == 0 then
	fail("no expected parameter rows in %s", expected_tsv)
end

local s = load_session(dir, snapshot)
if not s then
	fail("could not open session %s snapshot %s", dir, snapshot)
end
log("session loaded: " .. dir .. " snapshot " .. snapshot)

-- Find the drive VST3 processor on the reopened track. Display names differ
-- between Ardour versions ("drive" / "VST3: drive"), so match on the plugin
-- name, exactly like the host-load render leg does. The match must be unique:
-- binding by "last match wins" would silently assert against a different
-- processor if a second track ever carried a drive-named plugin.
local found = {}
for tr in Session:get_tracks():iter() do
	local saw_end = false
	for i = 0, 255 do
		local p = tr:nth_processor(i)
		if not p or p:isnil() then
			saw_end = true
			break
		end
		local ok, nm = pcall(function() return p:display_name() end)
		if not ok or not nm then
			ok, nm = pcall(function() return p:name() end)
		end
		if ok and nm and string.find(string.lower(tostring(nm)), "drive") then
			found[#found + 1] = {
				proc = p,
				where = string.format("track=%s processor=%d", tostring(tr:name()), i),
			}
		end
	end
	assert(saw_end, "processor enumeration did not end within 256 entries on "
		.. tostring(tr:name()))
end
if #found == 0 then
	fail("drive processor not found in the reopened session")
end
if #found > 1 then
	local where_list = {}
	for _, f in ipairs(found) do where_list[#where_list + 1] = f.where end
	fail("drive processor is ambiguous in the reopened session: %s",
		table.concat(where_list, ", "))
end
local proc, where = found[1].proc, found[1].where
log("drive processor: " .. tostring(where))

for _, row in ipairs(rows) do
	local value = ARDOUR.LuaAPI.get_processor_param(proc, row.index)
	if math.abs(value - row.value) > tol then
		fail("parameter %d differs after reopen: got %.12g expected %.12g tolerance %.3g",
			row.index, value, row.value, tol)
	end
	print(string.format("RECALLED_PARAM index=%d value=%.12g expected=%.12g tolerance=%.3g",
		row.index, value, row.value, tol))
end
print(string.format("PARAMETERS_MATCH count=%d tolerance=%.3g", #rows, tol))

if render then
	assert(outdir, "RENDER=1 needs an output directory")
	-- 75969a1c-3133-4694-864b-a1fa50e43348 = stock "WAV @ session-rate" preset
	local WAV_AT_SESSION_RATE = "75969a1c-3133-4694-864b-a1fa50e43348"
	local function export(tag)
		local se = Session:simple_export()
		se:set_folder(outdir)
		se:set_name(tag)
		se:set_range(0, 2 * 48000)
		se:set_preset(WAV_AT_SESSION_RATE)
		local ok = se:run_export()
		print(string.format("RENDER %s exit=%d ardour_xruns=%d", tag, ok and 0 or 1, Session:get_xrun_count()))
		assert(ok, "export failed: " .. tag)
	end

	-- Render first: the plugin still holds the values the reopened session gave it.
	export("post-save")

	-- Then put every parameter back to the DSP's declared init value and render
	-- again: the shell compares the two so that matching post-save against
	-- pre-save cannot pass vacuously. Each set must be accepted and read back,
	-- or a silent refusal would leave defaults.wav a second post-save render
	-- and the separation gate would fail for the wrong reason.
	local defaults = os.getenv("DEFAULTS")
	if defaults and defaults ~= "" then
		for pair in string.gmatch(defaults, "[^;]+") do
			local index, value = string.match(pair, "^%s*(%d+)%s*=%s*(.-)%s*$")
			assert(index and tonumber(value), "bad DEFAULTS pair: " .. tostring(pair))
			index, value = tonumber(index), tonumber(value)
			assert(ARDOUR.LuaAPI.set_processor_param(proc, index, value),
				string.format("set_processor_param(%d, %.12g) refused for the defaults render",
					index, value))
			local back = ARDOUR.LuaAPI.get_processor_param(proc, index)
			assert(math.abs(back - value) <= tol,
				string.format("default did not stick for parameter %d: got %.12g target %.12g",
					index, back, value))
		end
		export("defaults")
	end
end

print("VERIFY_DONE")
-- end of script: luasession performs the orderly shutdown; a nonzero exit
-- code means the script failed (assert/VERIFY_FAIL) or the host crashed.
