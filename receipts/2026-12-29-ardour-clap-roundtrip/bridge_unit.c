#include <lv2.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>

int main(void) {
  const LV2_Descriptor *d = lv2_descriptor(0);
  if (!d) { fprintf(stderr, "no descriptor\n"); return 1; }
  LV2_Handle h = d->instantiate(d, 48000.0, "./", NULL);
  if (!h) { fprintf(stderr, "instantiate failed\n"); return 1; }
  enum { N = 128 };
  float inl[N], inr[N], outl[N], outr[N];
  for (int i = 0; i < N; i++) inl[i] = inr[i] = 0.5f * sinf(2.0f * (float)M_PI * i / 16.0f);
  for (int i = 0; i < N; i++) outl[i] = outr[i] = 99.0f;
  d->connect_port(h, 0, inl);
  d->connect_port(h, 1, inr);
  d->connect_port(h, 2, outl);
  d->connect_port(h, 3, outr);
  d->activate(h);
  d->run(h, N);
  d->deactivate(h);
  d->cleanup(h);
  int bad = 0;
  for (int i = 0; i < N; i++) {
    if (fabsf(outl[i] - 0.5f * inl[i]) > 1e-7f) bad++;
    if (fabsf(outr[i] - 0.5f * inr[i]) > 1e-7f) bad++;
  }
  printf("bridge-unit bad=%d first=%.8f expected=%.8f\n", bad, outl[1], 0.5f * inl[1]);
  return bad ? 1 : 0;
}
