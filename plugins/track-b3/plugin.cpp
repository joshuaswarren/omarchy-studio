// Track B3 prompt-to-CLAP scaffold: a stereo effect with the lifecycle,
// factory, audio-port scan, parameter surface, and process loop wired
// correctly. The generated DSP and knobs live in prompt_dsp.h; the CLAP ABI
// plumbing here stays generic when the generator swaps the DSP out.

#include <clap/clap.h>

#include "prompt_dsp.h"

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

  prompt_dsp::Dsp dsp;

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

  static void CLAP_ABI resetCallback(const clap_plugin_t *plugin) {
    // CLAP reset contract: clear DSP state, PRESERVE parameter values.
    from(plugin)->dsp.reset();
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

    // The generated region handles param events (applied at their sample
    // offsets), missing input channels, and the per-sample math. The
    // constant_mask fast path is an optimization hint and is deliberately not
    // taken; correctness is identical either way.
    prompt_dsp::render(self->dsp, output->data32, output->channel_count, process->frames_count,
                       input && input->data32 ? input->data32 : nullptr,
                       input && input->data32 ? input->channel_count : 0, process->in_events);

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

  // --- params extension (clap.params) ---------------------------------------

  static uint32_t CLAP_ABI paramsCount(const clap_plugin_t *) { return prompt_dsp::kParamCount; }

  static bool CLAP_ABI paramsGetInfo(const clap_plugin_t *,
                                     uint32_t index,
                                     clap_param_info_t *info) {
    if (index >= prompt_dsp::kParamCount || !info) return false;
    const prompt_dsp::ParamSpec &spec = prompt_dsp::kParams[index];
    std::memset(info, 0, sizeof(*info));
    info->id = spec.id;
    info->flags = CLAP_PARAM_IS_AUTOMATABLE;
    info->cookie = nullptr;
    std::snprintf(info->name, sizeof(info->name), "%s", spec.name);
    info->min_value = spec.minValue;
    info->max_value = spec.maxValue;
    info->default_value = spec.defaultValue;
    return true;
  }

  static bool CLAP_ABI paramsGetValue(const clap_plugin_t *plugin, clap_id paramId, double *outValue) {
    if (!plugin || !plugin->plugin_data || !outValue) return false;
    if (!prompt_dsp::findParam(paramId)) return false;
    *outValue = from(plugin)->dsp.gain.load(std::memory_order_relaxed);
    return true;
  }

  static bool CLAP_ABI paramsValueToText(const clap_plugin_t *,
                                         clap_id paramId,
                                         double value,
                                         char *buffer,
                                         uint32_t bufferCapacity) {
    const prompt_dsp::ParamSpec *spec = prompt_dsp::findParam(paramId);
    return spec && prompt_dsp::formatParamText(*spec, value, buffer, bufferCapacity);
  }

  static bool CLAP_ABI paramsTextToValue(const clap_plugin_t *,
                                         clap_id paramId,
                                         const char *text,
                                         double *outValue) {
    const prompt_dsp::ParamSpec *spec = prompt_dsp::findParam(paramId);
    return spec && prompt_dsp::parseParamText(*spec, text, outValue);
  }

  // Flushes param changes when the plugin is not processing. This runs on the
  // main thread; the knob is an atomic, so the next audio block sees it.
  static void CLAP_ABI paramsFlush(const clap_plugin_t *plugin,
                                   const clap_input_events_t *in,
                                   const clap_output_events_t *out) {
    (void)out;
    if (!plugin || !plugin->plugin_data || !in) return;
    PluginInstance *self = from(plugin);
    const uint32_t count = in->size(in);
    for (uint32_t i = 0; i < count; ++i) {
      const clap_event_header_t *header = in->get(in, i);
      if (!header || header->space_id != CLAP_CORE_EVENT_SPACE_ID) continue;
      if (header->type != CLAP_EVENT_PARAM_VALUE) continue;
      prompt_dsp::applyParamValue(self->dsp,
                                  reinterpret_cast<const clap_event_param_value_t *>(header));
    }
  }

  static const void *CLAP_ABI getExtensionCallback(const clap_plugin_t *, const char *id) {
    if (!id) return nullptr;
    if (std::strcmp(id, CLAP_EXT_AUDIO_PORTS) == 0) return &audioPortsExtension;
    if (std::strcmp(id, CLAP_EXT_LATENCY) == 0) return &latencyExtension;
    if (std::strcmp(id, CLAP_EXT_PARAMS) == 0) return &paramsExtension;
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
  static inline const clap_plugin_params_t paramsExtension = {
    paramsCount,
    paramsGetInfo,
    paramsGetValue,
    paramsValueToText,
    paramsTextToValue,
    paramsFlush,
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
