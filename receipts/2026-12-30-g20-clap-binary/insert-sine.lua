-- Fragment: this exact block is spliced into benchmarks/rtl/reaper/rtl.lua by
-- verify-host-scratch.sh (sed insert next to the once-per-second status line).
    do
      local last, _, _, hits, miss, sent, peak = counters()
      local state = reaper.GetPlayState()
      assert((state == 1 or state == 5) and hits == sent and miss == 0)
      assert(hits == math.floor(now - t0) - 1)
      assert(last > 0)
      if hits == 3 then
        assert(reaper.TrackFX_GetCount(tr) == 1)
        local id = reaper.TrackFX_AddByName(tr, 'CLAP: g20sine', false, -1)
        local _, name = reaper.TrackFX_GetFXName(tr, id)
        local _, ident = reaper.TrackFX_GetNamedConfigParm(tr, id, 'fx_ident')
        w('INSERT id=%d name=%s ident=%s enabled=%s',id,name,ident,tostring(reaper.TrackFX_GetEnabled(tr,id)))
        assert(id == 1 and ident == 'org.faust.g20sine' and reaper.TrackFX_GetEnabled(tr,id))
        for i=0,2 do
          local _,k = reaper.TrackFX_GetParamName(tr,id,i)
          local _,v = reaper.TrackFX_GetFormattedParamValue(tr,id,i)
          w('param %d %s %s',i,k,v)
        end
      elseif hits == 6 then
        reaper.TrackFX_SetEnabled(tr,1,false)
        assert(not reaper.TrackFX_GetEnabled(tr,1))
        w('BYPASS id=1')
      end
    end
