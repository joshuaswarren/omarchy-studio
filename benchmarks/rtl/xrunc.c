#include <jack/jack.h>
#include <limits.h>
#include <math.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

static atomic_int xruns;
static jack_port_t *out_l, *out_r;
static jack_nframes_t sample_rate;
static double phase;

static int on_xrun(void *arg) {
  (void)arg;
  xruns++;
  return 0;
}

/* Real workload, not a bare sleep: the graph pulls a quiet 440 Hz sine
   through our output ports every cycle, so a stalled callback shows up
   in the xrun counter the same way a session under load would. */
static int on_process(jack_nframes_t n, void *arg) {
  (void)arg;
  float *l = (float *)jack_port_get_buffer(out_l, n);
  float *r = (float *)jack_port_get_buffer(out_r, n);
  const double step = 2.0 * M_PI * 440.0 / (double)sample_rate;
  for (jack_nframes_t i = 0; i < n; i++) {
    float s = (float)(0.005 * sin(phase)); /* ~-46 dBFS: real data, near-silent */
    phase += step;
    if (phase >= 2.0 * M_PI) phase -= 2.0 * M_PI;
    l[i] = s;
    r[i] = s;
  }
  return 0;
}

int main(int argc, char **argv) {
  /* A bad length must not become a silent "xruns=0 in 0 s" pass or, for a
     negative number, a sleep of about 136 years. */
  int secs = 60;
  if (argc > 1) {
    char *end;
    long v = strtol(argv[1], &end, 10);
    if (*end || v < 1 || v > INT_MAX) {
      fprintf(stderr, "usage: xrunc [seconds]\n");
      return 2;
    }
    secs = (int)v;
  }
  jack_client_t *c = jack_client_open("xrunc", JackNoStartServer, NULL);
  if (!c) {
    fprintf(stderr, "no jack server\n");
    return 1;
  }
  sample_rate = jack_get_sample_rate(c);
  jack_set_xrun_callback(c, on_xrun, NULL);
  jack_set_process_callback(c, on_process, NULL);
  out_l = jack_port_register(c, "out_l", JACK_DEFAULT_AUDIO_TYPE, JackPortIsOutput, 0);
  out_r = jack_port_register(c, "out_r", JACK_DEFAULT_AUDIO_TYPE, JackPortIsOutput, 0);
  if (!out_l || !out_r) {
    fprintf(stderr, "port registration failed\n");
    return 1;
  }
  if (jack_activate(c)) {
    fprintf(stderr, "jack_activate failed\n");
    return 1;
  }
  /* Best effort: no system playback ports (VM, device down) still counts. */
  jack_connect(c, "xrunc:out_l", "system:playback_1");
  jack_connect(c, "xrunc:out_r", "system:playback_2");
  printf("bufsize=%u rate=%u\n", jack_get_buffer_size(c), jack_get_sample_rate(c));
  fflush(stdout);
  sleep(secs);
  printf("xruns=%d in %d s\n", atomic_load(&xruns), secs);
  jack_client_close(c);
  return 0;
}
