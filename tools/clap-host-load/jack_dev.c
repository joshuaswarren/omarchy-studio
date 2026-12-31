/* jack_dev — a silent stereo JACK "interface": two physical playback ports and
 * two physical capture ports. Bitwig's JACK driver lists only devices with
 * physical ports, and a PipeWire null sink has none. Nothing is measured through
 * it; run.sh wires the DAW to its own probe instead.
 *
 * cc -O2 -Wall -Wextra -Werror -o jack_dev jack_dev.c -ljack
 */
#include <jack/jack.h>
#include <string.h>
#include <unistd.h>

static jack_port_t *cap[2];

static int process(jack_nframes_t n, void *arg)
{
	(void)arg;
	for (int c = 0; c < 2; c++)
		memset(jack_port_get_buffer(cap[c], n), 0, n * sizeof(float));
	return 0;
}

int main(void)
{
	static const char *pb[2] = {"playback_1", "playback_2"}, *cp[2] = {"capture_1", "capture_2"};
	jack_client_t *c = jack_client_open("g20dev", JackNoStartServer, NULL);

	if (!c)
		return 1;
	for (int i = 0; i < 2; i++) {
		jack_port_t *p = jack_port_register(c, pb[i], JACK_DEFAULT_AUDIO_TYPE,
						    JackPortIsInput | JackPortIsPhysical | JackPortIsTerminal, 0);
		cap[i] = jack_port_register(c, cp[i], JACK_DEFAULT_AUDIO_TYPE,
					    JackPortIsOutput | JackPortIsPhysical | JackPortIsTerminal, 0);
		if (!p || !cap[i])
			return 1;
	}
	jack_set_process_callback(c, process, NULL);
	if (jack_activate(c))
		return 1;
	for (;;)
		pause();
}
