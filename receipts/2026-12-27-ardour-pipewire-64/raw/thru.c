/* G20 control client: a minimal JACK pass-through (2 in -> 2 out, same cycle).
 * Stands in for jack_thru, which jack-example-tools 4-2 does not ship here.
 * Same hop structure as the Ardour master-bus loop: jack_delay -> thru -> jack_delay.
 * Usage: pw-jack thru [client-name] [seconds]
 */
#include <jack/jack.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static jack_port_t *in[2], *out[2];

static int process(jack_nframes_t n, void *arg) {
  (void)arg;
  for (int c = 0; c < 2; c++) {
    jack_default_audio_sample_t *i = jack_port_get_buffer(in[c], n);
    jack_default_audio_sample_t *o = jack_port_get_buffer(out[c], n);
    memcpy(o, i, n * sizeof(*o));
  }
  return 0;
}

int main(int argc, char **argv) {
  jack_client_t *c = jack_client_open(argc > 1 ? argv[1] : "thru", JackNullOption, NULL);
  if (!c) { fprintf(stderr, "thru: jack_client_open failed\n"); return 1; }
  jack_set_process_callback(c, process, NULL);
  char n[32];
  for (int ch = 0; ch < 2; ch++) {
    snprintf(n, sizeof n, "input_%d", ch + 1);
    if (!(in[ch] = jack_port_register(c, n, JACK_DEFAULT_AUDIO_TYPE, JackPortIsInput, 0))) return 1;
    snprintf(n, sizeof n, "output_%d", ch + 1);
    if (!(out[ch] = jack_port_register(c, n, JACK_DEFAULT_AUDIO_TYPE, JackPortIsOutput, 0))) return 1;
  }
  if (jack_activate(c)) { fprintf(stderr, "thru: activate failed\n"); return 1; }
  fprintf(stderr, "thru: active, buffer=%u rate=%u\n", jack_get_buffer_size(c), jack_get_sample_rate(c));
  sleep(argc > 2 ? atoi(argv[2]) : 3600);
  jack_deactivate(c);
  jack_client_close(c);
  return 0;
}
