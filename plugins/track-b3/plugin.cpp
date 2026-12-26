// Track B3 prompt-to-CLAP scaffold: a stereo pass-through effect with the
// lifecycle, factory, audio-port scan, and process loop wired correctly. The
// generated DSP belongs in PluginInstance::processSample().

#include <clap/clap.h>

#include <cstdio>
#include <cstring>
#include <new>

namespace {

constexpr const char *kPluginId = "com.warrenappliedlabs.omarchy-studio.track-b3-prompt";

const char *const kFeatures[] = {
  CLAP_PLUGIN_FEATURE_AUDIO_EFFECT,
  CLAP_PLUGIN_FEATURE_STEREO,
  nullptr,
};

const clap_plugin_descriptor_t kDescriptor = {
  CLAP_VERSION_INIT,
  kPluginId,
  "Track B3 Prompt Scaffold",
  "Warren Applied Labs",
  "https://github.com/joshuaswarren/omarchy-studio",
  "",
  "",
  "0.1.0",
  "C++ scaffold for prompt-generated native CLAP effects.",
  kFeatures,
};

struct PluginInstance {
  explicit PluginInstance(const clap_host_t *host_) : host(host_) {
    plugin.desc = &kDescriptor;
    plugin.plugin_data = this;
    plugin.init = initCallback;
    plugin.destroy = destroyCallback;
    plugin.activate = activateCallback;
    plugin.deactivate = deactivateCallback;
    plugin.start_processing = startProcessingCallback;
    plugin.stop_processing = stopProcessingCallback;
    plugin.reset = resetCallback;
    plugin.process = processCallback;
    plugin.get_extension = getExtensionCallback;
    plugin.on_main_thread = onMainThreadCallback;
  }

  static PluginInstance *from(const clap_plugin_t *plugin) {
    return static_cast<PluginInstance *>(plugin->plugin_data);
  }

  float processSample(float input, uint32_t channel) {
    // Replace this pass-through with generated DSP. Keep this function free of
    // allocation, locking, I/O, and unbounded work: it runs on the audio thread.
    (void)channel;
    return input;
  }

  static bool CLAP_ABI initCallback(const clap_plugin_t *) { return true; }

  static void CLAP_ABI destroyCallback(const clap_plugin_t *plugin) {
    delete from(plugin);
  }

  static bool CLAP_ABI activateCallback(const clap_plugin_t *plugin,
                                        double sampleRate,
                                        uint32_t minFrames,
                                        uint32_t maxFrames) {
    if (sampleRate <= 0.0 || minFrames == 0 || maxFrames < minFrames) return false;
    from(plugin)->sampleRate = sampleRate;
    return true;
  }

  static void CLAP_ABI deactivateCallback(const clap_plugin_t *) {}

  static bool CLAP_ABI startProcessingCallback(const clap_plugin_t *) { return true; }

  static void CLAP_ABI stopProcessingCallback(const clap_plugin_t *) {}

  static void CLAP_ABI resetCallback(const clap_plugin_t *) {
    // The pass-through has no state. Stateful generated DSP must clear that
    // state here; reset is part of the CLAP audio-thread contract.
  }

  static clap_process_status CLAP_ABI processCallback(const clap_plugin_t *plugin,
                                                      const clap_process_t *process) {
    if (!plugin || !plugin->plugin_data || !process || !process->audio_outputs ||
        process->audio_outputs_count == 0)
      return CLAP_PROCESS_ERROR;
    PluginInstance *self = from(plugin);

    const clap_audio_buffer_t *input =
      process->audio_inputs && process->audio_inputs_count > 0 ? &process->audio_inputs[0] : nullptr;
    clap_audio_buffer_t *output = &process->audio_outputs[0];
    if (!output->data32 || output->channel_count == 0) return CLAP_PROCESS_ERROR;

    // Validate every output pointer before writing any channel: ERROR must not
    // leave a partially rendered block behind.
    for (uint32_t channel = 0; channel < output->channel_count; ++channel)
      if (!output->data32[channel]) return CLAP_PROCESS_ERROR;

    for (uint32_t channel = 0; channel < output->channel_count; ++channel) {
      const bool hasInputChannel = input && input->data32 && channel < input->channel_count &&
                                   input->data32[channel];
      const bool constantInput =
        hasInputChannel && channel < 64 && (input->constant_mask & (uint64_t{1} << channel)) != 0;

      for (uint32_t frame = 0; frame < process->frames_count; ++frame) {
        const float in = hasInputChannel ? input->data32[channel][constantInput ? 0 : frame] : 0.0f;
        output->data32[channel][frame] = self->processSample(in, channel);
      }
    }

    return CLAP_PROCESS_CONTINUE;
  }

  static uint32_t CLAP_ABI audioPortsCount(const clap_plugin_t *, bool) { return 1; }

  static bool CLAP_ABI audioPortsGet(const clap_plugin_t *,
                                     uint32_t index,
                                     bool isInput,
                                     clap_audio_port_info_t *info) {
    if (index != 0 || !info) return false;
    std::memset(info, 0, sizeof(*info));
    info->id = 0;
    std::snprintf(info->name, sizeof(info->name), isInput ? "Main Input" : "Main Output");
    info->flags = CLAP_AUDIO_PORT_IS_MAIN;
    info->channel_count = 2;
    info->port_type = CLAP_PORT_STEREO;
    info->in_place_pair = CLAP_INVALID_ID;
    return true;
  }

  static uint32_t CLAP_ABI latencyGet(const clap_plugin_t *) { return 0; }

  static const void *CLAP_ABI getExtensionCallback(const clap_plugin_t *, const char *id) {
    if (!id) return nullptr;
    if (std::strcmp(id, CLAP_EXT_AUDIO_PORTS) == 0) return &audioPortsExtension;
    if (std::strcmp(id, CLAP_EXT_LATENCY) == 0) return &latencyExtension;
    return nullptr;
  }

  static void CLAP_ABI onMainThreadCallback(const clap_plugin_t *) {}

  static inline const clap_plugin_audio_ports_t audioPortsExtension = {
    audioPortsCount,
    audioPortsGet,
  };
  static inline const clap_plugin_latency_t latencyExtension = {
    latencyGet,
  };

  clap_plugin_t plugin{};
  const clap_host_t *host;
  double sampleRate = 48000.0;
};

uint32_t CLAP_ABI factoryGetPluginCount(const clap_plugin_factory_t *) { return 1; }

const clap_plugin_descriptor_t *CLAP_ABI
factoryGetPluginDescriptor(const clap_plugin_factory_t *, uint32_t index) {
  return index == 0 ? &kDescriptor : nullptr;
}

const clap_plugin_t *CLAP_ABI factoryCreatePlugin(const clap_plugin_factory_t *,
                                                  const clap_host_t *host,
                                                  const char *pluginId) {
  if (!host || !clap_version_is_compatible(host->clap_version) || !pluginId ||
      std::strcmp(pluginId, kPluginId) != 0)
    return nullptr;
  PluginInstance *instance = new (std::nothrow) PluginInstance(host);
  return instance ? &instance->plugin : nullptr;
}

const clap_plugin_factory_t kPluginFactory = {
  factoryGetPluginCount,
  factoryGetPluginDescriptor,
  factoryCreatePlugin,
};

bool CLAP_ABI entryInit(const char *) { return true; }
void CLAP_ABI entryDeinit() {}

const void *CLAP_ABI entryGetFactory(const char *factoryId) {
  return factoryId && std::strcmp(factoryId, CLAP_PLUGIN_FACTORY_ID) == 0 ? &kPluginFactory
                                                                          : nullptr;
}

} // namespace

extern "C" CLAP_EXPORT const clap_plugin_entry_t clap_entry = {
  CLAP_VERSION_INIT,
  entryInit,
  entryDeinit,
  entryGetFactory,
};
