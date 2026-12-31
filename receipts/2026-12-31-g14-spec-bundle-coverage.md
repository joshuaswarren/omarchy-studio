# Receipt: G14 Coreglass spec bundle coverage across five repos

- Date: 2026-12-31 (UTC), audited 06:57 to 07:05
- Scope: CI configuration and GitHub Actions results. No GPU, ANE or lab Mac was used.
- Repos: no document names the five. This audit uses the five that run Coreglass spec gates:
  omarchy-mlx, omarchy-ane, neuralsplice, coreglass and omarchy-studio.

## Result

| Question | Answer |
|---|---|
| Is any bundle missing or stale on `main`? | **No.** All four packs match Coreglass `main` in all five repos. |
| Does the gate run on every new or updated PR? | **Yes.** All five trigger on `pull_request` with no path filter. GitHub starts no run while a PR has merge conflicts. |
| Does a failing gate block the merge? | **Not everywhere.** Three repos have no required checks. |
| Has every open PR run the current gates? | **No.** 150 of 182 have not. |

**G14 is not complete.** Its bundles are clean, but the gates are not enforced on every PR.

## Bundles on `main`

Each repo pins one Coreglass commit. "Current" means the pack at that pin is byte-identical to
Coreglass `main` at `e6e18409`.

| Repo | `main` | Coreglass pin | Hardware | Numerics and rounding | Spill/occupancy | ANE safety | Gate on `main` |
|---|---|---|---|---|---|---|---|
| omarchy-mlx | `55c999ba` | `945c2ea5` | current | current | current | current | [pass](https://github.com/joshuaswarren/omarchy-mlx/actions/runs/52919531280) |
| omarchy-ane | `cc95ff60` | `945c2ea5` | current | current | current (1) | current | pass: [hardware](https://github.com/joshuaswarren/omarchy-ane/actions/runs/52918340115), [safety](https://github.com/joshuaswarren/omarchy-ane/actions/runs/52918340162), [numerics](https://github.com/joshuaswarren/omarchy-ane/actions/runs/52918340175) |
| neuralsplice | `ed254302` | `945c2ea5` | current | current | current | current | [pass](https://github.com/joshuaswarren/neuralsplice/actions/runs/52919549944) |
| coreglass | `e6e18409` | is the source | current | current | current | current | [pass](https://github.com/joshuaswarren/coreglass/actions/runs/52915006253) |
| omarchy-studio | `cd89252` | `276166bd` | current | current | current | current | [pass](https://github.com/joshuaswarren/omarchy-studio/actions/runs/52919747145) |

(1) omarchy-ane does not judge its programs against the Coreglass GPU register pack, because ANE
programs have no GPU registers. `tools/ane_kernel_spec.py` holds its 40 ANE programs to
per-program spill and occupancy ceilings in `tools/ci/ane-kernels.tsv`.

## Does removing a bundle fail the gate?

Each pack was deleted from a copy of the pinned Coreglass tree (for coreglass, from its own tree)
and the repo's gate commands were run locally. With nothing removed, all five passed.

| Repo | Hardware | Numerics and rounding | Spill/occupancy | ANE safety |
|---|---|---|---|---|
| omarchy-mlx | fails | fails | fails | fails |
| omarchy-ane | fails | fails | passes (1); fails without its own ceilings file | fails |
| neuralsplice | fails | fails | fails | fails |
| coreglass | fails | fails | fails | fails |
| omarchy-studio | fails | fails | fails | fails |

The same result on GitHub Actions, from PRs opened to fail:

- neuralsplice, [stale hardware pack](https://github.com/joshuaswarren/neuralsplice/actions/runs/52919616619)
  and [missing hardware pack](https://github.com/joshuaswarren/neuralsplice/actions/runs/52919621074)
- omarchy-ane, [stale numerics](https://github.com/joshuaswarren/omarchy-ane/actions/runs/52877965270)
  and [missing numerics](https://github.com/joshuaswarren/omarchy-ane/actions/runs/52880493317)

## Gaps found and fixed today

| Repo | Gap | Fix |
|---|---|---|
| neuralsplice | The pin predated the hardware pack and the gate passed without it. Numerics was stale. | [#634](https://github.com/joshuaswarren/neuralsplice/pull/634) |
| omarchy-ane | The hardware and numerics packs were stale. | [#1136](https://github.com/joshuaswarren/omarchy-ane/pull/1136) |
| omarchy-mlx | The gate passed with the hardware pack deleted. | [#3209](https://github.com/joshuaswarren/omarchy-mlx/pull/3209) |

## Still open

### 1. A failing gate does not block the merge in every repo

Checks required by the rules on `main`:

| Repo | Required now | Coreglass gates not required |
|---|---|---|
| omarchy-mlx | `numerics spec`, `FP16 bit-parity` | none for new runs: `numerics spec` fails if either Coreglass job fails |
| omarchy-ane | `ane-safety-spec` (hardware, timeouts, ANE ceilings) | `coreglass-numerics-spec`, `coreglass-ane-safety-spec` |
| neuralsplice | none | `coreglass-spec-gate` |
| coreglass | none | `coreglass-spec-gate`, `ane-safety-spec`, `ane-safety-bundle` |
| omarchy-studio | none | `coreglass-spec-gate` |

### 2. Older open PRs have not run the newer gates

A PR last pushed before a gate landed has no result for it.

| Repo | Open PRs | Ran every current gate | Missing at least one |
|---|---|---|---|
| omarchy-mlx | 140 | 5 | 135 |
| omarchy-ane | 7 | 4 | 3 |
| neuralsplice | 21 | 21 | 0 |
| coreglass | 11 | 1 | 10 |
| omarchy-studio | 3 | 1 | 2 |

All 135 in omarchy-mlx lack `coreglass-spill-occupancy-spec`, which landed today. 128 of them have
a `numerics spec` result from before that job existed, so a green one still satisfies the rule.

Requiring the gates by name closes both: a PR without a result could not merge until it is updated.

### 3. Nothing detects a pin that falls behind

The gates judge the pinned commit. When Coreglass `main` changes a pack, no gate reports that a pin
is behind; this audit compared them by hand. omarchy-studio also accepts a PR that moves the pin
back to an older valid pack, as does neuralsplice for every pack except hardware.

## Method

- Pins: `git show <pin>:specs/<pack>.json` compared with Coreglass `main`, on fresh clones.
- Required checks: `gh api repos/joshuaswarren/<repo>/rules/branches/main`.
- Open PRs: every open PR's head commit, all pages of its check runs, through the GraphQL API.
