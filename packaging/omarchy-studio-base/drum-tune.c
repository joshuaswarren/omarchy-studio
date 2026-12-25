// omarchy-studio-drum-tune <plugin.clap|src> [options] — headless spectral and
// decay auto-tuner for Track B3 drum templates (drum-plate.c).
//
// Hosts the compiled .clap directly (same skeleton as clap-render.c), fires
// one note-on, renders the hit at 48 kHz, measures fundamental (normalized
// autocorrelation), decay tau (envelope 1/e crossing) and spectral centroid
// (radix-2 FFT), then Nelder-Mead-optimizes the (pitch, inharm, decay)
// params toward the requested targets. Prints one JSON verdict; `synth tune`
// wraps this binary so generated drums are tuned without ROMs or ears.
//
// Options:
//   --f0 HZ         target fundamental (default: measure only)
//   --decay SEC     target decay tau (default: measure only)
//   --centroid HZ   target spectral centroid (default: none)
//   --seconds S     render length per evaluation (default 1.0)
//   --iters N       Nelder-Mead budget in evaluations (default 120)
//   --set k=v       fix any plugin param (e.g. pitch/decay/inharm/geometry/
//                   clock/dac_bits/level); params not set keep their
//                   defaults. --set on pitch/inharm/decay suppresses the
//                   optimizer for that param.

#include <clap/clap.h>
#include <dlfcn.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define RATE 48000
#define BLOCK 64
#define MAX_EV 32
#define MAX_PARAMS 256
#define FFT_N 16384

static void die(const char *fmt, const char *arg) {
  fprintf(stderr, "omarchy-studio-drum-tune: ");
  fprintf(stderr, fmt, arg);
  fputc('\n', stderr);
  exit(1);
}

// ---- host stub -------------------------------------------------------------
static const void *host_get_extension(const clap_host_t *h, const char *id) {
  (void)h; (void)id;
  return NULL;
}
static void host_noop(const clap_host_t *h) { (void)h; }
static const clap_host_t host = {
  CLAP_VERSION_INIT, NULL, "omarchy-studio-drum-tune", "omarchy-studio",
  "https://github.com/joshuaswarren/omarchy-studio", "0.1.0",
  host_get_extension, host_noop, host_noop, host_noop,
};

// ---- input events: heterogeneous queue (param values + one note-on) --------
static unsigned char ev_store[MAX_EV][256];
static const clap_event_header_t *ev_ptr[MAX_EV];
static uint32_t n_ev;
static uint32_t in_size(const clap_input_events_t *l) { (void)l; return n_ev; }
static const clap_event_header_t *in_get(const clap_input_events_t *l, uint32_t i) {
  (void)l;
  return i < n_ev ? ev_ptr[i] : NULL;
}
static const clap_input_events_t in_events = {NULL, in_size, in_get};
static bool out_push(const clap_output_events_t *l, const clap_event_header_t *e) {
  (void)l; (void)e;
  return true;
}
static const clap_output_events_t out_events = {NULL, out_push};

static void push_param(clap_id id, double v) {
  if (n_ev >= MAX_EV) die("%s", "event queue full");
  clap_event_param_value_t *e = (void *)ev_store[n_ev];
  memset(e, 0, sizeof *e);
  e->header.size = sizeof *e;
  e->header.space_id = CLAP_CORE_EVENT_SPACE_ID;
  e->header.type = CLAP_EVENT_PARAM_VALUE;
  e->param_id = id;
  e->note_id = e->port_index = e->channel = e->key = -1;
  e->value = v;
  ev_ptr[n_ev] = &e->header;
  n_ev++;
}
static void push_note_on(double velocity) {
  if (n_ev >= MAX_EV) die("%s", "event queue full");
  clap_event_note_t *e = (void *)ev_store[n_ev];
  memset(e, 0, sizeof *e);
  e->header.size = sizeof *e;
  e->header.space_id = CLAP_CORE_EVENT_SPACE_ID;
  e->header.type = CLAP_EVENT_NOTE_ON;
  e->note_id = -1;
  e->port_index = 0;
  e->channel = 0;
  e->key = 60;
  e->velocity = velocity;
  ev_ptr[n_ev] = &e->header;
  n_ev++;
}

// ---- plugin hosting ---------------------------------------------------------
static const clap_plugin_t *plug;
static const clap_plugin_params_t *pext;
static clap_param_info_t pinfos[MAX_PARAMS];
static uint32_t n_pinfos;
static void *lib;
static const clap_plugin_entry_t *entry;

static char *clap_path(const char *src) { // same rule as `synth render`
  size_t n = strlen(src);
  int need_dot = strchr(src, '/') == NULL;
  char *p = malloc(n + (need_dot ? 2 : 0) + 6);
  if (!p) die("%s", "out of memory");
  if (need_dot) { p[0] = '.'; p[1] = '/'; strcpy(p + 2, src); }
  else strcpy(p, src);
  size_t len = strlen(p);
  if (len >= 5 && strcmp(p + len - 5, ".clap") == 0) return p;
  char *slash = strrchr(p, '/'), *dot = strrchr(p, '.');
  if (dot && (!slash || dot > slash)) *dot = '\0';
  strcat(p, ".clap");
  return p;
}

static clap_id param_id(const char *name) {
  for (uint32_t i = 0; i < n_pinfos; i++)
    if (!strcmp(pinfos[i].name, name)) return pinfos[i].id;
  return CLAP_INVALID_ID;
}

static void load_plugin(const char *path) {
  lib = dlopen(path, RTLD_NOW | RTLD_LOCAL);
  if (!lib) die("cannot load %s", dlerror());
  entry = dlsym(lib, "clap_entry");
  if (!entry) die("%s exports no clap_entry — not a CLAP plugin", path);
  if (!clap_version_is_compatible(entry->clap_version))
    die("%s targets an incompatible CLAP version", path);
  if (!entry->init(path)) die("clap_entry.init failed for %s", path);
  const clap_plugin_factory_t *factory = entry->get_factory(CLAP_PLUGIN_FACTORY_ID);
  if (!factory || factory->get_plugin_count(factory) < 1) die("%s has no plugins", path);
  const clap_plugin_descriptor_t *desc = factory->get_plugin_descriptor(factory, 0);
  plug = factory->create_plugin(factory, &host, desc->id);
  if (!plug || !plug->init(plug)) die("cannot create plugin %s", desc->id);
  const clap_plugin_audio_ports_t *ports = plug->get_extension(plug, CLAP_EXT_AUDIO_PORTS);
  if (ports) {
    clap_audio_port_info_t info;
    if (ports->count(plug, false) < 1 || !ports->get(plug, 0, false, &info))
      die("%s has no audio output", desc->id);
  }
  pext = plug->get_extension(plug, CLAP_EXT_PARAMS);
  if (pext) {
    uint32_t count = pext->count(plug);
    for (uint32_t i = 0; i < count && n_pinfos < MAX_PARAMS; i++)
      if (pext->get_info(plug, i, &pinfos[n_pinfos])) n_pinfos++;
  }
}

// ---- render one hit ---------------------------------------------------------
static float *audio;     // mono mixdown of the rendered hit
static uint32_t n_frames;

static void render_hit(void) {
  memset(audio, 0, n_frames * sizeof(float));
  plug->reset(plug);
  float in0[BLOCK] = {0}, in1[BLOCK] = {0}, o0[BLOCK], o1[BLOCK];
  float *in[2] = {in0, in1}, *out[2] = {o0, o1};
  clap_audio_buffer_t ain = {in, NULL, 2, 0, 0}, aout = {out, NULL, 2, 0, 0};
  clap_process_t proc = {0};
  proc.frames_count = BLOCK;
  proc.audio_inputs = &ain; proc.audio_inputs_count = 1;
  proc.audio_outputs = &aout; proc.audio_outputs_count = 1;
  proc.in_events = &in_events; proc.out_events = &out_events;
  uint32_t blocks = n_frames / BLOCK;
  for (uint32_t b = 0; b < blocks; b++) {
    proc.steady_time = (int64_t)b * BLOCK;
    clap_process_status st = plug->process(plug, &proc);
    if (st == CLAP_PROCESS_ERROR) die("%s", "process() returned CLAP_PROCESS_ERROR");
    for (uint32_t i = 0; i < BLOCK; i++)
      audio[b * BLOCK + i] = 0.5f * (o0[i] + o1[i]);
    n_ev = 0; // events were consumed by the first block
  }
}

// ---- measurements -----------------------------------------------------------
static double fft_re[FFT_N], fft_im[FFT_N];
static void fft(double *re, double *im, int n) {
  for (int i = 1, j = 0; i < n; i++) { // bit-reversal
    int bit = n >> 1;
    for (; j & bit; bit >>= 1) j ^= bit;
    j ^= bit;
    if (i < j) {
      double t = re[i]; re[i] = re[j]; re[j] = t;
      t = im[i]; im[i] = im[j]; im[j] = t;
    }
  }
  for (int len = 2; len <= n; len <<= 1) {
    double ang = -2.0 * M_PI / len, wr = cos(ang), wi = sin(ang);
    for (int i = 0; i < n; i += len) {
      double cr = 1.0, ci = 0.0;
      for (int j = 0; j < len / 2; j++) {
        int u = i + j, v = i + j + len / 2;
        double tr = re[v] * cr - im[v] * ci, ti = re[v] * ci + im[v] * cr;
        re[v] = re[u] - tr; im[v] = im[u] - ti;
        re[u] += tr; im[u] += ti;
        double t = cr * wr - ci * wi; ci = cr * wi + ci * wr; cr = t;
      }
    }
  }
}

// f0 of a modal hit = the spectral peak nearest the plugin's mode-0
// (ratio[0] = 1 in the modal bank, so the base mode tracks `pitch`
// exactly). A lowest-strong-peak rule fails on drum material: the
// envelope's 1/f skirt has bumps that outrank a quiet base mode, and
// mode partials are inharmonic by design. hint <= 0 falls back to the
// lowest peak >= 15% of the max.
static double measure_f0(const float *x, uint32_t n, double hint) {
  if (n > FFT_N) n = FFT_N;
  for (uint32_t i = 0; i < FFT_N; i++) {
    double w = i < n ? 0.5 - 0.5 * cos(2.0 * M_PI * i / (n - 1)) : 0.0;
    fft_re[i] = i < n ? w * x[i] : 0.0;
    fft_im[i] = 0.0;
  }
  fft(fft_re, fft_im, FFT_N);
  static double mag[FFT_N / 2];
  double mmax = 0.0;
  for (uint32_t k = 1; k < FFT_N / 2; k++) {
    mag[k] = sqrt(fft_re[k] * fft_re[k] + fft_im[k] * fft_im[k]);
    if (mag[k] > mmax) mmax = mag[k];
  }
  if (mmax < 1e-9) return 0.0;
  if (hint > 0.0) {
    double best = -1.0, bestf = 0.0;
    for (uint32_t k = 2; k < FFT_N / 2 - 1; k++) {
      double f = (double)k * RATE / FFT_N;
      if (f < hint * 0.5 || f > hint * 2.0) continue;
      if (mag[k] < 0.05 * mmax || mag[k] < mag[k - 1] || mag[k] < mag[k + 1])
        continue;
      double dist = fabs(f - hint);
      if (dist < best || best < 0.0) { best = dist; bestf = f + 0.5 * (mag[k - 1] - mag[k + 1]) / (mag[k - 1] - 2.0 * mag[k] + mag[k + 1]) * RATE / FFT_N; }
    }
    if (bestf > 0.0) return bestf;
  }
  for (uint32_t k = 2; k < FFT_N / 2 - 1; k++) {
    if (mag[k] < 0.15 * mmax) continue;
    if (mag[k] < mag[k - 1] || mag[k] < mag[k + 1]) continue;
    double d = 0.5 * (mag[k - 1] - mag[k + 1]) / (mag[k - 1] - 2.0 * mag[k] + mag[k + 1]);
    return (k + d) * RATE / FFT_N;
  }
  return 0.0;
}

// Decay tau: the tail sets the audible ring — linear fit of log(envelope)
// over the region between 30% and 3% of peak, tau = -1/slope. Fitting the
// slope (not a single 1/e crossing) keeps fast early modes and S&H/DAC
// staircase ripple from corrupting the read.
static double measure_decay(const float *x, uint32_t n) {
  const float a = 1.0f - expf(-1.0f / (0.004f * RATE)); // 4 ms follower
  static float env[96000];
  if (n > sizeof env / sizeof env[0]) n = sizeof env / sizeof env[0];
  float e = 0.0f, peak = 0.0f;
  for (uint32_t i = 0; i < n; i++) {
    e += a * (fabsf(x[i]) - e);
    env[i] = e;
    if (e > peak) peak = e;
  }
  if (peak < 1e-5f) return 0.0;
  // least-squares slope of log(env) where env in [0.03, 0.3] * peak
  double sx = 0, sy = 0, sxx = 0, sxy = 0;
  uint32_t cnt = 0;
  for (uint32_t i = 0; i < n; i++) {
    if (env[i] < 0.03f * peak || env[i] > 0.3f * peak) continue;
    double t = (double)i / RATE, l = log(env[i]);
    sx += t; sy += l; sxx += t * t; sxy += t * l;
    cnt++;
  }
  if (cnt < 32) return 0.0;
  double slope = (cnt * sxy - sx * sy) / (cnt * sxx - sx * sx);
  return slope < 0 ? -1.0 / slope : 0.0;
}

// Spectral centroid of the first FFT_N samples (hann window, same FFT).
static double measure_centroid(const float *x, uint32_t n) {
  if (n > FFT_N) n = FFT_N;
  for (uint32_t i = 0; i < FFT_N; i++) {
    double w = i < n ? 0.5 - 0.5 * cos(2.0 * M_PI * i / (n - 1)) : 0.0;
    fft_re[i] = i < n ? w * x[i] : 0.0;
    fft_im[i] = 0.0;
  }
  fft(fft_re, fft_im, FFT_N);
  double num = 0.0, den = 0.0;
  for (uint32_t k = 1; k < FFT_N / 2; k++) {
    double m = sqrt(fft_re[k] * fft_re[k] + fft_im[k] * fft_im[k]);
    double f = (double)k * RATE / FFT_N;
    num += f * m; den += m;
  }
  return den > 1e-12 ? num / den : 0.0;
}

// ---- Nelder-Mead over (pitch, inharm, decay) ---------------------------------
static double tgt_f0, tgt_decay, tgt_centroid; // <= 0 disables each term
static double set_pitch, set_inharm, set_decay; // NaN = free dimension
static clap_id extra_set_id[MAX_EV];
static double extra_set_val[MAX_EV];
static int n_extra_sets;
static double pitch_lo = 30, pitch_hi = 500, inharm_lo = 0, inharm_hi = 2,
              decay_lo = 0.05, decay_hi = 3.0;
static long evals;
static int tune_pitch, tune_inharm, tune_decay; // which dims are free
static double p_pitch, p_inharm, p_decay;       // current point

static double clampd(double v, double lo, double hi) {
  return v < lo ? lo : v > hi ? hi : v;
}

static double evaluate(double pitch, double inharm, double decay,
                       double *f0_out, double *tau_out, double *cent_out);

// unpack a simplex point into (pitch, inharm, decay), honoring fixed dims
static void unpack_point(const double *v, double *pp, double *ii, double *dd) {
  int k = 0;
  *pp = tune_pitch ? v[k++] : p_pitch;
  *ii = tune_inharm ? v[k++] : p_inharm;
  *dd = tune_decay ? v[k++] : p_decay;
}

static double eval_point(const double *v) {
  double pp, ii, dd;
  unpack_point(v, &pp, &ii, &dd);
  return evaluate(clampd(pp, pitch_lo, pitch_hi),
                  clampd(ii, inharm_lo, inharm_hi),
                  clampd(dd, decay_lo, decay_hi), NULL, NULL, NULL);
}

static double evaluate(double pitch, double inharm, double decay,
                       double *f0_out, double *tau_out, double *cent_out) {
  evals++;
  n_ev = 0;
  for (int i = 0; i < n_extra_sets; i++)
    push_param(extra_set_id[i], extra_set_val[i]);
  push_param(param_id("pitch"), pitch);
  push_param(param_id("inharm"), inharm);
  push_param(param_id("decay"), decay);
  push_note_on(1.0);
  render_hit();
  double f0 = measure_f0(audio, n_frames, pitch);
  double tau = measure_decay(audio, n_frames);
  double cent = measure_centroid(audio, n_frames);
  if (f0_out) *f0_out = f0;
  if (tau_out) *tau_out = tau;
  if (cent_out) *cent_out = cent;
  double cost = 0.0;
  if (tgt_f0 > 0 && f0 > 0) {
    double d = (f0 - tgt_f0) / tgt_f0;
    cost += d * d;
  } else if (tgt_f0 > 0) {
    cost += 4.0; // unvoiced render
  }
  if (tgt_decay > 0) {
    double d = log(tau / tgt_decay);
    cost += d * d;
  }
  if (tgt_centroid > 0 && cent > 0) {
    double d = (cent - tgt_centroid) / tgt_centroid;
    cost += d * d;
  }
  return cost;
}

int main(int argc, char **argv) {
  const char *raw_path = NULL;
  const char *raw_sets[MAX_EV];
  int n_raw_sets = 0;
  double secs = 1.0;
  long budget = 120;
  tgt_f0 = tgt_decay = tgt_centroid = -1.0;
  set_pitch = set_inharm = set_decay = NAN;
  for (int i = 1; i < argc; i++) {
    if (!strcmp(argv[i], "--f0") && i + 1 < argc) tgt_f0 = atof(argv[++i]);
    else if (!strcmp(argv[i], "--decay") && i + 1 < argc) tgt_decay = atof(argv[++i]);
    else if (!strcmp(argv[i], "--centroid") && i + 1 < argc) tgt_centroid = atof(argv[++i]);
    else if (!strcmp(argv[i], "--seconds") && i + 1 < argc) secs = atof(argv[++i]);
    else if (!strcmp(argv[i], "--iters") && i + 1 < argc) budget = atol(argv[++i]);
    else if (!strcmp(argv[i], "--set") && i + 1 < argc) {
      if (n_raw_sets >= MAX_EV - 4) die("%s", "too many --set options");
      raw_sets[n_raw_sets++] = argv[++i];
    } else if (argv[i][0] == '-') {
      die("unknown option %s", argv[i]);
    } else {
      raw_path = argv[i];
    }
  }
  if (!raw_path) die("%s", "usage: omarchy-studio-drum-tune <plugin.clap|src> [--f0 HZ] [--decay S] [--centroid HZ] [--seconds S] [--iters N] [--set k=v]");

  char *path = clap_path(raw_path);
  load_plugin(path);
  for (int i = 0; i < n_raw_sets; i++) {
    char kv[128], *eq;
    strncpy(kv, raw_sets[i], sizeof kv - 1);
    kv[sizeof kv - 1] = 0;
    if (!(eq = strchr(kv, '='))) die("bad --set %s (want name=value)", kv);
    *eq = 0;
    char *end = NULL;
    double v = strtod(eq + 1, &end);
    if (end == eq + 1 || *end != '\0') die("bad --set value %s", raw_sets[i]);
    int found = -1;
    for (uint32_t j = 0; j < n_pinfos; j++)
      if (!strcmp(pinfos[j].name, kv)) { found = (int)j; break; }
    if (found < 0) die("unknown --set param %s", kv);
    if (v < pinfos[found].min_value || v > pinfos[found].max_value) {
      char msg[192];
      snprintf(msg, sizeof msg, "--set %s=%g is outside %g..%g", kv, v,
               pinfos[found].min_value, pinfos[found].max_value);
      die("%s", msg);
    }
    if (!strcmp(kv, "pitch")) set_pitch = v;
    else if (!strcmp(kv, "inharm")) set_inharm = v;
    else if (!strcmp(kv, "decay")) set_decay = v;
    else {
      extra_set_id[n_extra_sets] = pinfos[found].id;
      extra_set_val[n_extra_sets] = v;
      n_extra_sets++;
    }
  }
  n_frames = (uint32_t)(secs * RATE) / BLOCK * BLOCK;
  audio = malloc(n_frames * sizeof(float));
  if (!audio) die("%s", "out of memory");
  if (!plug->activate(plug, RATE, BLOCK, BLOCK)) die("%s", "cannot activate");
  if (!plug->start_processing(plug)) die("%s", "cannot start processing");

  // defaults = the plugin's declared defaults where not --set
  double d_pitch = 90, d_inharm = 1, d_decay = 0.4;
  for (uint32_t i = 0; i < n_pinfos; i++) {
    if (!strcmp(pinfos[i].name, "pitch")) d_pitch = pinfos[i].default_value;
    if (!strcmp(pinfos[i].name, "inharm")) d_inharm = pinfos[i].default_value;
    if (!strcmp(pinfos[i].name, "decay")) d_decay = pinfos[i].default_value;
  }
  p_pitch = isnan(set_pitch) ? d_pitch : set_pitch;
  p_inharm = isnan(set_inharm) ? d_inharm : set_inharm;
  p_decay = isnan(set_decay) ? d_decay : set_decay;

  tune_pitch = isnan(set_pitch) && tgt_f0 > 0;
  tune_inharm = isnan(set_inharm) && tgt_centroid > 0;
  tune_decay = isnan(set_decay) && tgt_decay > 0;
  int dims = tune_pitch + tune_inharm + tune_decay;

  double f0, tau, cent, cost;
  if (dims == 0) {
    cost = evaluate(p_pitch, p_inharm, p_decay, &f0, &tau, &cent);
  } else {
    // map free dims into x[dims]
    double x0[3], step[3] = {0};
    int d = 0;
    if (tune_pitch) { x0[d] = p_pitch; step[d] = 0.25 * p_pitch; d++; }
    if (tune_inharm) { x0[d] = p_inharm; step[d] = 0.25; d++; }
    if (tune_decay) { x0[d] = p_decay; step[d] = 0.4 * p_decay; d++; }

    // Nelder-Mead, standard coefficients
    double sx[4][3], sc[4];
    for (int i = 0; i <= dims; i++)
      for (int j = 0; j < dims; j++)
        sx[i][j] = x0[j] + (i == j + 1 ? step[j] : 0.0);
    for (int i = 0; i <= dims; i++)
      sc[i] = eval_point(sx[i]);
    while (evals < budget) {
      int lo = 0, hi = 0, hi2 = 0;
      for (int i = 1; i <= dims; i++) {
        if (sc[i] < sc[lo]) lo = i;
        if (sc[i] > sc[hi]) { hi2 = hi; hi = i; }
        else if (sc[i] > sc[hi2]) hi2 = i;
      }
      double c[3] = {0};
      for (int i = 0; i <= dims; i++)
        if (i != hi)
          for (int j = 0; j < dims; j++) c[j] += sx[i][j] / dims;
      double xr[3], xe[3], xc[3], cr, ce, cc;
      for (int j = 0; j < dims; j++) xr[j] = c[j] + (c[j] - sx[hi][j]);
      cr = eval_point(xr);
      if (cr < sc[lo]) {
        for (int j = 0; j < dims; j++) xe[j] = c[j] + 2.0 * (c[j] - sx[hi][j]);
        ce = eval_point(xe);
        if (ce < cr) { memcpy(sx[hi], xe, sizeof xe); sc[hi] = ce; }
        else { memcpy(sx[hi], xr, sizeof xr); sc[hi] = cr; }
      } else if (cr < sc[hi2]) {
        memcpy(sx[hi], xr, sizeof xr); sc[hi] = cr;
      } else {
        double g = cr < sc[hi] ? 0.5 : -0.5;
        for (int j = 0; j < dims; j++) xc[j] = c[j] + g * (sx[hi][j] - c[j]);
        cc = eval_point(xc);
        if (cc < (cr < sc[hi] ? cr : sc[hi])) {
          memcpy(sx[hi], xc, sizeof xc); sc[hi] = cc;
        } else { // shrink toward best
          for (int i = 0; i <= dims; i++) {
            if (i == lo) continue;
            for (int j = 0; j < dims; j++) sx[i][j] = sx[lo][j] + 0.5 * (sx[i][j] - sx[lo][j]);
            sc[i] = eval_point(sx[i]);
          }
        }
      }
      if (evals >= budget) break;
    }
    int lo = 0;
    for (int i = 1; i <= dims; i++)
      if (sc[i] < sc[lo]) lo = i;
    double pp, ii, dd;
    unpack_point(sx[lo], &pp, &ii, &dd);
    p_pitch = clampd(pp, pitch_lo, pitch_hi);
    p_inharm = clampd(ii, inharm_lo, inharm_hi);
    p_decay = clampd(dd, decay_lo, decay_hi);
    cost = evaluate(p_pitch, p_inharm, p_decay, &f0, &tau, &cent);
  }

  printf("{\"plugin\":\"%s\",\"evals\":%ld,\"cost\":%.6f,"
         "\"params\":{\"pitch\":%.4f,\"inharm\":%.4f,\"decay\":%.4f},"
         "\"measured\":{\"f0_hz\":%.2f,\"decay_s\":%.4f,\"centroid_hz\":%.1f},"
         "\"targets\":{\"f0_hz\":%.2f,\"decay_s\":%.4f,\"centroid_hz\":%.1f}}\n",
         path, evals, cost, p_pitch, p_inharm, p_decay,
         f0, tau, cent, tgt_f0, tgt_decay, tgt_centroid);

  plug->stop_processing(plug);
  plug->deactivate(plug);
  plug->destroy(plug);
  entry->deinit();
  dlclose(lib);
  free(audio);
  free(path);
  return 0;
}
