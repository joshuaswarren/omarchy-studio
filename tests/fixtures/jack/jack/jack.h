/* Minimal stand-in for <jack/jack.h>: only the calls benchmarks/rtl/xrunc.c makes.
   Used with fakejack.c so xrunc.c can be built and run without JACK installed. */
#ifndef FAKE_JACK_H
#define FAKE_JACK_H

#include <stdint.h>

typedef struct jack_client jack_client_t;
typedef struct jack_port jack_port_t;
typedef uint32_t jack_nframes_t;
typedef int jack_status_t;

typedef enum { JackNullOption = 0, JackNoStartServer = 1 } jack_options_t;
enum JackPortFlags { JackPortIsInput = 1, JackPortIsOutput = 2 };

#define JACK_DEFAULT_AUDIO_TYPE "32 bit float mono audio"

typedef int (*JackProcessCallback)(jack_nframes_t nframes, void *arg);
typedef int (*JackXRunCallback)(void *arg);

jack_client_t *jack_client_open(const char *client_name, jack_options_t options, jack_status_t *status, ...);
int jack_client_close(jack_client_t *client);
jack_nframes_t jack_get_sample_rate(jack_client_t *client);
jack_nframes_t jack_get_buffer_size(jack_client_t *client);
int jack_set_xrun_callback(jack_client_t *client, JackXRunCallback cb, void *arg);
int jack_set_process_callback(jack_client_t *client, JackProcessCallback cb, void *arg);
jack_port_t *jack_port_register(jack_client_t *client, const char *name, const char *type,
                                unsigned long flags, unsigned long buffer_size);
void *jack_port_get_buffer(jack_port_t *port, jack_nframes_t nframes);
int jack_activate(jack_client_t *client);
int jack_deactivate(jack_client_t *client);
int jack_connect(jack_client_t *client, const char *source, const char *destination);

#endif
