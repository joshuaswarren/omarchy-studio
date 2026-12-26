// Basic host smoke test for the Track B3 scaffold: load the .clap, walk the
// entry point and factory, instantiate the plugin, and process one 64-frame
// stereo block at 48 kHz.

#include <clap/clap.h>

#include <dlfcn.h>

#include <array>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <string>

namespace {

constexpr uint32_t kFrames = 64;

int fail(const char *message) {
  std::fprintf(stderr, "track-b3 host smoke: %s\n", message);
  return 1;
}

const void *CLAP_ABI hostGetExtension(const clap_host_t *, const char *) { return nullptr; }
void CLAP_ABI hostNoop(const clap_host_t *) {}

const clap_host_t kHost = {
  CLAP_VERSION_INIT,
  nullptr,
  "track-b3-host-smoke",
  "Omarchy Studio",
  "https://github.com/joshuaswarren/omarchy-studio",
  "0.1.0",
  hostGetExtension,
  hostNoop,
  hostNoop,
  hostNoop,
};

uint32_t CLAP_ABI inputEventsSize(const clap_input_events_t *) { return 0; }
const clap_event_header_t *CLAP_ABI inputEventsGet(const clap_input_events_t *, uint32_t) {
  return nullptr;
}
const clap_input_events_t kInputEvents = {nullptr, inputEventsSize, inputEventsGet};

bool CLAP_ABI outputEventsTryPush(const clap_output_events_t *, const clap_event_header_t *) {
  return false;
}
const clap_output_events_t kOutputEvents = {nullptr, outputEventsTryPush};

bool nearlyEqual(float a, float b) { return std::fabs(a - b) <= 1e-7f; }

} // namespace

int main(int argc, char **argv) {
  if (argc != 2) {
    std::fprintf(stderr, "usage: %s <track-b3-prompt.clap>\n", argv[0]);
    return 2;
  }

  void *library = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL);
  if (!library) {
    std::fprintf(stderr, "track-b3 host smoke: dlopen failed: %s\n", dlerror());
    return 1;
  }

  const auto *entry = static_cast<const clap_plugin_entry_t *>(dlsym(library, "clap_entry"));
  if (!entry) {
    dlclose(library);
    return fail("no clap_entry symbol");
  }
  if (!clap_version_is_compatible(entry->clap_version) || !entry->init || !entry->deinit ||
      !entry->get_factory) {
    dlclose(library);
    return fail("invalid clap_entry");
  }
  if (!entry->init(argv[1])) {
    dlclose(library);
    return fail("clap_entry.init failed");
  }

  const auto *factory =
    static_cast<const clap_plugin_factory_t *>(entry->get_factory(CLAP_PLUGIN_FACTORY_ID));
  if (!factory || factory->get_plugin_count(factory) != 1) {
    entry->deinit();
    dlclose(library);
    return fail("plugin factory missing or empty");
  }

  const clap_plugin_descriptor_t *descriptor = factory->get_plugin_descriptor(factory, 0);
  if (!descriptor || !descriptor->id || !descriptor->name) {
    entry->deinit();
    dlclose(library);
    return fail("plugin descriptor is incomplete");
  }
  const std::string pluginId = descriptor->id;

  const clap_plugin_t *plugin = factory->create_plugin(factory, &kHost, descriptor->id);
  if (!plugin) {
    entry->deinit();
    dlclose(library);
    return fail("plugin creation failed");
  }
  if (!plugin->init(plugin)) {
    plugin->destroy(plugin);
    entry->deinit();
    dlclose(library);
    return fail("plugin init failed");
  }

  const auto *audioPorts = static_cast<const clap_plugin_audio_ports_t *>(
    plugin->get_extension(plugin, CLAP_EXT_AUDIO_PORTS));
  clap_audio_port_info_t inputInfo{};
  clap_audio_port_info_t outputInfo{};
  if (!audioPorts || audioPorts->count(plugin, true) != 1 || audioPorts->count(plugin, false) != 1 ||
      !audioPorts->get(plugin, 0, true, &inputInfo) ||
      !audioPorts->get(plugin, 0, false, &outputInfo) || inputInfo.channel_count != 2 ||
      outputInfo.channel_count != 2) {
    plugin->destroy(plugin);
    entry->deinit();
    dlclose(library);
    return fail("stereo audio ports are not exposed");
  }

  if (!plugin->activate(plugin, 48000.0, kFrames, kFrames)) {
    plugin->destroy(plugin);
    entry->deinit();
    dlclose(library);
    return fail("activate failed");
  }
  if (!plugin->start_processing(plugin)) {
    plugin->deactivate(plugin);
    plugin->destroy(plugin);
    entry->deinit();
    dlclose(library);
    return fail("start_processing failed");
  }

  std::array<float, kFrames> inputLeft{};
  std::array<float, kFrames> inputRight{};
  std::array<float, kFrames> outputLeft{};
  std::array<float, kFrames> outputRight{};
  for (uint32_t i = 0; i < kFrames; ++i) {
    inputLeft[i] = 0.25f * std::sin(2.0f * 3.14159265358979323846f * static_cast<float>(i) / 16.0f);
    inputRight[i] = -0.5f * static_cast<float>(i) / static_cast<float>(kFrames);
    outputLeft[i] = outputRight[i] = -99.0f;
  }

  float *inputData[] = {inputLeft.data(), inputRight.data()};
  float *outputData[] = {outputLeft.data(), outputRight.data()};
  clap_audio_buffer_t input = {inputData, nullptr, 2, 0, 0};
  clap_audio_buffer_t output = {outputData, nullptr, 2, 0, 0};

  clap_process_t process{};
  process.steady_time = 0;
  process.frames_count = kFrames;
  process.transport = nullptr;
  process.audio_inputs = &input;
  process.audio_outputs = &output;
  process.audio_inputs_count = 1;
  process.audio_outputs_count = 1;
  process.in_events = &kInputEvents;
  process.out_events = &kOutputEvents;

  const clap_process_status status = plugin->process(plugin, &process);
  bool rendered = status == CLAP_PROCESS_CONTINUE;
  for (uint32_t i = 0; rendered && i < kFrames; ++i)
    rendered = nearlyEqual(outputLeft[i], inputLeft[i]) && nearlyEqual(outputRight[i], inputRight[i]);

  bool silent = false;
  if (rendered) {
    outputLeft.fill(-99.0f);
    outputRight.fill(-99.0f);
    process.steady_time = kFrames;
    process.audio_inputs = nullptr;
    process.audio_inputs_count = 0;
    silent = plugin->process(plugin, &process) == CLAP_PROCESS_CONTINUE;
    for (uint32_t i = 0; silent && i < kFrames; ++i)
      silent = outputLeft[i] == 0.0f && outputRight[i] == 0.0f;
  }

  plugin->stop_processing(plugin);
  plugin->deactivate(plugin);
  plugin->destroy(plugin);
  entry->deinit();
  dlclose(library);

  if (!rendered) return fail("process did not pass the stereo block through");
  if (!silent) return fail("missing input did not render silence");
  std::printf("track-b3 host smoke: ok (%s, %u frames)\n", pluginId.c_str(), kFrames);
  return 0;
}
