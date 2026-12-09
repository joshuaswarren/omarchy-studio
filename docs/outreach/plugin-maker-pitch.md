> **DRAFT — internal template only. Do NOT send.**
> Any outreach goes out by hand from a human after Joshua reviews the
> exact text and recipient. Agents never email, DM, or post on
> Joshua's behalf.

# Plugin-maker pitch template (issue #8)

Audience: small plugin makers who already ship, or could ship, native
Linux builds (CLAP / LV2 / Linux VST3 — no VST2, no Wine bridge).

## Subject

Native Linux users who want your plugins — Omarchy Studio

## Body skeleton

Hi {name},

Omarchy Studio is an open audio-workstation layer on Omarchy/Arch: a
day-one REAPER + Ardour setup on PipeWire-JACK with a curated native
plugin bundle, maintained RT benchmarks, and a rollback-safe update
workflow. {one sentence naming their plugin(s) and where a Linux build
already exists or nearly exists}.

Two things we can offer:

1. **An audience that already wants native builds.** The bundle ships
   free/open plugins as hard dependencies; the recommended-picks list
   points users at paid native plugins. We would rather link to a
   vendor page than a forum thread.
2. **Cheap ports.** The project's agent-assisted toolchain compiles and
   safety-tests generated CLAP plugins end to end (render harness +
   hard bounds on output), and the same harness can smoke-test a port.

What we ask: nothing heavy. If a Linux build exists, we would like to
list it as a recommended pick and note any quirks (activation, arch
support). If not, we are happy to share what porting would take.

Licensing matters to this audience more than feature count: simple
activation, offline use, and license recovery on a new machine. If
yours works that way, say so — it is the pitch.

{sign-off}

## Notes for the human sender

- Personalize the first paragraph per maker; a template that reads
  like a template does worse than silence.
- Only pitch makers whose licensing already fits (offline activation,
  no iLok-only tiers) — the project itself does not.
- Log replies in the receipt, not in this file.
