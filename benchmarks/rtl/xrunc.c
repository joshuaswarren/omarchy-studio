#include <jack/jack.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

static atomic_int xruns;

static int on_xrun(void *arg) {
  (void)arg;
  xruns++;
  return 0;
}

int main(int argc, char **argv) {
  int secs = argc > 1 ? atoi(argv[1]) : 60;
  jack_client_t *c = jack_client_open("xrunc", JackNoStartServer, NULL);
  if (!c) {
    fprintf(stderr, "no jack server\n");
    return 1;
  }
  jack_set_xrun_callback(c, on_xrun, NULL);
  if (jack_activate(c)) {
    fprintf(stderr, "jack_activate failed\n");
    return 1;
  }
  printf("bufsize=%u rate=%u\n", jack_get_buffer_size(c), jack_get_sample_rate(c));
  fflush(stdout);
  sleep(secs);
  printf("xruns=%d in %d s\n", atomic_load(&xruns), secs);
  jack_client_close(c);
  return 0;
}
