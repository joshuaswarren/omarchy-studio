/* tone_probe — play a 997 Hz sine into a DAW and measure what comes back.
 *
 *   tone_probe SECONDS OUT_PORT IN_PORT
 *
 * OUT_PORT is the DAW input the tone is sent to, IN_PORT the DAW output that is
 * measured. One second is discarded for settling, then every 100 ms window over
 * SECONDS gets its level at 997 Hz (single-bin DFT) and its broadband RMS.
 * tone_rms_db is the median window. A window is dirty when it is off that median
 * or holds anything but the tone by more than 0.5 dB: a DAW that misses a cycle
 * leaves a gap here that this client's own xrun count cannot see. The result is
 * one line of JSON. Exit 1 when the ports cannot be connected or the audio
 * stopped, never a guess.
 *
 * cc -O2 -Wall -Wextra -Werror -o tone_probe tone_probe.c -ljack -lm
 */
#include <jack/jack.h>
#include <math.h>
#include <stdatomic.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#define HZ 997.0
#define AMP 0.25
#define MAXWIN 6000 /* ten minutes */
#define DIRTY_DB 0.5

static jack_port_t *out, *in;
static double rate, sum2, re, im;
static double tone[MAXWIN], total[MAXWIN], sorted[MAXWIN];
static unsigned long long pos;
static unsigned counted, win, wins, winlen;
static atomic_int done, xruns;

static double db(double x) { return x > 1e-12 ? 20.0 * log10(x) : -240.0; }

static int process(jack_nframes_t n, void *arg)
{
	float *o = jack_port_get_buffer(out, n);
	const float *i = jack_port_get_buffer(in, n);
	(void)arg;
	for (jack_nframes_t k = 0; k < n; k++, pos++) {
		double ph = 2.0 * M_PI * fmod(HZ * (double)pos / rate, 1.0);
		o[k] = (float)(AMP * sin(ph));
		if (pos < (unsigned long long)rate || win >= wins)
			continue;
		sum2 += (double)i[k] * i[k];
		re += i[k] * cos(ph);
		im += i[k] * sin(ph);
		if (++counted == winlen) {
			tone[win] = db(sqrt(2) * hypot(re, im) / winlen);
			total[win++] = db(sqrt(sum2 / winlen));
			sum2 = re = im = 0;
			counted = 0;
		}
	}
	if (win >= wins)
		atomic_store(&done, 1);
	return 0;
}

static int xrun(void *arg)
{
	(void)arg;
	atomic_fetch_add(&xruns, 1);
	return 0;
}

static int ascending(const void *a, const void *b)
{
	double x = *(const double *)a, y = *(const double *)b;
	return (x > y) - (x < y);
}

int main(int argc, char **argv)
{
	char started[32];
	time_t now = time(NULL);
	unsigned dirty = 0, silent = 0;
	jack_client_t *c;
	int secs;

	if (argc != 4 || (secs = atoi(argv[1])) < 1 || secs * 10 > MAXWIN) {
		fprintf(stderr, "usage: tone_probe SECONDS OUT_PORT IN_PORT\n");
		return 2;
	}
	strftime(started, sizeof started, "%Y-%m-%dT%H:%M:%SZ", gmtime(&now));
	if (!(c = jack_client_open("tone_probe", JackNoStartServer, NULL)))
		return 1;
	rate = jack_get_sample_rate(c);
	winlen = (unsigned)(rate / 10);
	wins = (unsigned)secs * 10;
	out = jack_port_register(c, "out", JACK_DEFAULT_AUDIO_TYPE, JackPortIsOutput, 0);
	in = jack_port_register(c, "in", JACK_DEFAULT_AUDIO_TYPE, JackPortIsInput, 0);
	jack_set_process_callback(c, process, NULL);
	jack_set_xrun_callback(c, xrun, NULL);
	if (!out || !in || jack_activate(c))
		return 1;
	if (jack_connect(c, "tone_probe:out", argv[2]) || jack_connect(c, argv[3], "tone_probe:in")) {
		fprintf(stderr, "tone_probe: cannot connect %s / %s\n", argv[2], argv[3]);
		return 1;
	}
	for (int t = 0; t < (secs + 10) * 10 && !atomic_load(&done); t++)
		usleep(100000);
	if (!atomic_load(&done)) {
		fprintf(stderr, "tone_probe: the audio stopped before %u windows arrived\n", wins);
		return 1;
	}
	jack_nframes_t q = jack_get_buffer_size(c);
	jack_deactivate(c);
	memcpy(sorted, tone, wins * sizeof *tone);
	qsort(sorted, wins, sizeof *sorted, ascending);
	double median = sorted[wins / 2];
	for (unsigned w = 0; w < wins; w++) {
		silent += total[w] <= -200.0;
		dirty += fabs(tone[w] - median) > DIRTY_DB || fabs(total[w] - tone[w]) > DIRTY_DB;
	}
	printf("{\"started\":\"%s\",\"rate\":%.0f,\"quantum\":%u,\"seconds\":%d,\"hz\":%.0f,"
	       "\"sent_rms_db\":%.2f,\"tone_rms_db\":%.2f,\"tone_min_db\":%.2f,\"tone_max_db\":%.2f,"
	       "\"windows\":%u,\"dirty_windows\":%u,\"silent_windows\":%u,\"probe_xruns\":%d}\n",
	       started, rate, q, secs, HZ, db(AMP / sqrt(2)), median, sorted[0], sorted[wins - 1],
	       wins, dirty, silent, atomic_load(&xruns));
	jack_client_close(c);
	return 0;
}
