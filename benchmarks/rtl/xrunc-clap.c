/*
 * xrunc-clap.c — CLAP plugin RT xrun harness for Track C bundling.
 *
 * Loads a CLAP .so, instantiates its first plugin, and drives it from a
 * JACK process callback at the server's quantum (force it to 64/48000 with
 * `pw-metadata -n settings 0 clock.force-quantum 64 clock.force-rate 48000`
 * first). Counts xruns with jack_set_xrun_callback; the plugin's process()
 * runs on the audio thread exactly like a real session, on real JACK buffers.
 *
 * Modelled on benchmarks/rtl/xrunc.c. The plugin sees a quiet 440 Hz sine
 * into its input ports and writes into its output ports; parameters stay at
 * defaults, no GUI, no events. Plugins that are silent without MIDI still
 * count as exercised (process() is called every cycle).
 *
 * Usage: xrunc-clap <plugin.so> [seconds]
 * Prints: plugin=<name> bufsize=<n> rate=<n> sink=<port|none>
 *         channels=<in>/<out> out_peak=<left>/<right> nonfinite=<samples>
 *         oversize=<blocks> dropped=<blocks> overruns=<blocks>
 *         xruns=<n> in <secs> s, blocks=<n>, max_process_us=<us>
 * Exit: 0 iff it activated, ran the full duration, and saw 0 xruns, no
 * process() call longer than its period (an overrun), no
 * NaN/Inf output, no block larger than the plugin was activated for and no
 * block dropped for want of an output buffer.
 * out_peak is reported, not judged: an instrument is silent without notes.
 */

#include <dlfcn.h>
#include <jack/jack.h>
#include <clap/all.h>
#include <math.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

static atomic_int xruns;
static jack_port_t *out_l, *out_r, *in_l, *in_r;
static jack_nframes_t sample_rate;
static double phase;

/* Plugin state, all set on the main thread before jack_activate. */
static const clap_plugin_t *plugin;
static clap_host_t host;
static void *dl_handle;
static float **in_buf, **out_buf;
static uint32_t n_in, n_out; /* channels of the one port each way; 0: no port */
static uint32_t frames;
static atomic_int blocks_run;
static atomic_ullong max_process_ns;
/* Written by the audio thread only; main reads them after jack_client_close. */
static float out_peak[2];
static unsigned long nonfinite, oversize, dropped, overruns;
/* One block each: the sine the plugin reads, and where it renders on a cycle
   the server has no output buffer for. */
static float *sine, *scratch_l, *scratch_r;
static const char *plugin_name = "?";

static const void *host_get_extension(const clap_host_t *h, const char *id) {
  (void)h;
  fprintf(stderr, "xrunc-clap: host asked for extension %s (not provided)\n", id);
  return NULL;
}
static void host_request_restart(const clap_host_t *h) { (void)h; }
static void host_request_process(const clap_host_t *h) { (void)h; }
static void host_request_callback(const clap_host_t *h) { (void)h; }

/* Empty event lists, see the note at the process() call site. */
static uint32_t empty_in_size(const clap_input_events_t *list) {
  (void)list;
  return 0;
}
static const clap_event_header_t *empty_in_get(const clap_input_events_t *list,
                                               uint32_t index) {
  (void)list;
  (void)index;
  return NULL;
}
static clap_input_events_t in_events = { NULL, empty_in_size, empty_in_get };
static bool empty_out_try_push(const clap_output_events_t *list,
                               const clap_event_header_t *event) {
  (void)list;
  (void)event;
  return true;
}
static clap_output_events_t out_events = { NULL, empty_out_try_push };

static int on_xrun(void *arg) {
  (void)arg;
  xruns++;
  return 0;
}

static int on_process(jack_nframes_t n, void *arg) {
  (void)arg;
  float *ol = (float *)jack_port_get_buffer(out_l, n);
  float *or_ = (float *)jack_port_get_buffer(out_r, n);
  const double step = 2.0 * M_PI * 440.0 / (double)sample_rate;
  /* The server grew its quantum past what activate() promised the plugin. */
  if (n > frames) {
    if (ol) memset(ol, 0, n * sizeof(float));
    if (or_) memset(or_, 0, n * sizeof(float));
    oversize++;
    return 0;
  }
  /* PipeWire returns NULL when a port has no free buffer. The plugin still
     runs, so its timing stays real, but the block never reaches the sink. */
  if (!ol || !or_) {
    ol = scratch_l;
    or_ = scratch_r;
    dropped++;
  }
  /* Fill the input with a quiet 440 Hz sine. */
  for (jack_nframes_t i = 0; i < n; i++) {
    sine[i] = (float)(0.005 * sin(phase));
    phase += step;
    if (phase >= 2.0 * M_PI) phase -= 2.0 * M_PI;
  }

  /* Fill the buffers. */
  if (n_in > 0) in_buf[0] = sine;
  if (n_in > 1) in_buf[1] = sine;
  if (n_out > 0) out_buf[0] = ol;
  if (n_out > 1) out_buf[1] = or_;
  clap_audio_buffer_t in_ab = { in_buf, NULL, n_in, 0, 0 };
  clap_audio_buffer_t out_ab = { out_buf, NULL, n_out, 0, 0 };
  clap_process_t proc = {
      .steady_time = 0,
      .frames_count = n,
      .transport = NULL,
      .audio_inputs = &in_ab,
      .audio_outputs = &out_ab,
      .audio_inputs_count = n_in ? 1 : 0,
      .audio_outputs_count = n_out ? 1 : 0,
      /* Empty lists, not NULL: the CLAP spec allows NULL here, but
         clack-plugin's Events::from_raw dereferences them. */
      .in_events = &in_events,
      .out_events = &out_events,
  };
  struct timespec t0, t1;
  clock_gettime(CLOCK_MONOTONIC, &t0);
  clap_process_status st = plugin->process(plugin, &proc);
  clock_gettime(CLOCK_MONOTONIC, &t1);
  uint64_t dt = (uint64_t)(t1.tv_sec - t0.tv_sec) * 1000000000ULL +
                (uint64_t)(t1.tv_nsec - t0.tv_nsec);
  uint64_t cur = atomic_load(&max_process_ns);
  while (dt > cur && !atomic_compare_exchange_weak(&max_process_ns, &cur, dt)) {}
  /* PipeWire 1.4.2 skips the cycles a slow client misses without calling that
     client's xrun callback, so a block longer than its period is counted here. */
  if (dt * sample_rate > (uint64_t)n * 1000000000ULL) overruns++;
  atomic_fetch_add(&blocks_run, 1);
  if (st == CLAP_PROCESS_ERROR) {
    fprintf(stderr, "xrunc-clap: plugin returned CLAP_PROCESS_ERROR\n");
    exit(3);
  }
  for (uint32_t c = 0; c < n_out; c++) {
    for (jack_nframes_t i = 0; i < n; i++) {
      float a = fabsf(out_buf[c][i]);
      if (!isfinite(a)) nonfinite++;
      else if (a > out_peak[c]) out_peak[c] = a;
    }
  }
  return 0;
}

int main(int argc, char **argv) {
  if (argc < 2 || argc > 3) {
    fprintf(stderr, "usage: xrunc-clap <plugin.so> [seconds]\n");
    return 2;
  }
  int secs = 30;
  if (argc == 3) {
    char *end;
    long v = strtol(argv[2], &end, 10);
    if (*end || v < 1 || v > 3600) {
      fprintf(stderr, "usage: xrunc-clap <plugin.so> [seconds]\n");
      return 2;
    }
    secs = (int)v;
  }
  dl_handle = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL);
  if (!dl_handle) {
    fprintf(stderr, "dlopen %s: %s\n", argv[1], dlerror());
    return 1;
  }
  const clap_plugin_entry_t *entry = dlsym(dl_handle, "clap_entry");
  if (!entry || !entry->init(argv[1])) {
    fprintf(stderr, "clap_entry init failed\n");
    return 1;
  }
  const clap_plugin_factory_t *factory = entry->get_factory("clap.plugin-factory");
  if (!factory || factory->get_plugin_count(factory) == 0) {
    fprintf(stderr, "no plugin factory\n");
    return 1;
  }
  const clap_plugin_descriptor_t *desc = factory->get_plugin_descriptor(factory, 0);
  if (!desc) {
    fprintf(stderr, "no plugin descriptor\n");
    return 1;
  }
  plugin_name = desc->name;

  memset(&host, 0, sizeof(host));
  host.clap_version = CLAP_VERSION;
  host.name = "xrunc-clap";
  host.vendor = "omarchy-studio";
  host.version = "1.0";
  host.get_extension = host_get_extension;
  host.request_restart = host_request_restart;
  host.request_process = host_request_process;
  host.request_callback = host_request_callback;

  plugin = factory->create_plugin(factory, &host, desc->id);
  if (!plugin || !plugin->init(plugin)) {
    fprintf(stderr, "plugin create/init failed\n");
    return 1;
  }
  /* Audio port topology via the clap.audio-ports extension — a plugin
     may be mono, stereo or multichannel. */
  const clap_plugin_audio_ports_t *ports =
      plugin->get_extension(plugin, CLAP_EXT_AUDIO_PORTS);
  if (ports) {
    uint32_t ports_in = ports->count(plugin, true), ports_out = ports->count(plugin, false);
    clap_audio_port_info_t info;
    if (ports_in > 1 || ports_out > 1) {
      fprintf(stderr, "unsupported audio topology %u in / %u out ports: the harness wires one each way\n",
              (unsigned)ports_in, (unsigned)ports_out);
      return 1;
    }
    if (ports_in && ports->get(plugin, 0, true, &info)) n_in = info.channel_count;
    if (ports_out && ports->get(plugin, 0, false, &info)) n_out = info.channel_count;
  } else {
    n_in = 1;
    n_out = 1;
  }
  /* The harness wires one stereo JACK pair: a 0-port side (an instrument
     with no inputs, a probe with no outputs) keeps an empty channel list,
     and anything past stereo has no JACK buffer to feed it. Refuse larger
     topologies up front instead of handing the plugin uninitialized
     channel pointers. */
  if (n_in > 2 || n_out > 2) {
    fprintf(stderr, "unsupported audio topology %u in / %u out: the harness wires a stereo pair\n",
            (unsigned)n_in, (unsigned)n_out);
    return 1;
  }
  in_buf = malloc((n_in ? n_in : 1) * sizeof(float *));
  out_buf = malloc((n_out ? n_out : 1) * sizeof(float *));
  if (!in_buf || !out_buf) {
    fprintf(stderr, "port buffer alloc failed\n");
    return 1;
  }

  jack_client_t *c = jack_client_open("xrunc-clap", JackNoStartServer, NULL);
  if (!c) {
    fprintf(stderr, "no jack server\n");
    return 1;
  }
  /* Activate for the rate and quantum the server really runs. */
  sample_rate = jack_get_sample_rate(c);
  frames = jack_get_buffer_size(c);
  sine = calloc(frames, sizeof(float));
  scratch_l = calloc(frames, sizeof(float));
  scratch_r = calloc(frames, sizeof(float));
  if (!sine || !scratch_l || !scratch_r) {
    fprintf(stderr, "block buffer alloc failed\n");
    return 1;
  }
  if (!plugin->activate(plugin, (double)sample_rate, 1, frames)) {
    fprintf(stderr, "plugin activate failed\n");
    return 1;
  }
  if (!plugin->start_processing(plugin)) {
    fprintf(stderr, "plugin start_processing failed\n");
    return 1;
  }
  plugin->reset(plugin);
  jack_set_xrun_callback(c, on_xrun, NULL);
  jack_set_process_callback(c, on_process, NULL);
  in_l = jack_port_register(c, "in_l", JACK_DEFAULT_AUDIO_TYPE, JackPortIsInput, 0);
  in_r = jack_port_register(c, "in_r", JACK_DEFAULT_AUDIO_TYPE, JackPortIsInput, 0);
  out_l = jack_port_register(c, "out_l", JACK_DEFAULT_AUDIO_TYPE, JackPortIsOutput, 0);
  out_r = jack_port_register(c, "out_r", JACK_DEFAULT_AUDIO_TYPE, JackPortIsOutput, 0);
  if (!in_l || !in_r || !out_l || !out_r) {
    fprintf(stderr, "port registration failed\n");
    return 1;
  }
  if (jack_activate(c)) {
    fprintf(stderr, "jack_activate failed\n");
    return 1;
  }
  /* Best effort: the MacBook is the playback endpoint here (the
     MacBook Speakers DSP Out / StarTech USB device on jwm1), so try
     the plausible endpoints in order. An unconnected client still
     counts xruns against the server clock. */
  const char *sinks[][2] = {
      {"MacBook Speakers:playback_FL", "MacBook Speakers:playback_FR"},
      {"USB Advanced Audio Device Analog Stereo:playback_FL",
       "USB Advanced Audio Device Analog Stereo:playback_FR"},
      {"system:playback_1", "system:playback_2"},
      /* the null sink of tests/test_track_b3_xruns.sh */
      {"XrunLab:playback_FL", "XrunLab:playback_FR"},
      {NULL, NULL},
  };
  const char *sink = "none";
  for (int i = 0; sinks[i][0]; i++) {
    if (jack_connect(c, "xrunc-clap:out_l", sinks[i][0]) == 0 &&
        jack_connect(c, "xrunc-clap:out_r", sinks[i][1]) == 0) {
      sink = sinks[i][0];
      break;
    }
  }
  printf("plugin=%s bufsize=%u rate=%u sink=%s\n",
         plugin_name, jack_get_buffer_size(c), jack_get_sample_rate(c), sink);
  fflush(stdout);
  sleep(secs);
  /* Stop the audio thread before the plugin it calls goes away. */
  jack_client_close(c);
  printf("channels=%u/%u out_peak=%.6f/%.6f nonfinite=%lu oversize=%lu dropped=%lu overruns=%lu\n",
         n_in, n_out, (double)out_peak[0], (double)out_peak[1], nonfinite, oversize, dropped, overruns);
  printf("xruns=%d in %d s, blocks=%d, max_process_us=%llu\n",
         atomic_load(&xruns), secs, atomic_load(&blocks_run),
         atomic_load(&max_process_ns) / 1000);
  fflush(stdout);
  plugin->stop_processing(plugin);
  plugin->deactivate(plugin);
  plugin->destroy(plugin);
  entry->deinit();
  return atomic_load(&xruns) == 0 && atomic_load(&blocks_run) > 0 && nonfinite == 0 &&
                 oversize == 0 && dropped == 0 && overruns == 0 ? 0 : 1;
}
