// Second deliberately broken sibling of the drive-effect prompt fixture
// (tests/fixtures/prompts/drive-effect.txt), complementing the DC-bias one:
// the same cubic waveshaper, but the control mapping is inverted — full
// distortion at drive 0, almost clean at drive 100. Silence in still gives
// silence out and every sample stays finite, so this fixture reaches past
// the DC and finiteness checks and must be caught by the parameter-following
// measurements: at drive 0 the output already departs hard from the input.
// (A knob wired to nothing cannot serve here: Faust dead-code-eliminates
// unused hslider controls, so the defect has to live in the signal graph.)
// Do not "fix" this file.
import("stdfaust.lib");

declare name "drive-effect-inverted";
declare author "omarchy-studio synth prompt";
declare description "deliberately broken drive: inverted control mapping";

drive = hslider("drive", 65, 0, 100, 1);
mix = hslider("mix", 1, 0, 1, 0.01);

chain = _ : ef.cubicnl((100 - drive) / 200, 0);
drywet = _ <: *(1 - mix), (chain : *(mix)) : +;

process = drywet, drywet;
