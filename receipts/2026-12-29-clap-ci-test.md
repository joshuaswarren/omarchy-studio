# Receipt: Track B3 CLAP host render CI test (2026-12-29)

Goal G20: a passing CI test that instantiates a built CLAP plugin in a test
host, feeds a test buffer, and asserts non-zero output.

## What landed

- `third_party/clap/` — vendored upstream CLAP headers, tag `1.2.11`, MIT
  (upstream `LICENSE` included). No base distro image ships `clap/clap.h`, so
  the test harness compiled nowhere without a manual package install.
- `tests/test_clap_host_render.py` — compiles the bench test host
  (`packaging/omarchy-studio-base/clap-render.c`) and the clean fixture
  (`tests/fixtures/clap/fixture.c`, `FIXTURE=0`) with `cc` against the vendored
  headers, runs the host on the plugin offline, and asserts:
  1. exit 0 and the fixture's plugin id in the host output (instantiation
     through the CLAP factory, process() driven to completion);
  2. impulse stimulus: frame 0 is 1.0 in both channels, non-zero output exists;
  3. noise stimulus: more than half the samples non-zero, peak in (0.5, 1.5).
- `.github/workflows/squeal-share.yml` — the pull-request `smoke` job now runs
  `pytest -q tests/test_clap_host_render.py`; the main-branch `publish` job
  picks the file up automatically through the squeal `pytest` group.
- `tests/test_clap_render.sh` / `tests/test_clap_render_profile.sh` — fall back
  to the vendored headers when the system has none, so the full harness runs on
  any host with `cc` (previously self-skipped everywhere but Arch with `clap`
  installed).

## Evidence

Local run (this worktree, x86_64, gcc, clap 1.2.11 headers):

```
$ python3 -m pytest tests/test_clap_host_render.py -q
...                                                                      [100%]
3 passed in 3.44s
```

Renderer output on the clean fixture: `impulse.wav` frame 0 = (1.0, 1.0),
peak 1.0; `noise.wav` 96000 samples, peak 1.0078 (the host's de-meaned uniform
noise stimulus legitimately peaks a hair above 1.0 — the initial
`peak <= 1.0` assertion was wrong and was corrected to the (0.5, 1.5) sanity
band).

Negative control: zeroing the `noise.wav` data payload and re-running the
test's assertions rejects it (`nonzero=0`, `peak=0.0` — both assertions fail),
so the test cannot pass on silent output.

CI: the pull request's own `smoke` job run is the committed evidence link —
see the PR checks.
