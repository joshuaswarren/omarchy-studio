-- log which audio device REAPER opened
local path = os.getenv("MODE_LOG")
local t0 = reaper.time_precise()
local function q()
  if reaper.time_precise() - t0 < 3 then return reaper.defer(q) end
  local f = io.open(path, "w")
  f:write("version=" .. reaper.GetAppVersion() .. "\n")
  for _, k in ipairs({ "MODE", "IDENT_IN", "IDENT_OUT", "SRATE", "BSIZE" }) do
    local ok, v = reaper.GetAudioDeviceInfo(k, "")
    f:write(("%s=%s (%s)\n"):format(k, v, tostring(ok)))
  end
  f:write("DONE\n")
  f:close()
end
q()
