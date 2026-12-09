> **DRAFT — internal template only. Do NOT post.**
> Community posts go out by hand from a human after review. Agents
> never post publicly on Joshua's behalf.

# Community post template — The Audio Programmer / plugin-dev spaces (issue #8)

Audience: The Audio Programmer community and adjacent JUCE/plugin-dev
spaces. Goal: recruit porters and surface makers who already ship
Linux builds.

## Title

Showcase & discussion: a day-one native plugin stack on Linux (CLAP/LV2/VST3)

## Body skeleton

What shipped: `omarchy-studio-base` — one package that lands a working
REAPER/Ardour setup on PipeWire-JACK plus a native bundle
(lsp-plugins, x42, Dragonfly Reverb, Surge XT, Cardinal, sfizz,
ZynAddSubFX, Calf, Guitarix; Zam + Dragonfly where the arch repos have
them), floating-plugin window rules, and an RT benchmark harness.

Why post here:

- If your plugin ships a native Linux build, we want it on the
  recommended-picks list — paid is fine, simple licensing matters more.
- If you ported to Linux and hit friction, the failure mode is useful:
  which targets broke, what toolchain gap bit you.
- The repo also has an agent-driven CLAP pipeline (prompt -> dsp ->
  native .clap through an automated audio-safety harness). If you are
  curious what a "safe by construction" plugin scaffold looks like,
  the gate code is public.

Not asking for endorsements — asking who's shipping native builds and
what is missing.

## Notes for the human sender

- Check each community's self-promotion rules before posting anywhere.
- Lead with the technical artifact (harness, manifest), not the ask.
