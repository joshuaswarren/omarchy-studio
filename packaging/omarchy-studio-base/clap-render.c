// omarchy-studio-clap-render [--profile ...] <src|plugin.clap> <render-dir> — the B3.2
// bench renderer `omarchy-studio synth render` calls as SYNTH_RENDER.
//
// Loads the compiled .clap itself (the build `synth install` later checks by
// sha256), so the gate measures the binary that ships, whatever toolchain
// produced it (faust2clap, cmaj). Renders six stimuli at 48 kHz in 64-frame
// blocks through the factory's first plugin and writes the dspgate contract:
// impulse/silence/noise/stress6db/sweep/tone.wav (32-bit float) plus timing.txt,
// one process() duration in ns per block across all six renders, so a
// denormal slowdown in a decaying tail counts against the CPU budget.
// FTZ/DAZ stay off: denormal outputs must reach the gate, not be flushed.
//
// --profile runs the same plugin as a paced deadline profiler instead of
// rendering WAVs: each 64-frame block is started at its real-time deadline
// (absolute clock_nanosleep), so a descheduled or slow block is a missed
// deadline, not just a long number. It profiles three phases and writes
// <render-dir>/profile.txt (key=value lines, also printed): steady white noise,
// a knob sweep of one param at a time (so the worst block is attributed to the
// knob that was moving), and a NaN/Inf burst followed by clean input, which
// must produce finite output again within --recover-ms. Written from the CLAP
// specification and this file's own contract; no third-party profiler source.
// Exit status: 0 pass, 1 usage or load error, 2 a profile assertion failed.

#define _GNU_SOURCE
#include <clap/clap.h>
#include <dlfcn.h>
#include <errno.h>
#include <math.h>
#include <pthread.h>
#include <sched.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <time.h>
#include <unistd.h>

#define RATE 48000
#define BLOCK 64
#define BLOCKS 750 /* 1 s per render */
#define FRAMES (BLOCK * BLOCKS)
#define MAX_CH 8
#define MAX_PARAMS 256

static void die(const char *fmt, const char *arg) {
  fprintf(stderr, "omarchy-studio-clap-render: ");
  fprintf(stderr, fmt, arg);
  fputc('\n', stderr);
  exit(1);
}

// ---- host: the minimum a plugin may call back into -------------------------
static const void *host_get_extension(const clap_host_t *h, const char *id) {
  (void)h; (void)id;
  return NULL;
}
static void host_noop(const clap_host_t *h) { (void)h; }
static const clap_host_t host = {
  CLAP_VERSION_INIT, NULL, "omarchy-studio-clap-render", "omarchy-studio",
  "https://github.com/joshuaswarren/omarchy-studio", "0.1.0",
  host_get_extension, host_noop, host_noop, host_noop,
};

// ---- input events: param values + a small note queue per block -----------
#define MAX_NOTES 8
static clap_event_param_value_t events[MAX_PARAMS];
static clap_event_note_t notes[MAX_NOTES];
static uint32_t n_events, n_notes;
static uint32_t in_size(const clap_input_events_t *l) { (void)l; return n_events + n_notes; }
static const clap_event_header_t *in_get(const clap_input_events_t *l, uint32_t i) {
  (void)l;
  if (i < n_events) return &events[i].header;
  i -= n_events;
  return i < n_notes ? &notes[i].header : NULL;
}
static const clap_input_events_t in_events = {NULL, in_size, in_get};
static bool out_push(const clap_output_events_t *l, const clap_event_header_t *e) {
  (void)l; (void)e;
  return true; // the renderer ignores plugin output events
}
static const clap_output_events_t out_events = {NULL, out_push};

static void param_event(clap_event_param_value_t *e, const clap_param_info_t *p, double value) {
  memset(e, 0, sizeof *e);
  e->header.size = sizeof *e;
  e->header.space_id = CLAP_CORE_EVENT_SPACE_ID;
  e->header.type = CLAP_EVENT_PARAM_VALUE;
  e->param_id = p->id;
  e->cookie = p->cookie;
  e->note_id = e->port_index = e->channel = e->key = -1;
  e->value = value;
}

static void note_event(clap_event_note_t *e, uint16_t type, int16_t key, double velocity) {
  memset(e, 0, sizeof *e);
  e->header.size = sizeof *e;
  e->header.space_id = CLAP_CORE_EVENT_SPACE_ID;
  e->header.type = type;
  e->note_id = e->port_index = -1;
  e->channel = 0;
  e->key = key;
  e->velocity = velocity;
}

// ---- stimuli ----------------------------------------------------------------
enum { IMPULSE, SILENCE, NOISE, STRESS, SWEEP, TONE, CHOKE, N_RENDERS };
static const char *names[N_RENDERS] = {"impulse", "silence", "noise", "stress6db", "sweep", "tone", "choke"};

// dspgate's DC check reads the output mean, so the stimuli must carry none:
// 1 s of white noise has a sample mean near N^-1/2 (about -45 dBFS at +6 dBFS),
// enough to fail a clean pass-through. Subtract it once; fixed seed, so
// renders are reproducible.
static float noise[FRAMES];
static void make_noise(void) {
  uint32_t rng = 0x9e3779b9u;
  static double v[FRAMES];
  double sum = 0.0;
  for (long i = 0; i < FRAMES; i++) {
    rng ^= rng << 13; rng ^= rng >> 17; rng ^= rng << 5;
    sum += v[i] = (double)rng / 2147483648.0 - 1.0; // uniform in [-1, 1)
  }
  for (long i = 0; i < FRAMES; i++) noise[i] = (float)(v[i] - sum / FRAMES);
}

static float stimulus(int kind, long frame) {
  switch (kind) {
  case IMPULSE: return frame == 0 ? 1.0f : 0.0f;
  case NOISE:   return noise[frame];         // ~0 dBFS peak white noise
  case STRESS:  return 2.0f * noise[frame];  // ~+6 dBFS peak
  case SWEEP:   return 0.5f * (float)sin(2.0 * M_PI * 1000.0 * (double)frame / RATE);
  // Steady 997 Hz: the dspgate aliasing check reads this render. 997 is the
  // EBU reference frequency; at 48 kHz its harmonics miss the alias-folded
  // images a broken plugin produces, so off-grid energy means the plugin.
  case TONE:    return 0.9f * (float)sin(2.0 * M_PI * 997.0 * (double)frame / RATE);
  // CHOKE is silent on the audio inputs: the exercise rides on note events
  // (hit -> NOTE_CHOKE -> retrigger -> voice-steal), so the render reads
  // nothing but the plugin's own choke behaviour into the d2 check.
  default:      return 0.0f;
  }
}

// ---- voice probes: choke, retrigger and voice steal --------------------------
// A drum voice is not an effect, so the five base stimuli cannot show what the
// gate needs from it. These three renders drive it the way a machine does:
// one strike, then the choke param flipped mid-ring; two strikes 200 ms apart;
// three strikes 50 ms apart, so the third steals a voice that is still loud.
enum { V_CHOKE, V_RETRIGGER, V_STEAL, N_VOICE };
static const char *voice_names[N_VOICE] = {"choke", "retrigger", "steal"};
#define CHOKE_BLOCK 187 /* ~0.25 s: the choke flips while the ring is still up */

static float voice_stimulus(int v, long frame) {
  switch (v) {
  case V_CHOKE:     return frame == 0 ? 1.0f : 0.0f;
  case V_RETRIGGER: return (frame == 0 || frame == 9600) ? 1.0f : 0.0f;
  case V_STEAL:     return (frame == 0 || frame == 2400 || frame == 4800) ? 1.0f : 0.0f;
  default:          return 0.0f;
  }
}

static void write_wav(const char *path, float *out[], uint32_t ch) {
  FILE *f = fopen(path, "wb");
  if (!f) die("cannot write %s", path);
  uint32_t data = FRAMES * ch * 4, riff = 36 + data, fmt_len = 16, rate = RATE,
           byte_rate = RATE * ch * 4;
  uint16_t fmt = 3, chans = (uint16_t)ch, align = (uint16_t)(ch * 4), bits = 32;
  fwrite("RIFF", 1, 4, f); fwrite(&riff, 4, 1, f); fwrite("WAVEfmt ", 1, 8, f);
  fwrite(&fmt_len, 4, 1, f); fwrite(&fmt, 2, 1, f); fwrite(&chans, 2, 1, f);
  fwrite(&rate, 4, 1, f); fwrite(&byte_rate, 4, 1, f); fwrite(&align, 2, 1, f);
  fwrite(&bits, 2, 1, f); fwrite("data", 1, 4, f); fwrite(&data, 4, 1, f);
  for (long i = 0; i < FRAMES; i++)
    for (uint32_t c = 0; c < ch; c++) fwrite(&out[c][i], 4, 1, f);
  if (fclose(f) != 0) die("cannot write %s", path);
}

// ---- --profile: the paced worst-block deadline profiler ---------------------
typedef struct {
  int profile, stress;
  int corners;       // sweep render: checkered param-corner drive, stepped included
  int no_gate;       // report deadline misses without failing the run on them
  long load_threads; // -1: pick (2 when pinned to one core, else one per online CPU)
  long budget_pct;   // a block misses when it completes later than this share of its period
  long recover_ms;   // NaN/Inf must be gone from the output within this long
  long cpu;          // -1: do not pin
  long rt;           // 0: SCHED_OTHER, else the SCHED_FIFO priority
  int voice;         // also render the choke / retrigger / voice-steal probes
  int n_sets;        // --set name=value pairs, applied before every non-sweep render
  const char *sets[MAX_PARAMS];
} opts_t;

typedef struct { // what run_profile() drives; the buffers are main()'s
  const clap_plugin_t *plug;
  const clap_param_info_t *params;
  uint32_t n_params, in_ch, out_ch;
  float **in, **out;
  clap_process_t *proc;
} rig_t;

#define PERIOD_NS ((long long)BLOCK * 1000000000LL / RATE)
#define WARMUP_BLOCKS 128 /* paced but not scored: page faults and cold caches */
#define SWEEP_BLOCKS 64   /* per param: min -> max -> min */
#define BURST_BLOCKS 12   /* NaN, +Inf, -Inf, repeating */
#define RECOVER_BLOCKS BLOCKS
#define MAX_PHASES (MAX_PARAMS + 2)
#define MAX_SAMPLES (BURST_BLOCKS + RECOVER_BLOCKS)

typedef struct {
  char name[96];
  int param;                // swept param index, -1 outside a sweep
  long blocks, misses;
  long long p99_ns, max_ns; // process() wall time
  long long max_cpu_ns;     // the most on-CPU time any one block used: scheduler noise cannot inflate it
  long max_cpu_block;
  double max_cpu_value;     // the swept param's value at that block
} phase_t;

typedef struct { // the block that finished latest relative to its deadline
  long long total, wall, cpu, late;
  int phase, param;
  long block;
  double value;
} worst_t;

static struct {
  long long due_ns;                   // nominal start of the next block
  long long limit_ns;                 // a block completing later than this after its start missed
  long long samples[MAX_SAMPLES];     // process() wall time of the current phase's blocks
  phase_t phases[MAX_PHASES];
  int n_phases;
  worst_t worst;
  long blocks, misses, nonfinite;
} pf;

static atomic_int load_stop;
static atomic_ullong load_spins;

static long long now_ns(clockid_t clock) {
  struct timespec t;
  clock_gettime(clock, &t);
  return (long long)t.tv_sec * 1000000000LL + t.tv_nsec;
}

static int pin_cpu(long cpu) { // the calling thread
  cpu_set_t set;
  CPU_ZERO(&set);
  if (cpu < 0 || cpu >= CPU_SETSIZE) return -1;
  CPU_SET((int)cpu, &set);
  return sched_setaffinity(0, sizeof set, &set);
}

// Competing work: float math plus strided stores over 4 MiB, so it contends for
// the core and for cache. Every thread runs until load_stop.
static void *load_main(void *arg) {
  long cpu = (long)(intptr_t)arg;
  enum { N = 1 << 20 };
  if (cpu >= 0) pin_cpu(cpu);
  float *buf = calloc(N, sizeof(float));
  float x = 1.0f;
  unsigned long long n = 0;
  while (buf && !atomic_load_explicit(&load_stop, memory_order_relaxed)) {
    for (int i = 0; i < 4096; i++) {
      x = x * 1.0000001f + sqrtf(x + (float)i);
      if (x > 1e6f) x = 1.0f;
      buf[(n * 16 + (unsigned long long)i * 1031) & (N - 1)] = x;
    }
    n += 4096;
    atomic_fetch_add_explicit(&load_spins, 4096, memory_order_relaxed);
  }
  free(buf);
  return NULL;
}

static int cmp_ll(const void *a, const void *b) {
  long long x = *(const long long *)a, y = *(const long long *)b;
  return (x > y) - (x < y);
}

static void restart_clock(const rig_t *r) {
  r->plug->reset(r->plug); // no state carries from one phase into the next
  pf.due_ns = now_ns(CLOCK_MONOTONIC) + 2000000LL;
}

static phase_t *begin_phase(const char *prefix, const char *name, int param, const rig_t *r) {
  phase_t *ph = &pf.phases[pf.n_phases++];
  ph->param = param;
  size_t k = (size_t)snprintf(ph->name, sizeof ph->name, "%s", prefix);
  for (; *name && k + 1 < sizeof ph->name; name++) // keep the name one key=value token
    ph->name[k++] = (unsigned char)*name <= ' ' || *name == '=' ? '_' : *name;
  ph->name[k] = '\0';
  restart_clock(r);
  return ph;
}

static void end_phase(phase_t *ph) {
  if (!ph->blocks) return;
  qsort(pf.samples, (size_t)ph->blocks, sizeof pf.samples[0], cmp_ll);
  ph->max_ns = pf.samples[ph->blocks - 1];
  ph->p99_ns = pf.samples[(ph->blocks * 99 + 99) / 100 - 1];
}

// One block, started at its deadline. ph == NULL runs it unscored.
static void paced_block(const rig_t *r, phase_t *ph, long block, int param, double value) {
  struct timespec due = {(time_t)(pf.due_ns / 1000000000LL), (long)(pf.due_ns % 1000000000LL)};
  while (clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &due, NULL) == EINTR) {}
  long long t0 = now_ns(CLOCK_MONOTONIC), c0 = now_ns(CLOCK_THREAD_CPUTIME_ID);
  clap_process_status st = r->plug->process(r->plug, r->proc);
  long long c1 = now_ns(CLOCK_THREAD_CPUTIME_ID), t1 = now_ns(CLOCK_MONOTONIC);
  if (st == CLAP_PROCESS_ERROR) die("%s", "process() returned CLAP_PROCESS_ERROR while profiling");
  worst_t b = {t1 - pf.due_ns, t1 - t0, c1 - c0, t0 - pf.due_ns, pf.n_phases - 1, param, block, value};
  // A block that runs past the next deadline is one miss: restart the schedule
  // from its end instead of charging every block that follows for the backlog.
  pf.due_ns = t1 > pf.due_ns + PERIOD_NS ? t1 : pf.due_ns + PERIOD_NS;
  r->proc->steady_time += BLOCK;
  if (!ph) return;
  pf.samples[ph->blocks++] = b.wall;
  pf.blocks++;
  if (b.total > pf.limit_ns) { ph->misses++; pf.misses++; }
  if (b.total > pf.worst.total) pf.worst = b;
  if (b.cpu > ph->max_cpu_ns) { ph->max_cpu_ns = b.cpu; ph->max_cpu_block = block; ph->max_cpu_value = value; }
}

static long count_nonfinite(const rig_t *r) {
  long bad = 0;
  for (uint32_t c = 0; c < r->out_ch; c++)
    for (int i = 0; i < BLOCK; i++) bad += !isfinite(r->out[c][i]);
  return bad;
}

static void fill_noise(const rig_t *r, long frame0) {
  for (int i = 0; i < BLOCK; i++)
    for (uint32_t c = 0; c < r->in_ch; c++) r->in[c][i] = noise[(frame0 + i) % FRAMES];
}

static void set_defaults(const rig_t *r) {
  for (uint32_t p = 0; p < r->n_params; p++)
    param_event(&events[n_events++], &r->params[p], r->params[p].default_value);
}

// Why a block ran long. "cpu": the block alone used more than the budget, so it
// would miss with the core to itself. Otherwise the scheduler cost it: it
// started late ("late"), or process() spent most of its wall time off the CPU
// ("preempted"). A block that ran about as long as it used the CPU is "cpu".
static const char *block_kind(const worst_t *w, long long limit_ns) {
  if (w->cpu > limit_ns) return "cpu";
  if (w->late > w->wall) return "late";
  if (w->wall - w->cpu > w->wall / 2) return "preempted";
  return "cpu";
}

// The policy the kernel reports for this thread, not the one that was asked for.
static void current_sched(char *out, size_t n) {
  struct sched_param sp;
  int pol = sched_getscheduler(0);
  if (pol == SCHED_FIFO && sched_getparam(0, &sp) == 0) snprintf(out, n, "fifo:%d", sp.sched_priority);
  else snprintf(out, n, "other");
}

static void report(FILE *f, const opts_t *o, const char *id, const char *sched, int threads,
                   long long wall_ms, long rec_blocks, const char fails[][320], int n_fails) {
  const worst_t *w = &pf.worst;
  const char *kind = block_kind(w, pf.limit_ns);
  const phase_t *hot = &pf.phases[0];
  for (int i = 1; i < pf.n_phases; i++)
    if (pf.phases[i].max_cpu_ns > hot->max_cpu_ns) hot = &pf.phases[i];
  fprintf(f, "mode=profile\nplugin=%s\nrate=%d\nblock=%d\nperiod_ns=%lld\nbudget_pct=%ld\n", id, RATE,
          BLOCK, PERIOD_NS, o->budget_pct);
  fprintf(f, "load=%s\nload_threads=%d\nload_spins=%llu\nsched=%s\ncpu_pin=%ld\ndeadline_gate=%s\n",
          o->stress ? "stress" : "none", threads, (unsigned long long)atomic_load(&load_spins), sched,
          o->cpu, o->no_gate ? "off" : "on");
  fprintf(f, "wall_ms=%lld\nblocks=%ld\nmisses=%ld\nnonfinite_outputs=%ld\n", wall_ms, pf.blocks,
          pf.misses, pf.nonfinite);
  fprintf(f, "nan_recovery_blocks=%ld\nnan_recovery_ms=%.2f\nrecover_limit_ms=%ld\n", rec_blocks,
          rec_blocks < 0 ? -1.0 : (double)rec_blocks * BLOCK * 1000.0 / RATE, o->recover_ms);
  fprintf(f, "worst_phase=%s\nworst_block=%ld\n", pf.phases[w->phase].name, w->block);
  if (w->param >= 0) fprintf(f, "worst_param=%s\nworst_param_value=%.6g\n", pf.phases[w->phase].name + 6, w->value);
  else fprintf(f, "worst_param=-\nworst_param_value=-\n");
  fprintf(f, "worst_kind=%s\nworst_wall_ns=%lld\nworst_cpu_ns=%lld\nworst_late_ns=%lld\nworst_total_ns=%lld\n",
          kind, w->wall, w->cpu, w->late, w->total);
  fprintf(f, "hot_phase=%s\nhot_block=%ld\nhot_cpu_ns=%lld\n", hot->name, hot->max_cpu_block, hot->max_cpu_ns);
  if (hot->param >= 0) fprintf(f, "hot_param=%s\nhot_param_value=%.6g\n", hot->name + 6, hot->max_cpu_value);
  else fprintf(f, "hot_param=-\nhot_param_value=-\n");
  for (int i = 0; i < pf.n_phases; i++)
    fprintf(f, "phase=%s blocks=%ld p99_ns=%lld max_ns=%lld max_cpu_ns=%lld misses=%ld\n", pf.phases[i].name,
            pf.phases[i].blocks, pf.phases[i].p99_ns, pf.phases[i].max_ns, pf.phases[i].max_cpu_ns,
            pf.phases[i].misses);
  for (int i = 0; i < n_fails; i++) fprintf(f, "fail=%s\n", fails[i]);
  fprintf(f, "verdict=%s\n", n_fails ? "fail" : "pass");
}

static int run_profile(const rig_t *r, const opts_t *o, const char *dir, const char *id) {
  char file[4096], sched[32] = "other";
  pthread_t th[256];
  int threads = 0;
  pf.limit_ns = PERIOD_NS * o->budget_pct / 100;
  pf.worst.phase = 0; // a run with no scored block still has something to name
  if (o->cpu >= 0 && pin_cpu(o->cpu) != 0) {
    char why[128];
    snprintf(why, sizeof why, "%ld: %s", o->cpu, strerror(errno));
    die("cannot pin to cpu %s", why);
  }
  if (o->stress) {
    long want = o->load_threads >= 0 ? o->load_threads
                : o->cpu >= 0 ? 2 : sysconf(_SC_NPROCESSORS_ONLN);
    threads = (int)(want > 256 ? 256 : want < 1 ? 1 : want);
    for (int i = 0; i < threads; i++) // before SCHED_FIFO: a thread inherits its creator's policy
      if (pthread_create(&th[i], NULL, load_main, (void *)(intptr_t)o->cpu) != 0)
        die("%s", "cannot start a load thread");
  }
  if (o->rt) {
    struct sched_param sp = {.sched_priority = (int)o->rt};
    if (sched_setscheduler(0, SCHED_FIFO, &sp) != 0) {
      char why[128];
      snprintf(why, sizeof why, "%ld: %s", o->rt, strerror(errno));
      die("cannot get SCHED_FIFO priority %s", why);
    }
  }
  current_sched(sched, sizeof sched);

  long long t_start = now_ns(CLOCK_MONOTONIC);
  restart_clock(r); // the warm-up is paced but is not a reported phase
  n_events = 0;
  set_defaults(r);
  for (long b = 0; b < WARMUP_BLOCKS; b++) {
    fill_noise(r, b * BLOCK);
    paced_block(r, NULL, b, -1, 0.0);
    n_events = 0;
  }

  // Phase 1: steady white noise, every param at its default.
  phase_t *ph = begin_phase("", "noise", -1, r);
  n_events = 0;
  set_defaults(r);
  for (long b = 0; b < BLOCKS; b++) {
    fill_noise(r, b * BLOCK);
    paced_block(r, ph, b, -1, 0.0);
    pf.nonfinite += count_nonfinite(r);
    n_events = 0;
  }
  end_phase(ph);

  // Phase 2: one param at a time min -> max -> min, so the worst block is
  // charged to the knob that was moving when it happened.
  for (uint32_t p = 0; p < r->n_params; p++) {
    ph = begin_phase("sweep:", r->params[p].name, (int)p, r);
    n_events = 0;
    set_defaults(r);
    for (long b = 0; b < SWEEP_BLOCKS; b++) {
      double t = (double)b / (SWEEP_BLOCKS - 1), pos = t < 0.5 ? 2.0 * t : 2.0 - 2.0 * t;
      double v = r->params[p].min_value + pos * (r->params[p].max_value - r->params[p].min_value);
      n_events = 0;
      if (b == 0) { // every param starts at its default; the swept one at its minimum
        set_defaults(r);
        param_event(&events[p], &r->params[p], v);
      } else {
        param_event(&events[n_events++], &r->params[p], v);
      }
      fill_noise(r, b * BLOCK);
      paced_block(r, ph, b, (int)p, v);
      pf.nonfinite += count_nonfinite(r);
    }
    end_phase(ph);
  }

  // Phase 3: a NaN/+Inf/-Inf burst, then clean noise. The plugin may emit
  // garbage while it is fed garbage; it must be finite again within the limit.
  ph = begin_phase("", "nan_recovery", -1, r);
  n_events = 0;
  set_defaults(r);
  long last_bad = -1;
  for (long b = 0; b < BURST_BLOCKS + RECOVER_BLOCKS; b++) {
    if (b < BURST_BLOCKS) {
      float v = b % 3 == 0 ? NAN : b % 3 == 1 ? INFINITY : -INFINITY;
      for (int i = 0; i < BLOCK; i++)
        for (uint32_t c = 0; c < r->in_ch; c++) r->in[c][i] = v;
    } else {
      fill_noise(r, (b - BURST_BLOCKS) * BLOCK);
    }
    paced_block(r, ph, b, -1, 0.0);
    n_events = 0;
    if (b >= BURST_BLOCKS && count_nonfinite(r) > 0) last_bad = b - BURST_BLOCKS;
  }
  end_phase(ph);
  long rec_blocks = last_bad < 0 ? 0 : last_bad == RECOVER_BLOCKS - 1 ? -1 : last_bad + 1;
  long long wall_ms = (now_ns(CLOCK_MONOTONIC) - t_start) / 1000000LL;

  atomic_store(&load_stop, 1);
  for (int i = 0; i < threads; i++) pthread_join(th[i], NULL);

  char fails[3][320];
  int n_fails = 0;
  const worst_t *w = &pf.worst;
  if (pf.misses && !o->no_gate)
    snprintf(fails[n_fails++], sizeof fails[0],
             "deadline: %ld blocks finished later than %ld%% of the %lld ns period; worst %lld ns in %s block %ld",
             pf.misses, o->budget_pct, PERIOD_NS, w->total, pf.phases[w->phase].name, w->block);
  if (pf.nonfinite)
    snprintf(fails[n_fails++], sizeof fails[0],
             "nonfinite: %ld non-finite output samples on finite input", pf.nonfinite);
  long allowed = o->recover_ms * RATE / (1000L * BLOCK);
  if (rec_blocks < 0)
    snprintf(fails[n_fails++], sizeof fails[0],
             "nan_recovery: output still non-finite %d ms after the NaN/Inf burst",
             (int)(RECOVER_BLOCKS * BLOCK * 1000L / RATE));
  else if (rec_blocks > allowed)
    snprintf(fails[n_fails++], sizeof fails[0],
             "nan_recovery: output took %.0f ms to become finite, limit %ld ms",
             (double)rec_blocks * BLOCK * 1000.0 / RATE, o->recover_ms);

  snprintf(file, sizeof file, "%s/profile.txt", dir);
  FILE *f = fopen(file, "w");
  if (!f) die("cannot write %s", file);
  report(f, o, id, sched, threads, wall_ms, rec_blocks, (const char (*)[320])fails, n_fails);
  if (fclose(f) != 0) die("cannot write %s", file);
  report(stdout, o, id, sched, threads, wall_ms, rec_blocks, (const char (*)[320])fails, n_fails);
  return n_fails ? 2 : 0;
}

// Option values: a whole decimal number or a usage error naming the option.
static long opt_num(const char *opt, const char *val, long min, long max) {
  char *end;
  errno = 0;
  long v = strtol(val, &end, 10);
  if (errno || *val == '\0' || *end != '\0' || v < min || v > max) {
    char msg[96];
    snprintf(msg, sizeof msg, "%s must be a whole number from %ld to %ld", opt, min, max);
    die("%s", msg);
  }
  return v;
}

static int parse_args(int argc, char **argv, opts_t *o) { // -> index of <src>
  const char *profile_only = NULL, *threads_opt = NULL;
  *o = (opts_t){0, 0, 0, 0, -1, 100, 500, -1, 0, 0, 0, {NULL}};
  int i = 1;
  for (; i < argc && strncmp(argv[i], "--", 2) == 0; i++) {
    const char *a = argv[i];
    if (strcmp(a, "--profile") == 0) { o->profile = 1; continue; }
    if (strcmp(a, "--voice") == 0) { o->voice = 1; continue; }
    if (strcmp(a, "--param-corners") == 0) { o->corners = 1; continue; }
    if (strcmp(a, "--set") == 0) {
      if (++i >= argc) die("%s", "--set needs a value");
      if (o->n_sets >= MAX_PARAMS) die("%s", "too many --set options");
      if (!strchr(argv[i], '=')) die("--set wants name=value, got %s", argv[i]);
      o->sets[o->n_sets++] = argv[i];
      continue;
    }
    if (strcmp(a, "--no-deadline-gate") == 0) {
      o->no_gate = 1;
      profile_only = profile_only ? profile_only : a;
      continue;
    }
    int takes = strcmp(a, "--load") == 0 || strcmp(a, "--load-threads") == 0 ||
                strcmp(a, "--budget-pct") == 0 || strcmp(a, "--recover-ms") == 0 ||
                strcmp(a, "--cpu") == 0 || strcmp(a, "--rt") == 0;
    if (!takes) die("unknown option %s", a);
    if (++i >= argc) die("%s needs a value", a);
    profile_only = profile_only ? profile_only : a;
    if (strcmp(a, "--load") == 0) {
      if (strcmp(argv[i], "stress") != 0) die("unknown --load kind %s (want stress)", argv[i]);
      o->stress = 1;
    } else if (strcmp(a, "--load-threads") == 0) {
      o->load_threads = opt_num(a, argv[i], 1, 256);
      threads_opt = a;
    } else if (strcmp(a, "--budget-pct") == 0) {
      o->budget_pct = opt_num(a, argv[i], 1, 100000);
    } else if (strcmp(a, "--recover-ms") == 0) {
      o->recover_ms = opt_num(a, argv[i], 1, 60000);
    } else if (strcmp(a, "--cpu") == 0) {
      o->cpu = opt_num(a, argv[i], 0, 1023);
    } else {
      o->rt = opt_num(a, argv[i], 1, 99);
    }
  }
  if (profile_only && !o->profile) die("%s needs --profile", profile_only);
  if (o->voice && o->profile)
    die("%s", "--voice renders WAVs; it cannot be combined with --profile");
  if (threads_opt && !o->stress) die("%s needs --load stress", threads_opt);
  return i;
}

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

int main(int argc, char **argv) {
  opts_t opt;
  int first = parse_args(argc, argv, &opt);
  if (argc - first != 2)
    die("%s", "usage: omarchy-studio-clap-render [--param-corners] "
              "[--profile [--load stress] [--load-threads N] "
              "[--cpu N] [--rt PRIO] [--budget-pct N] [--no-deadline-gate] [--recover-ms MS]] "
              "[--set name=value]... [--voice] <src|plugin.clap> <render-dir>");
  char *path = clap_path(argv[first]);
  const char *dir = argv[first + 1];
  make_noise();

  void *lib = dlopen(path, RTLD_NOW | RTLD_LOCAL);
  if (!lib) die("cannot load %s", dlerror());
  const clap_plugin_entry_t *entry = dlsym(lib, "clap_entry");
  if (!entry) die("%s exports no clap_entry — not a CLAP plugin", path);
  if (!clap_version_is_compatible(entry->clap_version))
    die("%s targets an incompatible CLAP version", path);
  if (!entry->init(path)) die("clap_entry.init failed for %s", path);
  const clap_plugin_factory_t *factory = entry->get_factory(CLAP_PLUGIN_FACTORY_ID);
  if (!factory || factory->get_plugin_count(factory) < 1) die("%s has no plugins", path);
  // shortcut: renders the factory's first plugin; faust2clap and cmaj emit one per file.
  const clap_plugin_descriptor_t *desc = factory->get_plugin_descriptor(factory, 0);
  const clap_plugin_t *plug = factory->create_plugin(factory, &host, desc->id);
  if (!plug || !plug->init(plug)) die("cannot create plugin %s", desc->id);

  uint32_t in_ch = 2, out_ch = 2;
  const clap_plugin_audio_ports_t *ports = plug->get_extension(plug, CLAP_EXT_AUDIO_PORTS);
  if (ports) {
    clap_audio_port_info_t info;
    if (ports->count(plug, true) < 1 || !ports->get(plug, 0, true, &info))
      die("%s has no audio input — the gate renders effects", desc->id);
    in_ch = info.channel_count;
    if (ports->count(plug, false) < 1 || !ports->get(plug, 0, false, &info))
      die("%s has no audio output", desc->id);
    out_ch = info.channel_count;
  }
  if (in_ch < 1 || in_ch > MAX_CH || out_ch < 1 || out_ch > MAX_CH)
    die("%s: unsupported main-port channel count", desc->id);

  // Sweep every automatable, continuous, writable param min -> max -> min.
  clap_param_info_t params[MAX_PARAMS];
  uint32_t n_params = 0;
  const clap_plugin_params_t *pext = plug->get_extension(plug, CLAP_EXT_PARAMS);
  if (pext) {
    uint32_t count = pext->count(plug);
    for (uint32_t i = 0; i < count && n_params < MAX_PARAMS; i++) {
      clap_param_info_t p;
      if (!pext->get_info(plug, i, &p)) continue;
      if (!(p.flags & CLAP_PARAM_IS_AUTOMATABLE) ||
          (p.flags & CLAP_PARAM_IS_READONLY))
        continue;
      // The corner sweep keeps stepped params: a discrete knob has real
      // corners (its ends), and the checkered drive exercises every one.
      if (!opt.corners && (p.flags & CLAP_PARAM_IS_STEPPED))
        continue;
      params[n_params++] = p;
    }
  }

  // --set name=value: applied at block 0 of every render except the sweep,
  // which drives every param itself. Values must land inside the param range,
  // so a corner sweep can never ask a plugin for a value it does not accept.
  int set_idx[MAX_PARAMS];
  double set_val[MAX_PARAMS];
  for (int i = 0; i < opt.n_sets; i++) {
    const char *eq = strchr(opt.sets[i], '=');
    size_t n = (size_t)(eq - opt.sets[i]);
    char name[128];
    if (n >= sizeof name) die("--set name too long: %s", opt.sets[i]);
    memcpy(name, opt.sets[i], n);
    name[n] = '\0';
    char *end;
    double v = strtod(eq + 1, &end);
    if (end == eq + 1 || *end != '\0') die("--set value is not a number: %s", opt.sets[i]);
    int found = -1;
    for (uint32_t p = 0; p < n_params; p++)
      if (strcasecmp(params[p].name, name) == 0) { found = (int)p; break; }
    if (found < 0) die("--set names no automatable param: %s", name);
    if (v < params[found].min_value || v > params[found].max_value) {
      char msg[192];
      snprintf(msg, sizeof msg, "--set %s=%g is outside %g..%g", name, v,
               params[found].min_value, params[found].max_value);
      die("%s", msg);
    }
    set_idx[i] = found;
    set_val[i] = v;
  }
  int choke_idx = -1;
  for (uint32_t p = 0; p < n_params; p++)
    if (strcasecmp(params[p].name, "choke") == 0) { choke_idx = (int)p; break; }
  // Audio-triggered drum voices (feature "drum", no note ports, automatable
  // choke param, e.g. drum1983) trigger on audio input rather than CLAP note
  // events, so enable the voice probes automatically outside --profile.
  if (!opt.voice && !opt.profile && choke_idx >= 0 &&
      !plug->get_extension(plug, CLAP_EXT_NOTE_PORTS) && desc->features) {
    for (const char *const *f = desc->features; *f; f++) {
      if (strcmp(*f, CLAP_PLUGIN_FEATURE_DRUM) == 0) {
        opt.voice = 1;
        break;
      }
    }
  }
  if (opt.voice && choke_idx < 0)
    die("%s", "--voice needs an automatable param named choke");

  if (!plug->activate(plug, RATE, BLOCK, BLOCK)) die("cannot activate %s", desc->id);
  if (!plug->start_processing(plug)) die("cannot start processing %s", desc->id);

  float *in[MAX_CH], *out[MAX_CH], *out_buf[MAX_CH];
  for (uint32_t c = 0; c < MAX_CH; c++) {
    in[c] = calloc(BLOCK, sizeof(float));
    out_buf[c] = calloc(BLOCK, sizeof(float));
    out[c] = calloc(FRAMES, sizeof(float));
    if (!in[c] || !out_buf[c] || !out[c]) die("%s", "out of memory");
  }
  clap_audio_buffer_t ain = {in, NULL, in_ch, 0, 0}, aout = {out_buf, NULL, out_ch, 0, 0};
  clap_process_t proc = {0};
  proc.frames_count = BLOCK;
  proc.audio_inputs = &ain; proc.audio_inputs_count = 1;
  proc.audio_outputs = &aout; proc.audio_outputs_count = 1;
  proc.in_events = &in_events; proc.out_events = &out_events;

  int rc = 0;
  if (opt.profile) {
    rig_t rig = {plug, params, n_params, in_ch, out_ch, in, out_buf, &proc};
    printf("omarchy-studio-clap-render: profile %s (%s) -> %s\n", desc->id, path, dir);
    rc = run_profile(&rig, &opt, dir, desc->id);
    goto done;
  }

  char file[4096];
  snprintf(file, sizeof file, "%s/timing.txt", dir);
  FILE *timing = fopen(file, "w");
  if (!timing) die("cannot write %s", file);

  for (int r = 0; r < N_RENDERS; r++) {
    plug->reset(plug); // no state carries from one render into the next
    for (long b = 0; b < BLOCKS; b++) {
      for (int i = 0; i < BLOCK; i++) {
        float s = stimulus(r, b * BLOCK + i);
        for (uint32_t c = 0; c < in_ch; c++) in[c][i] = s;
      }
      n_events = 0;
      n_notes = 0;
      if (r == SWEEP) {
        double t = (double)b / (BLOCKS - 1), pos = t < 0.5 ? 2.0 * t : 2.0 - 2.0 * t;
        for (uint32_t p = 0; p < n_params; p++) {
          // --param-corners: every param pinned at an extreme, flipped per
          // param on staggered 64-block (~85 ms) phases — a checkered walk
          // over the corner hypercube instead of the ramped min -> max -> min.
          // The hold matters: a short flip is averaged out by a plugin's own
          // param smoothing, so thresholds between the corners would never
          // be crossed.
          double v = opt.corners
            ? (((b / 64 + (long)p) & 1) ? params[p].max_value : params[p].min_value)
            : params[p].min_value + pos * (params[p].max_value - params[p].min_value);
          param_event(&events[n_events++], &params[p], v);
        }
      } else if (b == 0) {
        // Every non-sweep render starts at param defaults (overridden by any
        // --set flags): reset() clears audio state only, so without this the
        // sweep render would park every knob at its minimum for later renders.
        for (uint32_t p = 0; p < n_params; p++) {
          double v = params[p].default_value;
          for (int i = 0; i < opt.n_sets; i++)
            if (set_idx[i] == (int)p) v = set_val[i];
          param_event(&events[n_events++], &params[p], v);
        }
      }
      // Choke exercise: hit at 0.1 s, NOTE_CHOKE at 0.2 s, a new hit at
      // 0.3 s, a retrigger at 0.4 s (single-voice steal), a final choke at
      // 0.6 s. dspgate's 2nd-difference check reads the choke.wav slope
      // breaks this leaves behind.
      if (r == CHOKE) {
        switch (b) {
        case 75:  note_event(&notes[n_notes++], CLAP_EVENT_NOTE_ON, 60, 1.0); break;
        case 150: note_event(&notes[n_notes++], CLAP_EVENT_NOTE_CHOKE, 60, 0.0); break;
        case 225: note_event(&notes[n_notes++], CLAP_EVENT_NOTE_ON, 64, 0.9); break;
        case 300: note_event(&notes[n_notes++], CLAP_EVENT_NOTE_ON, 64, 0.95); break;
        case 450: note_event(&notes[n_notes++], CLAP_EVENT_NOTE_CHOKE, 64, 0.0); break;
        }
      }
      proc.steady_time = b * BLOCK;
      struct timespec t0, t1;
      clock_gettime(CLOCK_MONOTONIC, &t0);
      clap_process_status st = plug->process(plug, &proc);
      clock_gettime(CLOCK_MONOTONIC, &t1);
      if (st == CLAP_PROCESS_ERROR) die("process() returned CLAP_PROCESS_ERROR on %s", names[r]);
      fprintf(timing, "%lld\n",
              (long long)(t1.tv_sec - t0.tv_sec) * 1000000000LL + (t1.tv_nsec - t0.tv_nsec));
      for (uint32_t c = 0; c < out_ch; c++)
        memcpy(out[c] + b * BLOCK, out_buf[c], BLOCK * sizeof(float));
    }
    snprintf(file, sizeof file, "%s/%s.wav", dir, names[r]);
    write_wav(file, out, out_ch > 2 ? 2 : out_ch); // dspgate reads mono or stereo
  }
  if (opt.voice) {
    /* voice.txt records the parameter values the voice probes rendered with,
       so the gate can locate the sample & hold clock without guessing. */
    snprintf(file, sizeof file, "%s/voice.txt", dir);
    FILE *vf = fopen(file, "w");
    if (!vf) die("cannot write %s", file);
    fprintf(vf, "# clap-render --voice: parameter values the voice probes rendered with\n");
    for (uint32_t p = 0; p < n_params; p++) {
      double v = params[p].default_value;
      for (int i = 0; i < opt.n_sets; i++)
        if (set_idx[i] == (int)p) v = set_val[i];
      fprintf(vf, "%s=%.6f\n", params[p].name, v);
    }
    fclose(vf);
    for (int v = 0; v < N_VOICE; v++) {
      plug->reset(plug);
      for (long b = 0; b < BLOCKS; b++) {
        for (int i = 0; i < BLOCK; i++) {
          float s = voice_stimulus(v, b * BLOCK + i);
          for (uint32_t c = 0; c < in_ch; c++) in[c][i] = s;
        }
        n_events = 0;
        n_notes = 0;
        if (b == 0) {
          for (uint32_t p = 0; p < n_params; p++) {
            double v = params[p].default_value;
            for (int i = 0; i < opt.n_sets; i++)
              if (set_idx[i] == (int)p) v = set_val[i];
            param_event(&events[n_events++], &params[p], v);
          }
        }
        if (v == V_CHOKE && b == CHOKE_BLOCK)
          param_event(&events[n_events++], &params[choke_idx], params[choke_idx].max_value);
        proc.steady_time = b * BLOCK;
        struct timespec t0, t1;
        clock_gettime(CLOCK_MONOTONIC, &t0);
        clap_process_status st = plug->process(plug, &proc);
        clock_gettime(CLOCK_MONOTONIC, &t1);
        if (st == CLAP_PROCESS_ERROR)
          die("process() returned CLAP_PROCESS_ERROR on %s", voice_names[v]);
        fprintf(timing, "%lld\n",
                (long long)(t1.tv_sec - t0.tv_sec) * 1000000000LL + (t1.tv_nsec - t0.tv_nsec));
        for (uint32_t c = 0; c < out_ch; c++)
          memcpy(out[c] + b * BLOCK, out_buf[c], BLOCK * sizeof(float));
      }
      snprintf(file, sizeof file, "%s/%s.wav", dir, voice_names[v]);
      write_wav(file, out, out_ch > 2 ? 2 : out_ch);
    }
  }
  if (fclose(timing) != 0) die("cannot write %s/timing.txt", dir);
  // Report before teardown: desc lives in the plugin's mapping, gone after dlclose.
  printf("omarchy-studio-clap-render: %s (%s) -> %s\n", desc->id, path, dir);

done:
  plug->stop_processing(plug);
  plug->deactivate(plug);
  plug->destroy(plug);
  entry->deinit();
  dlclose(lib);
  for (uint32_t c = 0; c < MAX_CH; c++) {
    free(in[c]);
    free(out_buf[c]);
    free(out[c]);
  }
  free(path);
  return rc;
}
