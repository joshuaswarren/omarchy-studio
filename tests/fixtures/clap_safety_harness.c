/* clap_safety_harness — drives clap_safety.h with synthetic signals and
 * prints key=value measurements for tests/test_clap_safety.sh to assert.
 * No CLAP headers needed: the wrapper is pure DSP. */
#include <math.h>
#include <stdio.h>
#include <string.h>

#include "clap_safety.h"

#define RATE 48000.0
#define N 48000

static float buf[N];

static void run(const char *kind)
{
    memset(buf, 0, sizeof(buf));
    clap_safety *s = clap_safety_create(RATE, 1);
    if (!s) {
        fprintf(stderr, "create failed\n");
        return;
    }
    printf("latency=%u\n", clap_safety_latency(s));

    if (!strcmp(kind, "sine")) {
        for (uint32_t i = 0; i < N; i++)
            buf[i] = 0.5f * sinf(2.0f * (float)M_PI * 440.0f * (float)i / (float)RATE);
        float *bufs[1] = { buf };
        clap_safety_process(s, bufs, N);
        float pk = 0.0f;
        for (uint32_t i = 2000; i < N; i++)
            if (fabsf(buf[i]) > pk)
                pk = fabsf(buf[i]);
        printf("peak=%.6f\ngain=%.6f\n", pk, clap_safety_gain(s));
    } else if (!strcmp(kind, "burst")) {
        /* quiet, then a 2.0-amplitude burst at 10k — the lookahead gain
         * must already be down when the burst exits the delay line. */
        for (uint32_t i = 0; i < N; i++)
            buf[i] = 0.25f * sinf(2.0f * (float)M_PI * 440.0f * (float)i / (float)RATE);
        for (uint32_t i = 10000; i < 20000; i++)
            buf[i] = 2.0f * sinf(2.0f * (float)M_PI * 440.0f * (float)i / (float)RATE);
        float *bufs[1] = { buf };
        clap_safety_process(s, bufs, N);
        float pk = 0.0f, on_pk = 0.0f;
        uint32_t L = clap_safety_latency(s);
        for (uint32_t i = 0; i < N; i++)
            if (fabsf(buf[i]) > pk)
                pk = fabsf(buf[i]);
        for (uint32_t i = 10000 + L; i < 10000 + L + 480; i++)
            if (fabsf(buf[i]) > on_pk)
                on_pk = fabsf(buf[i]);
        printf("peak=%.6f\nonset_peak=%.6f\ngain=%.6f\n", pk, on_pk, clap_safety_gain(s));
    } else if (!strcmp(kind, "dc")) {
        for (uint32_t i = 0; i < N; i++)
            buf[i] = 0.5f;
        float *bufs[1] = { buf };
        clap_safety_process(s, bufs, N);
        float mean = 0.0f;
        for (uint32_t i = N - 2000; i < N; i++)
            mean += buf[i];
        printf("tail_mean=%.6f\n", mean / 2000.0f);
    } else if (!strcmp(kind, "square")) {
        /* ±3.0 square at 5 kHz: every edge is an inter-sample over. */
        for (uint32_t i = 0; i < N; i++)
            buf[i] = ((i / 5) & 1) ? 3.0f : -3.0f;
        float *bufs[1] = { buf };
        clap_safety_process(s, bufs, N);
        float pk = 0.0f;
        for (uint32_t i = 0; i < N; i++)
            if (fabsf(buf[i]) > pk)
                pk = fabsf(buf[i]);
        printf("peak=%.6f\n", pk);
    } else if (!strcmp(kind, "nan")) {
        for (uint32_t i = 0; i < N; i++)
            buf[i] = 0.2f;
        buf[5000] = NAN;
        buf[6000] = INFINITY;
        buf[7000] = -INFINITY;
        float *bufs[1] = { buf };
        clap_safety_process(s, bufs, N);
        int finite = 1;
        float pk = 0.0f;
        for (uint32_t i = 0; i < N; i++) {
            if (!isfinite(buf[i]))
                finite = 0;
            if (fabsf(buf[i]) > pk)
                pk = fabsf(buf[i]);
        }
        printf("finite=%d\npeak=%.6f\n", finite, pk);
    } else if (!strcmp(kind, "sym")) {
        /* odd symmetry: cs_softclip(-x) == -cs_softclip(x) and monotonic */
        float xs[] = { 0.5f, 0.9f, 1.0f, 1.5f, 2.0f, 3.0f };
        float max_asym = 0.0f;
        int mono = 1;
        float prev = 0.0f;
        for (size_t i = 0; i < sizeof(xs) / sizeof(xs[0]); i++) {
            float pos = cs_softclip(xs[i]);
            float neg = cs_softclip(-xs[i]);
            float err = fabsf(pos + neg);
            if (err > max_asym) max_asym = err;
            if (pos < prev || pos > 1.0f || neg < -1.0f) mono = 0;
            prev = pos;
        }
        printf("max_asym=%.8f\nmonotonic=%d\ncm2=%.6f\n", max_asym, mono, cs_softclip(-2.0f));
    } else if (!strcmp(kind, "hf")) {
        /* 10 kHz and ~16 kHz (incommensurate with 48 kHz) quiet sine: < 0.1 dB loss */
        float freqs[2] = { 10000.0f, 15997.0f };
        float peaks[2] = { 0.0f, 0.0f };
        for (int f = 0; f < 2; f++) {
            clap_safety_reset(s);
            for (uint32_t i = 0; i < N; i++)
                buf[i] = 0.5f * sinf(2.0f * (float)M_PI * freqs[f] * (float)i / (float)RATE);
            float *bufs[1] = { buf };
            clap_safety_process(s, bufs, N);
            for (uint32_t i = 4000; i < N; i++)
                if (fabsf(buf[i]) > peaks[f]) peaks[f] = fabsf(buf[i]);
        }
        printf("peak_10k=%.6f\npeak_16k=%.6f\n", peaks[0], peaks[1]);
    } else if (!strcmp(kind, "tail")) {
        /* 0.1 s signal followed by 9.9 s silence: zero subnormals in tail */
        const float min_norm = 1.17549435e-38f;
        int subnormals = 0;
        for (int sec = 0; sec < 10; sec++) {
            memset(buf, 0, sizeof(buf));
            if (sec == 0) {
                for (uint32_t i = 0; i < 4800; i++)
                    buf[i] = 0.5f * sinf(2.0f * (float)M_PI * 440.0f * (float)i / (float)RATE);
            }
            float *bufs[1] = { buf };
            clap_safety_process(s, bufs, N);
            for (uint32_t i = 0; i < N; i++) {
                float a = fabsf(buf[i]);
                if (a != 0.0f && a < min_norm) subnormals++;
            }
        }
        printf("subnormals=%d\n", subnormals);
    } else {
        fprintf(stderr, "unknown kind: %s\n", kind);
        clap_safety_destroy(s);
        exit(2);
    }
    clap_safety_destroy(s);
}

int main(int argc, char **argv)
{
    if (argc < 2) {
        fprintf(stderr, "usage: %s sine|burst|dc|square|nan|sym|hf|tail\n", argv[0]);
        return 2;
    }
    run(argv[1]);
    return 0;
}
