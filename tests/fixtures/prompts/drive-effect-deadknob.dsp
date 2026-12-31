// Second deliberately broken sibling of the drive-effect prompt fixture
// (tests/fixtures/prompts/drive-effect.txt), complementing the DC-bias one:
// the same cubic waveshaper, but the shaper amount is hardwired — the `drive`
// knob is exposed to the host yet wired to nothing. Silence in still gives
// silence out, so this fixture reaches past the DC check and must be caught by
// the parameter-following measurements: at drive 0 the output already departs
// hard from the input, and the knob never moves it. Do not "fix" this file.
import("stdfaust.lib");

declare name "drive-effect-deadknob";
declare author "omarchy-studio synth prompt";
declare description "deliberately broken drive: knob disconnected, amount hardwired";

drive = hslider("drive", 65, 0, 100, 1);
mix = hslider("mix", 1, 0, 1, 0.01);

chain = _ : ef.cubicnl(0.325, 0);
drywet = _ <: *(1 - mix), (chain : *(mix)) : +;

process = drywet, drywet;
