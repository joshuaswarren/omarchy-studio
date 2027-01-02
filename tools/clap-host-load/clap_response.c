/* clap_response — a CLAP plugin's gain at one frequency, measured with no DAW.
 *
 *   clap_response PLUGIN.clap HZ   ->  dB, e.g. -27.95
 *
 * Instantiates the first plugin in the file at 48 kHz / 64 frames with default
 * parameters, feeds a stereo sine, skips one second and compares output RMS with
 * input RMS on the left channel over the next one. run.sh uses the number as the
 * expected wet - dry difference inside a DAW.
 *
 * cc -O2 -Wall -Wextra -Werror -o clap_response clap_response.c -ldl -lm
 */
#include <clap/clap.h>
#include <dlfcn.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>

#define N 64
#define RATE 48000

static const void *ext(const clap_host_t *h, const char *id) { (void)h; (void)id; return NULL; }
static void nop(const clap_host_t *h) { (void)h; }
static uint32_t no_events(const clap_input_events_t *l) { (void)l; return 0; }
static const clap_event_header_t *no_event(const clap_input_events_t *l, uint32_t i)
{ (void)l; (void)i; return NULL; }
static bool drop(const clap_output_events_t *l, const clap_event_header_t *e)
{ (void)l; (void)e; return true; }

int main(int argc, char **argv)
{
	const clap_host_t host = {CLAP_VERSION_INIT, NULL, "clap_response", "omarchy-studio", "", "1",
				  ext, nop, nop, nop};
	const clap_input_events_t in_ev = {NULL, no_events, no_event};
	const clap_output_events_t out_ev = {NULL, drop};
	static float in[2][N], out[2][N];
	float *ip[2] = {in[0], in[1]}, *op[2] = {out[0], out[1]};
	clap_audio_buffer_t ib = {ip, NULL, 2, 0, 0}, ob = {op, NULL, 2, 0, 0};
	double si = 0, so = 0;
	void *dl;

	if (argc != 3 || !(dl = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL))) {
		fprintf(stderr, "usage: clap_response PLUGIN.clap HZ (%s)\n", argc == 3 ? dlerror() : "arguments");
		return 2;
	}
	const clap_plugin_entry_t *entry = dlsym(dl, "clap_entry");
	if (!entry || !entry->init(argv[1]))
		return 1;
	const clap_plugin_factory_t *f = entry->get_factory(CLAP_PLUGIN_FACTORY_ID);
	const clap_plugin_descriptor_t *d = f ? f->get_plugin_descriptor(f, 0) : NULL;
	const clap_plugin_t *p = d ? f->create_plugin(f, &host, d->id) : NULL;
	if (!p || !p->init(p) || !p->activate(p, RATE, N, N) || !p->start_processing(p))
		return 1;
	for (long pos = 0; pos < 2 * RATE; pos += N) {
		clap_process_t pr = {.steady_time = pos, .frames_count = N, .audio_inputs = &ib,
				     .audio_outputs = &ob, .audio_inputs_count = 1,
				     .audio_outputs_count = 1, .in_events = &in_ev, .out_events = &out_ev};
		for (int k = 0; k < N; k++)
			in[0][k] = in[1][k] = (float)(0.25 * sin(2 * M_PI * atof(argv[2]) * (double)(pos + k) / RATE));
		if (p->process(p, &pr) == CLAP_PROCESS_ERROR)
			return 1;
		for (int k = 0; k < N && pos >= RATE; k++) {
			si += (double)in[0][k] * in[0][k];
			so += (double)out[0][k] * out[0][k];
		}
	}
	p->stop_processing(p);
	p->deactivate(p);
	p->destroy(p);
	entry->deinit();
	if (so <= 0)
		return 1;
	printf("%.2f\n", 10 * log10(so / si));
	return 0;
}
