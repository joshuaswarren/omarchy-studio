// Behavioral probe for the note-driven instrument that the prompt fixtures
// compile to — the voice prompt goes through `omarchy-studio synth prompt`
// (declare nvoices + the freq/gain/gate poly convention controls) and
// faust2clap, then the track-b3 lanes in .github/workflows/track-b3.yml run
// this probe under ctest in a plain Release build and again under ASan + UBSan:
//
//   instrument_probe <plugin.clap> ring <note> <hz>
//     The plugin must describe itself as an instrument: no audio inputs, one
//     stereo output, a CLAP-dialect note input. The probe then renders a
//     timeline: silence, a CLAP note-on for <note> at velocity 1.0, a held
//     note, a CLAP note-off, and a tail. It asserts:
//       - the output before the note-on is silent (note-on is what sounds),
//       - during the hold the output is non-silent and its pitch is the
//         frequency of <note> (<hz>, within 3%),
//       - after the release the tail decays back to silence,
//       - every sample is finite and the note never overshoots ±1.5.
//     Loop the probe with the fixture's own prompt text: the voice is
//     `analog saw voice, attack 5ms, release 400ms` — 440 Hz at note 69.
//
//   instrument_probe <plugin.clap> silent
//     The negative control: the same instrument, loaded and activated, gets
//     a full render and no note events at all. It must output silence — a
//     voice that drones without a note-on, or a plugin that leaked its
//     watchdog into the buffer, fails here.
//
// Exit status is the verdict: 0 pass, 1 fail (the reason on stderr), 2 usage.

#include <clap/clap.h>

#include <dlfcn.h>

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string>
#include <utility>
#include <vector>

namespace {

constexpr double kSampleRate = 48000.0;
constexpr uint32_t kFrames = 64;

// Timeline, in seconds from the start of the render.
constexpr double kPreNote = 0.10;   // silence before the note-on
constexpr double kHold = 0.50;      // note held (note-on -> note-off)
constexpr double kTail = 1.00;      // after the note-off
// Measurement windows, as [start, end) seconds.
constexpr double kNoteWindowStart = 0.35; // attack long over; still held
constexpr double kNoteWindowEnd = 0.60;
constexpr double kTailWindowStart = 1.50; // 600 ms into a 400 ms release
constexpr double kTailWindowEnd = 1.60;

// Silence floor: the generator's guard flushes below 1e-15, so anything the
// gate calls silence is effectively exact zero. 1e-4 leaves a wide margin.
constexpr double kSilentRms = 1e-4;
// A held voice at velocity 1.0 sounds near full scale (a sawtooth is ~0.58
// RMS before its envelope); 0.02 is far below any real voice and far above
// anything that could pass the silence floor.
constexpr double kNoteRms = 0.02;

int fail(const std::string &message) {
  std::fprintf(stderr, "instrument probe: %s\n", message.c_str());
  return 1;
}

const void *CLAP_ABI hostGetExtension(const clap_host_t *, const char *) { return nullptr; }
void CLAP_ABI hostNoop(const clap_host_t *) {}

const clap_host_t kHost = {
  CLAP_VERSION_INIT,
  nullptr,
  "track-b3-instrument-probe",
  "Omarchy Studio",
  "https://github.com/joshuaswarren/omarchy-studio",
  "0.1.0",
  hostGetExtension,
  hostNoop,
  hostNoop,
  hostNoop,
};

// A scheduled note event: `block` is the render block whose in_events list
// carries it (at frame 0 of the block).
struct ScheduledNote {
  uint64_t block = 0;
  clap_event_note_t event{};
};

// Host-side event queue: serves the events of the current block only.
struct EventQueue {
  std::vector<clap_event_note_t> events;

  static uint32_t CLAP_ABI size(const clap_input_events_t *list) {
    return static_cast<uint32_t>(static_cast<const EventQueue *>(list->ctx)->events.size());
  }
  static const clap_event_header_t *CLAP_ABI get(const clap_input_events_t *list, uint32_t index) {
    const EventQueue *self = static_cast<const EventQueue *>(list->ctx);
    return index < self->events.size() ? &self->events[index].header : nullptr;
  }
  static bool CLAP_ABI tryPush(const clap_output_events_t *, const clap_event_header_t *) {
    return false; // output events are not part of the verdict
  }

  clap_input_events_t input{this, size, get};
  clap_output_events_t output{nullptr, tryPush};
};

clap_event_note_t makeNote(uint16_t type, int16_t key, double velocity) {
  clap_event_note_t note{};
  note.header.size = sizeof note;
  note.header.time = 0;
  note.header.space_id = CLAP_CORE_EVENT_SPACE_ID;
  note.header.type = type;
  note.header.flags = 0;
  note.note_id = -1;
  note.port_index = 0;
  note.channel = 0;
  note.key = key;
  note.velocity = velocity;
  return note;
}

struct Plugin {
  const clap_plugin_t *instance = nullptr;
  const clap_plugin_entry_t *entry = nullptr;
  void *library = nullptr;
  bool entryInitialized = false;

  ~Plugin() {
    if (instance) instance->destroy(instance);
    if (entry && entryInitialized) entry->deinit();
    if (library) dlclose(library);
  }
  Plugin(const Plugin &) = delete;
  Plugin &operator=(const Plugin &) = delete;
  Plugin() = default;
};

// dlopen the bundle and instantiate its only plugin. `createError` carries the
// reason out; nullptr means failure.
bool openPlugin(const char *path, Plugin &out, std::string &error) {
  out.library = dlopen(path, RTLD_NOW | RTLD_LOCAL);
  if (!out.library) {
    error = std::string("dlopen failed: ") + dlerror();
    return false;
  }
  out.entry = static_cast<const clap_plugin_entry_t *>(dlsym(out.library, "clap_entry"));
  if (!out.entry || !clap_version_is_compatible(out.entry->clap_version) || !out.entry->init ||
      !out.entry->get_factory) {
    error = "invalid clap_entry";
    return false;
  }
  if (!out.entry->init(path)) {
    error = "clap_entry.init failed";
    return false;
  }
  out.entryInitialized = true;
  const auto *factory =
    static_cast<const clap_plugin_factory_t *>(out.entry->get_factory(CLAP_PLUGIN_FACTORY_ID));
  if (!factory || factory->get_plugin_count(factory) < 1) {
    error = "plugin factory missing or empty";
    return false;
  }
  const clap_plugin_descriptor_t *descriptor = factory->get_plugin_descriptor(factory, 0);
  if (!descriptor || !descriptor->id) {
    error = "plugin descriptor is incomplete";
    return false;
  }
  out.instance = factory->create_plugin(factory, &kHost, descriptor->id);
  if (!out.instance) {
    error = "plugin creation failed";
    return false;
  }
  if (!out.instance->init(out.instance)) {
    error = "plugin init failed";
    return false;
  }
  return true;
}

bool activate(const clap_plugin_t *plugin, std::string &error) {
  if (!plugin->activate(plugin, kSampleRate, kFrames, kFrames)) {
    error = "activate failed";
    return false;
  }
  if (!plugin->start_processing(plugin)) {
    plugin->deactivate(plugin);
    error = "start_processing failed";
    return false;
  }
  return true;
}

void deactivate(const clap_plugin_t *plugin) {
  plugin->stop_processing(plugin);
  plugin->deactivate(plugin);
}

// The plugin must describe itself as an instrument: the INSTRUMENT feature,
// no audio inputs, one stereo output, and a CLAP note input port. A voice
// that came out as an audio effect would still pass the silence control
// vacuously — this is what makes that negative control mean something.
bool checkInstrumentShape(const clap_plugin_t *plugin, std::string &error) {
  const auto *descriptor = plugin->desc;
  bool isInstrument = false;
  if (descriptor && descriptor->features) {
    for (const char *const *f = descriptor->features; *f; ++f) {
      if (std::strcmp(*f, CLAP_PLUGIN_FEATURE_INSTRUMENT) == 0) {
        isInstrument = true;
        break;
      }
    }
  }
  if (!isInstrument) {
    error = "plugin does not declare the INSTRUMENT feature";
    return false;
  }
  const auto *ports = static_cast<const clap_plugin_audio_ports_t *>(
    plugin->get_extension(plugin, CLAP_EXT_AUDIO_PORTS));
  if (!ports || !ports->count || !ports->get) {
    error = "plugin exposes no audio ports extension";
    return false;
  }
  if (ports->count(plugin, true) != 0) {
    error = "instrument has " + std::to_string(ports->count(plugin, true)) +
            " audio input(s) — a note-driven voice has none";
    return false;
  }
  if (ports->count(plugin, false) != 1) {
    error = "instrument has " + std::to_string(ports->count(plugin, false)) +
            " audio output(s), expected 1";
    return false;
  }
  clap_audio_port_info_t info{};
  if (!ports->get(plugin, 0, false, &info)) {
    error = "cannot query audio output port 0";
    return false;
  }
  if (info.channel_count != 2) {
    error = "audio output is not stereo (" + std::to_string(info.channel_count) + " channel(s))";
    return false;
  }
  const auto *notes = static_cast<const clap_plugin_note_ports_t *>(
    plugin->get_extension(plugin, CLAP_EXT_NOTE_PORTS));
  if (!notes || !notes->count || !notes->get) {
    error = "plugin exposes no note ports extension — it cannot receive note events";
    return false;
  }
  if (notes->count(plugin, true) < 1) {
    error = "instrument exposes no note input port";
    return false;
  }
  clap_note_port_info_t noteInfo{};
  if (!notes->get(plugin, 0, true, &noteInfo)) {
    error = "cannot query note input port 0";
    return false;
  }
  if ((noteInfo.supported_dialects & CLAP_NOTE_DIALECT_CLAP) == 0) {
    error = "note input does not accept the CLAP note dialect";
    return false;
  }
  return true;
}

struct Window {
  double sumSq = 0.0;
  uint64_t samples = 0;
  std::vector<float> mono; // filled only for windows that are pitch-analyzed

  double rms() const { return samples ? std::sqrt(sumSq / double(samples)) : 0.0; }
};

struct RenderReport {
  bool finite = true;
  double peak = 0.0;
  bool processError = false;
};

// Render the whole timeline. Block 0 starts at t=0; `scheduled` note events
// are delivered at frame 0 of their block. Windows measure the left output
// channel (the fixture is dual-mono).
RenderReport renderTimeline(const clap_plugin_t *plugin,
                            const std::vector<ScheduledNote> &scheduled, uint64_t totalBlocks,
                            const std::vector<std::pair<double, double>> &windowRanges,
                            std::vector<Window> &windows, bool collectMono) {
  RenderReport report;
  std::array<float, kFrames> outL{}, outR{};
  float *outData[] = {outL.data(), outR.data()};
  clap_audio_buffer_t output = {outData, nullptr, 2, 0, 0};
  EventQueue events;
  clap_process_t process{};
  process.frames_count = kFrames;
  process.audio_inputs = nullptr;
  process.audio_inputs_count = 0;
  process.audio_outputs = &output;
  process.audio_outputs_count = 1;
  process.in_events = &events.input;
  process.out_events = &events.output;
  process.steady_time = -1;
  process.transport = nullptr;

  windows.assign(windowRanges.size(), Window{});
  for (uint64_t block = 0; block < totalBlocks && !report.processError; ++block) {
    events.events.clear();
    for (const auto &note : scheduled)
      if (note.block == block) events.events.push_back(note.event);
    outL.fill(NAN);
    outR.fill(NAN);
    if (plugin->process(plugin, &process) == CLAP_PROCESS_ERROR) {
      report.processError = true;
      break;
    }
    for (uint32_t i = 0; i < kFrames; ++i) {
      const uint64_t index = block * kFrames + i;
      const double t = double(index) / kSampleRate;
      if (!std::isfinite(outL[i]) || !std::isfinite(outR[i])) {
        report.finite = false;
        continue;
      }
      report.peak = std::max(report.peak, std::max(std::fabs(double(outL[i])),
                                                   std::fabs(double(outR[i]))));
      for (size_t w = 0; w < windowRanges.size(); ++w) {
        if (t >= windowRanges[w].first && t < windowRanges[w].second) {
          windows[w].sumSq += double(outL[i]) * double(outL[i]);
          windows[w].samples += 1;
          if (collectMono) windows[w].mono.push_back(outL[i]);
        }
      }
    }
  }
  return report;
}

// Frequency of the strongest periodic component in a held note, from the
// rising zero crossings of the mean-removed signal. A sawtooth (even the
// band-limited one) crosses its mean exactly once rising per period, so the
// crossing rate is the fundamental. Returns 0 when the window has no usable
// periodicity.
double estimateFrequency(const std::vector<float> &x) {
  if (x.size() < 64) return 0.0;
  double sum = 0.0;
  for (float v : x) sum += v;
  const double mean = sum / double(x.size());
  double peak = 0.0;
  for (float v : x) peak = std::max(peak, std::fabs(double(v) - mean));
  if (peak <= 0.0) return 0.0;
  const double band = 0.25 * peak; // hysteresis: ignore ripple around the mean
  bool armed = false;
  std::vector<double> rising;
  for (size_t i = 0; i < x.size(); ++i) {
    const double v = double(x[i]) - mean;
    if (v <= -band) {
      armed = true;
    } else if (armed && v >= band) {
      // linear interpolation of the crossing between i-1 and i
      const double prev = double(x[i - 1]) - mean;
      const double frac = (band - prev) / (v - prev);
      rising.push_back(double(i - 1) + frac);
      armed = false;
    }
  }
  if (rising.size() < 3) return 0.0;
  const double span = rising.back() - rising.front();
  if (span <= 0.0) return 0.0;
  return double(rising.size() - 1) * kSampleRate / span;
}

// The `ring` scenario: pre-note silence, note-on, hold, note-off, tail.
int probeRing(const char *path, int note, double expectedHz) {
  Plugin plugin;
  std::string error;
  if (!openPlugin(path, plugin, error)) return fail(error);
  if (!checkInstrumentShape(plugin.instance, error)) return fail(error);
  if (!activate(plugin.instance, error)) return fail(error);

  const uint64_t preBlocks = uint64_t(std::llround(kPreNote * kSampleRate)) / kFrames;
  const uint64_t holdBlocks = uint64_t(std::llround(kHold * kSampleRate)) / kFrames;
  const uint64_t tailBlocks = uint64_t(std::llround(kTail * kSampleRate)) / kFrames;
  const uint64_t totalBlocks = preBlocks + holdBlocks + tailBlocks;

  std::vector<ScheduledNote> scheduled;
  scheduled.push_back({preBlocks, makeNote(CLAP_EVENT_NOTE_ON, int16_t(note), 1.0)});
  scheduled.push_back(
    {preBlocks + holdBlocks, makeNote(CLAP_EVENT_NOTE_OFF, int16_t(note), 0.0)});

  // Windows: pre-note silence, held note (pitch + level), release tail.
  const std::vector<std::pair<double, double>> ranges = {
    {0.0, kPreNote}, {kNoteWindowStart, kNoteWindowEnd}, {kTailWindowStart, kTailWindowEnd}};
  std::vector<Window> windows;
  const RenderReport report =
    renderTimeline(plugin.instance, scheduled, totalBlocks, ranges, windows, true);
  deactivate(plugin.instance);

  if (report.processError) return fail("process() returned an error");
  if (!report.finite) return fail("output is not finite everywhere (NaN/Inf in the render)");
  if (report.peak > 1.5) {
    char buf[128];
    std::snprintf(buf, sizeof buf, "output overshoots full scale: peak %.3f", report.peak);
    return fail(buf);
  }
  if (windows[0].rms() > kSilentRms)
    return fail("the instrument sounds before note-on (rms " +
                std::to_string(windows[0].rms()) + ") — the voice is droning, not note-driven");
  if (windows[1].rms() < kNoteRms)
    return fail("no non-silent output while the note is held (rms " +
                std::to_string(windows[1].rms()) + ", need >= " + std::to_string(kNoteRms) + ")");
  const double measuredHz = estimateFrequency(windows[1].mono);
  if (measuredHz <= 0.0) return fail("cannot measure a pitch while the note is held");
  if (std::fabs(measuredHz - expectedHz) > 0.03 * expectedHz) {
    char buf[192];
    std::snprintf(buf, sizeof buf,
                  "held note %d sounds at %.2f Hz, expected %.2f Hz (within 3%%)", note,
                  measuredHz, expectedHz);
    return fail(buf);
  }
  if (windows[2].rms() > kSilentRms)
    return fail("the release does not decay to silence (tail rms " +
                std::to_string(windows[2].rms()) + " in the window " +
                std::to_string(kTailWindowStart) + "-" + std::to_string(kTailWindowEnd) + " s)");
  std::printf("instrument probe: note %d (%.2f Hz) held: rms %.4f, pitch %.2f Hz, "
              "release tail rms %.2e, pre-note rms %.2e\n", note, expectedHz,
              windows[1].rms(), measuredHz, windows[2].rms(), windows[0].rms());
  return 0;
}

// The negative control: no note events at all must render silence.
int probeSilent(const char *path) {
  Plugin plugin;
  std::string error;
  if (!openPlugin(path, plugin, error)) return fail(error);
  if (!checkInstrumentShape(plugin.instance, error)) return fail(error);
  if (!activate(plugin.instance, error)) return fail(error);

  const uint64_t totalBlocks = uint64_t(std::llround(kTailWindowEnd * kSampleRate)) / kFrames;
  std::vector<Window> windows;
  const RenderReport report =
    renderTimeline(plugin.instance, {}, totalBlocks, {{0.0, kTailWindowEnd}}, windows, false);
  deactivate(plugin.instance);

  if (report.processError) return fail("process() returned an error");
  if (!report.finite) return fail("output is not finite everywhere (NaN/Inf in the render)");
  if (windows[0].rms() > kSilentRms)
    return fail("the instrument is not silent without note events (rms " +
                std::to_string(windows[0].rms()) + ")");
  std::printf("instrument probe: no note events: rms %.2e over %.2f s, peak %.2e\n",
              windows[0].rms(), kTailWindowEnd, report.peak);
  return 0;
}

} // namespace

int main(int argc, char **argv) {
  if (argc < 3) {
    std::fprintf(stderr, "usage: %s <plugin.clap> ring <note> <hz>\n"
                         "       %s <plugin.clap> silent\n",
                 argv[0], argv[0]);
    return 2;
  }
  const std::string mode = argv[2];
  try {
    if (mode == "ring" && argc == 5)
      return probeRing(argv[1], std::stoi(argv[3]), std::stod(argv[4]));
    if (mode == "silent" && argc == 3) return probeSilent(argv[1]);
  } catch (const std::exception &) {
    std::fprintf(stderr, "instrument probe: bad numeric argument\n");
    return 2;
  }
  std::fprintf(stderr, "instrument probe: bad mode or argument count '%s'\n", mode.c_str());
  return 2;
}
