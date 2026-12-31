// Track B3 integration test: loads the built .clap the way a host does
// (dlopen -> clap_entry -> factory -> create -> init -> activate -> process)
// and asserts the G20 contract end to end:
//   1. no crash across the full lifecycle, including hostile calls;
//   2. the prompt parameter count and metadata;
//   3. expected audio output for known knob values (exact where the gain is a
//      power of two, since multiplying by 2^n is exact in binary floats).
//
// Expected values are hardcoded here on purpose: they must not be able to
// drift in lockstep with prompt_dsp.h, which param_unit.cpp already checks.

#include <clap/clap.h>

#include <dlfcn.h>

#include <array>
#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>

namespace {

constexpr uint32_t kFrames = 64;
constexpr double kSampleRate = 48000.0;

// The contract under test. Keep in sync with plugins/track-b3/prompt_dsp.h.
constexpr uint32_t kExpectedParamCount = 1;
constexpr clap_id kExpectedParamId = 0;
constexpr double kExpectedMin = 0.0;
constexpr double kExpectedMax = 4.0;
constexpr double kExpectedDefault = 1.0;
constexpr const char *kExpectedParamName = "Gain";
constexpr const char *kExpectedPluginId =
  "com.warrenappliedlabs.omarchy-studio.track-b3-prompt";

int g_checks = 0;
int g_failures = 0;

#define CHECK(cond)                                                                                \
  do {                                                                                             \
    ++g_checks;                                                                                     \
    if (!(cond)) {                                                                                  \
      ++g_failures;                                                                                 \
      std::fprintf(stderr, "b3-integration: FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond);          \
    }                                                                                               \
  } while (0)

#define REQUIRE(cond)                                                                              \
  do {                                                                                             \
    ++g_checks;                                                                                     \
    if (!(cond)) {                                                                                  \
      ++g_failures;                                                                                 \
      std::fprintf(stderr, "b3-integration: ABORT %s:%d: %s\n", __FILE__, __LINE__, #cond);         \
      return false;                                                                                 \
    }                                                                                               \
  } while (0)

// --- host callbacks ----------------------------------------------------------

const void *CLAP_ABI hostGetExtension(const clap_host_t *, const char *) { return nullptr; }
void CLAP_ABI hostNoop(const clap_host_t *) {}

clap_host_t makeHost() {
  clap_host_t host = {CLAP_VERSION_INIT, nullptr, "track-b3-integration-host", "Omarchy Studio",
                      "https://github.com/joshuaswarren/omarchy-studio", "0.1.0",
                      hostGetExtension, hostNoop, hostNoop, hostNoop};
  return host;
}

// --- CLAP event queues --------------------------------------------------------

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

uint32_t CLAP_ABI inputEventsEmptySize(const clap_input_events_t *) { return 0; }
const clap_event_header_t *CLAP_ABI inputEventsEmptyGet(const clap_input_events_t *, uint32_t) {
  return nullptr;
}
const clap_input_events_t kEmptyEvents = {nullptr, inputEventsEmptySize, inputEventsEmptyGet};

bool CLAP_ABI outputEventsTryPush(const clap_output_events_t *, const clap_event_header_t *) {
  return false;
}
const clap_output_events_t kOutputEvents = {nullptr, outputEventsTryPush};

// --- audio helpers --------------------------------------------------------------

using Block = std::array<float, kFrames>;

void fillInput(Block &left, Block &right) {
  for (uint32_t i = 0; i < kFrames; ++i) {
    left[i] = 0.25f * std::sin(2.0f * 3.14159265358979323846f * static_cast<float>(i) / 16.0f);
    right[i] = -0.5f * static_cast<float>(i) / static_cast<float>(kFrames);
  }
}

// Processes one stereo block through the plugin. Returns the process status;
// the caller asserts on it.
clap_process_status processBlock(const clap_plugin_t *plugin,
                                 const clap_input_events_t *inEvents,
                                 const float *inL,
                                 const float *inR,
                                 Block &outL,
                                 Block &outR,
                                 bool withInput = true,
                                 uint32_t frames = kFrames) {
  outL.fill(-99.0f);
  outR.fill(-99.0f);
  float *inputData[] = {const_cast<float *>(inL), const_cast<float *>(inR)};
  float *outputData[] = {outL.data(), outR.data()};
  clap_audio_buffer_t input = {withInput ? inputData : nullptr, nullptr, withInput ? 2u : 0u, 0, 0};
  clap_audio_buffer_t output = {outputData, nullptr, 2, 0, 0};

  clap_process_t process{};
  process.steady_time = 0;
  process.frames_count = frames;
  process.transport = nullptr;
  process.audio_inputs = &input;
  process.audio_outputs = &output;
  process.audio_inputs_count = withInput ? 1u : 0u;
  process.audio_outputs_count = 1;
  process.in_events = inEvents ? inEvents : &kEmptyEvents;
  process.out_events = &kOutputEvents;
  return plugin->process(plugin, &process);
}

// Drives one block and asserts: CONTINUE status and exactly `gain * input` on
// both channels (exact for power-of-two gains).
void expectGainBlock(const clap_plugin_t *plugin, const clap_input_events_t *inEvents, double gain,
                     const Block &inL, const Block &inR, Block &outL, Block &outR) {
  const clap_process_status status =
    processBlock(plugin, inEvents, inL.data(), inR.data(), outL, outR);
  CHECK(status == CLAP_PROCESS_CONTINUE);
  for (uint32_t i = 0; i < kFrames; ++i) {
    CHECK(outL[i] == static_cast<float>(inL[i] * gain));
    CHECK(outR[i] == static_cast<float>(inR[i] * gain));
  }
}

// --- session: everything the teardown needs -----------------------------------

struct HostSession {
  void *library = nullptr;
  const clap_plugin_entry_t *entry = nullptr;
  const clap_plugin_t *plugin = nullptr;
  bool entryInited = false;

  void teardown() {
    if (plugin) {
      plugin->destroy(plugin);
      plugin = nullptr;
    }
    if (entry && entryInited) {
      entry->deinit();
      entryInited = false;
    }
    if (library) {
      dlclose(library);
      library = nullptr;
    }
  }
};

// The whole suite; returns false only on an abort-worthy failure.
bool runSuite(const char *clapPath, HostSession &session) {
  // 1. Library load: dlopen + clap_entry sanity -------------------------------
  session.library = dlopen(clapPath, RTLD_NOW | RTLD_LOCAL);
  REQUIRE(session.library != nullptr);
  session.entry = static_cast<const clap_plugin_entry_t *>(dlsym(session.library, "clap_entry"));
  REQUIRE(session.entry != nullptr);
  REQUIRE(clap_version_is_compatible(session.entry->clap_version));
  REQUIRE(session.entry->init != nullptr && session.entry->deinit != nullptr &&
          session.entry->get_factory != nullptr);
  REQUIRE(session.entry->init(clapPath));
  session.entryInited = true;

  const clap_plugin_entry_t *entry = session.entry;

  // 2. Factory + descriptor ----------------------------------------------------
  const auto *factory =
    static_cast<const clap_plugin_factory_t *>(entry->get_factory(CLAP_PLUGIN_FACTORY_ID));
  REQUIRE(factory != nullptr);
  REQUIRE(entry->get_factory("clap.not-a-factory") == nullptr);
  REQUIRE(factory->get_plugin_count(factory) == 1);
  REQUIRE(factory->get_plugin_descriptor(factory, 1) == nullptr);
  const clap_plugin_descriptor_t *descriptor = factory->get_plugin_descriptor(factory, 0);
  REQUIRE(descriptor != nullptr);
  REQUIRE(descriptor->id != nullptr && std::strcmp(descriptor->id, kExpectedPluginId) == 0);
  REQUIRE(descriptor->name != nullptr && descriptor->name[0] != '\0');
  REQUIRE(descriptor->version != nullptr && descriptor->version[0] != '\0');

  const clap_host_t kHost = makeHost();

  // 3. Hostile creation paths must return null, not crash ----------------------
  REQUIRE(factory->create_plugin(factory, &kHost, "com.example.wrong-id") == nullptr);
  REQUIRE(factory->create_plugin(factory, nullptr, kExpectedPluginId) == nullptr);
  {
    const clap_plugin_t *bare = factory->create_plugin(factory, &kHost, kExpectedPluginId);
    REQUIRE(bare != nullptr);
    if (bare) bare->destroy(bare); // destroy without init: must not crash
  }

  // 4. Create + init + extensions ----------------------------------------------
  session.plugin = factory->create_plugin(factory, &kHost, kExpectedPluginId);
  REQUIRE(session.plugin != nullptr);
  const clap_plugin_t *plugin = session.plugin;
  REQUIRE(plugin->init(plugin));

  const auto *audioPorts =
    static_cast<const clap_plugin_audio_ports_t *>(plugin->get_extension(plugin,
                                                                         CLAP_EXT_AUDIO_PORTS));
  const auto *params =
    static_cast<const clap_plugin_params_t *>(plugin->get_extension(plugin, CLAP_EXT_PARAMS));
  const auto *latency =
    static_cast<const clap_plugin_latency_t *>(plugin->get_extension(plugin, CLAP_EXT_LATENCY));
  REQUIRE(audioPorts != nullptr);
  REQUIRE(params != nullptr);
  REQUIRE(latency != nullptr);
  CHECK(plugin->get_extension(plugin, "clap.does-not-exist") == nullptr);
  CHECK(plugin->get_extension(plugin, nullptr) == nullptr);

  // 5. Parameter count + metadata (the G20 headline assertions) -----------------
  REQUIRE(params->count(plugin) == kExpectedParamCount);
  clap_param_info_t info{};
  CHECK(params->get_info(plugin, kExpectedParamCount, &info) == false);
  REQUIRE(params->get_info(plugin, 0, &info));
  CHECK(info.id == kExpectedParamId);
  CHECK((info.flags & CLAP_PARAM_IS_AUTOMATABLE) != 0);
  CHECK(std::isfinite(info.min_value) && std::isfinite(info.max_value) &&
        std::isfinite(info.default_value));
  CHECK(info.min_value == kExpectedMin);
  CHECK(info.max_value == kExpectedMax);
  CHECK(info.default_value == kExpectedDefault);
  CHECK(info.min_value <= info.default_value && info.default_value <= info.max_value);
  CHECK(info.name[0] != '\0' && std::strcmp(info.name, kExpectedParamName) == 0);
  CHECK(params->get_info(plugin, 0, nullptr) == false);

  double value = -99.0;
  CHECK(params->get_value(plugin, kExpectedParamId, &value));
  CHECK(value == kExpectedDefault);
  CHECK(params->get_value(plugin, 999, &value) == false);
  CHECK(params->get_value(plugin, kExpectedParamId, nullptr) == false);

  char text[64] = {};
  CHECK(params->value_to_text(plugin, kExpectedParamId, 1.0, text, sizeof(text)));
  CHECK(text[0] != '\0');
  double parsed = 0.0;
  CHECK(params->text_to_value(plugin, kExpectedParamId, text, &parsed));
  CHECK(std::fabs(parsed - 1.0) < 1e-9); // display round-trip
  CHECK(params->text_to_value(plugin, kExpectedParamId, "2", &parsed) && parsed == 2.0);
  CHECK(params->text_to_value(plugin, kExpectedParamId, "9", &parsed) && parsed == kExpectedMax);
  CHECK(params->text_to_value(plugin, kExpectedParamId, "garbage", &parsed) == false);
  CHECK(params->value_to_text(plugin, 999, 1.0, text, sizeof(text)) == false);

  // 6. Audio ports + latency ------------------------------------------------------
  REQUIRE(audioPorts->count(plugin, true) == 1);
  REQUIRE(audioPorts->count(plugin, false) == 1);
  clap_audio_port_info_t portIn{};
  clap_audio_port_info_t portOut{};
  REQUIRE(audioPorts->get(plugin, 0, true, &portIn));
  REQUIRE(audioPorts->get(plugin, 0, false, &portOut));
  CHECK((portIn.flags & CLAP_AUDIO_PORT_IS_MAIN) != 0);
  CHECK((portOut.flags & CLAP_AUDIO_PORT_IS_MAIN) != 0);
  CHECK(portIn.channel_count == 2 && portOut.channel_count == 2);
  CHECK(portIn.port_type != nullptr && std::strcmp(portIn.port_type, CLAP_PORT_STEREO) == 0);
  CHECK(audioPorts->get(plugin, 1, true, &portIn) == false);
  CHECK(latency->get(plugin) == 0);

  // 7. Activation guards ------------------------------------------------------------
  CHECK(plugin->activate(plugin, kSampleRate, 0, kFrames) == false); // min frames 0
  CHECK(plugin->activate(plugin, kSampleRate, kFrames, 16) == false); // max < min
  CHECK(plugin->activate(plugin, 0.0, kFrames, kFrames) == false); // bad sample rate
  CHECK(plugin->activate(plugin, kSampleRate, kFrames, kFrames));
  CHECK(plugin->start_processing(plugin));

  Block inL{}, inR{}, outL{}, outR{};
  fillInput(inL, inR);

  // 8. Expected audio output: default knob = exact pass-through ------------------
  expectGainBlock(plugin, nullptr, 1.0, inL, inR, outL, outR);

  // 9. Knob via automation event at sample 0 ---------------------------------------
  EventList events;
  events.push(0, kExpectedParamId, 0.5);
  expectGainBlock(plugin, events.wrap(), 0.5, inL, inR, outL, outR);
  CHECK(params->get_value(plugin, kExpectedParamId, &value) && value == 0.5);

  // 10. Mid-block automation: old value before the event sample ---------------------
  events.events.clear();
  events.push(32, kExpectedParamId, 0.25);
  {
    const clap_process_status status = processBlock(plugin, events.wrap(), inL.data(), inR.data(),
                                                    outL, outR);
    CHECK(status == CLAP_PROCESS_CONTINUE);
    for (uint32_t i = 0; i < kFrames; ++i) {
      // Knob state persists across blocks: the 0.5 set in step 9 holds until
      // the event sample, then 0.25 takes over.
      CHECK(outL[i] == (i < 32 ? static_cast<float>(inL[i] * 0.5)
                               : static_cast<float>(inL[i] * 0.25)));
      CHECK(outR[i] == (i < 32 ? static_cast<float>(inR[i] * 0.5)
                               : static_cast<float>(inR[i] * 0.25)));
    }
  }

  // 11. Out-of-range automation clamps to the knob range ----------------------------
  events.events.clear();
  events.push(0, kExpectedParamId, 100.0);
  expectGainBlock(plugin, events.wrap(), 4.0, inL, inR, outL, outR);
  CHECK(params->get_value(plugin, kExpectedParamId, &value) && value == kExpectedMax);

  // 12. Zero gain renders exact silence -----------------------------------------------
  events.events.clear();
  events.push(0, kExpectedParamId, 0.0);
  expectGainBlock(plugin, events.wrap(), 0.0, inL, inR, outL, outR);

  // 13. Hostile events are ignored -------------------------------------------------------
  events.events.clear();
  events.push(8, 999, 0.0);                     // unknown id
  events.push(9, kExpectedParamId, 3.0,         // right id, wrong event space
              CLAP_EVENT_PARAM_VALUE, 7);
  events.push(10, kExpectedParamId, 3.0, CLAP_EVENT_MIDI); // wrong type
  // Undersized payloads: only header->size bytes are valid memory for an
  // event, so these must be ignored without reading past them (and without
  // moving the knob).
  events.push(11, kExpectedParamId, 3.0, CLAP_EVENT_PARAM_VALUE, CLAP_CORE_EVENT_SPACE_ID,
              sizeof(clap_event_header_t));
  events.push(12, kExpectedParamId, 3.0, CLAP_EVENT_PARAM_VALUE, CLAP_CORE_EVENT_SPACE_ID, 8);
  expectGainBlock(plugin, events.wrap(), 0.0, inL, inR, outL, outR); // gain stays 0

  // 14. reset() preserves parameter values ------------------------------------------------
  plugin->reset(plugin);
  CHECK(params->get_value(plugin, kExpectedParamId, &value) && value == 0.0);
  expectGainBlock(plugin, nullptr, 0.0, inL, inR, outL, outR);

  // 15. Missing input renders silence --------------------------------------------------------
  {
    const clap_process_status nullStatus =
      processBlock(plugin, nullptr, nullptr, nullptr, outL, outR, false);
    CHECK(nullStatus == CLAP_PROCESS_CONTINUE);
    for (uint32_t i = 0; i < kFrames; ++i) CHECK(outL[i] == 0.0f && outR[i] == 0.0f);
  }

  // 16. Zero-frame block: CONTINUE, buffers untouched. Hand-rolled (not the
  // processBlock helper, which pre-fills the outputs) so the sentinel proves
  // the plugin never wrote.
  {
    Block guardL{}, guardR{};
    guardL.fill(-7.0f);
    guardR.fill(-7.0f);
    float *inputData[] = {const_cast<float *>(inL.data()), const_cast<float *>(inR.data())};
    float *outputData[] = {guardL.data(), guardR.data()};
    clap_audio_buffer_t input = {inputData, nullptr, 2, 0, 0};
    clap_audio_buffer_t output = {outputData, nullptr, 2, 0, 0};
    clap_process_t process{};
    process.frames_count = 0;
    process.audio_inputs = &input;
    process.audio_outputs = &output;
    process.audio_inputs_count = 1;
    process.audio_outputs_count = 1;
    process.in_events = &kEmptyEvents;
    process.out_events = &kOutputEvents;
    CHECK(plugin->process(plugin, &process) == CLAP_PROCESS_CONTINUE);
    bool untouched = true;
    for (uint32_t i = 0; i < kFrames; ++i)
      untouched = untouched && guardL[i] == -7.0f && guardR[i] == -7.0f;
    CHECK(untouched);
  }

  // 17. Broken output descriptors return CLAP_PROCESS_ERROR, no crash ----------------------
  {
    Block scratchL{}, scratchR{};
    float *outputData[] = {scratchL.data(), scratchR.data()};
    clap_audio_buffer_t output = {nullptr, nullptr, 2, 0, 0}; // no data32
    clap_audio_buffer_t input = {nullptr, nullptr, 0, 0, 0};
    clap_process_t process{};
    process.frames_count = kFrames;
    process.audio_inputs = &input;
    process.audio_outputs = &output;
    process.audio_inputs_count = 0;
    process.audio_outputs_count = 1;
    process.in_events = &kEmptyEvents;
    process.out_events = &kOutputEvents;
    CHECK(plugin->process(plugin, &process) == CLAP_PROCESS_ERROR);
    output.data32 = outputData;
    process.audio_outputs_count = 0; // no outputs at all
    CHECK(plugin->process(plugin, &process) == CLAP_PROCESS_ERROR);
    process.audio_outputs = nullptr;
    CHECK(plugin->process(plugin, &process) == CLAP_PROCESS_ERROR);
    CHECK(plugin->process(nullptr, &process) == CLAP_PROCESS_ERROR);
  }

  // 18. flush() applies queued param changes while stopped ----------------------------------
  plugin->stop_processing(plugin);
  plugin->deactivate(plugin);
  events.events.clear();
  events.push(0, kExpectedParamId, 2.0);
  params->flush(plugin, events.wrap(), &kOutputEvents);
  CHECK(params->get_value(plugin, kExpectedParamId, &value) && value == 2.0);
  params->flush(plugin, nullptr, &kOutputEvents); // null list: must not crash

  // 19. Re-activate cycle at a different rate; flushed knob still drives audio -------------
  CHECK(plugin->activate(plugin, 96000.0, 16, 128));
  CHECK(plugin->start_processing(plugin));
  expectGainBlock(plugin, nullptr, 2.0, inL, inR, outL, outR);
  events.events.clear();
  events.push(0, kExpectedParamId, 1.0);
  expectGainBlock(plugin, events.wrap(), 1.0, inL, inR, outL, outR);

  // 20. Clean teardown -----------------------------------------------------------------------
  plugin->stop_processing(plugin);
  plugin->deactivate(plugin);
  session.plugin = nullptr;
  plugin->destroy(plugin);
  entry->deinit();
  session.entryInited = false;
  session.entry = nullptr;
  dlclose(session.library);
  session.library = nullptr;
  return true;
}

} // namespace

int main(int argc, char **argv) {
  if (argc != 2) {
    std::fprintf(stderr, "usage: %s <track-b3-prompt.clap>\n", argv[0]);
    return 2;
  }

  HostSession session;
  const bool ok = runSuite(argc == 2 ? argv[1] : "", session);
  session.teardown(); // idempotent; also runs after an abort

  if (!ok || g_failures != 0) {
    std::fprintf(stderr, "b3-integration: FAIL (%d checks, %d failures)\n", g_checks, g_failures);
    return 1;
  }
  std::printf("b3-integration: PASS (%d checks, %u params, %u-frame blocks at %.0f Hz)\n", g_checks,
              kExpectedParamCount, kFrames, kSampleRate);
  return 0;
}
