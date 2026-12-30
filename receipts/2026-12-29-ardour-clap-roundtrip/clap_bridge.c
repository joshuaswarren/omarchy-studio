// Minimal stereo LV2 carrier for the gated promptgain CLAP. It exists only
// because Ardour 9.10 has no CLAP plugin type; the CLAP binary itself is
// dlopen'ed and does all audio processing here.
#include <clap/clap.h>
#include <lv2.h>
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define BRIDGE_URI "https://github.com/joshuaswarren/omarchy-studio/lv2/clap-bridge"
#define MAX_BLOCK 65536

typedef struct {
  float *in[2];
  float *out[2];
  void *dl;
  const clap_plugin_entry_t *entry;
  const clap_plugin_t *plug;
  double rate;
  int64_t steady;
  int active;
  int processing;
  int bad;
} bridge_t;

static const void *host_get_extension(const clap_host_t *h, const char *id) {
  (void)h; (void)id;
  return NULL;
}
static void host_noop(const clap_host_t *h) { (void)h; }
static const clap_host_t host = {
  CLAP_VERSION_INIT, NULL, "omarchy-lv2-clap-bridge", "omarchy-studio",
  "https://github.com/joshuaswarren/omarchy-studio", "0.1.0",
  host_get_extension, host_noop, host_noop, host_noop,
};

static uint32_t in_size(const clap_input_events_t *l) { (void)l; return 0; }
static const clap_event_header_t *in_get(const clap_input_events_t *l, uint32_t i) {
  (void)l; (void)i;
  return NULL;
}
static bool out_push(const clap_output_events_t *l, const clap_event_header_t *e) {
  (void)l; (void)e;
  return true;
}
static const clap_input_events_t in_events = {NULL, in_size, in_get};
static const clap_output_events_t out_events = {NULL, out_push};

static void unload(bridge_t *b) {
  if (b->plug) {
    if (b->active) {
      if (b->processing) b->plug->stop_processing(b->plug);
      b->plug->deactivate(b->plug);
    }
    b->plug->destroy(b->plug);
    b->plug = NULL;
  }
  if (b->entry) {
    b->entry->deinit();
    b->entry = NULL;
  }
  if (b->dl) {
    dlclose(b->dl);
    b->dl = NULL;
  }
}

static LV2_Handle instantiate(const LV2_Descriptor *d, double rate, const char *bundle_path,
                              const LV2_Feature *const *features) {
  (void)d; (void)bundle_path; (void)features;
  bridge_t *b = calloc(1, sizeof *b);
  if (!b) return NULL;
  b->rate = rate;

  const char *path = getenv("OMARCHY_PROMPT_CLAP");
  if (!path || !*path) path = "/home/joshuawarren/.clap/promptgain.clap";
  b->dl = dlopen(path, RTLD_NOW | RTLD_LOCAL);
  if (!b->dl) {
    fprintf(stderr, "omarchy-clap-bridge: dlopen %s failed: %s\n", path, dlerror());
    free(b);
    return NULL;
  }
  b->entry = (const clap_plugin_entry_t *)dlsym(b->dl, "clap_entry");
  if (!b->entry || !b->entry->init(path)) goto fail;
  const clap_plugin_factory_t *factory =
    (const clap_plugin_factory_t *)b->entry->get_factory(CLAP_PLUGIN_FACTORY_ID);
  if (!factory || factory->get_plugin_count(factory) < 1) goto fail;
  const clap_plugin_descriptor_t *pd = factory->get_plugin_descriptor(factory, 0);
  if (!pd) goto fail;
  b->plug = factory->create_plugin(factory, &host, pd->id);
  if (!b->plug || !b->plug->init(b->plug)) goto fail;

  const clap_plugin_audio_ports_t *ap =
    (const clap_plugin_audio_ports_t *)b->plug->get_extension(b->plug, CLAP_EXT_AUDIO_PORTS);
  clap_audio_port_info_t pi;
  if (!ap || ap->count(b->plug, true) != 1 || ap->count(b->plug, false) != 1 ||
      !ap->get(b->plug, 0, true, &pi) || pi.channel_count != 2 ||
      !ap->get(b->plug, 0, false, &pi) || pi.channel_count != 2) {
    fprintf(stderr, "omarchy-clap-bridge: %s is not a stereo effect\n", pd->id);
    goto fail;
  }
  fprintf(stderr, "omarchy-clap-bridge: loaded CLAP %s (%s) from %s\n", pd->name, pd->id, path);
  return b;

fail:
  fprintf(stderr, "omarchy-clap-bridge: CLAP instantiation failed\n");
  unload(b);
  free(b);
  return NULL;
}

static void connect_port(LV2_Handle instance, uint32_t port, void *data) {
  bridge_t *b = instance;
  if (port < 2) b->in[port] = data;
  else if (port < 4) b->out[port - 2] = data;
}

static void activate(LV2_Handle instance) {
  bridge_t *b = instance;
  if (!b->plug->activate(b->plug, b->rate, 1, MAX_BLOCK)) {
    b->bad = 1;
    return;
  }
  b->active = 1;
  b->processing = b->plug->start_processing(b->plug) ? 1 : 0;
  if (!b->processing) b->bad = 1;
}

static void silence(bridge_t *b, uint32_t n) {
  for (int c = 0; c < 2; c++)
    if (b->out[c]) memset(b->out[c], 0, n * sizeof(float));
}

static void run(LV2_Handle instance, uint32_t n) {
  bridge_t *b = instance;
  if (!n) return;
  if (b->bad || !b->processing || n > MAX_BLOCK || !b->in[0] || !b->in[1] || !b->out[0] || !b->out[1]) {
    silence(b, n);
    return;
  }
  float *in_data[2] = {b->in[0], b->in[1]};
  float *out_data[2] = {b->out[0], b->out[1]};
  clap_audio_buffer_t input = {in_data, NULL, 2, 0, 0};
  clap_audio_buffer_t output = {out_data, NULL, 2, 0, 0};
  clap_process_t proc = {
    b->steady, n, NULL, &input, &output, 1, 1, &in_events, &out_events,
  };
  if (b->plug->process(b->plug, &proc) == CLAP_PROCESS_ERROR) {
    silence(b, n);
    b->bad = 1;
  }
  b->steady += n;
}

static void deactivate(LV2_Handle instance) {
  bridge_t *b = instance;
  if (b->processing) {
    b->plug->stop_processing(b->plug);
    b->processing = 0;
  }
  if (b->active) {
    b->plug->deactivate(b->plug);
    b->active = 0;
  }
}

static void cleanup(LV2_Handle instance) {
  bridge_t *b = instance;
  unload(b);
  free(b);
}

static const void *extension_data(const char *uri) {
  (void)uri;
  return NULL;
}

static const LV2_Descriptor descriptor = {
  BRIDGE_URI, instantiate, connect_port, activate, run, deactivate, cleanup, extension_data,
};

LV2_SYMBOL_EXPORT const LV2_Descriptor *lv2_descriptor(uint32_t index) {
  return index == 0 ? &descriptor : NULL;
}
