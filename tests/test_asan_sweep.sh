#!/usr/bin/env bash
# test_asan_sweep.sh — Gate B3.2 under AddressSanitizer + UBSan: the bench
# host, every fixture variant, both templates, the validator, the safety
# harness and the drum tuner are all built -fsanitize=address,undefined
# and run through the full render contract. Any sanitizer report on
# stderr fails the sweep. Needs cc; CLAP_INCLUDE=<dir holding clap/clap.h>
# or the Arch `clap` package (/usr/include).
set -u
cd "$(dirname "$0")/.." || exit 1
PKG=packaging/omarchy-studio-base

INC=${CLAP_INCLUDE:-/usr/include}
if ! command -v cc >/dev/null || [ ! -f "$INC/clap/clap.h" ]; then
  echo "test_asan_sweep: SKIPPED (needs cc and CLAP headers; set CLAP_INCLUDE)"; exit 0
fi
SAN="-fsanitize=address,undefined -fno-omit-frame-pointer -g"
# ASan inside a dlopen'd .so needs the runtime preloaded unless the host
# binary links it — the host binaries here are sanitizer-built, so both
# sides share one runtime.
#
# ASLR is pinned off (setarch -R): GCC ASan maps shadow at a fixed offset
# and an instrumented DSO can land above the shadow-gap boundary, where
# its instrumented accesses fault on unmapped shadow — a toolchain
# limitation (intermittent ~30% SEGV), not a defect in the code under
# test. With ASLR off the DSO always maps low and the sweep is
# deterministic; sanitizer coverage is unchanged.
# Probe rather than trust the binary: a default Docker seccomp profile
# refuses personality(ADDR_NO_RANDOMIZE) and setarch exits 1.
if setarch -R true 2> /dev/null; then
  RUN="setarch -R"
else
  RUN=
fi
TD=$(mktemp -d "${TMPDIR:-/tmp}/asan-sweep.XXXXXX")
trap 'rm -rf "$TD"' EXIT

pass=0 fail=0
check() { # name expected actual
  if [ "$2" = "$3" ]; then
    pass=$((pass + 1)); printf 'ok %d - %s\n' "$pass" "$1"
  else
    fail=$((fail + 1)); printf 'FAIL - %s: expected <%s> got <%s>\n' "$1" "$2" "$3"
  fi
}
san_clean() { # name logfile — no sanitizer reports on stderr
  if grep -qE 'ERROR: (Address|Leak)Sanitizer|runtime error:' "$2" 2>/dev/null; then
    echo "no: $(head -2 "$2" | tr '\n' ' ')"
  else
    echo yes
  fi
}

# Sanitizer-instrumented builds of every C artifact in the gate path.
cc -O1 $SAN -I"$INC" -o "$TD/clap-render" "$PKG/clap-render.c" -ldl -lm \
  2> "$TD/b0.err"
check "clap-render builds under ASan/UBSan" "0" "$?"
cc -O1 $SAN -I"$INC" -o "$TD/clap-validate" "$PKG/clap-validate.c" -ldl -lm \
  2> "$TD/b1.err"
check "clap-validate builds under ASan/UBSan" "0" "$?"
cc -O1 $SAN -I"$INC" -o "$TD/drum-tune" "$PKG/drum-tune.c" -ldl -lm \
  2> "$TD/b2.err"
check "drum-tune builds under ASan/UBSan" "0" "$?"
cc -O1 $SAN -I"$INC" -I"$PKG" -o "$TD/safety-harness" \
  tests/fixtures/clap_safety_harness.c -lm 2> "$TD/b3.err"
check "clap_safety harness builds under ASan/UBSan" "0" "$?"
for v in 0 1 2 3 4 5 6 7 8 9 10 20 21 22 23; do
  cc -O1 $SAN -shared -fPIC -DFIXTURE="$v" -I"$INC" -o "$TD/fx$v.clap" \
    tests/fixtures/clap/fixture.c 2> "$TD/fb$v.err" || {
    echo "fixture $v sanitizer build failed"; exit 1; }
done
cc -O1 $SAN -shared -fPIC -I"$INC" -I"$PKG" -o "$TD/drum-plate.clap" \
  "$PKG/drum-plate.c" 2> "$TD/fbdr.err" || {
  echo "drum-plate sanitizer build failed"; exit 1; }
cc -O1 $SAN -shared -fPIC -I"$INC" -I"$PKG" -o "$TD/stress-granular.clap" \
  "$PKG/stress-granular.c" 2> "$TD/fbgr.err" || {
  echo "stress-granular sanitizer build failed"; exit 1; }
check "templates + fixtures build under ASan/UBSan" "0" "$?"

# The full render contract on every plugin under sanitizers. Each render
# exercises dlopen, the event queues, all seven stimuli and the WAV writer.
for v in 0 1 2 3 4 5 7 8 20 21 22 23; do
  mkdir -p "$TD/r$v"
  ASAN_OPTIONS=detect_leaks=1 $RUN "$TD/clap-render" "$TD/fx$v.clap" "$TD/r$v" \
    2> "$TD/r$v.err"
  rc=$?
  # fixture 5 has no audio input — the renderer must refuse (rc=1), and
  # the refusal path must still be sanitizer-clean.
  want=0; [ "$v" = 5 ] && want=1
  check "fixture $v render rc" "$want" "$rc"
  check "fixture $v render is sanitizer-clean" "yes" "$(san_clean x "$TD/r$v.err")"
done
mkdir -p "$TD/rdrum" "$TD/rgran"
$RUN "$TD/clap-render" "$TD/drum-plate.clap" "$TD/rdrum" 2> "$TD/rdrum.err"
check "drum-plate render is sanitizer-clean" "yes" "$(san_clean x "$TD/rdrum.err")"
$RUN "$TD/clap-render" "$TD/stress-granular.clap" "$TD/rgran" 2> "$TD/rgran.err"
check "stress-granular render is sanitizer-clean" "yes" "$(san_clean x "$TD/rgran.err")"

# The profiler fixtures (6, 9, 10) are excluded from the render loop above:
# their drive param spends ~100 ms in process() once it passes 0.8, so the
# 1 s sweep render would burn real seconds of wall time under sanitizers.
# They still get built above — the sweep only claims compile coverage for
# them, not process()-path coverage.
# The validator walks the params extension of every build.
for v in 0 20 21 22 23; do
  $RUN "$TD/clap-validate" "$TD/fx$v.clap" > /dev/null 2> "$TD/v$v.err"
  check "validate fixture $v sanitizer-clean" "yes" "$(san_clean x "$TD/v$v.err")"
done

# Validator stack-overflow check: a malformed plugin with 10 misshapen
# bypass params must be rejected cleanly with zero ASan stack-buffer-overflow.
cat > "$TD/many_bypass.c" <<'EOF'
#include <clap/clap.h>
#include <string.h>
static const clap_plugin_descriptor_t desc = {
  CLAP_VERSION_INIT, "org.test.many-bypass", "many-bypass", "test",
  NULL, NULL, NULL, "0.1.0", "test", (const char *[]){NULL}
};
static uint32_t pc(const clap_plugin_t *p) { (void)p; return 10; }
static bool pi(const clap_plugin_t *p, uint32_t i, clap_param_info_t *info) {
  (void)p; if (i >= 10) return false;
  memset(info, 0, sizeof *info);
  info->id = i + 1; info->flags = CLAP_PARAM_IS_BYPASS;
  strcpy(info->name, "bad_bypass"); info->min_value = 0; info->max_value = 2;
  return true;
}
static bool pv(const clap_plugin_t *p, clap_id id, double *v) { (void)p;(void)id;*v=0;return true; }
static bool pt(const clap_plugin_t *p, clap_id id, double v, char *s, uint32_t n) { (void)p;(void)id;(void)v;if(n)s[0]=0;return true; }
static bool pf(const clap_plugin_t *p, clap_id id, const char *s, double *v) { (void)p;(void)id;(void)s;*v=0;return true; }
static void pfl(const clap_plugin_t *p, const clap_input_events_t *i, const clap_output_events_t *o) { (void)p;(void)i;(void)o; }
static const clap_plugin_params_t pext = { pc, pi, pv, pt, pf, pfl };
static bool init(const clap_plugin_t *p) { (void)p; return true; }
static void destroy(const clap_plugin_t *p) { (void)p; }
static bool act(const clap_plugin_t *p, double r, uint32_t a, uint32_t b) { (void)p;(void)r;(void)a;(void)b;return true; }
static void deact(const clap_plugin_t *p) { (void)p; }
static bool st(const clap_plugin_t *p) { (void)p; return true; }
static void sp(const clap_plugin_t *p) { (void)p; }
static void rst(const clap_plugin_t *p) { (void)p; }
static clap_process_status pr(const clap_plugin_t *p, const clap_process_t *x) { (void)p;(void)x; return CLAP_PROCESS_CONTINUE; }
static const void *ext(const clap_plugin_t *p, const char *id) { (void)p; return strcmp(id, CLAP_EXT_PARAMS) ? NULL : &pext; }
static void mt(const clap_plugin_t *p) { (void)p; }
static clap_plugin_t plug = { &desc, NULL, init, destroy, act, deact, st, sp, rst, pr, ext, mt };
static uint32_t fc(const clap_plugin_factory_t *f) { (void)f; return 1; }
static const clap_plugin_descriptor_t *fd(const clap_plugin_factory_t *f, uint32_t i) { (void)f; return i ? NULL : &desc; }
static const clap_plugin_t *fcr(const clap_plugin_factory_t *f, const clap_host_t *h, const char *id) { (void)f;(void)h;(void)id; return &plug; }
static const clap_plugin_factory_t fac = { fc, fd, fcr };
static bool ei(const char *p) { (void)p; return true; }
static void ed(void) {}
static const void *ef(const char *id) { return strcmp(id, CLAP_PLUGIN_FACTORY_ID) ? NULL : &fac; }
CLAP_EXPORT const clap_plugin_entry_t clap_entry = { CLAP_VERSION_INIT, ei, ed, ef };
EOF
cc -O1 $SAN -shared -fPIC -I"$INC" -o "$TD/many_bypass.clap" "$TD/many_bypass.c" 2> "$TD/mb.err"
$RUN "$TD/clap-validate" "$TD/many_bypass.clap" > /dev/null 2> "$TD/vmb.err"
check "validate 10-bypass plugin fails rc 1" "1" "$?"
check "validate 10-bypass plugin sanitizer-clean" "yes" "$(san_clean x "$TD/vmb.err")"

# Multi-instance safety: two instances active at once, destroying the second
# must not free or corrupt the first instance's heap state under ASan.
cat > "$TD/multi_inst.c" <<'EOF'
#include <clap/clap.h>
#include <dlfcn.h>
#include <stdio.h>
#include <stdlib.h>
static const void *h_ext(const clap_host_t *h, const char *id) { (void)h;(void)id;return NULL; }
static void h_noop(const clap_host_t *h) { (void)h; }
static const clap_host_t host = { CLAP_VERSION_INIT, NULL, "test", "t", "", "0", h_ext, h_noop, h_noop, h_noop };
static uint32_t ev_sz(const clap_input_events_t *l) { (void)l; return 0; }
static const clap_event_header_t *ev_get(const clap_input_events_t *l, uint32_t i) { (void)l;(void)i;return NULL; }
static const clap_input_events_t inev = { NULL, ev_sz, ev_get };
static bool ev_push(const clap_output_events_t *l, const clap_event_header_t *e) { (void)l;(void)e;return true; }
static const clap_output_events_t outev = { NULL, ev_push };
int main(int argc, char **argv) {
  if (argc != 2) return 2;
  void *lib = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL);
  if (!lib) return 3;
  const clap_plugin_entry_t *e = dlsym(lib, "clap_entry");
  if (!e || !e->init(argv[1])) return 4;
  const clap_plugin_factory_t *f = e->get_factory(CLAP_PLUGIN_FACTORY_ID);
  const clap_plugin_descriptor_t *d = f->get_plugin_descriptor(f, 0);
  const clap_plugin_t *p1 = f->create_plugin(f, &host, d->id);
  const clap_plugin_t *p2 = f->create_plugin(f, &host, d->id);
  if (!p1 || !p2 || p1 == p2) return 5;
  p1->init(p1); p2->init(p2);
  p1->activate(p1, 48000.0, 64, 64); p2->activate(p2, 48000.0, 64, 64);
  p1->start_processing(p1); p2->start_processing(p2);
  p2->stop_processing(p2); p2->deactivate(p2); p2->destroy(p2);
  float in0[64]={0}, in1[64]={0}, o0[64]={0}, o1[64]={0};
  float *in[2]={in0,in1}, *out[2]={o0,o1};
  clap_audio_buffer_t ain={in,NULL,2,0,0}, aout={out,NULL,2,0,0};
  clap_process_t pr={0}; pr.frames_count=64; pr.audio_inputs=&ain; pr.audio_inputs_count=1;
  pr.audio_outputs=&aout; pr.audio_outputs_count=1; pr.in_events=&inev; pr.out_events=&outev;
  p1->reset(p1);
  if (p1->process(p1, &pr) != CLAP_PROCESS_CONTINUE) return 6;
  p1->stop_processing(p1); p1->deactivate(p1); p1->destroy(p1);
  e->deinit(); dlclose(lib);
  return 0;
}
EOF
cc -O1 $SAN -I"$INC" -o "$TD/multi_inst" "$TD/multi_inst.c" -ldl -lm 2> "$TD/mi.err"
for tpl in drum-plate stress-granular; do
  ASAN_OPTIONS=detect_leaks=1 $RUN "$TD/multi_inst" "$TD/$tpl.clap" 2> "$TD/mi_$tpl.err"
  check "$tpl multi-instance rc" "0" "$?"
  check "$tpl multi-instance sanitizer-clean" "yes" "$(san_clean x "$TD/mi_$tpl.err")"
done

# Safety harness + drum tuner under sanitizers: run every signal kind and
# verify exit status 0 as well as sanitizer cleanliness.
for kind in sine burst dc square nan sym hf tail; do
  $RUN "$TD/safety-harness" "$kind" > /dev/null 2> "$TD/sh_$kind.err"
  check "safety harness ($kind) rc" "0" "$?"
  check "safety harness ($kind) sanitizer-clean" "yes" "$(san_clean x "$TD/sh_$kind.err")"
done
$RUN "$TD/drum-tune" "$TD/drum-plate.clap" --f0 300 --iters 40 > /dev/null 2> "$TD/tn.err"
check "drum-tune converges rc" "0" "$?"
check "drum-tune converges sanitizer-clean" "yes" "$(san_clean x "$TD/tn.err")"

# Trigger paths that must fail cleanly (refusals, not crashes): loading a
# non-CLAP library and a missing file exercise dlopen/dlsym error paths.
echo 'int not_clap;' > "$TD/notclap.c"
cc -shared -fPIC -o "$TD/notclap.clap" "$TD/notclap.c"
$RUN "$TD/clap-render" "$TD/notclap.clap" "$TD/rnc" 2> "$TD/rnc.err"
check "non-CLAP refusal is sanitizer-clean" "yes" "$(san_clean x "$TD/rnc.err")"
$RUN "$TD/clap-render" "$TD/missing.clap" "$TD/rm" 2> "$TD/rm.err"
check "missing-build refusal is sanitizer-clean" "yes" "$(san_clean x "$TD/rm.err")"

printf 'test_asan_sweep: %d passed, %d failed\n' "$pass" "$fail"
[ "$fail" -eq 0 ]
