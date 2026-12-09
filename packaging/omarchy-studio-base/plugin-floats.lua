------------------------------------------------------------------------------
-- REAPER editors and menus
--
-- REAPER gives its project and secondary windows the same XWayland class.
-- Match the editor titles so the project follows the user's normal layout.
------------------------------------------------------------------------------

hl.window_rule({
  name = "studio-reaper-editors",
  match = {
    initial_class = "(?i)^reaper$",
    initial_title = "^(FX:.*|Add FX.*|Routing for .*|[[:alnum:]_]+: .* - (Track [0-9]+.*|Master Track.*))$",
    xwayland = true,
  },
  float = true,
})

hl.window_rule({
  name = "studio-reaper-menus",
  match = { class = "(?i)^reaper$", initial_title = "^$", xwayland = true },
  float = true,
  min_size = { 1, 1 },
  no_initial_focus = true,
})

------------------------------------------------------------------------------
-- Ardour and standalone plugin windows
--
-- Keep the existing floating defaults for Ardour editors and plugin hosts
-- when Omarchy loads its Lua configuration.
------------------------------------------------------------------------------

hl.window_rule({
  name = "studio-ardour-editors",
  match = { initial_class = "(?i)^ardour.*$", initial_title = "negative:(?i)^ardour.*$" },
  float = true,
  no_initial_focus = true,
})

-- Bitwig 6 and Studio One 7 editors float and never take the keyboard on
-- open: Space is the DAW transport key, so plugin windows wait for a click.
hl.window_rule({
  name = "studio-bitwig-editors",
  match = { initial_class = "(?i)^bitwig.*$", initial_title = "negative:(?i)^bitwig.*$" },
  float = true,
  no_initial_focus = true,
})

hl.window_rule({
  name = "studio-one-editors",
  match = { initial_class = "(?i)^(studio.*one|presonus).*$", initial_title = "negative:(?i)^studio one.*$" },
  float = true,
  no_initial_focus = true,
})

-- REAPER's FX editors carry the same no-focus rule (the menus rule above
-- already sets it for the empty-title popups).
hl.window_rule({
  name = "studio-reaper-editors-nofocus",
  match = {
    initial_class = "(?i)^reaper$",
    initial_title = "^(FX:.*|Add FX.*|Routing for .*|[[:alnum:]_]+: .* - (Track [0-9]+.*|Master Track.*))$",
    xwayland = true,
  },
  no_initial_focus = true,
})

hl.window_rule({
  name = "studio-plugin-hosts",
  match = { initial_class = "(?i)^(carla|cardinal|guitarix|zynaddsubfx|surge-xt).*$" },
  float = true,
})
