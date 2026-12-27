/* A scripted JACK server for testing benchmarks/rtl clients without JACK
   (xrunc.c, reaper/vloop.c).
   Env: FAKE_JACK_LOG=<file> appends one line per call.
        FAKE_JACK_DUMP=<file> receives "left right" per frame the process callback wrote
        to the first two ports.
        FAKE_JACK_OPEN_FAIL=1       jack_client_open returns NULL.
        FAKE_JACK_REG_FAIL=1|2      the first|second port registration returns NULL.
        FAKE_JACK_ACTIVATE_FAIL=1   jack_activate returns 1.
        FAKE_JACK_CONNECT_RC=<n>    jack_connect returns n (default 0).
        FAKE_JACK_RATE, FAKE_JACK_BUFSIZE   server rate (48000) and period (64).
        FAKE_JACK_CYCLES=<n>        process cycles run inside jack_activate (4).
        FAKE_JACK_XRUNS=<n>         xrun callbacks fired inside jack_activate (0).
        FAKE_JACK_LOOP_DELAY=<n>    feed each input port a copy of the output port
        registered before it, n frames late (the first two ports are outputs, the next
        two inputs). The copy comes from frames the client has already written, so a
        loop faster than one period shows up as silence, as it would on a real graph.
        A sample the client wrote less than n frames ago is not delivered yet. */
#include <jack/jack.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

struct jack_client {
  int unused;
};
struct jack_port {
  float *buf;
};

enum { MAX_FRAMES = 65536, MAX_PORTS = 4, MAX_LOOP_FRAMES = 4000000 };

static struct jack_client the_client;
static struct jack_port ports[MAX_PORTS];
static unsigned long port_flags[MAX_PORTS];
static int nports;
static JackProcessCallback process_cb;
static void *process_arg;
static JackXRunCallback xrun_cb;
static void *xrun_arg;
static float *loop_hist; /* [frame][channel]: everything written to the output ports */
static long loop_frames;
static long loop_delay = -1;

static long env_long(const char *name, long def) {
  const char *v = getenv(name);
  return v && *v ? atol(v) : def;
}

static void note(const char *fmt, ...) {
  const char *path = getenv("FAKE_JACK_LOG");
  if (!path) return;
  FILE *f = fopen(path, "a");
  if (!f) return;
  va_list ap;
  va_start(ap, fmt);
  vfprintf(f, fmt, ap);
  va_end(ap);
  fputc('\n', f);
  fclose(f);
}

jack_client_t *jack_client_open(const char *name, jack_options_t options, jack_status_t *status, ...) {
  (void)status;
  note("open %s options=%d", name, (int)options);
  if (env_long("FAKE_JACK_OPEN_FAIL", 0)) return NULL;
  return &the_client;
}

int jack_client_close(jack_client_t *c) {
  (void)c;
  note("close");
  return 0;
}

jack_nframes_t jack_get_sample_rate(jack_client_t *c) {
  (void)c;
  return (jack_nframes_t)env_long("FAKE_JACK_RATE", 48000);
}

jack_nframes_t jack_get_buffer_size(jack_client_t *c) {
  (void)c;
  return (jack_nframes_t)env_long("FAKE_JACK_BUFSIZE", 64);
}

int jack_set_xrun_callback(jack_client_t *c, JackXRunCallback cb, void *arg) {
  (void)c;
  xrun_cb = cb;
  xrun_arg = arg;
  note("set_xrun_callback");
  return 0;
}

int jack_set_process_callback(jack_client_t *c, JackProcessCallback cb, void *arg) {
  (void)c;
  process_cb = cb;
  process_arg = arg;
  note("set_process_callback");
  return 0;
}

jack_port_t *jack_port_register(jack_client_t *c, const char *name, const char *type,
                                unsigned long flags, unsigned long buffer_size) {
  (void)c;
  note("port %s type=[%s] flags=%lu buffer_size=%lu", name, type, flags, buffer_size);
  if (nports >= MAX_PORTS || env_long("FAKE_JACK_REG_FAIL", 0) == nports + 1) return NULL;
  ports[nports].buf = calloc(MAX_FRAMES, sizeof(float));
  port_flags[nports] = flags;
  return &ports[nports++];
}

void *jack_port_get_buffer(jack_port_t *p, jack_nframes_t n) {
  (void)n;
  return p->buf;
}

/* Before each cycle: input port i (flags JackPortIsInput) mirrors output port i - 2,
 * loop_delay frames late, from what the client has written so far. */
static void feed_loop(jack_nframes_t n, long cycle) {
  if (loop_delay < 0) return;
  for (int i = 0; i < nports; i++) {
    if (!(port_flags[i] & JackPortIsInput) || i < 2) continue;
    int ch = i - 2;
    for (jack_nframes_t f = 0; f < n; f++) {
      long want = cycle * (long)n + f - loop_delay;
      ports[i].buf[f] = want >= 0 && want < loop_frames ? loop_hist[want * 2 + ch] : 0.0f;
    }
  }
}

static void keep_outputs(jack_nframes_t n) {
  if (loop_delay < 0) return;
  for (jack_nframes_t f = 0; f < n && loop_frames < MAX_LOOP_FRAMES; f++) {
    loop_hist[loop_frames * 2] = nports > 0 ? ports[0].buf[f] : 0.0f;
    loop_hist[loop_frames * 2 + 1] = nports > 1 ? ports[1].buf[f] : 0.0f;
    loop_frames++;
  }
}

int jack_activate(jack_client_t *c) {
  (void)c;
  if (env_long("FAKE_JACK_ACTIVATE_FAIL", 0)) {
    note("activate failed");
    return 1;
  }
  note("activate");
  loop_delay = env_long("FAKE_JACK_LOOP_DELAY", -1);
  if (loop_delay >= 0) loop_hist = calloc((size_t)MAX_LOOP_FRAMES, 2 * sizeof(float));
  long xruns = env_long("FAKE_JACK_XRUNS", 0);
  for (long i = 0; i < xruns; i++) xrun_cb(xrun_arg);
  jack_nframes_t n = (jack_nframes_t)env_long("FAKE_JACK_BUFSIZE", 64);
  const char *dump = getenv("FAKE_JACK_DUMP");
  FILE *d = dump ? fopen(dump, "w") : NULL;
  long cycles = env_long("FAKE_JACK_CYCLES", 4);
  for (long k = 0; k < cycles; k++) {
    feed_loop(n, k);
    process_cb(n, process_arg);
    if (d)
      for (jack_nframes_t i = 0; i < n; i++) fprintf(d, "%.17g %.17g\n", ports[0].buf[i], ports[1].buf[i]);
    keep_outputs(n);
  }
  if (d) fclose(d);
  return 0;
}

int jack_deactivate(jack_client_t *c) {
  (void)c;
  note("deactivate");
  return 0;
}

int jack_connect(jack_client_t *c, const char *src, const char *dst) {
  (void)c;
  note("connect %s %s", src, dst);
  return (int)env_long("FAKE_JACK_CONNECT_RC", 0);
}
