# Receipt: G14 Coreglass spec bundle coverage across the five target repos

- Date: 2026-12-31 (UTC), audited 06:57 to 07:05; SelfForge-Toolkit added, job links and required checks read again by 08:11
- Scope: CI configuration and GitHub Actions results. No GPU, ANE or lab Mac was used.
- Target repos: coreglass, omarchy-ane, omarchy-mlx, neuralsplice and SelfForge-Toolkit.
  omarchy-studio also runs the gate and is listed as a sixth repo.

## Passing spec-gate job per target repo

Each link is one CI job that passed on a push to `main`.

| Target repo | `main` | Passing spec-gate jobs |
| --- | --- | --- |
| coreglass | `e6e18409` | [`coreglass-spec-gate`](https://github.com/joshuaswarren/coreglass/actions/runs/52915006253/job/163821282548), [`ane-safety-spec`](https://github.com/joshuaswarren/coreglass/actions/runs/52915006253/job/163821282123), [`ane-safety-bundle`](https://github.com/joshuaswarren/coreglass/actions/runs/52915006253/job/163821282193) |
| omarchy-ane | `cc95ff60` | [`ane-safety-spec`](https://github.com/joshuaswarren/omarchy-ane/actions/runs/52918340115/job/163832195850) (hardware), [`coreglass-ane-safety-spec`](https://github.com/joshuaswarren/omarchy-ane/actions/runs/52918340162/job/163832195838), [`coreglass-numerics-spec`](https://github.com/joshuaswarren/omarchy-ane/actions/runs/52918340175/job/163832196037) |
| omarchy-mlx | `e1f21dae` | [`coreglass-spec-gate`](https://github.com/joshuaswarren/omarchy-mlx/actions/runs/52924003086/job/163850628943), [`coreglass-spill-occupancy-spec`](https://github.com/joshuaswarren/omarchy-mlx/actions/runs/52924003086/job/163850628706), [`numerics spec`](https://github.com/joshuaswarren/omarchy-mlx/actions/runs/52924003086/job/163850784690) |
| neuralsplice | `ed254302` | [`coreglass-spec-gate`](https://github.com/joshuaswarren/neuralsplice/actions/runs/52919549944/job/163836098132) |
| SelfForge-Toolkit | `801946d9` | [`coreglass-spec-gate`](https://github.com/joshuaswarren/SelfForge-Toolkit/actions/runs/52928717240/job/163866012215) |

## Result

| Question | Answer |
| --- | --- |
| Is any bundle missing or stale on `main`? | **No.** All four packs match Coreglass `main` in all six repos. |
| Does the gate run on every new or updated PR? | **Yes.** All six trigger on `pull_request` with no path filter. GitHub starts no run while a PR has merge conflicts. |
| Does a failing gate block the merge? | **Not everywhere.** Three repos have no required checks. |
| Has every open PR run the current gates? | **No.** 168 of 200 have not. |

**G14 is not complete.** Its bundles are clean, but the gates are not enforced on every PR.

## Bundles on `main`

Each repo pins one Coreglass commit. "Current" means the pack at that pin is byte-identical to
Coreglass `main` at `e6e18409`.

| Repo | `main` | Coreglass pin | Hardware | Numerics and rounding | Spill/occupancy | ANE safety | Gate on `main` |
| --- | --- | --- | --- | --- | --- | --- | --- |
| omarchy-mlx | `e1f21dae` | `945c2ea5` | current | current | current | current | [pass](https://github.com/joshuaswarren/omarchy-mlx/actions/runs/52924003086) |
| omarchy-ane | `cc95ff60` | `945c2ea5` | current | current | current (1) | current | pass: [hardware](https://github.com/joshuaswarren/omarchy-ane/actions/runs/52918340115), [safety](https://github.com/joshuaswarren/omarchy-ane/actions/runs/52918340162), [numerics](https://github.com/joshuaswarren/omarchy-ane/actions/runs/52918340175) |
| neuralsplice | `ed254302` | `945c2ea5` | current | current | current | current | [pass](https://github.com/joshuaswarren/neuralsplice/actions/runs/52919549944) |
| coreglass | `e6e18409` | is the source | current | current | current | current | [pass](https://github.com/joshuaswarren/coreglass/actions/runs/52915006253) |
| SelfForge-Toolkit | `801946d9` | `e6e18409` | current | current | current | current | [pass](https://github.com/joshuaswarren/SelfForge-Toolkit/actions/runs/52928717240) |
| omarchy-studio | `cd89252` | `276166bd` | current | current | current | current | [pass](https://github.com/joshuaswarren/omarchy-studio/actions/runs/52919747145) |

(1) omarchy-ane does not judge its programs against the Coreglass GPU register pack, because ANE
programs have no GPU registers. `tools/ane_kernel_spec.py` holds its 40 ANE programs to
per-program spill and occupancy ceilings in `tools/ci/ane-kernels.tsv`.

SelfForge-Toolkit tracks no GPU or ANE kernel source files except two grader fixtures with planted
bugs, which its gate exempts. Its pass covers the packs and the planted violations, not measurements
of its own kernels. Kernels embedded in Python are not judged.

## Does removing a bundle fail the gate?

Each pack was deleted from a copy of the pinned Coreglass tree (for coreglass, from its own tree)
and the repo's gate commands were run locally. With nothing removed, all six passed.

| Repo | Hardware | Numerics and rounding | Spill/occupancy | ANE safety |
| --- | --- | --- | --- | --- |
| omarchy-mlx | fails | fails | fails | fails |
| omarchy-ane | fails | fails | passes (1); fails without its own ceilings file | fails |
| neuralsplice | fails | fails | fails | fails |
| coreglass | fails | fails | fails | fails |
| SelfForge-Toolkit | fails | fails | fails | fails |
| omarchy-studio | fails | fails | fails | fails |

The same result on GitHub Actions, from PRs opened to fail:

- neuralsplice, [stale hardware pack](https://github.com/joshuaswarren/neuralsplice/actions/runs/52919616619)
  and [missing hardware pack](https://github.com/joshuaswarren/neuralsplice/actions/runs/52919621074)
- omarchy-ane, [stale numerics](https://github.com/joshuaswarren/omarchy-ane/actions/runs/52877965270)
  and [missing numerics](https://github.com/joshuaswarren/omarchy-ane/actions/runs/52880493317)

## Gaps found and fixed today

| Repo | Gap | Fix |
| --- | --- | --- |
| neuralsplice | The pin predated the hardware pack and the gate passed without it. Numerics was stale. | [#634](https://github.com/joshuaswarren/neuralsplice/pull/634) |
| omarchy-ane | The hardware and numerics packs were stale. | [#1136](https://github.com/joshuaswarren/omarchy-ane/pull/1136) |
| omarchy-mlx | The gate passed with the hardware pack deleted. | [#3209](https://github.com/joshuaswarren/omarchy-mlx/pull/3209) |
| SelfForge-Toolkit | CI ran Coreglass's Lean kernel proofs but did not check the spec packs. | [#629](https://github.com/joshuaswarren/SelfForge-Toolkit/pull/629) |

## Still open

### 1. A failing gate does not block the merge in every repo

Checks required by the rules on `main`:

| Repo | Required now | Coreglass gates not required |
| --- | --- | --- |
| omarchy-mlx | `numerics spec`, `FP16 bit-parity` | none for new runs: `numerics spec` fails if either Coreglass job fails |
| omarchy-ane | `ane-safety-spec` (hardware, timeouts, ANE ceilings) | `coreglass-numerics-spec`, `coreglass-ane-safety-spec` |
| neuralsplice | none | `coreglass-spec-gate` |
| coreglass | none | `coreglass-spec-gate`, `ane-safety-spec`, `ane-safety-bundle` |
| SelfForge-Toolkit | `holdout-gate`, `coreglass-spec-gate` | none |
| omarchy-studio | none | `coreglass-spec-gate` |

### 2. Older open PRs have not run the newer gates

A PR last pushed before a gate landed has no result for it.

| Repo | Open PRs | Ran every current gate | Missing at least one |
| --- | --- | --- | --- |
| omarchy-mlx | 140 | 5 | 135 |
| omarchy-ane | 7 | 4 | 3 |
| neuralsplice | 21 | 21 | 0 |
| coreglass | 11 | 1 | 10 |
| SelfForge-Toolkit | 18 | 0 | 18 |
| omarchy-studio | 3 | 1 | 2 |

SelfForge-Toolkit was counted at 08:08, just after its gate landed; the others at 07:05. Its gate is
required by name, so its 18 older PRs cannot merge until they are updated and pass.

All 135 in omarchy-mlx lack `coreglass-spill-occupancy-spec`, which landed today. 128 of them have
a `numerics spec` result from before that job existed, so a green one still satisfies the rule.

Requiring the gates by name in the other repos closes both: a PR without a result could not merge
until it is updated.

### 3. Nothing detects a pin that falls behind

The gates judge the pinned commit. When Coreglass `main` changes a pack, no gate reports that a pin
is behind; this audit compared them by hand. omarchy-studio also accepts a PR that moves the pin
back to an older valid pack, as does neuralsplice for every pack except hardware.

## Method

- Pins: `git show <pin>:specs/<pack>.json` compared with Coreglass `main`, on fresh clones.
- Required checks: `gh api repos/joshuaswarren/<repo>/rules/branches/main` and
  `gh api repos/joshuaswarren/<repo>/branches/main/protection`. Only SelfForge-Toolkit uses the second.
- Open PRs: every open PR's head commit, all pages of its check runs, through the GraphQL API.
