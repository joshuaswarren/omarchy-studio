// Behavioral probe for prompt-generated CLAP effects, run under ctest by the
// Track B3 lanes in .github/workflows/track-b3.yml. Unlike host_smoke (which
// proves the scaffold loads), this probe is the gate the generated effect has
// to pass:
//
//   effect_probe <plugin.clap> effect <param> <lo> <hi>
//     The plugin must expose <param> as an automatable parameter. With the
//     parameter at <lo> the processed 750 Hz sine stays close to the input;
//     at <hi> it must differ strongly — the parameter, not chance, specifies
//     how the output departs from the input. Output must be finite, must not
//     collapse to silence, and silence in must give silence back out (the
//     DC-offset rule: a broken plugin that biases its output fails here).
//
//   effect_probe <plugin.clap> expect-broken <param> <lo> <hi>
//     The negative control: passes only when the plugin is structurally the
//     right effect (it loads, exposes stereo ports and the automatable
//     parameter) AND the measurement stages above still reject it. A wrong
//     path, a corrupt bundle or a probe crash exits nonzero here, so the
//     control cannot pass for the wrong reason.
//
//   effect_probe <plugin.clap> reverb
//     Load and initialize a stereo effect and verify its response to an
//     impulse: dry is transparent, wet has a sustained, finite tail.
//
//   effect_probe <plugin.clap> state <param> <value>
//     Parameter state must survive save and reload: set <param> to <value> on
//     one instance, save its state, load that state into a fresh instance and
//     the parameter must read back the value that was saved, not the default.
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
#include <vector>

namespace {

constexpr double kSampleRate = 48000.0;
constexpr uint32_t kFrames = 64;   // 48000 / 750 = 64: exactly one cycle per block
constexpr uint32_t kBlocks = 8;
constexpr double kToneFreq = 750.0;
constexpr double kToneAmp = 0.5;
constexpr double kPi = 3.14159265358979323846;

int fail(const std::string &message) {
  std::fprintf(stderr, "effect probe: %s\n", message.c_str());
  return 1;
}

const void *CLAP_ABI hostGetExtension(const clap_host_t *, const char *) { return nullptr; }
void CLAP_ABI hostNoop(const clap_host_t *) {}

const clap_host_t kHost = {
  CLAP_VERSION_INIT,
  nullptr,
  "track-b3-effect-probe",
  "Omarchy Studio",
  "https://github.com/joshuaswarren/omarchy-studio",
  "0.1.0",
  hostGetExtension,
  hostNoop,
  hostNoop,
  hostNoop,
};

// Host-side event queues. The probe drives at most one parameter event per
// run, installed at frame 0 of the first rendered block.
struct EventQueue {
  clap_event_param_value_t paramEvent{};
  uint32_t count = 0;

  static uint32_t CLAP_ABI size(const clap_input_events_t *list) {
    return static_cast<const EventQueue *>(list->ctx)->count;
  }
  static const clap_event_header_t *CLAP_ABI get(const clap_input_events_t *list, uint32_t index) {
    const EventQueue *self = static_cast<const EventQueue *>(list->ctx);
    return index < self->count ? &self->paramEvent.header : nullptr;
  }
  static bool CLAP_ABI tryPush(const clap_output_events_t *, const clap_event_header_t *) {
    return false; // the queue is full: output events are not part of the verdict
  }

  clap_input_events_t input{this, size, get};
  clap_output_events_t output{nullptr, tryPush};

  void setParam(const clap_param_info_t &info, double value) {
    std::memset(&paramEvent, 0, sizeof paramEvent);
    paramEvent.header.size = sizeof paramEvent;
    paramEvent.header.space_id = CLAP_CORE_EVENT_SPACE_ID;
    paramEvent.header.type = CLAP_EVENT_PARAM_VALUE;
    paramEvent.param_id = info.id;
    paramEvent.cookie = info.cookie;
    paramEvent.note_id = paramEvent.port_index = paramEvent.channel = paramEvent.key = -1;
    paramEvent.value = value;
    count = 1;
  }
};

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

bool findParam(const clap_plugin_t *plugin, const char *name, clap_param_info_t &info,
               std::string &error) {
  const auto *params = static_cast<const clap_plugin_params_t *>(
    plugin->get_extension(plugin, CLAP_EXT_PARAMS));
  if (!params || !params->count || !params->get_info) {
    error = "plugin exposes no params extension";
    return false;
  }
  const uint32_t count = params->count(plugin);
  for (uint32_t i = 0; i < count; ++i) {
    clap_param_info_t candidate{};
    if (!params->get_info(plugin, i, &candidate)) continue;
    if (std::strcmp(candidate.name, name) == 0) {
      info = candidate;
      return true;
    }
  }
  error = std::string("no parameter named '") + name + "' among " + std::to_string(count) +
          " parameter(s)";
  return false;
}

struct Measurement {
  double meanAbsDiff = 0.0;
  double rmsOut = 0.0;
  double maxAbsOut = 0.0;
  uint64_t samples = 0;
  bool finite = true;
};

// Render kBlocks blocks of the 750 Hz tone with the given parameter event
// installed for the first block, measuring the tail blocks (the event has
// long since landed) on both channels. 750 Hz at 48 kHz is exactly one cycle
// per 64-frame block, so the input is phase-continuous across blocks even
// though the buffer is refilled from the same block-local indices.
Measurement renderTone(const clap_plugin_t *plugin, EventQueue &events) {
  std::array<float, kFrames> inL{}, inR{}, outL{}, outR{};
  for (uint32_t i = 0; i < kFrames; ++i) {
    const double t = static_cast<double>(i) / kSampleRate;
    inL[i] = static_cast<float>(kToneAmp * std::sin(2.0 * kPi * kToneFreq * t));
    inR[i] = inL[i]; // the fixture prompts generate dual-mono chains
  }
  float *inData[] = {inL.data(), inR.data()};
  float *outData[] = {outL.data(), outR.data()};
  clap_audio_buffer_t input = {inData, nullptr, 2, 0, 0};
  clap_audio_buffer_t output = {outData, nullptr, 2, 0, 0};

  Measurement m;
  for (uint32_t block = 0; block < kBlocks; ++block) {
    outL.fill(-99.0f);
    outR.fill(-99.0f);
    clap_process_t process{};
    process.steady_time = static_cast<int64_t>(block) * kFrames;
    process.frames_count = kFrames;
    process.audio_inputs = &input;
    process.audio_outputs = &output;
    process.audio_inputs_count = 1;
    process.audio_outputs_count = 1;
    process.in_events = &events.input;
    process.out_events = &events.output;
    if (plugin->process(plugin, &process) == CLAP_PROCESS_ERROR) {
      m.finite = false;
      return m;
    }
    events.count = 0; // the parameter event belongs to the first block only
    if (block + 1 < kBlocks / 2) continue; // settle, then measure the tail
    for (uint32_t channel = 0; channel < 2; ++channel) {
      for (uint32_t i = 0; i < kFrames; ++i) {
        const float in = inData[channel][i];
        const float out = outData[channel][i];
        if (!std::isfinite(out)) {
          m.finite = false;
          return m;
        }
        m.meanAbsDiff += std::fabs(static_cast<double>(out) - in);
        m.rmsOut += static_cast<double>(out) * out;
        m.maxAbsOut = std::max(m.maxAbsOut, static_cast<double>(std::fabs(out)));
        ++m.samples;
      }
    }
  }
  m.meanAbsDiff /= static_cast<double>(m.samples);
  m.rmsOut = std::sqrt(m.rmsOut / static_cast<double>(m.samples));
  return m;
}

// Silence in must give silence back: the DC-offset rule, measured on the
// plugin as loaded (fixture default parameter values).
double renderSilencePeak(const clap_plugin_t *plugin, EventQueue &events) {
  std::array<float, kFrames> inL{}, inR{}, outL{}, outR{};
  float *inData[] = {inL.data(), inR.data()};
  float *outData[] = {outL.data(), outR.data()};
  clap_audio_buffer_t input = {inData, nullptr, 2, 0, 0};
  clap_audio_buffer_t output = {outData, nullptr, 2, 0, 0};
  double peak = 0.0;
  events.count = 0;
  for (uint32_t block = 0; block < 4; ++block) {
    outL.fill(-99.0f);
    outR.fill(-99.0f);
    clap_process_t process{};
    process.steady_time = static_cast<int64_t>(block) * kFrames;
    process.frames_count = kFrames;
    process.audio_inputs = &input;
    process.audio_outputs = &output;
    process.audio_inputs_count = 1;
    process.audio_outputs_count = 1;
    process.in_events = &events.input;
    process.out_events = &events.output;
    if (plugin->process(plugin, &process) == CLAP_PROCESS_ERROR) return 1.0;
    for (uint32_t i = 0; i < kFrames; ++i) {
      peak = std::max(peak, static_cast<double>(std::fabs(outL[i])));
      peak = std::max(peak, static_cast<double>(std::fabs(outR[i])));
    }
  }
  return peak;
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

// Where the effect gate stopped. The measurement stages are the ones a broken
// DSP must be caught by; the earlier structural stages only prove the probe is
// talking to the right plugin, so a failure there must never count as the gate
// biting (that is what keeps the negative control honest).
enum class Verdict {
  pass,
  load,      // dlopen/entry/factory/init — structural
  ports,     // not a stereo effect with audio input — structural
  param,     // parameter missing or not automatable — structural
  activate,  // activate/start_processing — structural
  silence,   // silence in does not give silence out (DC/bias) — measurement
  finite,    // NaN/Inf in the render — measurement
  collapse,  // output collapses toward silence — measurement
  loDiff,    // low parameter value already departs from the input — measurement
  hiDiff,    // high parameter value does not depart from the input — measurement
  ratio,     // the parameter does not control the departure — measurement
};

struct EffectOutcome {
  Verdict verdict = Verdict::pass;
  std::string message;
  bool paramSeen = false; // the probe reached the measurement stages
};

bool hasStereoPorts(const clap_plugin_t *plugin) {
  const auto *ports = static_cast<const clap_plugin_audio_ports_t *>(
    plugin->get_extension(plugin, CLAP_EXT_AUDIO_PORTS));
  clap_audio_port_info_t in{}, out{};
  return ports && ports->count(plugin, true) == 1 && ports->count(plugin, false) == 1 &&
         ports->get(plugin, 0, true, &in) && ports->get(plugin, 0, false, &out) &&
         in.channel_count == 2 && out.channel_count == 2;
}

int probeReverb(const char *path) {
  Plugin plugin;
  std::string error;
  if (!openPlugin(path, plugin, error)) return fail(error);
  if (!hasStereoPorts(plugin.instance)) return fail("reverb does not have stereo audio ports");
  clap_param_info_t mix{};
  if (!findParam(plugin.instance, "mix", mix, error)) return fail(error);
  if (!(mix.flags & CLAP_PARAM_IS_AUTOMATABLE) || mix.min_value != 0 || mix.max_value != 1)
    return fail("reverb mix must be automatable from 0 to 1");
  if (!activate(plugin.instance, error)) return fail(error);

  std::array<float, kFrames> inL{}, inR{}, outL{}, outR{};
  float *inData[] = {inL.data(), inR.data()};
  float *outData[] = {outL.data(), outR.data()};
  clap_audio_buffer_t input = {inData, nullptr, 2, 0, 0};
  clap_audio_buffer_t output = {outData, nullptr, 2, 0, 0};
  constexpr unsigned kLateBlock = 75;  // 100 ms after the impulse at 48 kHz
  constexpr unsigned kTailBlocks = 250;
  float latePeak = 0;
  auto renderImpulse = [&](bool wet) {
    EventQueue events;
    events.setParam(mix, wet ? 1.0 : 0.0);
    clap_process_t process{};
    process.frames_count = kFrames;
    process.audio_inputs = &input;
    process.audio_outputs = &output;
    process.audio_inputs_count = process.audio_outputs_count = 1;
    process.in_events = &events.input;
    process.out_events = &events.output;
    for (unsigned block = 0; block < kTailBlocks; ++block) {
      inL[0] = block == 0 ? 0.5f : 0.0f;
      outL.fill(NAN);
      outR.fill(NAN);
      process.steady_time = -1; // no host sample clock
      if (plugin.instance->process(plugin.instance, &process) == CLAP_PROCESS_ERROR)
        return false;
      events.count = 0;
      for (unsigned i = 0; i < kFrames; ++i) {
        if (!std::isfinite(outL[i]) || !std::isfinite(outR[i]) ||
            std::abs(outL[i]) > 1.0f || std::abs(outR[i]) > 1e-6f)
          return false;
        if (!wet && std::abs(outL[i] - inL[i]) > 1e-6f) return false;
        if (wet && block >= kLateBlock)
          latePeak = std::max(latePeak, std::abs(outL[i]));
      }
    }
    return true;
  };
  const bool dryOk = renderImpulse(false);
  plugin.instance->reset(plugin.instance);
  const bool wetOk = renderImpulse(true);
  deactivate(plugin.instance);
  if (!dryOk) return fail("reverb at mix 0 did not pass the impulse through cleanly");
  if (!wetOk) return fail("reverb at mix 1 returned an error, invalid samples or stereo bleed");
  if (latePeak <= 1e-5f) return fail("reverb at mix 1 has no measurable tail after 100 ms");
  std::printf("effect probe: reverb loaded and initialized; dry impulse passed through, "
              "wet tail peak after 100 ms: %.6g\n", latePeak);
  return 0;
}

EffectOutcome measureEffect(const char *path, const char *paramName, double lo, double hi) {
  EffectOutcome out;
  auto stop = [&out](Verdict v, const std::string &message) {
    out.verdict = v;
    out.message = message;
    return out;
  };
  Plugin plugin;
  std::string error;
  if (!openPlugin(path, plugin, error)) return stop(Verdict::load, error);

  if (!hasStereoPorts(plugin.instance))
    return stop(Verdict::ports, "plugin is not a stereo effect with audio input");

  clap_param_info_t param{};
  if (!findParam(plugin.instance, paramName, param, error)) return stop(Verdict::param, error);
  if ((param.flags & CLAP_PARAM_IS_AUTOMATABLE) == 0)
    return stop(Verdict::param,
                std::string("parameter '") + paramName + "' is not automatable");
  if (lo < param.min_value || hi > param.max_value || lo >= hi)
    return stop(Verdict::param,
                std::string("probe range ") + std::to_string(lo) + ".." + std::to_string(hi) +
                  " outside parameter range " + std::to_string(param.min_value) + ".." +
                  std::to_string(param.max_value));
  out.paramSeen = true;

  if (!activate(plugin.instance, error)) return stop(Verdict::activate, error);

  EventQueue events;
  const double silencePeak = renderSilencePeak(plugin.instance, events);
  if (silencePeak > 1e-4) {
    deactivate(plugin.instance);
    return stop(Verdict::silence,
                "silence in does not give silence out: peak " + std::to_string(silencePeak) +
                  " (DC/bias defect)");
  }

  Measurement atLo, atHi;
  {
    EventQueue loEvents;
    loEvents.setParam(param, lo);
    atLo = renderTone(plugin.instance, loEvents);
  }
  plugin.instance->reset(plugin.instance);
  {
    EventQueue hiEvents;
    hiEvents.setParam(param, hi);
    atHi = renderTone(plugin.instance, hiEvents);
  }
  deactivate(plugin.instance);

  if (!atLo.finite || !atHi.finite)
    return stop(Verdict::finite, "output is not finite everywhere (NaN/Inf in the render)");
  if (atHi.rmsOut < 0.2)
    return stop(Verdict::collapse,
                "output collapses toward silence at high " + std::string(paramName) + " (rms " +
                  std::to_string(atHi.rmsOut) + ")");
  if (atLo.meanAbsDiff > 0.06)
    return stop(Verdict::loDiff,
                "at low " + std::string(paramName) +
                  " the output already departs from the input by " +
                  std::to_string(atLo.meanAbsDiff) +
                  " mean abs — the effect is not following its parameter");
  if (atHi.meanAbsDiff < 0.1)
    return stop(Verdict::hiDiff,
                "at high " + std::string(paramName) +
                  " the output tracks the input (mean abs diff " + std::to_string(atHi.meanAbsDiff) +
                  ") — the effect does nothing");
  if (atHi.meanAbsDiff < 4.0 * atLo.meanAbsDiff)
    return stop(Verdict::ratio,
                "the parameter does not control the departure from the input: " +
                  std::to_string(atLo.meanAbsDiff) + " at low vs " +
                  std::to_string(atHi.meanAbsDiff) + " at high");

  char summary[256];
  std::snprintf(summary, sizeof summary, "%s %.17g -> mean abs diff %.4f, %s %.17g -> %.4f "
                "(rms %.3f), silence peak %.2e",
                paramName, lo, atLo.meanAbsDiff, paramName, hi, atHi.meanAbsDiff, atHi.rmsOut,
                silencePeak);
  out.message = summary;
  return out;
}

// The probe is the gate. `effect` mode exits nonzero when the plugin fails any
// stage. `expect-broken` mode is the negative control: it passes only when the
// plugin is structurally the right effect (loads, stereo ports, automatable
// parameter present) AND the measurement stages reject it — a wrong path, a
// corrupt bundle or a probe crash can no longer masquerade as the gate biting.
int probeEffect(const char *path, const char *paramName, double lo, double hi) {
  const EffectOutcome outcome = measureEffect(path, paramName, lo, hi);
  if (outcome.verdict != Verdict::pass) return fail(outcome.message);
  std::printf("effect probe: %s\n", outcome.message.c_str());
  return 0;
}

int probeExpectBroken(const char *path, const char *paramName, double lo, double hi) {
  const EffectOutcome outcome = measureEffect(path, paramName, lo, hi);
  switch (outcome.verdict) {
  case Verdict::pass:
    return fail("the deliberately broken plugin PASSED the gate — the probe is vacuous (" +
                outcome.message + ")");
  case Verdict::load:
  case Verdict::ports:
  case Verdict::param:
  case Verdict::activate:
    return fail("the broken fixture did not even reach the measurement stages (" +
                outcome.message + ") — the control proves nothing about the gate");
  default:
    break;
  }
  std::printf("effect probe: broken fixture rejected at the measurement stage as designed: %s\n",
              outcome.message.c_str());
  return 0;
}

// ostream/istream over an in-memory buffer for the state roundtrip.
struct StateBuffer {
  std::vector<char> bytes;
  size_t readPos = 0;

  static int64_t CLAP_ABI write(const clap_ostream_t *stream, const void *buffer, uint64_t size) {
    auto *self = static_cast<StateBuffer *>(stream->ctx);
    const char *first = static_cast<const char *>(buffer);
    self->bytes.insert(self->bytes.end(), first, first + size);
    return static_cast<int64_t>(size);
  }
  static int64_t CLAP_ABI read(const clap_istream_t *stream, void *buffer, uint64_t size) {
    auto *self = static_cast<StateBuffer *>(stream->ctx);
    if (self->readPos >= self->bytes.size()) return 0;
    const uint64_t left = self->bytes.size() - self->readPos;
    const uint64_t n = size < left ? size : left;
    std::memcpy(buffer, self->bytes.data() + self->readPos, n);
    self->readPos += n;
    return static_cast<int64_t>(n);
  }

  clap_ostream_t ostream{this, write};
  clap_istream_t istream{this, read};
};

bool readParam(const clap_plugin_t *plugin, clap_id id, double &value) {
  const auto *params = static_cast<const clap_plugin_params_t *>(
    plugin->get_extension(plugin, CLAP_EXT_PARAMS));
  return params && params->get_value && params->get_value(plugin, id, &value);
}

int probeState(const char *path, const char *paramName, double value) {
  std::string error;
  clap_param_info_t param{};

  // Instance A: set the parameter away from its default, then save.
  StateBuffer state;
  {
    Plugin a;
    if (!openPlugin(path, a, error)) return fail(error);
    if (!findParam(a.instance, paramName, param, error)) return fail(error);
    if ((param.flags & CLAP_PARAM_IS_AUTOMATABLE) == 0)
      return fail(std::string("parameter '") + paramName + "' is not automatable");
    if (!activate(a.instance, error)) return fail(error);
    EventQueue events;
    events.setParam(param, value);
    // One block of tone is enough for the event to land in the DSP state.
    (void)renderTone(a.instance, events);
    deactivate(a.instance);

    double applied = 0.0;
    if (!readParam(a.instance, param.id, applied) || std::fabs(applied - value) > 1e-3)
      return fail("parameter did not apply before save (read back " + std::to_string(applied) +
                  ", wanted " + std::to_string(value) + ")");

    const auto *stateExt = static_cast<const clap_plugin_state_t *>(
      a.instance->get_extension(a.instance, CLAP_EXT_STATE));
    if (!stateExt || !stateExt->save || !stateExt->load)
      return fail("plugin exposes no state extension — nothing survives a reload");
    if (!stateExt->save(a.instance, &state.ostream) || state.bytes.empty())
      return fail("state save failed or wrote nothing");
  }

  // Instance B: a fresh instance must come up at the default, then the saved
  // state must restore the value — not the default, not noise.
  {
    Plugin b;
    if (!openPlugin(path, b, error)) return fail(error);
    double initial = 0.0;
    if (!readParam(b.instance, param.id, initial))
      return fail("fresh instance does not report the parameter");
    if (std::fabs(initial - value) <= 1e-3 && std::fabs(param.default_value - value) > 1e-3) {
      // The fresh instance already holding the target value would make the
      // roundtrip vacuous: nothing proves the load did the work.
      return fail("fresh instance already holds the target value — the roundtrip proves nothing");
    }
    const auto *stateExt = static_cast<const clap_plugin_state_t *>(
      b.instance->get_extension(b.instance, CLAP_EXT_STATE));
    if (!stateExt || !stateExt->load) return fail("plugin exposes no state load");
    if (!stateExt->load(b.instance, &state.istream))
      return fail("state load rejected the saved bytes");
    double restored = 0.0;
    if (!readParam(b.instance, param.id, restored))
      return fail("parameter unreadable after state load");
    if (std::fabs(restored - value) > 1e-3)
      return fail("parameter state did not survive save and reload: wanted " +
                  std::to_string(value) + ", read back " + std::to_string(restored) +
                  " (default " + std::to_string(param.default_value) + ")");
    std::printf("effect probe: %s %.17g saved, reloaded into a fresh instance at %.17g "
                "(default %.17g)\n",
                paramName, value, restored, param.default_value);
  }
  return 0;
}

} // namespace

int main(int argc, char **argv) {
  if (argc < 3) {
    std::fprintf(stderr, "usage: %s <plugin.clap> effect <param> <lo> <hi>\n"
                         "       %s <plugin.clap> expect-broken <param> <lo> <hi>\n"
                         "       %s <plugin.clap> state <param> <value>\n"
                         "       %s <plugin.clap> reverb\n",
                 argv[0], argv[0], argv[0], argv[0]);
    return 2;
  }
  const std::string mode = argv[2];
  try {
    if (mode == "reverb" && argc == 3) return probeReverb(argv[1]);
    if (mode == "effect" && argc == 6)
      return probeEffect(argv[1], argv[3], std::stod(argv[4]), std::stod(argv[5]));
    if (mode == "expect-broken" && argc == 6)
      return probeExpectBroken(argv[1], argv[3], std::stod(argv[4]), std::stod(argv[5]));
    if (mode == "state" && argc == 5) return probeState(argv[1], argv[3], std::stod(argv[4]));
  } catch (const std::exception &) {
    std::fprintf(stderr, "effect probe: bad numeric argument\n");
    return 2;
  }
  std::fprintf(stderr, "effect probe: bad mode or argument count '%s'\n", mode.c_str());
  return 2;
}
