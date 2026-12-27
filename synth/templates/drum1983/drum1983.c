// drum1983 — the Counterfactual 1983 Drum template: a zero-ROM parametric drum
// voice, no samples anywhere, every sound derived from geometry and clock.
//
//   alloy / plate / damping  ->  6-mode plate resonator bank (inharmonic ratios)
//                            ->  variable-clock sample & hold
//                            ->  switchable 6 / 8 / 12-bit vintage DAC
//                            ->  VCA envelope, choke and voice steal
//                            ->  DC blocker + reconstruction low-pass
//
// This is the reference implementation the tests render and fit against; the
// Faust source next to it (drum1983.dsp) carries the same topology and
// parameter set for faust2clap / cmaj builds.
//
// The audio input is the trigger: a rising |x| over 0.25 fires the voice with
// the peak as velocity, and a new strike while the envelope is still up is a
// voice steal (the old voice is cut, not faded out). `choke` >= 0.5 damps the
// voice in ~5 ms and holds it off, which is what a closed hi-hat does to an
// open one. No allocations and no globals beyond one static instance, so it
// runs clean under -fsanitize=address,undefined.

#include <clap/clap.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* Defect variants for the gate's voice checks — the fixture.c pattern: the
   clean template is what ships, the defects are what the gate must catch.
   DRUM_DEFECT 1: the choke chops instead of ramping (choke click)
   DRUM_DEFECT 2: a retrigger mutes the voice for 10 ms (steal hole)
   DRUM_DEFECT 3: no reconstruction filter, so the sample & hold's images
                  ring at full level (metallic aliasing) */
#ifndef DRUM_DEFECT
#define DRUM_DEFECT 0
#endif

#define DRUM_RATE 48000.0
#define N_MODES 6
#define TRIG_ON 0.25
#define TRIG_OFF 0.10
/* Circular-plate mode ratios: inharmonic by construction, so the partials
   never line up into a pitch. */
static const double PLATE[N_MODES] = {1.0, 2.76, 5.40, 8.93, 13.34, 18.64};
/* Denormal guard: FTZ/DAZ stay off in the renderer, so a decaying tail that
   reaches the subnormal range must be zeroed here or the gate fails it. */
#define TINY 1e-25

enum {
  P_ALLOY = 1,
  P_PLATE = 2,
  P_DAMPING = 3,
  P_CLOCK = 4,
  P_DAC_BITS = 5,
  P_VCA_DECAY = 6,
  P_CHOKE = 7,
  P_LEVEL = 8,
  P_BYPASS = 9,
  P_COUNT = 9
};

typedef struct {
  const char *name;
  double min, max, def;
  uint32_t flags;
} param_t;

static const param_t PARAMS[P_COUNT] = {
  {"alloy", 0.0, 1.0, 0.5, CLAP_PARAM_IS_AUTOMATABLE},
  {"plate", 0.0, 1.0, 0.5, CLAP_PARAM_IS_AUTOMATABLE},
  {"damping", 0.0, 1.0, 0.3, CLAP_PARAM_IS_AUTOMATABLE},
  {"clock", 20.0, 20000.0, 8000.0, CLAP_PARAM_IS_AUTOMATABLE},
  {"dac_bits", 6.0, 12.0, 8.0, CLAP_PARAM_IS_AUTOMATABLE},
  {"vca_decay", 0.0, 1.0, 0.5, CLAP_PARAM_IS_AUTOMATABLE},
  {"choke", 0.0, 1.0, 0.0, CLAP_PARAM_IS_AUTOMATABLE},
  {"level", 0.0, 1.0, 0.5, CLAP_PARAM_IS_AUTOMATABLE},
  {"bypass", 0.0, 1.0, 0.0,
   CLAP_PARAM_IS_AUTOMATABLE | CLAP_PARAM_IS_STEPPED | CLAP_PARAM_IS_ENUM | CLAP_PARAM_IS_BYPASS},
};

typedef struct {
  clap_plugin_t plugin;
  double v[P_COUNT];
  /* resonator bank */
  double y1[N_MODES], y2[N_MODES];
  double burst, env, atk;
  long mute;
  /* sample & hold */
  double phase, hold;
  /* output stage */
  double dc_x1, dc_y1, lp1, lp2;
  uint32_t rng;
  int armed;
} drum_t;

static double clampd(double v, double lo, double hi) { return v < lo ? lo : v > hi ? hi : v; }
static double tiny0(double v) { return (v < TINY && v > -TINY) ? 0.0 : v; }

/* The DAC is switchable, not continuous: 6, 8 or 12 bits, nearest wins. */
static int dac_bits(double v) { return v < 7.0 ? 6 : v < 10.0 ? 8 : 12; }

static uint32_t lcg(uint32_t *s) { *s = *s * 1664525u + 1013904223u; return *s >> 8; }

static void drum_reset(const clap_plugin_t *p) {
  drum_t *d = p->plugin_data;
  for (int i = 0; i < P_COUNT; i++) d->v[i] = PARAMS[i].def;
  memset(d->y1, 0, sizeof d->y1);
  memset(d->y2, 0, sizeof d->y2);
  d->burst = d->env = d->atk = 0.0;
  d->phase = d->hold = 0.0;
  d->dc_x1 = d->dc_y1 = d->lp1 = d->lp2 = 0.0;
  d->rng = 0x1983u;
  d->armed = 1;
  d->mute = 0;
}

static bool drum_init(const clap_plugin_t *p) { drum_reset(p); return true; }
static void drum_destroy(const clap_plugin_t *p) { free(p->plugin_data); }
static bool drum_activate(const clap_plugin_t *p, double rate, uint32_t lo, uint32_t hi) {
  (void)p; (void)rate; (void)lo; (void)hi;
  return true;
}
static void drum_deactivate(const clap_plugin_t *p) { (void)p; }
static bool drum_start(const clap_plugin_t *p) { (void)p; return true; }
static void drum_stop(const clap_plugin_t *p) { (void)p; }

// ---- ports: stereo in (trigger/excitation) and stereo out (mono voice) -----
static uint32_t ports_count(const clap_plugin_t *p, bool is_input) { (void)p; (void)is_input; return 1; }
static bool ports_get(const clap_plugin_t *p, uint32_t i, bool is_input, clap_audio_port_info_t *info) {
  (void)p;
  if (i != 0) return false;
  memset(info, 0, sizeof *info);
  info->id = is_input ? 0 : 1;
  strcpy(info->name, is_input ? "trigger" : "out");
  info->flags = CLAP_AUDIO_PORT_IS_MAIN;
  info->channel_count = 2;
  info->port_type = CLAP_PORT_STEREO;
  info->in_place_pair = CLAP_INVALID_ID;
  return true;
}
static const clap_plugin_audio_ports_t ports = {ports_count, ports_get};

// ---- params -----------------------------------------------------------------
static uint32_t params_count(const clap_plugin_t *p) { (void)p; return P_COUNT; }
static bool params_info(const clap_plugin_t *p, uint32_t i, clap_param_info_t *info) {
  (void)p;
  if (i >= P_COUNT) return false;
  memset(info, 0, sizeof *info);
  info->id = i + 1;
  info->flags = PARAMS[i].flags;
  strcpy(info->name, PARAMS[i].name);
  info->min_value = PARAMS[i].min;
  info->max_value = PARAMS[i].max;
  info->default_value = PARAMS[i].def;
  return true;
}
static bool params_value(const clap_plugin_t *p, clap_id id, double *v) {
  drum_t *d = p->plugin_data;
  if (id < 1 || id > P_COUNT) return false;
  *v = d->v[id - 1];
  return true;
}
static bool params_to_text(const clap_plugin_t *p, clap_id id, double v, char *s, uint32_t n) {
  (void)p;
  if (id < 1 || id > P_COUNT) return false;
  snprintf(s, n, "%.3f", v);
  return true;
}
static bool params_from_text(const clap_plugin_t *p, clap_id id, const char *s, double *v) {
  (void)p;
  if (id < 1 || id > P_COUNT) return false;
  char *end;
  double x = strtod(s, &end);
  if (end == s) return false;
  *v = clampd(x, PARAMS[id - 1].min, PARAMS[id - 1].max);
  return true;
}
static void params_flush(const clap_plugin_t *p, const clap_input_events_t *in,
                         const clap_output_events_t *out) {
  (void)p; (void)in; (void)out;
}
static const clap_plugin_params_t params = {params_count, params_info, params_value,
                                            params_to_text, params_from_text, params_flush};

static clap_process_status drum_process(const clap_plugin_t *p, const clap_process_t *proc) {
  drum_t *d = p->plugin_data;
  for (uint32_t i = 0; i < proc->in_events->size(proc->in_events); i++) {
    const clap_event_header_t *h = proc->in_events->get(proc->in_events, i);
    if (h->space_id != CLAP_CORE_EVENT_SPACE_ID || h->type != CLAP_EVENT_PARAM_VALUE) continue;
    const clap_event_param_value_t *e = (const clap_event_param_value_t *)h;
    if (e->param_id < 1 || e->param_id > P_COUNT) continue;
    d->v[e->param_id - 1] = clampd(e->value, PARAMS[e->param_id - 1].min, PARAMS[e->param_id - 1].max);
  }

  const double alloy = d->v[P_ALLOY - 1], plate = d->v[P_PLATE - 1];
  const double damping = d->v[P_DAMPING - 1], clock = d->v[P_CLOCK - 1];
  const double vca = d->v[P_VCA_DECAY - 1], level = d->v[P_LEVEL - 1];
  const int bits = dac_bits(d->v[P_DAC_BITS - 1]);
  const int choked = d->v[P_CHOKE - 1] >= 0.5;
  const int bypassed = d->v[P_BYPASS - 1] >= 0.5;
  const double steps = (double)(1 << (bits - 1)) - 1.0;

  const double f0 = 60.0 * pow(2.0, 2.0 * plate);
  const double base_tau = 0.05 + 0.55 * (1.0 - damping);
  double r[N_MODES], c[N_MODES], g[N_MODES];
  for (int m = 0; m < N_MODES; m++) {
    double f = f0 * (1.0 + (PLATE[m] - 1.0) * (0.5 + alloy));
    /* 9.6 kHz ceiling: modes above it only alias against the sample & hold
       and cost CPU, they are not part of a drum's voice. */
    if (f > 0.2 * DRUM_RATE) f = 0.2 * DRUM_RATE;
    double tau = base_tau / (1.0 + 0.5 * m);
    r[m] = exp(-1.0 / (tau * DRUM_RATE));
    c[m] = 2.0 * r[m] * cos(2.0 * M_PI * f / DRUM_RATE);
    g[m] = 1.0 / (1.0 + m);
  }
  const double burst_k = exp(-1.0 / (0.0012 * DRUM_RATE));
  const double env_k = exp(-1.0 / ((0.02 + 0.6 * vca) * DRUM_RATE));
  const double choke_k = exp(-1.0 / (0.005 * DRUM_RATE));
#if DRUM_DEFECT != 3
  const double lp_k = exp(-2.0 * M_PI * 9000.0 / DRUM_RATE);
#endif

  for (uint32_t i = 0; i < proc->frames_count; i++) {
    float in = 0.0f;
    if (proc->audio_inputs_count) {
      for (uint32_t ch = 0; ch < proc->audio_inputs[0].channel_count; ch++)
        if (fabsf(proc->audio_inputs[0].data32[ch][i]) > fabsf(in))
          in = proc->audio_inputs[0].data32[ch][i];
    }
    double a = fabs((double)in);

    /* Trigger: rising edge over TRIG_ON, re-armed below TRIG_OFF. A strike
       while the envelope is still up is a voice steal — the old voice is cut
       by the new one, exactly like a one-voice-per-part machine. */
    if (a > TRIG_ON && d->armed && !choked) {
      d->burst = 1.0;
      d->atk = 0.0;
      d->env = 1.0;
      d->armed = 0;
#if DRUM_DEFECT == 2
      d->mute = 480; /* the old voice is muted, not stolen: a 10 ms hole */
#endif
    } else if (a < TRIG_OFF) {
      d->armed = 1;
    }

    /* 1 ms raised-cosine attack: a mallet lands, it does not teleport, and
       the ramp keeps the strike's first sample from being a full-scale step. */
    double exc = 0.0;
    if (d->burst > TINY) {
      if (d->atk < 1.0) d->atk = d->atk + 1.0 / (0.001 * DRUM_RATE);
      double ramp = 0.5 - 0.5 * cos(M_PI * (d->atk > 1.0 ? 1.0 : d->atk));
      double n = (double)lcg(&d->rng) / 8388608.0 - 1.0;
      exc = n * d->burst * ramp * 0.4;
      d->burst = tiny0(d->burst * burst_k);
    }

    double s = 0.0;
    for (int m = 0; m < N_MODES; m++) {
      double y = exc + c[m] * d->y1[m] - r[m] * r[m] * d->y2[m];
      d->y2[m] = d->y1[m];
      d->y1[m] = tiny0(y);
      /* Weight the ring, not the strike: the upper modes are quieter, which is
         both how a plate behaves and what keeps a 9 kHz partial from reading
         as a full-scale step. */
      s += y * g[m];
    }
    /* Normalised so the bank stays inside the DAC's range: a clipped
       quantizer would turn the strike into a square wave. */
    s *= 1.0 / 3.0;

    /* Variable-clock sample & hold: the output only moves on a clock tick. */
    d->phase += clock / DRUM_RATE;
    if (d->phase >= 1.0) { d->phase -= floor(d->phase); d->hold = s; }

    /* Vintage DAC: mid-tread quantizer at the selected bit depth. */
    double q = floor(clampd(d->hold, -1.0, 1.0) * steps + 0.5) / steps;

    d->env = tiny0(d->env * (choked ? choke_k : env_k));
    double v = q * d->env;
#if DRUM_DEFECT == 1
    if (choked) v = 0.0; /* chop, no ramp: a click at the flip */
#endif
    if (d->mute > 0) {
      d->mute--;
      v = 0.0;
    }

    /* DC blocker (20 Hz) then a two-pole reconstruction low-pass. */
    double dc = v - d->dc_x1 + 0.999 * d->dc_y1;
    d->dc_x1 = tiny0(v);
    d->dc_y1 = tiny0(dc);
#if DRUM_DEFECT == 3
    d->lp1 = d->lp2 = dc; /* no reconstruction: the S&H images ring */
#else
    d->lp1 = tiny0(dc + lp_k * (d->lp1 - dc));
    d->lp2 = tiny0(d->lp1 + lp_k * (d->lp2 - d->lp1));
#endif

    /* Fixed 0.6 headroom: at level 1 the voice sits about 4.4 dB under full
       scale, so the sample & hold's aliasing steps stay well inside the
       gate's click bound instead of grazing it. */
    float out = bypassed ? 0.0f : (float)(d->lp2 * level * 0.6);
    for (uint32_t ch = 0; ch < proc->audio_outputs[0].channel_count; ch++)
      proc->audio_outputs[0].data32[ch][i] = out;
  }
  return CLAP_PROCESS_CONTINUE;
}

static const void *drum_ext(const clap_plugin_t *p, const char *id) {
  (void)p;
  if (!strcmp(id, CLAP_EXT_AUDIO_PORTS)) return &ports;
  if (!strcmp(id, CLAP_EXT_PARAMS)) return &params;
  return NULL;
}
static void drum_main_thread(const clap_plugin_t *p) { (void)p; }

static const clap_plugin_descriptor_t desc = {
  CLAP_VERSION_INIT, "org.omarchy-studio.synth.drum1983", "drum1983", "omarchy-studio",
  NULL, NULL, NULL, "0.1.0", "Counterfactual 1983 Drum (zero-ROM parametric voice)",
  (const char *[]){CLAP_PLUGIN_FEATURE_INSTRUMENT, CLAP_PLUGIN_FEATURE_DRUM, NULL},
};

static uint32_t f_count(const clap_plugin_factory_t *f) { (void)f; return 1; }
static const clap_plugin_descriptor_t *f_desc(const clap_plugin_factory_t *f, uint32_t i) {
  (void)f;
  return i == 0 ? &desc : NULL;
}
static const clap_plugin_t *f_create(const clap_plugin_factory_t *f, const clap_host_t *h, const char *id) {
  (void)f; (void)h;
  if (strcmp(id, desc.id) != 0) return NULL;
  drum_t *d = calloc(1, sizeof *d);
  if (!d) return NULL;
  d->plugin = (clap_plugin_t){
    &desc, d, drum_init, drum_destroy, drum_activate, drum_deactivate,
    drum_start, drum_stop, drum_reset, drum_process, drum_ext, drum_main_thread,
  };
  return &d->plugin;
}
static const clap_plugin_factory_t factory = {f_count, f_desc, f_create};

static bool e_init(const char *path) { (void)path; return true; }
static void e_deinit(void) {}
static const void *e_factory(const char *id) {
  return strcmp(id, CLAP_PLUGIN_FACTORY_ID) ? NULL : &factory;
}
CLAP_EXPORT const clap_plugin_entry_t clap_entry = {CLAP_VERSION_INIT, e_init, e_deinit, e_factory};
