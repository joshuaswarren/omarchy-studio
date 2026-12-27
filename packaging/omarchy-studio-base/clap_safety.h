/*
 * clap_safety.h — output safety wrapper for AI-generated CLAP plugins.
 *
 * Generated DSP cannot be trusted to stay in bounds: a bad coefficient
 * can emit DC, NaN, or a burst that clips the bus. This header is the
 * reusable last-stage guard every omarchy-studio C template wraps its
 * process() output with. Three stages, in order:
 *
 *   1. DC guard      — one-pole high-pass (y = x - x1 + R*y1, R ~ 0.9993)
 *                      removes a constant or slowly-drifting DC offset
 *                      before it can bias the peak detector downstream.
 *                      Cutoff ~ 5 Hz @ 48 kHz: audible content passes.
 *
 *   2. Lookahead     — the audio is delayed by CS_LOOKAHEAD_MS (5 ms)
 *      gain-match      while a sidechain peak meter watches the pending
 *                      window. The feed-forward gain required to keep the
 *                      pending peak at or below CS_CEILING is computed the
 *                      moment the peak *enters* the delay line, so the gain
 *                      ramp happens across the lookahead window and is
 *                      already settled when the peak exits. Release back
 *                      toward unity (~80 ms) keeps quiet material at
 *                      gain 1.0 — matched, uncolored passthrough.
 *
 *   3. 2x oversampled — the gained sample is upsampled 2x (linear interp
 *      soft clip       midpoint), the nonlinear clipping residual above
 *                      CS_CEILING is evaluated at both phases and averaged
 *                      back to base rate, then bounded strictly below full
 *                      scale. Quiet audio below CS_CEILING passes through
 *                      bit-exact with zero high-frequency rolloff.
 *
 * NaN/Inf in any input sample is replaced by silence at the DC stage —
 * a generated plugin that produces non-finite output must never pass
 * it to the bus.
 *
 * The wrapper reports its latency (the lookahead, in samples) through
 * clap_safety_latency() so templates can expose it via the CLAP
 * latency extension.
 *
 * Cost: allocation happens in clap_safety_create() only; process() is
 * O(n) per channel, RT-safe (no malloc, no locks).
 */
#ifndef OMARCHY_CLAP_SAFETY_H
#define OMARCHY_CLAP_SAFETY_H

#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#define CS_LOOKAHEAD_MS 5.0
#define CS_CEILING 0.891f /* -1 dBFS: the wrapper's hard output bound */
#define CS_ATTACK_S 0.0003
#define CS_RELEASE_S 0.080
#define CS_DC_R 0.9993

typedef struct {
    float *abuf;   /* delayed audio, cap samples */
    float *pbuf;   /* |x| sidechain, same positions */
    uint32_t r;    /* ring index: pop reads it, push fills it */
    uint32_t cap;  /* lookahead length in samples */
    float pmax;    /* max over pbuf (pending window peak) */
    float g;       /* smoothed feed-forward gain */
    float dc_x1;   /* DC blocker: x[n-1] */
    float dc_y1;   /* DC blocker: y[n-1] */
    float sc_prev; /* soft clip: previous post-clip sample for 2x interp */
} clap_safety_chan;

typedef struct {
    uint32_t channels;
    uint32_t lookahead; /* = cap, samples; report via clap_latency ext */
    float atk, rel;     /* per-sample gain poles */
    clap_safety_chan *c;
} clap_safety;

static inline float cs_softclip(float x)
{
    /* knee at the ceiling: identity below CS_CEILING, asymptotic to the
     * tanh bound < 1.0 above it — strictly bounded at full scale and odd
     * symmetric (cs_softclip(-x) == -cs_softclip(x)). */
    const float T = CS_CEILING, H = 1.0f - CS_CEILING;
    if (x > T)
        return T + H * tanhf((x - T) / H);
    if (x < -T)
        return -T + H * tanhf((x + T) / H);
    return x;
}

static inline clap_safety *clap_safety_create(double rate, uint32_t channels)
{
    clap_safety *s = calloc(1, sizeof(*s));
    if (!s || channels == 0 || rate <= 0.0) {
        free(s);
        return NULL;
    }
    s->channels = channels;
    s->lookahead = (uint32_t)(rate * CS_LOOKAHEAD_MS / 1000.0);
    if (s->lookahead < 8)
        s->lookahead = 8;
    s->atk = 1.0f - expf(-1.0f / (float)(rate * CS_ATTACK_S));
    s->rel = 1.0f - expf(-1.0f / (float)(rate * CS_RELEASE_S));
    s->c = calloc(channels, sizeof(*s->c));
    if (!s->c) {
        free(s);
        return NULL;
    }
    for (uint32_t i = 0; i < channels; i++) {
        s->c[i].cap = s->lookahead;
        s->c[i].abuf = calloc(s->lookahead, sizeof(float));
        s->c[i].pbuf = calloc(s->lookahead, sizeof(float));
        if (!s->c[i].abuf || !s->c[i].pbuf) {
            clap_safety *tmp = s;
            for (uint32_t j = 0; j <= i; j++) {
                free(tmp->c[j].abuf);
                free(tmp->c[j].pbuf);
            }
            free(tmp->c);
            free(tmp);
            return NULL;
        }
        s->c[i].g = 1.0f;
    }
    return s;
}

static inline void clap_safety_reset(clap_safety *s)
{
    if (!s)
        return;
    for (uint32_t i = 0; i < s->channels; i++) {
        clap_safety_chan *c = &s->c[i];
        memset(c->abuf, 0, c->cap * sizeof(float));
        memset(c->pbuf, 0, c->cap * sizeof(float));
        c->r = 0;
        c->pmax = 0.0f;
        c->g = 1.0f;
        c->dc_x1 = 0.0f;
        c->dc_y1 = 0.0f;
        c->sc_prev = 0.0f;
    }
}

static inline void clap_safety_destroy(clap_safety *s)
{
    if (!s)
        return;
    for (uint32_t i = 0; i < s->channels; i++) {
        free(s->c[i].abuf);
        free(s->c[i].pbuf);
    }
    free(s->c);
    free(s);
}

static inline uint32_t clap_safety_latency(const clap_safety *s)
{
    return s ? s->lookahead : 0;
}

/* Current smoothed safety gain (1.0 = transparent). For telemetry. */
static inline float clap_safety_gain(const clap_safety *s)
{
    float g = 1.0f;
    if (!s)
        return g;
    for (uint32_t i = 0; i < s->channels; i++)
        if (s->c[i].g < g)
            g = s->c[i].g;
    return g;
}

/* Rescan the sidechain window after its argmax popped out. */
static inline float cs_rescan_peak(const clap_safety_chan *c)
{
    float m = 0.0f;
    for (uint32_t i = 0; i < c->cap; i++)
        if (c->pbuf[i] > m)
            m = c->pbuf[i];
    return m;
}

/*
 * Process one channel in place: buf[n] is the plugin's raw output, replaced
 * by the guarded output delayed by clap_safety_latency(s) samples.
 */
static inline void clap_safety_process_chan(clap_safety *s, uint32_t ch, float *buf, uint32_t n)
{
    clap_safety_chan *c = &s->c[ch];
    for (uint32_t i = 0; i < n; i++) {
        float x = buf[i];

        /* Stage 1: DC guard (also the NaN/Inf firewall + denormal flush). */
        if (!isfinite(x))
            x = 0.0f;
        float dc = x - c->dc_x1 + (float)CS_DC_R * c->dc_y1;
        if (fabsf(dc) < 1e-25f)
            dc = 0.0f;
        c->dc_x1 = x;
        c->dc_y1 = dc;

        /* Stage 2: feed-forward lookahead gain. Pop first, then push into
         * the just-freed slot — a pushed sample wraps the whole ring and
         * exits exactly cap = lookahead samples later. The pbuf window
         * therefore holds |x| for the samples that exit over the next
         * lookahead period: a peak entering now is seen CS_LOOKAHEAD_MS
         * before it reaches the output, so the gain is already ramping
         * when it arrives. */
        float y = c->abuf[c->r];
        float ap = c->pbuf[c->r];
        c->abuf[c->r] = dc;
        float ax = fabsf(dc);
        c->pbuf[c->r] = ax;
        c->r++;
        if (c->r == c->cap)
            c->r = 0;
        if (ap >= c->pmax && ap > 0.0f)
            c->pmax = cs_rescan_peak(c); /* argmax left the window */
        else if (ax > c->pmax)
            c->pmax = ax;

        float g_req = c->pmax > CS_CEILING ? CS_CEILING / c->pmax : 1.0f;
        c->g += (g_req - c->g) * (g_req < c->g ? s->atk : s->rel);
        y *= c->g;
        if (fabsf(y) < 1e-25f)
            y = 0.0f;

        /* Stage 3: 2x oversampled soft clip — average only the nonlinear
         * clipping residual across midpoint and current phases so quiet
         * audio below CS_CEILING passes through bit-exact with zero HF
         * rolloff, while over-ceiling peaks stay strictly < 1.0. */
        float mid = 0.5f * (c->sc_prev + y);
        c->sc_prev = y;
        float out = y + 0.5f * ((cs_softclip(mid) - mid) + (cs_softclip(y) - y));
        if (out > CS_CEILING || out < -CS_CEILING)
            out = cs_softclip(out);
        buf[i] = out;
    }
}

/* Whole-buffer entry point: guarded per channel, in place. */
static inline void clap_safety_process(clap_safety *s, float **bufs, uint32_t n)
{
    for (uint32_t ch = 0; ch < s->channels; ch++)
        clap_safety_process_chan(s, ch, bufs[ch], n);
}

#endif /* OMARCHY_CLAP_SAFETY_H */
