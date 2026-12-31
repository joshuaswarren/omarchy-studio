// Track B3 prompt-generated DSP: the parameter table and render loop that the
// prompt generator owns. plugin.cpp wires this into the CLAP ABI and stays
// generic, so this header is also unit-testable without dlopen'ing a module.
//
// Everything here runs on the CLAP audio thread: no allocation, locking, I/O,
// or unbounded work.

#ifndef TRACK_B3_PROMPT_DSP_H
#define TRACK_B3_PROMPT_DSP_H

#include <clap/clap.h>

#include <atomic>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>

namespace prompt_dsp {

// --- prompt knob table ------------------------------------------------------

// One row per knob the prompt asked for. kParamCount is the number the host
// scan (plugin params extension) and the CI integration gate assert against.
constexpr uint32_t kParamCount = 1;

constexpr clap_id kGainParamId = 0;

struct ParamSpec {
  clap_id id;
  const char *name;
  double minValue;
  double maxValue;
  double defaultValue;
};

inline constexpr ParamSpec kParams[kParamCount] = {
  {kGainParamId, "Gain", 0.0, 4.0, 1.0},
};

static_assert(sizeof(kParams) / sizeof(kParams[0]) == kParamCount,
              "kParamCount must match the knob table");

// Returns the table row for `id`, or nullptr when the id is not one of ours.
inline const ParamSpec *findParam(clap_id id) {
  for (uint32_t i = 0; i < kParamCount; ++i)
    if (kParams[i].id == id) return &kParams[i];
  return nullptr;
}

// Parameter values must never leave [minValue, maxValue]; a non-finite value
// falls back to the default so a bad automation curve cannot blow up the
// render. Everything the plugin stores goes through this clamp.
inline double clampParam(const ParamSpec &spec, double value) {
  if (!std::isfinite(value)) return spec.defaultValue;
  if (value < spec.minValue) return spec.minValue;
  if (value > spec.maxValue) return spec.maxValue;
  return value;
}

// value_to_text: fixed two-decimal display, clamped so a host can never show
// an out-of-range value. text_to_value round-trips this exactly.
inline bool formatParamText(const ParamSpec &spec, double value, char *buffer,
                            uint32_t bufferCapacity) {
  if (!buffer || bufferCapacity == 0) return false;
  std::snprintf(buffer, bufferCapacity, "%.2f", clampParam(spec, value));
  return true;
}

// text_to_value: strict strtod with no trailing garbage, then the usual clamp.
inline bool parseParamText(const ParamSpec &spec, const char *text, double *outValue) {
  if (!text || !outValue || text[0] == '\0') return false;
  char *end = nullptr;
  const double parsed = std::strtod(text, &end);
  if (end == text) return false;
  while (*end == ' ' || *end == '\t') ++end;
  if (*end != '\0') return false;
  if (!std::isfinite(parsed)) return false;
  *outValue = clampParam(spec, parsed);
  return true;
}

// --- render state -----------------------------------------------------------

struct Dsp {
  // Knob value the DSP reads. std::atomic because the host may write from the
  // main thread (params flush, get/set) while the audio thread renders;
  // relaxed ordering is enough for a scalar knob.
  std::atomic<double> gain{kParams[0].defaultValue};

  // CLAP reset() contract: clear DSP state but PRESERVE parameter values.
  // The gain-only scaffold keeps no other state, so this is a no-op.
  void reset() {}
};

// The generated per-sample DSP. Keep this function free of allocation,
// locking, I/O, and unbounded work: it runs on the audio thread.
inline float processSample(const Dsp &dsp, float input, uint32_t channel) {
  (void)channel;
  return static_cast<float>(static_cast<double>(input) * dsp.gain.load(std::memory_order_relaxed));
}

// Applies one full-size CLAP param value event on the audio thread. Unknown
// ids and out-of-range values are rejected/clamped here, never trusted. The
// caller must have validated the event's declared size — dispatchEvent does.
inline void applyParamValue(Dsp &dsp, const clap_event_param_value_t *event) {
  if (!event) return;
  const ParamSpec *spec = findParam(event->param_id);
  if (!spec) return;
  dsp.gain.store(clampParam(*spec, event->value), std::memory_order_relaxed);
}

// Central filter for one core-space event header: validates the declared size
// BEFORE any read past the header, then the space, type, and param-value
// payload size. Only header->size bytes are valid memory for an event, so an
// undersized hostile event must never be cast to a larger type.
inline void dispatchEvent(Dsp &dsp, const clap_event_header_t *header) {
  if (!header) return;
  if (header->size < sizeof(clap_event_header_t)) return;
  if (header->space_id != CLAP_CORE_EVENT_SPACE_ID) return;
  if (header->type != CLAP_EVENT_PARAM_VALUE) return;
  if (header->size < sizeof(clap_event_param_value_t)) return;
  applyParamValue(dsp, reinterpret_cast<const clap_event_param_value_t *>(header));
}

// Renders one block: drains param events at their sample offsets, then writes
// every output channel. Missing input channels (null buffer, fewer channels,
// or null channel pointers) render silence, as does a null `inData`. Hosts
// deliver in_events sorted by time; events past the block end wait for the
// host's next block. PRECONDITION: every outData[channel] pointer is valid —
// the plugin validates this before delegating, and direct callers (unit
// tests) must do the same.
inline void render(Dsp &dsp,
                   float *const *outData,
                   uint32_t outChannels,
                   uint32_t frames,
                   const float *const *inData = nullptr,
                   uint32_t inChannels = 0,
                   const clap_input_events_t *inEvents = nullptr) {
  if (!outData || outChannels == 0) return;
  uint32_t eventIndex = 0;
  const uint32_t eventCount = inEvents ? inEvents->size(inEvents) : 0;
  for (uint32_t frame = 0; frame < frames; ++frame) {
    while (eventIndex < eventCount) {
      const clap_event_header_t *header = inEvents->get(inEvents, eventIndex);
      if (!header || header->time > frame) break;
      ++eventIndex;
      dispatchEvent(dsp, header);
    }
    for (uint32_t channel = 0; channel < outChannels; ++channel) {
      const float in =
        inData && channel < inChannels && inData[channel] ? inData[channel][frame] : 0.0f;
      outData[channel][frame] = processSample(dsp, in, channel);
    }
  }
}

} // namespace prompt_dsp

#endif // TRACK_B3_PROMPT_DSP_H
