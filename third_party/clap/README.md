# Vendored CLAP headers

Upstream: https://github.com/free-audio/clap, tag `1.2.11`, MIT license
(`LICENSE` in this directory is the upstream copy). Only `include/` is
vendored; the upstream build system, helpers and artwork are not.

Why vendored: the B3.2 bench renderer (`packaging/omarchy-studio-base/clap-render.c`)
and its test fixtures compile against `<clap/clap.h>`, which no base distro
image ships. Vendoring makes `tests/test_clap_host_render.py` and
`tests/test_clap_render*.sh` compile anywhere `cc` exists — including CI —
with a pinned, reproducible header set instead of a network fetch at test time.

Use: `-I third_party/clap/include`. Upgrade by replacing `include/` and
`LICENSE` with a newer upstream tag and updating the version above.
