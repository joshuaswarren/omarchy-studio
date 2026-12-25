/*
 * stress-granular.c — omarchy-studio Track B3 gate-stress template.
 *
 * Clean-room granular time-stretch + forced buffer-repeat FX, built to
 * exercise Gate B3.2 end to end (the renders are the stress input):
 *
 *   stereo in -> mono ring buffer (1 s) -> 4 Hann-windowed grain readers
 *             -> stretch-rate resampling -> level -> clap_safety
 *
 * `stretch` slows the grain read rate below real time (classic granular
 * stretch); `repeat` freezes the write head so the grain pool loops the
 * last captured region — the forced-buffer-repeat stutter the template
 * exists to stress-test. `grain` sets window length; grain length only
 * applies at relaunch so a mid-grain resize can't tear the window.
 *
 * Defaults (stretch=1, repeat=0, 4x-overlap Hann sum) make the engine a
 * delayed near-unity passthrough: 4 Hann grains at quarter-hop overlap are
 * COLA (sum to a constant 2.0, normalized by 0.5 back to unity), so the
 * steady-tone render stays clean through the off-harmonic alias check while
 * the sweep/stress renders put real granular content under the gate.
 *
 * All continuous params run through a ~5 ms one-pole smoother — the
 * param sweep ramps every knob min->max->min and unsmoothed grain
 * changes would read as zipper clicks to the 2nd-difference detector.
 *
 * The output stage is wrapped in clap_safety.h (NaN/Inf->silence, DC
 * guard, 5 ms lookahead gain-match, 2x oversampled soft clip).
 */
#include <clap/clap.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "clap_safety.h"

#define GRAN_GRAINS 4
#define GRAN_RB 48000 /* 1 s capture ring at 48 kHz */

typedef struct {
    clap_plugin_t plugin;
    double rate;
    /* params */
    double stretch, grain_ms, level;
    int repeat, bypass;
    /* smoothed values (5 ms one-pole) */
    double stretch_s, grain_s, level_s, smooth_k;
    int just_reset;
    /* grain engine */
    float ring[GRAN_RB];
    int w_head;
    double g_pos[GRAN_GRAINS];
    uint32_t g_age[GRAN_GRAINS], g_len[GRAN_GRAINS];
    /* safety wrapper (owns its delay lines) */
    clap_safety *safety;
} gran_t;

static const clap_plugin_descriptor_t desc = {
    CLAP_VERSION_INIT, "org.omarchy-studio.stress-granular", "stress-granular",
    "omarchy-studio", NULL, NULL, NULL, "0.1.0",
    "granular stretch + buffer-repeat gate stress template",
    (const char *[]){ CLAP_PLUGIN_FEATURE_AUDIO_EFFECT, NULL },
};

/* ---- audio ports: stereo in + stereo out ----------------------------- */
static uint32_t ports_count(const clap_plugin_t *p, bool is_input)
{
    (void)p; (void)is_input;
    return 1;
}
static bool ports_get(const clap_plugin_t *p, uint32_t i, bool is_input,
                      clap_audio_port_info_t *info)
{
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
static const clap_plugin_audio_ports_t ports = { ports_count, ports_get };

/* ---- latency --------------------------------------------------------- */
static uint32_t latency_get(const clap_plugin_t *p)
{
    const gran_t *d = p->plugin_data;
    return d->safety ? clap_safety_latency(d->safety) : 0;
}
static const clap_plugin_latency_t lat_ext = { latency_get };

/* ---- params ----------------------------------------------------------- */
typedef struct {
    clap_id id;
    uint32_t flags;
    const char *name;
    double min, max, def;
} gran_param_t;

static const gran_param_t gran_params[] = {
    { 1, CLAP_PARAM_IS_AUTOMATABLE, "stretch", 0.25, 1.0, 1.0 },
    { 2, CLAP_PARAM_IS_AUTOMATABLE, "grain", 20.0, 400.0, 150.0 },
    { 3, CLAP_PARAM_IS_AUTOMATABLE | CLAP_PARAM_IS_STEPPED, "repeat",
      0.0, 1.0, 0.0 },
    { 4, CLAP_PARAM_IS_AUTOMATABLE, "level", 0.0, 1.0, 0.8 },
    { 5, CLAP_PARAM_IS_AUTOMATABLE | CLAP_PARAM_IS_STEPPED |
         CLAP_PARAM_IS_ENUM | CLAP_PARAM_IS_BYPASS, "bypass", 0.0, 1.0, 0.0 },
};

static uint32_t params_count(const clap_plugin_t *p)
{
    (void)p;
    return sizeof gran_params / sizeof gran_params[0];
}
static bool params_info(const clap_plugin_t *p, uint32_t i, clap_param_info_t *info)
{
    (void)p;
    if (i >= params_count(p)) return false;
    memset(info, 0, sizeof *info);
    info->id = gran_params[i].id;
    info->flags = gran_params[i].flags;
    strcpy(info->name, gran_params[i].name);
    info->min_value = gran_params[i].min;
    info->max_value = gran_params[i].max;
    info->default_value = gran_params[i].def;
    return true;
}
static bool params_value(const clap_plugin_t *p, clap_id id, double *v)
{
    const gran_t *d = p->plugin_data;
    switch (id) {
    case 1: *v = d->stretch; return true;
    case 2: *v = d->grain_ms; return true;
    case 3: *v = d->repeat; return true;
    case 4: *v = d->level; return true;
    case 5: *v = d->bypass; return true;
    }
    return false;
}
static bool params_to_text(const clap_plugin_t *p, clap_id id, double v,
                           char *s, uint32_t n)
{
    (void)p; (void)id;
    snprintf(s, n, "%.4g", v);
    return true;
}
static bool params_from_text(const clap_plugin_t *p, clap_id id, const char *s,
                             double *v)
{
    (void)p; (void)id;
    char *end = NULL;
    double x = strtod(s, &end);
    if (end == s) return false;
    *v = x;
    return true;
}
static void params_flush(const clap_plugin_t *p, const clap_input_events_t *in,
                         const clap_output_events_t *out)
{
    (void)p; (void)in; (void)out;
}
static const clap_plugin_params_t params_ext = {
    params_count, params_info, params_value,
    params_to_text, params_from_text, params_flush,
};

/* ---- grain engine ------------------------------------------------------ */
static uint32_t gran_grain_len(const gran_t *d)
{
    uint32_t len = (uint32_t)(d->grain_s * d->rate / 1000.0);
    if (len < 64) len = 64;
    if (len > GRAN_RB / 2) len = GRAN_RB / 2;
    return len;
}

static void gran_stagger(gran_t *d)
{
    uint32_t len = gran_grain_len(d);
    for (int g = 0; g < GRAN_GRAINS; g++) {
        d->g_len[g] = len;
        d->g_age[g] = (uint32_t)g * len / GRAN_GRAINS;
        d->g_pos[g] = (double)d->w_head - d->stretch_s * (double)len;
    }
}

static void grain_relaunch(gran_t *d, int g)
{
    uint32_t len = gran_grain_len(d);
    d->g_len[g] = len;
    /* start reading len*rate samples behind the write head */
    d->g_pos[g] = (double)d->w_head - d->stretch_s * (double)len;
    d->g_age[g] = 0;
}

static float gran_sample(gran_t *d, float in_l, float in_r)
{
    /* smoothed params */
    d->stretch_s += (d->stretch - d->stretch_s) * d->smooth_k;
    d->grain_s += (d->grain_ms - d->grain_s) * d->smooth_k;
    d->level_s += (d->level - d->level_s) * d->smooth_k;

    /* capture: mono sum into the ring; `repeat` freezes the write head so
     * the grain pool keeps looping the last region (buffer repeat). */
    if (!d->repeat) {
        d->ring[d->w_head] = 0.5f * (in_l + in_r);
        if (++d->w_head >= GRAN_RB) d->w_head = 0;
    }

    double wet = 0.0;
    for (int g = 0; g < GRAN_GRAINS; g++) {
        if (d->g_age[g] >= d->g_len[g])
            grain_relaunch(d, g);
        double win = 0.5 - 0.5 * cos(2.0 * M_PI * d->g_age[g] / d->g_len[g]);
        long i0 = (long)floor(d->g_pos[g]);
        double frac = d->g_pos[g] - i0;
        long a = ((i0 % GRAN_RB) + GRAN_RB) % GRAN_RB;
        long b = (a + 1) % GRAN_RB;
        wet += ((double)d->ring[a] * (1.0 - frac) + (double)d->ring[b] * frac) * win;
        d->g_pos[g] += d->stretch_s;
        d->g_age[g]++;
    }
    /* 4x-overlap Hann at quarter-hop is COLA at sum 2.0 — normalize back to unity. */
    return (float)(wet * 0.5);
}

/* ---- plugin lifecycle --------------------------------------------------- */
static bool gran_init(const clap_plugin_t *p)
{
    gran_t *d = p->plugin_data;
    d->stretch = gran_params[0].def;
    d->grain_ms = gran_params[1].def;
    d->repeat = (int)gran_params[2].def;
    d->level = gran_params[3].def;
    d->bypass = 0;
    return true;
}
static void gran_destroy(const clap_plugin_t *p)
{
    gran_t *d = p->plugin_data;
    clap_safety_destroy(d->safety);
    d->safety = NULL;
    free(d);
}
static bool gran_activate(const clap_plugin_t *p, double rate, uint32_t lo, uint32_t hi)
{
    (void)lo; (void)hi;
    gran_t *d = p->plugin_data;
    d->rate = rate;
    d->smooth_k = 1.0 - exp(-1.0 / (0.005 * rate));
    d->stretch_s = d->stretch;
    d->grain_s = d->grain_ms;
    d->level_s = d->level;
    memset(d->ring, 0, sizeof d->ring);
    d->w_head = 0;
    gran_stagger(d);
    d->just_reset = 1;
    clap_safety_destroy(d->safety);
    d->safety = clap_safety_create(rate, 2);
    return d->safety != NULL;
}
static void gran_deactivate(const clap_plugin_t *p)
{
    gran_t *d = p->plugin_data;
    clap_safety_destroy(d->safety);
    d->safety = NULL;
}
static bool gran_start(const clap_plugin_t *p) { (void)p; return true; }
static void gran_stop(const clap_plugin_t *p) { (void)p; }
static void gran_reset(const clap_plugin_t *p)
{
    gran_t *d = p->plugin_data;
    d->stretch_s = d->stretch;
    d->grain_s = d->grain_ms;
    d->level_s = d->level;
    memset(d->ring, 0, sizeof d->ring);
    d->w_head = 0;
    gran_stagger(d);
    d->just_reset = 1;
    clap_safety_reset(d->safety);
}

static clap_process_status gran_process(const clap_plugin_t *p, const clap_process_t *proc)
{
    gran_t *d = p->plugin_data;
    for (uint32_t i = 0; i < proc->in_events->size(proc->in_events); i++) {
        const clap_event_header_t *h = proc->in_events->get(proc->in_events, i);
        if (h->space_id != CLAP_CORE_EVENT_SPACE_ID)
            continue;
        if (h->type == CLAP_EVENT_PARAM_VALUE) {
            const clap_event_param_value_t *e = (const clap_event_param_value_t *)h;
            switch (e->param_id) {
            case 1: d->stretch = e->value; break;
            case 2: d->grain_ms = e->value; break;
            case 3: d->repeat = (int)(e->value + 0.5); break;
            case 4: d->level = e->value; break;
            case 5: d->bypass = (int)(e->value + 0.5); break;
            }
        }
    }
    if (d->just_reset) {
        d->stretch_s = d->stretch;
        d->grain_s = d->grain_ms;
        d->level_s = d->level;
        gran_stagger(d);
        d->just_reset = 0;
    }

    for (uint32_t i = 0; i < proc->frames_count; i++) {
        float in_l = 0.0f, in_r = 0.0f;
        if (proc->audio_inputs_count) {
            in_l = proc->audio_inputs[0].data32[0][i];
            in_r = proc->audio_inputs[0].data32[1][i];
        }
        float wet = gran_sample(d, in_l, in_r); /* capture keeps running */
        float m = (float)d->level_s;
        proc->audio_outputs[0].data32[0][i] =
            d->bypass ? in_l : in_l * (1.0f - m) + wet * m;
        proc->audio_outputs[0].data32[1][i] =
            d->bypass ? in_r : in_r * (1.0f - m) + wet * m;
    }
    /* last-stage safety wrapper: DC guard + lookahead gain + OS clip */
    clap_safety_process(d->safety, proc->audio_outputs[0].data32,
                        proc->frames_count);
    return CLAP_PROCESS_CONTINUE;
}

static const void *gran_ext(const clap_plugin_t *p, const char *id)
{
    (void)p;
    if (!strcmp(id, CLAP_EXT_AUDIO_PORTS)) return &ports;
    if (!strcmp(id, CLAP_EXT_PARAMS)) return &params_ext;
    if (!strcmp(id, CLAP_EXT_LATENCY)) return &lat_ext;
    return NULL;
}
static void gran_main_thread(const clap_plugin_t *p) { (void)p; }

static uint32_t f_count(const clap_plugin_factory_t *f) { (void)f; return 1; }
static const clap_plugin_descriptor_t *f_desc(const clap_plugin_factory_t *f, uint32_t i)
{
    (void)f;
    return i == 0 ? &desc : NULL;
}
static const clap_plugin_t *f_create(const clap_plugin_factory_t *f,
                                     const clap_host_t *h, const char *id)
{
    (void)f; (void)h;
    if (strcmp(id, desc.id) != 0)
        return NULL;
    gran_t *d = calloc(1, sizeof *d);
    if (!d)
        return NULL;
    d->plugin = (clap_plugin_t){
        &desc, d, gran_init, gran_destroy, gran_activate,
        gran_deactivate, gran_start, gran_stop, gran_reset,
        gran_process, gran_ext, gran_main_thread,
    };
    return &d->plugin;
}
static const clap_plugin_factory_t factory = { f_count, f_desc, f_create };

static bool e_init(const char *path) { (void)path; return true; }
static void e_deinit(void) {}
static const void *e_factory(const char *id)
{
    return strcmp(id, CLAP_PLUGIN_FACTORY_ID) ? NULL : &factory;
}
CLAP_EXPORT const clap_plugin_entry_t clap_entry = {
    CLAP_VERSION_INIT, e_init, e_deinit, e_factory,
};
