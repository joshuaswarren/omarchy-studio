-- ////////////////////////////////////////////////////////////////////////////
-- REAPER project edits
--
-- Each call runs on REAPER's main thread. Resolve tracks and envelopes, make
-- the edit, and write one named Undo entry during the same ReaScript action.
-- ////////////////////////////////////////////////////////////////////////////

local section = "OmarchyStudioMCP"
local request = reaper.GetExtState(section, "request")
reaper.DeleteExtState(section, "request", false)

local args = {}
for hex in (request .. ":"):gmatch("([^:]*):") do
  args[#args + 1] = hex:gsub("(%x%x)", function(pair)
    return string.char(tonumber(pair, 16))
  end)
end

local operation = args[1]
local label = args[2]
local project = reaper.EnumProjects(-1, "")
local function track(index)
  return assert(reaper.GetTrack(project, tonumber(index)), "Track index does not exist")
end

local function envelope(index, name)
  return assert(reaper.GetTrackEnvelopeByName(track(index), name), "Envelope does not exist")
end

local function effect(index, fx_index)
  local target = track(index)
  local fx = tonumber(fx_index)
  assert(fx >= 0 and fx < reaper.TrackFX_GetCount(target), "FX index does not exist")
  return target, fx
end

local changes = {
  insert_track = function()
    local index = tonumber(args[3])
    assert(index <= reaper.CountTracks(project), "Track index is past the end of the project")
    reaper.InsertTrackAtIndex(index, true)
  end,
  set_track_gain = function()
    assert(reaper.SetMediaTrackInfo_Value(track(args[3]), "D_VOL", 10 ^ (tonumber(args[4]) / 20)))
  end,
  add_effect = function()
    local fx = reaper.TrackFX_AddByName(track(args[3]), args[4], false, -1)
    assert(fx >= 0, "REAPER could not load that FX")
    return tostring(fx)
  end,
  set_effect_parameter = function()
    local target, fx = effect(args[3], args[4])
    local parameter = tonumber(args[5])
    assert(parameter < reaper.TrackFX_GetNumParams(target, fx), "Parameter index does not exist")
    assert(reaper.TrackFX_SetParamNormalized(target, fx, parameter, tonumber(args[6])))
  end,
  insert_midi_note = function()
    local target = track(args[3])
    local start_time, end_time = tonumber(args[4]), tonumber(args[5])
    local item = assert(reaper.CreateNewMIDIItemInProj(target, start_time, end_time, false))
    local take = assert(reaper.GetActiveTake(item))
    local start_ppq = reaper.MIDI_GetPPQPosFromProjTime(take, start_time)
    local end_ppq = reaper.MIDI_GetPPQPosFromProjTime(take, end_time)
    if not reaper.MIDI_InsertNote(take, false, false, start_ppq, end_ppq, 0,
                                 tonumber(args[6]), tonumber(args[7]), false) then
      reaper.DeleteTrackMediaItem(target, item)
      error("REAPER could not insert the MIDI note")
    end
  end,
  import_media = function()
    local target = track(args[3])
    local path = args[4]
    local position = tonumber(args[5])
    local source = reaper.PCM_Source_CreateFromFile(path)
    assert(source, "REAPER could not load the media file")
    local length = reaper.GetMediaSourceLength(source, false)
    local item = assert(reaper.AddMediaItemToTrack(target), "REAPER could not add a media item")
    local take = assert(reaper.AddTakeToMediaItem(item), "REAPER could not add a take")
    assert(reaper.SetMediaItemTake_Source(take, source), "REAPER could not set the take source")
    assert(reaper.SetMediaItemPosition(item, position, false), "REAPER could not position the item")
    assert(reaper.SetMediaItemLength(item, length, false), "REAPER could not size the item")
    return tostring(reaper.GetMediaItemInfo_Value(item, "IP_ITEMNUMBER"))
  end,
  set_level_automation = function()
    local volume = envelope(args[3], "Volume")
    local time = tonumber(args[4])
    local value = reaper.ScaleToEnvelopeMode(reaper.GetEnvelopeScalingMode(volume),
                                            10 ^ (tonumber(args[5]) / 20))
    local index = reaper.GetEnvelopePointByTime(volume, time)
    local exists, point_time, _, shape, tension, selected = reaper.GetEnvelopePoint(volume, index)
    if exists and math.abs(point_time - time) < 1e-7 then
      assert(reaper.SetEnvelopePoint(volume, index, time, value, shape, tension, selected, false))
    else
      assert(reaper.InsertEnvelopePoint(volume, time, value, 0, 0, false, false))
    end
  end,
}

local function execute()
  if operation == "undo" then
    assert(reaper.Undo_CanUndo2(project) == label, "The Studio edit is no longer the top Undo entry")
    assert(reaper.Undo_DoUndo2(project) == 1, "REAPER could not undo the Studio edit")
    return label
  end
  local change = assert(changes[operation], "Unknown Studio edit")
  reaper.Undo_BeginBlock2(project)
  local ok, result = pcall(change)
  reaper.Undo_EndBlock2(project, label, -1)
  reaper.UpdateArrange()
  assert(ok, result)
  assert(reaper.Undo_CanUndo2(project) == label, "REAPER did not record the Studio Undo entry")
  return result or ""
end

local ok, result = pcall(execute)
reaper.SetExtState(section, "result", (ok and "ok:" or "error:") .. tostring(result), false)
