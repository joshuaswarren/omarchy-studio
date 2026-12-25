// omarchy-studio-clap-validate <src|plugin.clap> — the B3.2 structural
// validator `omarchy-studio synth gate` runs on the gated build.
//
// Loads the compiled .clap itself (the same binary `synth install` later
// checks by sha256), walks clap_entry -> factory -> params, and applies the
// production-readiness rules that matter before a plugin reaches a host —
// a port of the MIT-licensed wrac-xtask CLAP checks:
//   plugin-requires-bypass     a host bypass parameter must be exposed
//   bypass-param-shape         at most one bypass; stepped+enum, range
//                              0..1, default 0 or 1
//   fender-studio-pro-generic-editor-single-knob
//                              exactly one visible non-bypass parameter
//                              breaks the Fender generic editor; expose
//                              zero or at least two
// The fourth wrac rule (LUNA VST3 ParamID == index) is reported as
// skipped: this validator only sees CLAP builds.
//
// Output is one JSON line like dspgate's; exit 0 on pass, 1 on any
// violation or load failure.

#include <clap/clap.h>
#include <dlfcn.h>
#include <math.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define MAX_PARAMS 1024
#define MAX_FAILURES 32

static void die(const char *fmt, const char *arg) {
  fprintf(stderr, "omarchy-studio-clap-validate: ");
  fprintf(stderr, fmt, arg);
  fputc('\n', stderr);
  exit(1);
}

static const void *host_get_extension(const clap_host_t *h, const char *id) {
  (void)h; (void)id;
  return NULL;
}
static void host_noop(const clap_host_t *h) { (void)h; }
static const clap_host_t host = {
  CLAP_VERSION_INIT, NULL, "omarchy-studio-clap-validate", "omarchy-studio",
  "https://github.com/joshuaswarren/omarchy-studio", "0.1.0",
  host_get_extension, host_noop, host_noop, host_noop,
};

static char *clap_path(const char *src) { // same rule as `synth render`
  size_t n = strlen(src);
  int need_dot = strchr(src, '/') == NULL;
  char *p = malloc(n + (need_dot ? 2 : 0) + 6);
  if (!p) die("%s", "out of memory");
  if (need_dot) { p[0] = '.'; p[1] = '/'; strcpy(p + 2, src); }
  else strcpy(p, src);
  size_t len = strlen(p);
  if (len >= 5 && strcmp(p + len - 5, ".clap") == 0) return p;
  char *slash = strrchr(p, '/'), *dot = strrchr(p, '.');
  if (dot && (!slash || dot > slash)) *dot = '\0';
  strcat(p, ".clap");
  return p;
}

// The verdict doc goes to hosts and logs unescaped-adjacent; keep the same
// JSON string escaping dspgate uses.
static void json_escape(const char *s) {
  for (; *s; s++) {
    unsigned char c = (unsigned char)*s;
    if (c == '"' || c == '\\') printf("\\%c", c);
    else if (c < 0x20) printf("\\u%04x", c);
    else putchar(c);
  }
}

static int nearly(double a, double b) { return fabs(a - b) <= 1e-6; }

static void record_failure(char failures[MAX_FAILURES][512], int *n_fail,
                           int *total_fail, const char *fmt, ...) {
  (*total_fail)++;
  if (*n_fail >= MAX_FAILURES) return;
  va_list ap;
  va_start(ap, fmt);
  vsnprintf(failures[(*n_fail)++], 512, fmt, ap);
  va_end(ap);
}

int main(int argc, char **argv) {
  if (argc != 2)
    die("%s", "usage: omarchy-studio-clap-validate <src|plugin.clap>");
  char *path = clap_path(argv[1]);

  void *lib = dlopen(path, RTLD_NOW | RTLD_LOCAL);
  if (!lib) die("cannot load %s", dlerror());
  const clap_plugin_entry_t *entry = dlsym(lib, "clap_entry");
  if (!entry) die("%s exports no clap_entry — not a CLAP plugin", path);
  if (!clap_version_is_compatible(entry->clap_version))
    die("%s targets an incompatible CLAP version", path);
  if (!entry->init(path)) die("clap_entry.init failed for %s", path);
  const clap_plugin_factory_t *factory = entry->get_factory(CLAP_PLUGIN_FACTORY_ID);
  if (!factory || factory->get_plugin_count(factory) < 1) die("%s has no plugins", path);
  const clap_plugin_descriptor_t *desc = factory->get_plugin_descriptor(factory, 0);
  const clap_plugin_t *plug = factory->create_plugin(factory, &host, desc->id);
  if (!plug || !plug->init(plug)) die("cannot create plugin %s", desc->id);

  // Param schema is the whole surface these rules read; no activation needed.
  const clap_plugin_params_t *pext = plug->get_extension(plug, CLAP_EXT_PARAMS);
  clap_param_info_t params[MAX_PARAMS];
  uint32_t n_params = 0;
  if (pext) {
    uint32_t count = pext->count(plug);
    if (count > MAX_PARAMS) count = MAX_PARAMS;
    for (uint32_t i = 0; i < count; i++)
      if (pext->get_info(plug, i, &params[n_params])) n_params++;
  }
  // Copy the bits the rules need before teardown frees the plugin's strings.
  typedef struct {
    clap_id id;
    uint32_t flags;
    char name[CLAP_NAME_SIZE];
    double min, max, def;
  } param_t;
  param_t ps[MAX_PARAMS];
  for (uint32_t i = 0; i < n_params; i++) {
    ps[i].id = params[i].id;
    ps[i].flags = params[i].flags;
    snprintf(ps[i].name, sizeof ps[i].name, "%s", params[i].name);
    ps[i].min = params[i].min_value;
    ps[i].max = params[i].max_value;
    ps[i].def = params[i].default_value;
  }
  char plugin_id[256], plugin_name[CLAP_NAME_SIZE];
  snprintf(plugin_id, sizeof plugin_id, "%s", desc->id);
  snprintf(plugin_name, sizeof plugin_name, "%s", desc->name ? desc->name : "");

  plug->destroy(plug);
  entry->deinit();
  dlclose(lib);

  int visible = 0, n_bypass = 0;
  for (uint32_t i = 0; i < n_params; i++) {
    int bypass = (ps[i].flags & CLAP_PARAM_IS_BYPASS) != 0;
    if (bypass) n_bypass++;
    else if (!(ps[i].flags & (CLAP_PARAM_IS_HIDDEN | CLAP_PARAM_IS_READONLY)))
      visible++;
  }

  // violations[i] strings; bounded to MAX_FAILURES so malformed plugins with
  // many bad params can never overflow the stack.
  char failures[MAX_FAILURES][512];
  int n_fail = 0, total_fail = 0;
  int rule_requires_bypass = 0, rule_bypass_shape = 0, rule_single_knob = 0;

  if (n_bypass == 0) {
    rule_requires_bypass = 1;
    record_failure(failures, &n_fail, &total_fail,
                   "plugin-requires-bypass: no host bypass parameter is exposed");
  }
  if (n_bypass > 1) {
    rule_bypass_shape = 1;
    record_failure(failures, &n_fail, &total_fail,
                   "bypass-param-shape: %d bypass parameters exposed, only one is allowed",
                   n_bypass);
  }
  for (uint32_t i = 0; i < n_params; i++) {
    if (!(ps[i].flags & CLAP_PARAM_IS_BYPASS)) continue;
    int stepped = (ps[i].flags & CLAP_PARAM_IS_STEPPED) != 0;
    int is_enum = (ps[i].flags & CLAP_PARAM_IS_ENUM) != 0;
    int booldef = nearly(ps[i].def, 0.0) || nearly(ps[i].def, 1.0);
    if (!stepped || !is_enum || !nearly(ps[i].min, 0.0) ||
        !nearly(ps[i].max, 1.0) || !booldef) {
      rule_bypass_shape = 1;
      record_failure(failures, &n_fail, &total_fail,
                     "bypass-param-shape: id=%u name=\"%s\" stepped=%d enum=%d "
                     "min=%g max=%g default=%g — needs stepped+enum, range 0..1, "
                     "default 0 or 1",
                     (unsigned)ps[i].id, ps[i].name, stepped, is_enum, ps[i].min,
                     ps[i].max, ps[i].def);
    }
  }
  if (visible == 1) {
    rule_single_knob = 1;
    record_failure(failures, &n_fail, &total_fail,
                   "fender-studio-pro-generic-editor-single-knob: exactly one visible "
                   "non-bypass parameter — Fender generic editors render no knob; "
                   "expose zero or at least two");
  }

  printf("{\"plugin\":\"");
  json_escape(plugin_id);
  printf("\",\"name\":\"");
  json_escape(plugin_name);
  printf("\",\"params\":%u,\"visible_non_bypass_params\":%d,\"bypass_params\":%d,",
         n_params, visible, n_bypass);
  printf("\"rules\":{");
  printf("\"plugin-requires-bypass\":\"%s\",", rule_requires_bypass ? "fail" : "pass");
  printf("\"bypass-param-shape\":\"%s\",", rule_bypass_shape ? "fail" : "pass");
  printf("\"fender-studio-pro-generic-editor-single-knob\":\"%s\",",
         rule_single_knob ? "fail" : "pass");
  printf("\"luna-vst3-param-id-must-match-index\":\"skipped\"}");
  printf(",\"failures\":[");
  for (int i = 0; i < n_fail; i++) {
    if (i) putchar(',');
    putchar('"');
    json_escape(failures[i]);
    putchar('"');
  }
  printf("],\"pass\":%s}\n", total_fail == 0 ? "true" : "false");
  free(path);
  return total_fail == 0 ? 0 : 1;
}
