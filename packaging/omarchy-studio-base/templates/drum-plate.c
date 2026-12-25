/*
 * drum-plate.c — omarchy-studio Track B3 prompt-to-CLAP drum template.
 *
 * Clean-room zero-ROM drum voice in the EPROM-era topology — the
 * counterfactual 1983 voice: no samples, no copyrighted EPROM images:
 *
 *   alloy/plate modal bank (geometry + damping)
 *      ->  variable-clock sample & hold
 *      ->  switchable 6/8/12-bit linear DAC
 *      ->  analog envelope VCA + choke
 *
 * The modal bank is a struck plate: eight two-pole resonators at the
 * free-bar partial series (1, 2.76, 5.40, 8.93, 13.34, 18.64, 24.76,
 * 31.81) raised to the `inharm` exponent, each with its own decay.
 * The `geometry` knob morphs the ratio table toward a denser struck-alloy
 * disc series (a metal pad against the plate), `decay` sets the damping.
 * The S&H then re-quantizes time the way a variable-clock playback head
 * does — hold each value `clock` samples — and the DAC re-quantizes
 * level at a switchable vintage depth (6/8/12-bit mid-tread). The VCA is
 * an analog stage after the digital degradation: instant-attack
 * exponential decay plus a mild RC lowpass that rounds the DAC steps.
 *
 * Trigger: any note-on (velocity scales the hit), or a rising edge on
 * the stepped `trigger` param for hosts/automation without note input.
 * A retrigger chokes the ringing modes — drum-machine voice-steal.
 * An explicit choke (NOTE_CHOKE, or a rising edge on the `choke` param)
 * damps the plate like a hand on a cymbal: mode states and the VCA
 * envelope decay over a few milliseconds, never a hard cut.
 *
 * The audio input passes through summed with the voice so the template
 * loads in FX slots and renders through the Gate B3.2 contract; the
 * output stage is wrapped in clap_safety.h (DC guard, 5 ms lookahead
 * gain-match, 2x oversampled soft clip) — this plugin can never clip
 * or leak DC onto the bus.
 */
#include <clap/clap.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "clap_safety.h"

#define DRUM_MODES 8

typedef struct {
    clap_plugin_t plugin;
    double rate;
    /* params */
    double pitch, decay, inharm, clock, level, geometry;
    int dac_bits, bypass, trigger, choke;
    int last_trigger, last_choke;
    /* voice state */
    double r[DRUM_MODES], cosw[DRUM_MODES], y1[DRUM_MODES], y2[DRUM_MODES];
    double vca_env, vca_target, vca_rc, vca_y;
    int sounding, choking;
    /* variable-clock S&H */
    float sh_held;
    uint32_t sh_count;
    /* safety wrapper (owns its delay lines) */
    clap_safety *safety;
} drum_t;

static const double mode_ratio_plate[DRUM_MODES] = {
    1.0, 2.756, 5.404, 8.933, 13.345, 18.64, 24.76, 31.81,
};
/* Struck-alloy disc: the dense inharmonic series a metal pad / cymbal
 * voice needs — `geometry` morphs each mode between the two tables. */
static const double mode_ratio_alloy[DRUM_MODES] = {
    1.0, 1.51, 2.19, 3.09, 4.28, 5.85, 7.85, 10.40,
};
/* Switchable vintage DAC depth: mid-tread scale 2^(bits-1). */
static const int dac_bits_tab[3] = {6, 8, 12};

static const clap_plugin_descriptor_t desc = {
    CLAP_VERSION_INIT, "org.omarchy-studio.drum-plate", "drum-plate", "omarchy-studio",
    NULL, NULL, NULL, "0.1.0", "zero-ROM modal drum plate",
    (const char *[]){ CLAP_PLUGIN_FEATURE_INSTRUMENT, CLAP_PLUGIN_FEATURE_DRUM, NULL },
};

/* ---- audio ports: stereo in (thru) + stereo out --------------------- */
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

/* ---- note ports: one in ---------------------------------------------- */
static uint32_t nports_count(const clap_plugin_t *p, bool is_input)
{
    (void)p;
    return is_input ? 1 : 0;
}
static bool nports_get(const clap_plugin_t *p, uint32_t i, bool is_input,
                       clap_note_port_info_t *info)
{
    (void)p;
    if (i != 0 || !is_input) return false;
    memset(info, 0, sizeof *info);
    info->id = 0;
    info->supported_dialects = CLAP_NOTE_DIALECT_CLAP;
    info->preferred_dialect = CLAP_NOTE_DIALECT_CLAP;
    strcpy(info->name, "notes");
    return true;
}
static const clap_plugin_note_ports_t nports = { nports_count, nports_get };

/* ---- latency: report the safety wrapper's lookahead ------------------ */
static uint32_t latency_get(const clap_plugin_t *p)
{
    const drum_t *d = p->plugin_data;
    return d->safety ? clap_safety_latency(d->safety) : 0;
}
static const clap_plugin_latency_t lat_ext = { latency_get };

/* ---- params ----------------------------------------------------------- */
typedef struct {
    clap_id id;
    uint32_t flags;
    const char *name;
    double min, max, def;
} drum_param_t;

static const drum_param_t drum_params[] = {
    { 1, CLAP_PARAM_IS_AUTOMATABLE, "pitch",    30.0, 500.0, 90.0 },
    { 2, CLAP_PARAM_IS_AUTOMATABLE, "decay",    0.05,   3.0,  0.4 },
    { 3, CLAP_PARAM_IS_AUTOMATABLE, "inharm",   0.0,    2.0,  1.0 },
    { 9, CLAP_PARAM_IS_AUTOMATABLE, "geometry", 0.0,    1.0,  0.0 },
    { 4, CLAP_PARAM_IS_AUTOMATABLE, "clock",    1.0,   64.0,  8.0 },
    /* 0=6-bit, 1=8-bit, 2=12-bit — the switchable vintage DAC depth */
    { 5, CLAP_PARAM_IS_AUTOMATABLE | CLAP_PARAM_IS_STEPPED |
         CLAP_PARAM_IS_ENUM, "dac_bits", 0.0, 2.0, 0.0 },
    { 6, CLAP_PARAM_IS_AUTOMATABLE, "level",    0.0,    1.0,  0.8 },
    { 7, CLAP_PARAM_IS_STEPPED,     "trigger",  0.0,    1.0,  0.0 },
    { 10, CLAP_PARAM_IS_STEPPED,    "choke",    0.0,    1.0,  0.0 },
    { 8, CLAP_PARAM_IS_AUTOMATABLE | CLAP_PARAM_IS_STEPPED |
         CLAP_PARAM_IS_ENUM | CLAP_PARAM_IS_BYPASS, "bypass", 0.0, 1.0, 0.0 },
};

static uint32_t params_count(const clap_plugin_t *p)
{
    (void)p;
    return sizeof drum_params / sizeof drum_params[0];
}
static bool params_info(const clap_plugin_t *p, uint32_t i, clap_param_info_t *info)
{
    (void)p;
    if (i >= params_count(p)) return false;
    memset(info, 0, sizeof *info);
    info->id = drum_params[i].id;
    info->flags = drum_params[i].flags;
    strcpy(info->name, drum_params[i].name);
    info->min_value = drum_params[i].min;
    info->max_value = drum_params[i].max;
    info->default_value = drum_params[i].def;
    return true;
}
static bool params_value(const clap_plugin_t *p, clap_id id, double *v)
{
    const drum_t *d = p->plugin_data;
    switch (id) {
    case 1: *v = d->pitch; return true;
    case 2: *v = d->decay; return true;
    case 3: *v = d->inharm; return true;
    case 4: *v = d->clock; return true;
    case 5: *v = d->dac_bits; return true;
    case 6: *v = d->level; return true;
    case 7: *v = d->trigger; return true;
    case 8: *v = d->bypass; return true;
    case 9: *v = d->geometry; return true;
    case 10: *v = d->choke; return true;
    }
    return false;
}
static bool params_to_text(const clap_plugin_t *p, clap_id id, double v,
                           char *s, uint32_t n)
{
    (void)p;
    if (id == 5) {
        static const char *names[] = {"6-bit", "8-bit", "12-bit"};
        int i = (int)(v + 0.5);
        if (i < 0) i = 0;
        if (i > 2) i = 2;
        snprintf(s, n, "%s", names[i]);
        return true;
    }
    (void)id;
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

/* ---- voice ------------------------------------------------------------ */
static void voice_trigger(drum_t *d, double velocity)
{
    /* voice-steal: one modal bank, so a retrigger re-strikes the plate */
    for (int i = 0; i < DRUM_MODES; i++) {
        double ratio = mode_ratio_plate[i]
            + d->geometry * (mode_ratio_alloy[i] - mode_ratio_plate[i]);
        double f = d->pitch * pow(ratio, d->inharm);
        if (f > d->rate * 0.45) f = d->rate * 0.45;
        double w = 2.0 * M_PI * f / d->rate;
        double tau = d->decay / (1.0 + 0.7 * i); /* high modes die faster */
        d->r[i] = exp(-1.0 / (tau * d->rate));
        d->cosw[i] = cos(w);
        /* a re-strike superposes the impulse on the ringing state —
         * a hard reset clicks; a real plate keeps its energy */
        d->y1[i] += sin(w) * velocity; /* impulse in quadrature: peak ~1 */
    }
    d->vca_target = velocity; /* env chases this over ~1 ms: no step */
    /* analog VCA: ~8 kHz RC rounds the DAC steps */
    d->vca_rc = exp(-2.0 * M_PI * 8000.0 / d->rate);
    d->sounding = 1;
    d->choking = 0;
}

/* A hand on the plate: damp the mode states and the VCA envelope over a
 * few milliseconds. Never a hard cut — the gate's 2nd-difference check
 * reads the choke edge for a click. */
static void voice_choke(drum_t *d)
{
    if (d->sounding)
        d->choking = 1;
}

static float voice_sample(drum_t *d)
{
    /* 1. alloy/plate modal bank */
    double x = 0.0;
    if (d->sounding) {
        for (int i = 0; i < DRUM_MODES; i++) {
            double y = 2.0 * d->r[i] * d->cosw[i] * d->y1[i]
                     - d->r[i] * d->r[i] * d->y2[i];
            d->y2[i] = d->y1[i];
            d->y1[i] = y;
            x += y / DRUM_MODES;
        }
        if (d->choking) {
            double rc = exp(-1.0 / (0.003 * d->rate));
            for (int i = 0; i < DRUM_MODES; i++) {
                d->y1[i] *= rc;
                d->y2[i] *= rc;
            }
            if (d->vca_env < 1e-4) {
                d->choking = 0;
                d->sounding = 0;
            }
        }
    }

    /* 2. variable-clock sample & hold */
    if (++d->sh_count >= (uint32_t)(d->clock < 1.0 ? 1.0 : d->clock)) {
        d->sh_count = 0;
        d->sh_held = (float)x;
    }
    x = d->sh_held;

    /* 3. switchable 6/8/12-bit linear DAC: signed mid-tread levels.
     * Mid-tread keeps q(0) = 0 — a mid-riser would hold a small bias on
     * every zero crossing and leak a decaying DC step through the VCA. */
    {
        int bits = dac_bits_tab[d->dac_bits < 0 ? 0 : d->dac_bits > 2 ? 2 : d->dac_bits];
        double q = (double)(1 << (bits - 1));
        if (x > 1.0) x = 1.0;
        if (x < -1.0) x = -1.0;
        x = floor(x * q + 0.5) / q;
    }

    /* 4. analog envelope VCA + choke: the target carries the per-hit
     * exp decay and the 2 ms choke damp; vca_env chases it over ~1 ms
     * so a retrigger slews the multiplier instead of stepping it under
     * a ringing signal. Then the first-order RC lowpass rounds the
     * DAC steps. */
    d->vca_target *= exp(-1.0 / (d->decay * d->rate));
    if (d->choking)
        d->vca_target *= exp(-1.0 / (0.002 * d->rate));
    d->vca_env += (d->vca_target - d->vca_env)
                * (1.0 - exp(-1.0 / (0.001 * d->rate)));
    x = x * d->vca_env * d->level;
    d->vca_y = x * (1.0 - d->vca_rc) + d->vca_rc * d->vca_y;
    return (float)d->vca_y;
}

/* ---- plugin lifecycle --------------------------------------------------- */
static bool drum_init(const clap_plugin_t *p)
{
    drum_t *d = p->plugin_data;
    d->pitch = drum_params[0].def;
    d->decay = drum_params[1].def;
    d->inharm = drum_params[2].def;
    d->geometry = drum_params[3].def;
    d->clock = drum_params[4].def;
    d->dac_bits = (int)drum_params[5].def;
    d->level = drum_params[6].def;
    return true;
}
static void drum_destroy(const clap_plugin_t *p)
{
    drum_t *d = p->plugin_data;
    clap_safety_destroy(d->safety);
    d->safety = NULL;
}
static bool drum_activate(const clap_plugin_t *p, double rate, uint32_t lo, uint32_t hi)
{
    (void)lo; (void)hi;
    drum_t *d = p->plugin_data;
    d->rate = rate;
    clap_safety_destroy(d->safety);
    d->safety = clap_safety_create(rate, 2);
    return d->safety != NULL;
}
static void drum_deactivate(const clap_plugin_t *p)
{
    drum_t *d = p->plugin_data;
    clap_safety_destroy(d->safety);
    d->safety = NULL;
}
static bool drum_start(const clap_plugin_t *p) { (void)p; return true; }
static void drum_stop(const clap_plugin_t *p) { (void)p; }
static void drum_reset(const clap_plugin_t *p)
{
    drum_t *d = p->plugin_data;
    memset(d->y1, 0, sizeof d->y1);
    memset(d->y2, 0, sizeof d->y2);
    d->sounding = 0;
    d->choking = 0;
    d->vca_env = 0.0;
    d->vca_target = 0.0;
    d->vca_y = 0.0;
    d->last_trigger = 0;
    d->last_choke = 0;
    d->sh_count = 0;
    d->sh_held = 0.0f;
    if (d->safety) {
        clap_safety_destroy(d->safety);
        d->safety = clap_safety_create(d->rate, 2);
    }
}

static clap_process_status drum_process(const clap_plugin_t *p, const clap_process_t *proc)
{
    drum_t *d = p->plugin_data;
    for (uint32_t i = 0; i < proc->in_events->size(proc->in_events); i++) {
        const clap_event_header_t *h = proc->in_events->get(proc->in_events, i);
        if (h->space_id != CLAP_CORE_EVENT_SPACE_ID)
            continue;
        if (h->type == CLAP_EVENT_PARAM_VALUE) {
            const clap_event_param_value_t *e = (const clap_event_param_value_t *)h;
            switch (e->param_id) {
            case 1: d->pitch = e->value; break;
            case 2: d->decay = e->value; break;
            case 3: d->inharm = e->value; break;
            case 4: d->clock = e->value; break;
            case 5: d->dac_bits = (int)(e->value + 0.5); break;
            case 6: d->level = e->value; break;
            case 7: d->trigger = (int)(e->value + 0.5); break;
            case 8: d->bypass = (int)(e->value + 0.5); break;
            case 9: d->geometry = e->value; break;
            case 10: d->choke = (int)(e->value + 0.5); break;
            }
        } else if (h->type == CLAP_EVENT_NOTE_ON) {
            const clap_event_note_t *e = (const clap_event_note_t *)h;
            voice_trigger(d, e->velocity > 0.0 ? e->velocity : 1.0);
        } else if (h->type == CLAP_EVENT_NOTE_CHOKE) {
            voice_choke(d);
        }
    }
    /* stepped `trigger` param: rising edge fires the voice */
    if (d->trigger && !d->last_trigger)
        voice_trigger(d, 1.0);
    d->last_trigger = d->trigger;
    /* stepped `choke` param: rising edge damps the plate */
    if (d->choke && !d->last_choke)
        voice_choke(d);
    d->last_choke = d->choke;

    for (uint32_t i = 0; i < proc->frames_count; i++) {
        float v = d->bypass ? 0.0f : voice_sample(d);
        for (int c = 0; c < 2; c++) {
            float in = proc->audio_inputs_count
                           ? proc->audio_inputs[0].data32[c][i]
                           : 0.0f;
            proc->audio_outputs[0].data32[c][i] = in + v;
        }
    }
    /* last-stage safety wrapper: DC guard + lookahead gain + OS clip */
    clap_safety_process(d->safety, proc->audio_outputs[0].data32,
                        proc->frames_count);
    return CLAP_PROCESS_CONTINUE;
}

static const void *drum_ext(const clap_plugin_t *p, const char *id)
{
    (void)p;
    if (!strcmp(id, CLAP_EXT_AUDIO_PORTS)) return &ports;
    if (!strcmp(id, CLAP_EXT_NOTE_PORTS)) return &nports;
    if (!strcmp(id, CLAP_EXT_PARAMS)) return &params_ext;
    if (!strcmp(id, CLAP_EXT_LATENCY)) return &lat_ext;
    return NULL;
}
static void drum_main_thread(const clap_plugin_t *p) { (void)p; }

static drum_t the_drum = {
    .plugin = { &desc, &the_drum, drum_init, drum_destroy, drum_activate,
                drum_deactivate, drum_start, drum_stop, drum_reset,
                drum_process, drum_ext, drum_main_thread },
};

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
    return strcmp(id, desc.id) ? NULL : &the_drum.plugin;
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
