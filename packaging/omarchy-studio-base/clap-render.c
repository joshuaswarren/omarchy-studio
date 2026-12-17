// omarchy-studio-clap-render <src|plugin.clap> <render-dir> — the B3.2
// bench renderer `omarchy-studio synth render` calls as SYNTH_RENDER.
//
// Loads the compiled .clap itself (the build `synth install` later checks by
// sha256), so the gate measures the binary that ships, whatever toolchain
// produced it (faust2clap, cmaj). Renders five stimuli at 48 kHz in 64-frame
// blocks through the factory's first plugin and writes the dspgate contract:
// impulse/silence/noise/stress6db/sweep.wav (32-bit float) plus timing.txt,
// one process() duration in ns per block across all five renders, so a
// denormal slowdown in a decaying tail counts against the CPU budget.
// FTZ/DAZ stay off: denormal outputs must reach the gate, not be flushed.

#include <clap/clap.h>
#include <dlfcn.h>
#include <errno.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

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

// ---- input events: at most one param value per swept param per block ------
static clap_event_param_value_t events[MAX_PARAMS];
static uint32_t n_events;
static uint32_t in_size(const clap_input_events_t *l) { (void)l; return n_events; }
static const clap_event_header_t *in_get(const clap_input_events_t *l, uint32_t i) {
  (void)l;
  return i < n_events ? &events[i].header : NULL;
}
static const clap_input_events_t in_events = {NULL, in_size, in_get};
static bool out_push(const clap_output_events_t *l, const clap_event_header_t *e) {
  (void)l; (void)e;
  return true; // the renderer ignores plugin output events
}
static const clap_output_events_t out_events = {NULL, out_push};

// ---- stimuli ----------------------------------------------------------------
enum { IMPULSE, SILENCE, NOISE, STRESS, SWEEP, N_RENDERS };
static const char *names[N_RENDERS] = {"impulse", "silence", "noise", "stress6db", "sweep"};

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
  default:      return 0.0f;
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

static char *clap_path(const char *src) { // same rule as `synth render`
  size_t n = strlen(src);
  char *p = malloc(n + 6);
  if (!p) die("%s", "out of memory");
  strcpy(p, src);
  if (n >= 5 && strcmp(src + n - 5, ".clap") == 0) return p;
  char *slash = strrchr(p, '/'), *dot = strrchr(p, '.');
  if (dot && (!slash || dot > slash)) *dot = '\0';
  strcat(p, ".clap");
  return p;
}

int main(int argc, char **argv) {
  if (argc != 3) die("%s", "usage: omarchy-studio-clap-render <src|plugin.clap> <render-dir>");
  char *path = clap_path(argv[1]);
  const char *dir = argv[2];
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
          (p.flags & (CLAP_PARAM_IS_STEPPED | CLAP_PARAM_IS_READONLY)))
        continue;
      params[n_params++] = p;
    }
  }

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
      if (r == SWEEP) {
        double t = (double)b / (BLOCKS - 1), pos = t < 0.5 ? 2.0 * t : 2.0 - 2.0 * t;
        for (uint32_t p = 0; p < n_params; p++) {
          clap_event_param_value_t *e = &events[n_events++];
          memset(e, 0, sizeof *e);
          e->header.size = sizeof *e;
          e->header.space_id = CLAP_CORE_EVENT_SPACE_ID;
          e->header.type = CLAP_EVENT_PARAM_VALUE;
          e->param_id = params[p].id;
          e->cookie = params[p].cookie;
          e->note_id = e->port_index = e->channel = e->key = -1;
          e->value = params[p].min_value + pos * (params[p].max_value - params[p].min_value);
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
  if (fclose(timing) != 0) die("cannot write %s/timing.txt", dir);
  // Report before teardown: desc lives in the plugin's mapping, gone after dlclose.
  printf("omarchy-studio-clap-render: %s (%s) -> %s\n", desc->id, path, dir);

  plug->stop_processing(plug);
  plug->deactivate(plug);
  plug->destroy(plug);
  entry->deinit();
  dlclose(lib);
  return 0;
}
