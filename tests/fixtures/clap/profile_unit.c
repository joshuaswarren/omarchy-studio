// Unit checks for the pure rules inside clap-render.c's profiler, compiled against the
// renderer source itself (its main renamed), so they test the code that ships and not a copy:
// why a block ran long, the per-phase p99/max, and the non-finite sample count.
// tests/test_clap_render_profile.sh builds and runs this.
#define main clap_render_main
#include "clap-render.c"
#undef main

static int failures, checks;
static void check_str(const char *name, const char *want, const char *got) {
  checks++;
  if (strcmp(want, got)) {
    failures++;
    printf("FAIL - %s: expected <%s> got <%s>\n", name, want, got);
  }
}
static void check_ll(const char *name, long long want, long long got) {
  checks++;
  if (want != got) {
    failures++;
    printf("FAIL - %s: expected <%lld> got <%lld>\n", name, want, got);
  }
}

static const char *kind(long long total_unused, long long wall, long long cpu, long long late, long long limit) {
  worst_t w = {total_unused, wall, cpu, late, 0, -1, 0, 0.0};
  return block_kind(&w, limit);
}

int main(void) {
  const long long limit = 1333333;
  // A block whose own CPU time is over the budget is a cpu block, however long it waited as well.
  check_str("cpu over budget, long wall", "cpu", kind(0, 10000000, 2000000, 0, limit));
  check_str("cpu exactly at budget is not over it (long wall, so it reads preempted)", "preempted",
            kind(0, 10000000, limit, 0, limit));
  check_str("cpu one ns over budget is cpu", "cpu", kind(0, 10000000, limit + 1, 0, limit));
  check_str("mostly off the CPU is preempted", "preempted", kind(0, 5000000, 100, 0, limit));
  check_str("started later than it ran is late", "late", kind(0, 1000, 100, 9000000, limit));
  check_str("late equal to wall is not late", "preempted", kind(0, 100, 0, 100, limit));
  check_str("exactly half off the CPU is not preempted", "cpu", kind(0, 100, 50, 0, limit));
  check_str("just over half off the CPU is preempted", "preempted", kind(0, 100, 49, 0, limit));
  check_str("a short block that used its CPU is cpu", "cpu", kind(0, 900000, 880000, 0, limit));

  // p99 and max of a phase's block times, from unsorted samples.
  phase_t ph = {0};
  for (int i = 0; i < 100; i++) pf.samples[i] = (i * 37) % 100 + 1; // 1..100, shuffled
  ph.blocks = 100;
  end_phase(&ph);
  check_ll("max of 100 samples", 100, ph.max_ns);
  check_ll("p99 of 100 samples", 99, ph.p99_ns);
  for (int i = 0; i < 64; i++) pf.samples[i] = 64 - i; // 64..1
  ph.blocks = 64;
  end_phase(&ph);
  check_ll("max of 64 samples", 64, ph.max_ns);
  check_ll("p99 of 64 samples is the slowest of them", 64, ph.p99_ns);
  pf.samples[0] = 7;
  ph.blocks = 1;
  end_phase(&ph);
  check_ll("p99 of one sample", 7, ph.p99_ns);
  phase_t none = {0};
  end_phase(&none);
  check_ll("an empty phase has no p99", 0, none.p99_ns);

  // Non-finite samples: counted over the plugin's output channels only.
  float ch0[BLOCK] = {0}, ch1[BLOCK] = {0}, ch2[BLOCK] = {0};
  ch0[3] = NAN; ch0[10] = INFINITY; ch1[63] = -INFINITY; ch2[0] = NAN;
  float *chans[3] = {ch0, ch1, ch2};
  rig_t rig = {NULL, NULL, 0, 2, 2, NULL, chans, NULL};
  check_ll("NaN, +Inf and -Inf in two channels", 3, count_nonfinite(&rig));
  rig.out_ch = 1;
  check_ll("only the plugin's output channels count", 2, count_nonfinite(&rig));
  ch0[3] = ch0[10] = 0.0f;
  check_ll("clean output counts none", 0, count_nonfinite(&rig));
  ch0[5] = 1e-45f; // subnormal is finite: the gate judges it elsewhere
  check_ll("a subnormal is finite", 0, count_nonfinite(&rig));

  printf("profile_unit: %d checks, %d failed\n", checks, failures);
  return failures != 0;
}
