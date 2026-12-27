/* Standalone JACK client reference probe for an audio loop (the virtual PipeWire
 * loop in reaper_rtl.sh, or a physical cable on a real interface).
 *
 * Sends a burst train (16 samples of 0.5, once a second) on both output ports and
 * times the return's onset on the input ports with the same one-counter method as
 * the REAPER JSFX probe (omarchy_rtl_probe), so the two numbers differ only by what
 * REAPER adds. The input is never copied to the output, so there is no feedback loop.
 *
 * Usage: vloop [seconds] [interval_s]   (default 8 s, 1 s; 0 < seconds <= 86400, 0 < interval <= 60)
 * Output: one "t=..." line a second, then one RESULT line.
 * Build: cc -O2 -o vloop vloop.c -ljack   (run under pw-jack for the PipeWire shim)
 */
#include <jack/jack.h>
#include <math.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

static jack_port_t *out_l, *out_r, *in_l, *in_r;
static jack_nframes_t srate, interval;
static atomic_int xruns;
static const float AMP = 0.5f;
static const long long WIDTH = 16; /* samples per burst, the same signal as the JSFX probe */

/* All state lives in the process callback: one counter, no other clock. */
static struct {
  long long n;        /* samples processed since start */
  long long last_tx;  /* sample position of the burst being timed */
  int pending;        /* a burst is out and has had no reading yet */
  long long last, min, max;
  long long hits, miss;
  float inpeak;       /* highest input sample since start, for bisecting a silent loop */
} st = { 0, 0, 0, 0, 65536, 0, 0, 0, 0.0f };

static int on_xrun(void *arg) { (void)arg; xruns++; return 0; }

static int on_process(jack_nframes_t nframes, void *arg) {
  (void)arg;
  float *ol = (float *)jack_port_get_buffer(out_l, nframes);
  float *or = (float *)jack_port_get_buffer(out_r, nframes);
  const float *il = (const float *)jack_port_get_buffer(in_l, nframes);
  const float *ir = (const float *)jack_port_get_buffer(in_r, nframes);
  for (jack_nframes_t i = 0; i < nframes; i++) {
    long long pos = st.n++;
    float peak = fmaxf(fabsf(il[i]), fabsf(ir[i]));
    if (peak > st.inpeak) st.inpeak = peak;
    /* Same rule as omarchy_rtl_probe: a return under 16 samples after its burst is
     * a straggler, so the burst ends with no reading and nothing later in it counts. */
    if (st.pending && peak > AMP * 0.5f) {
      if (pos - st.last_tx >= 16) {
        long long rtl = pos - st.last_tx;
        st.last = rtl;
        if (rtl < st.min) st.min = rtl;
        if (rtl > st.max) st.max = rtl;
        st.hits++;
      } else {
        st.miss++;
      }
      st.pending = 0;
    }
    if (st.pending && pos - st.last_tx >= (long long)interval) {
      st.miss++;
      st.pending = 0;
    }
    long long phase = pos % (long long)interval;
    float out = phase < WIDTH ? AMP : 0.0f;
    if (phase == 0) {
      st.last_tx = pos;
      st.pending = 1;
    }
    ol[i] = out;
    or[i] = out;
  }
  return 0;
}

static double now_s(void) {
  struct timespec ts;
  clock_gettime(CLOCK_MONOTONIC, &ts);
  return ts.tv_sec + ts.tv_nsec / 1e9;
}

/* Whole-string decimal number in (0, limit]; anything else is rejected. */
static int parse_positive(const char *s, double limit, double *out) {
  char *end;
  double v = strtod(s, &end);
  if (end == s || *end != '\0' || !(v > 0.0) || !(v <= limit)) return 0;
  *out = v;
  return 1;
}

int main(int argc, char **argv) {
  double secs = 8.0, interval_s = 1.0;
  if (argc > 3 || (argc > 1 && !parse_positive(argv[1], 86400.0, &secs)) ||
      (argc > 2 && !parse_positive(argv[2], 60.0, &interval_s))) {
    fprintf(stderr, "usage: %s [seconds 0 < s <= 86400] [interval_s 0 < s <= 60]\n", argv[0]);
    return 2;
  }
  jack_client_t *client = jack_client_open("vloop", JackNullOption, NULL);
  if (!client) { fprintf(stderr, "vloop: jack_client_open failed\n"); return 1; }
  srate = jack_get_sample_rate(client);
  interval = (jack_nframes_t)llround(interval_s * srate);
  if (interval < 1) interval = 1;
  out_l = jack_port_register(client, "out1", JACK_DEFAULT_AUDIO_TYPE, JackPortIsOutput, 0);
  out_r = jack_port_register(client, "out2", JACK_DEFAULT_AUDIO_TYPE, JackPortIsOutput, 0);
  in_l = jack_port_register(client, "in1", JACK_DEFAULT_AUDIO_TYPE, JackPortIsInput, 0);
  in_r = jack_port_register(client, "in2", JACK_DEFAULT_AUDIO_TYPE, JackPortIsInput, 0);
  if (!out_l || !out_r || !in_l || !in_r) { fprintf(stderr, "vloop: port registration failed\n"); return 1; }
  jack_set_process_callback(client, on_process, NULL);
  jack_set_xrun_callback(client, on_xrun, NULL);
  if (jack_activate(client)) { fprintf(stderr, "vloop: jack_activate failed\n"); return 1; }

  /* The harness wires the loop after this line appears. */
  printf("READY srate=%u bufsize=%u\n", srate, jack_get_buffer_size(client));
  fflush(stdout);
  double t0 = now_s(), next = t0;
  while (now_s() - t0 < secs) {
    if (now_s() >= next) {
      printf("t=%.1f last=%lld min=%lld max=%lld hits=%lld miss=%lld xruns=%d bufsize=%u inpeak=%.3f\n",
             now_s() - t0, st.last, st.min, st.max, st.hits, st.miss, xruns,
             jack_get_buffer_size(client), st.inpeak);
      fflush(stdout);
      next += 1.0;
    }
    usleep(20000);
  }
  printf("RESULT srate=%u bufsize=%u last=%lld min=%lld max=%lld hits=%lld miss=%lld xruns=%d inpeak=%.3f\n",
         srate, jack_get_buffer_size(client), st.last, st.min, st.max, st.hits, st.miss, xruns,
         st.inpeak);
  fflush(stdout);
  jack_deactivate(client);
  jack_client_close(client);
  return 0;
}
