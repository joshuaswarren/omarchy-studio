// Unit tests for the Track B3 prompt-generated DSP (prompt_dsp.h). These run
// against the header directly — no dlopen, no CLAP host — so a knob-table or
// render-loop regression fails here before the plugin is even built into a
// .clap. Cross-checked from outside the plugin by integration_host.cpp, which
// loads the built binary and re-asserts the contract through the CLAP ABI.

#include "prompt_dsp.h"

#include <algorithm>
#include <cmath>
#include <cstdio>
#include <vector>

namespace {

int g_checks = 0;
int g_failures = 0;

#define CHECK(cond)                                                                                \
  do {                                                                                             \
    ++g_checks;                                                                                    \
    if (!(cond)) {                                                                                 \
      ++g_failures;                                                                                \
      std::fprintf(stderr, "param_unit: FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond);             \
    }                                                                                              \
  } while (0)

constexpr uint32_t kFrames = 64;

// --- CLAP input event list built over stable storage ------------------------

struct EventList {
  std::vector<clap_event_param_value_t> events;
  std::vector<const clap_event_header_t *> headers;

  void push(uint32_t time, clap_id paramId, double value, uint16_t type = CLAP_EVENT_PARAM_VALUE,
            uint16_t spaceId = CLAP_CORE_EVENT_SPACE_ID,
            uint32_t declaredSize = sizeof(clap_event_param_value_t)) {
    clap_event_param_value_t ev{};
    ev.header.size = declaredSize;
    ev.header.time = time;
    ev.header.space_id = spaceId;
    ev.header.type = type;
    ev.param_id = paramId;
    ev.value = value;
    events.push_back(ev);
  }

  // Call after the last push(): vector reallocation would dangle pointers.
  const clap_input_events_t *wrap() {
    headers.clear();
    for (const clap_event_param_value_t &ev : events) headers.push_back(&ev.header);
    return &api;
  }

  static uint32_t CLAP_ABI sizeCallback(const clap_input_events_t *list) {
    return static_cast<uint32_t>(static_cast<const EventList *>(list->ctx)->headers.size());
  }
  static const clap_event_header_t *CLAP_ABI getCallback(const clap_input_events_t *list,
                                                         uint32_t index) {
    const EventList *self = static_cast<const EventList *>(list->ctx);
    return index < self->headers.size() ? self->headers[index] : nullptr;
  }

  clap_input_events_t api = {this, sizeCallback, getCallback};
};

// Fills both channels with a deterministic input ramp (never subnormal).
void fillInput(std::vector<float> &left, std::vector<float> &right) {
  for (uint32_t i = 0; i < kFrames; ++i) {
    left[i] = 0.25f * std::sin(2.0f * 3.14159265358979323846f * static_cast<float>(i) / 16.0f);
    right[i] = -0.5f * static_cast<float>(i) / static_cast<float>(kFrames);
  }
}

} // namespace

int main() {
  using prompt_dsp::kGainParamId;
  using prompt_dsp::kParamCount;
  using prompt_dsp::kParams;

  // --- knob table ------------------------------------------------------------
  CHECK(kParamCount == 1);
  CHECK(kParams[0].id == kGainParamId);
  for (uint32_t i = 0; i < kParamCount; ++i) {
    const prompt_dsp::ParamSpec &spec = kParams[i];
    CHECK(spec.name && spec.name[0] != '\0');
    CHECK(std::isfinite(spec.minValue) && std::isfinite(spec.maxValue) &&
          std::isfinite(spec.defaultValue));
    CHECK(spec.minValue <= spec.defaultValue && spec.defaultValue <= spec.maxValue);
    CHECK(spec.minValue <= 1.0 && spec.maxValue >= 1.0); // unity gain must be in range
    for (uint32_t j = i + 1; j < kParamCount; ++j) CHECK(spec.id != kParams[j].id);
  }

  // --- find / clamp ----------------------------------------------------------
  CHECK(prompt_dsp::findParam(kGainParamId) == &kParams[0]);
  CHECK(prompt_dsp::findParam(4242) == nullptr);

  const prompt_dsp::ParamSpec &gain = kParams[0];
  CHECK(prompt_dsp::clampParam(gain, -1.0) == 0.0);
  CHECK(prompt_dsp::clampParam(gain, 2.5) == 2.5);
  CHECK(prompt_dsp::clampParam(gain, 100.0) == 4.0);
  CHECK(prompt_dsp::clampParam(gain, std::nan("")) == 1.0);
  CHECK(prompt_dsp::clampParam(gain, HUGE_VAL) == 1.0);

  // --- display text round-trip ----------------------------------------------
  char text[32] = {};
  CHECK(prompt_dsp::formatParamText(gain, 1.0, text, sizeof(text)));
  double parsed = -99.0;
  CHECK(prompt_dsp::parseParamText(gain, text, &parsed));
  CHECK(parsed == 1.0);
  CHECK(prompt_dsp::formatParamText(gain, 100.0, text, sizeof(text))); // clamped for display
  CHECK(prompt_dsp::parseParamText(gain, text, &parsed) && parsed == 4.0);
  CHECK(!prompt_dsp::parseParamText(gain, "garbage", &parsed));
  CHECK(!prompt_dsp::parseParamText(gain, "1.5 junk", &parsed));
  CHECK(!prompt_dsp::parseParamText(gain, "", &parsed));
  CHECK(!prompt_dsp::formatParamText(gain, 1.0, nullptr, sizeof(text)));
  CHECK(!prompt_dsp::formatParamText(gain, 1.0, text, 0));

  // --- Dsp defaults + reset contract ------------------------------------------
  prompt_dsp::Dsp dsp;
  CHECK(dsp.gain.load() == 1.0);
  dsp.gain.store(0.25);
  dsp.reset(); // reset must PRESERVE parameter values
  CHECK(dsp.gain.load() == 0.25);

  // --- applyParamValue ---------------------------------------------------------
  clap_event_param_value_t ev{};
  ev.header.size = sizeof(ev);
  ev.header.time = 0;
  ev.header.space_id = CLAP_CORE_EVENT_SPACE_ID;
  ev.header.type = CLAP_EVENT_PARAM_VALUE;
  ev.param_id = kGainParamId;
  ev.value = 0.5;
  prompt_dsp::applyParamValue(dsp, &ev);
  CHECK(dsp.gain.load() == 0.5);
  ev.value = 100.0;
  prompt_dsp::applyParamValue(dsp, &ev);
  CHECK(dsp.gain.load() == 4.0);
  ev.value = std::nan("");
  prompt_dsp::applyParamValue(dsp, &ev);
  CHECK(dsp.gain.load() == 1.0); // non-finite falls back to default
  ev.param_id = 999;
  ev.value = 0.125;
  prompt_dsp::applyParamValue(dsp, &ev);
  CHECK(dsp.gain.load() == 1.0); // unknown id ignored
  prompt_dsp::applyParamValue(dsp, nullptr);
  CHECK(dsp.gain.load() == 1.0); // null event ignored

  // --- processSample -----------------------------------------------------------
  CHECK(prompt_dsp::processSample(dsp, 0.25f, 0) == 0.25f);
  dsp.gain.store(0.5);
  CHECK(prompt_dsp::processSample(dsp, 0.25f, 0) == 0.125f);
  CHECK(prompt_dsp::processSample(dsp, 0.25f, 1) == 0.125f);
  dsp.gain.store(1.0);

  // --- render: buffers ----------------------------------------------------------
  std::vector<float> inL(kFrames), inR(kFrames), outL(kFrames, -99.0f), outR(kFrames, -99.0f);
  fillInput(inL, inR);
  const float *inData[] = {inL.data(), inR.data()};
  float *outData[] = {outL.data(), outR.data()};

  prompt_dsp::render(dsp, outData, 2, kFrames, inData, 2, nullptr);
  for (uint32_t i = 0; i < kFrames; ++i) {
    CHECK(outL[i] == inL[i]); // unity gain is an exact pass-through
    CHECK(outR[i] == inR[i]);
  }

  std::fill(outL.begin(), outL.end(), -99.0f);
  std::fill(outR.begin(), outR.end(), -99.0f);
  prompt_dsp::render(dsp, outData, 2, kFrames, nullptr, 0, nullptr); // missing input -> silence
  for (uint32_t i = 0; i < kFrames; ++i) {
    CHECK(outL[i] == 0.0f);
    CHECK(outR[i] == 0.0f);
  }

  prompt_dsp::render(dsp, nullptr, 2, kFrames, inData, 2, nullptr); // null output -> no crash

  // --- render: param events at sample offsets -----------------------------------
  EventList list;
  list.push(0, kGainParamId, 0.5);
  list.wrap();
  std::fill(outL.begin(), outL.end(), -99.0f);
  std::fill(outR.begin(), outR.end(), -99.0f);
  prompt_dsp::render(dsp, outData, 2, kFrames, inData, 2, list.wrap());
  for (uint32_t i = 0; i < kFrames; ++i) {
    CHECK(outL[i] == 0.5f * inL[i]); // gain 0.5 is exact in binary floating point
    CHECK(outR[i] == 0.5f * inR[i]);
  }

  list.events.clear();
  list.push(32, kGainParamId, 2.0);
  list.wrap();
  std::fill(outL.begin(), outL.end(), -99.0f);
  std::fill(outR.begin(), outR.end(), -99.0f);
  prompt_dsp::render(dsp, outData, 2, kFrames, inData, 2, list.wrap());
  CHECK(dsp.gain.load() == 2.0);
  for (uint32_t i = 0; i < kFrames; ++i) {
    // Knob state persists across blocks: the 0.5 from the previous block holds
    // until the event sample, then 2.0 takes over.
    CHECK(outL[i] == (i < 32 ? 0.5f * inL[i] : 2.0f * inL[i]));
    CHECK(outR[i] == (i < 32 ? 0.5f * inR[i] : 2.0f * inR[i]));
  }

  list.events.clear();
  list.push(16, kGainParamId, 0.5);
  list.push(48, kGainParamId, 0.25);
  list.wrap();
  prompt_dsp::render(dsp, outData, 2, kFrames, inData, 2, list.wrap());
  CHECK(dsp.gain.load() == 0.25);
  for (uint32_t i = 0; i < kFrames; ++i) {
    // 2.0 from the previous block until sample 16, then 0.5, then 0.25 at 48.
    const float expectL = i < 16 ? 2.0f * inL[i] : (i < 48 ? 0.5f * inL[i] : 0.25f * inL[i]);
    const float expectR = i < 16 ? 2.0f * inR[i] : (i < 48 ? 0.5f * inR[i] : 0.25f * inR[i]);
    CHECK(outL[i] == expectL);
    CHECK(outR[i] == expectR);
  }

  list.events.clear();
  list.push(kFrames, kGainParamId, 4.0); // at the block end: never drained this block
  list.wrap();
  prompt_dsp::render(dsp, outData, 2, kFrames, inData, 2, list.wrap());
  for (uint32_t i = 0; i < kFrames; ++i) CHECK(outL[i] == 0.25f * inL[i]);
  list.events.clear();
  list.push(0, kGainParamId, 4.0);
  list.wrap();
  prompt_dsp::render(dsp, outData, 2, kFrames, inData, 2, list.wrap()); // next block applies it
  for (uint32_t i = 0; i < kFrames; ++i) CHECK(outL[i] == 4.0f * inL[i]);
  dsp.gain.store(1.0);

  // --- render: hostile events are ignored ---------------------------------------
  list.events.clear();
  list.push(8, 999, 0.0);               // unknown id
  list.push(9, kGainParamId, 1.0,       // right id...
            CLAP_EVENT_PARAM_VALUE, 7); // ...wrong event space
  list.push(10, kGainParamId, 1.0, CLAP_EVENT_MIDI);
  list.wrap();
  prompt_dsp::render(dsp, outData, 2, kFrames, inData, 2, list.wrap());
  for (uint32_t i = 0; i < kFrames; ++i) CHECK(outL[i] == inL[i]); // pass-through untouched

  // Undersized events must never be read past their declared extent: a header
  // claiming only header bytes (or less) is ignored even though type/space
  // look like a param change. The knob must not move.
  list.events.clear();
  list.push(8, kGainParamId, 0.0, CLAP_EVENT_PARAM_VALUE, CLAP_CORE_EVENT_SPACE_ID,
            sizeof(clap_event_header_t));
  list.push(9, kGainParamId, 0.0, CLAP_EVENT_PARAM_VALUE, CLAP_CORE_EVENT_SPACE_ID, 8);
  list.wrap();
  prompt_dsp::render(dsp, outData, 2, kFrames, inData, 2, list.wrap());
  CHECK(dsp.gain.load() == 1.0);
  for (uint32_t i = 0; i < kFrames; ++i) CHECK(outL[i] == inL[i]);

  // dispatchEvent centralizes the same hostile-input filter.
  clap_event_param_value_t hostile{};
  hostile.header.size = sizeof(clap_event_header_t); // undersized for param_value
  hostile.header.space_id = CLAP_CORE_EVENT_SPACE_ID;
  hostile.header.type = CLAP_EVENT_PARAM_VALUE;
  hostile.param_id = kGainParamId;
  hostile.value = 0.0;
  prompt_dsp::dispatchEvent(dsp, &hostile.header);
  CHECK(dsp.gain.load() == 1.0);
  prompt_dsp::dispatchEvent(dsp, nullptr);
  CHECK(dsp.gain.load() == 1.0);

  // --- degenerate blocks ---------------------------------------------------------
  prompt_dsp::render(dsp, outData, 2, 0, inData, 2, nullptr); // zero frames -> no crash
  prompt_dsp::render(dsp, outData, 0, kFrames, inData, 2, nullptr);

  std::printf("param_unit: %d checks, %d failed\n", g_checks, g_failures);
  return g_failures == 0 ? 0 : 1;
}
