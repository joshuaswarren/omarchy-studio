// Test fixture for tests/test_clap_render.sh: a stereo gain effect with one
// automatable `gain` param (0..2, default 1, smoothed per sample). FIXTURE
// selects a defect for the B3.2 gate to catch:
//   0 clean, 1 NaN on one sample, 2 DC offset, 3 click when gain passes 1.5,
//   4 busy-waits ~100 us per block (CPU budget), 5 no audio input port.
#include <clap/clap.h>
#include <string.h>
#include <time.h>

#ifndef FIXTURE
#define FIXTURE 0
#endif

typedef struct {
  clap_plugin_t plugin;
  double target, gain;
  long frame;
  int clicked;
} fx_t;

static const clap_plugin_descriptor_t desc = {
  CLAP_VERSION_INIT, "org.omarchy-studio.test.fixture", "fixture", "omarchy-studio",
  NULL, NULL, NULL, "0.1.0", "test fixture", (const char *[]){CLAP_PLUGIN_FEATURE_AUDIO_EFFECT, NULL},
};

static uint32_t ports_count(const clap_plugin_t *p, bool is_input) {
  (void)p;
  return (is_input && FIXTURE == 5) ? 0 : 1;
}
static bool ports_get(const clap_plugin_t *p, uint32_t i, bool is_input, clap_audio_port_info_t *info) {
  (void)p;
  if (i != 0) return false;
  memset(info, 0, sizeof *info);
  info->id = is_input ? 0 : 1;
  strcpy(info->name, is_input ? "in" : "out");
  info->flags = CLAP_AUDIO_PORT_IS_MAIN;
  info->channel_count = 2;
  info->port_type = CLAP_PORT_STEREO;
  info->in_place_pair = CLAP_INVALID_ID;
  return true;
}
static const clap_plugin_audio_ports_t ports = {ports_count, ports_get};

static uint32_t params_count(const clap_plugin_t *p) { (void)p; return 1; }
static bool params_info(const clap_plugin_t *p, uint32_t i, clap_param_info_t *info) {
  (void)p;
  if (i != 0) return false;
  memset(info, 0, sizeof *info);
  info->id = 7;
  info->flags = CLAP_PARAM_IS_AUTOMATABLE;
  strcpy(info->name, "gain");
  info->min_value = 0.0; info->max_value = 2.0; info->default_value = 1.0;
  return true;
}
static bool params_value(const clap_plugin_t *p, clap_id id, double *v) {
  *v = ((fx_t *)p->plugin_data)->target;
  return id == 7;
}
static bool params_to_text(const clap_plugin_t *p, clap_id id, double v, char *s, uint32_t n) {
  (void)p; (void)id; (void)v; (void)s; (void)n;
  return false;
}
static bool params_from_text(const clap_plugin_t *p, clap_id id, const char *s, double *v) {
  (void)p; (void)id; (void)s; (void)v;
  return false;
}
static void params_flush(const clap_plugin_t *p, const clap_input_events_t *in, const clap_output_events_t *out) {
  (void)p; (void)in; (void)out;
}
static const clap_plugin_params_t params = {params_count, params_info, params_value,
                                            params_to_text, params_from_text, params_flush};

static bool fx_init(const clap_plugin_t *p) { (void)p; return true; }
static void fx_destroy(const clap_plugin_t *p) { (void)p; }
static bool fx_activate(const clap_plugin_t *p, double r, uint32_t lo, uint32_t hi) {
  (void)p; (void)r; (void)lo; (void)hi;
  return true;
}
static void fx_deactivate(const clap_plugin_t *p) { (void)p; }
static bool fx_start(const clap_plugin_t *p) { (void)p; return true; }
static void fx_stop(const clap_plugin_t *p) { (void)p; }
static void fx_reset(const clap_plugin_t *p) {
  fx_t *fx = p->plugin_data;
  fx->target = fx->gain = 1.0;
  fx->frame = 0;
  fx->clicked = 0;
}

static clap_process_status fx_process(const clap_plugin_t *p, const clap_process_t *proc) {
  fx_t *fx = p->plugin_data;
  for (uint32_t i = 0; i < proc->in_events->size(proc->in_events); i++) {
    const clap_event_header_t *h = proc->in_events->get(proc->in_events, i);
    if (h->space_id == CLAP_CORE_EVENT_SPACE_ID && h->type == CLAP_EVENT_PARAM_VALUE)
      fx->target = ((const clap_event_param_value_t *)h)->value;
  }
  if (FIXTURE == 4) {
    struct timespec t0, t;
    clock_gettime(CLOCK_MONOTONIC, &t0);
    do clock_gettime(CLOCK_MONOTONIC, &t);
    while ((t.tv_sec - t0.tv_sec) * 1000000000L + (t.tv_nsec - t0.tv_nsec) < 100000L);
  }
  for (uint32_t i = 0; i < proc->frames_count; i++, fx->frame++) {
    fx->gain += 0.001 * (fx->target - fx->gain);
    for (int c = 0; c < 2; c++) {
      float in = proc->audio_inputs_count ? proc->audio_inputs[0].data32[c][i] : 0.0f;
      float out = (float)(fx->gain * in);
      if (FIXTURE == 1 && fx->frame == 1000) out = 0.0f / 0.0f;
      if (FIXTURE == 2) out += 0.01f;
      // Opposite-sign full-scale spike: a step of at least 1.0 whatever the tone does.
      if (FIXTURE == 3 && fx->gain > 1.5 && !fx->clicked) out = in >= 0.0f ? -1.0f : 1.0f;
      proc->audio_outputs[0].data32[c][i] = out;
    }
    if (FIXTURE == 3 && fx->gain > 1.5) fx->clicked = 1;
  }
  return CLAP_PROCESS_CONTINUE;
}

static const void *fx_ext(const clap_plugin_t *p, const char *id) {
  (void)p;
  if (!strcmp(id, CLAP_EXT_AUDIO_PORTS)) return &ports;
  if (!strcmp(id, CLAP_EXT_PARAMS)) return &params;
  return NULL;
}
static void fx_main_thread(const clap_plugin_t *p) { (void)p; }

static fx_t the_fx = {
  {&desc, &the_fx, fx_init, fx_destroy, fx_activate, fx_deactivate, fx_start, fx_stop,
   fx_reset, fx_process, fx_ext, fx_main_thread},
  1.0, 1.0, 0, 0,
};

static uint32_t f_count(const clap_plugin_factory_t *f) { (void)f; return 1; }
static const clap_plugin_descriptor_t *f_desc(const clap_plugin_factory_t *f, uint32_t i) {
  (void)f;
  return i == 0 ? &desc : NULL;
}
static const clap_plugin_t *f_create(const clap_plugin_factory_t *f, const clap_host_t *h, const char *id) {
  (void)f; (void)h;
  return strcmp(id, desc.id) ? NULL : &the_fx.plugin;
}
static const clap_plugin_factory_t factory = {f_count, f_desc, f_create};

static bool e_init(const char *path) { (void)path; return true; }
static void e_deinit(void) {}
static const void *e_factory(const char *id) {
  return strcmp(id, CLAP_PLUGIN_FACTORY_ID) ? NULL : &factory;
}
CLAP_EXPORT const clap_plugin_entry_t clap_entry = {CLAP_VERSION_INIT, e_init, e_deinit, e_factory};
