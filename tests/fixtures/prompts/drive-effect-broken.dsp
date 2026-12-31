// Deliberately broken sibling of the drive-effect prompt fixture
// (tests/fixtures/prompts/drive-effect.txt): the same cubic waveshaper the
// prompt compiler emits, but a +0.05 DC bias is added after the shaper — the
// defect class the B3.2 DC-offset rule exists to catch. The ctest probe's
// negative control (plugins/track-b3, WILL_FAIL) passes only because this
// plugin is rejected; if the probe ever stops measuring what it claims, the
// control fails with it. Do not "fix" this file.
import("stdfaust.lib");

declare name "drive-effect-broken";
declare author "omarchy-studio synth prompt";
declare description "deliberately broken drive: +0.05 DC bias on the output";

drive = hslider("drive", 65, 0, 100, 1);
mix = hslider("mix", 1, 0, 1, 0.01);

chain = _ : ef.cubicnl(drive / 200, 0) : +(0.05);
drywet = _ <: *(1 - mix), (chain : *(mix)) : +;

process = drywet, drywet;
