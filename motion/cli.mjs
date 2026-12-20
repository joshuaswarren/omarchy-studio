#!/usr/bin/env node
// omarchy-studio motion — local registry, template contract, procedural SFX
// and the two-pass visual component QA gate. Zero dependencies; Node >= 22.
//
//   node motion/cli.mjs registry check [--registry <path>] [--json]
//   node motion/cli.mjs registry lock  [--registry <path>]
//   node motion/cli.mjs contract check --template <dir> [--registry <path>] [--json]
//   node motion/cli.mjs timeline --template <dir> --frame <n> [--registry <path>] [--json]
//   node motion/cli.mjs lint <paths...> [--json]
//   node motion/cli.mjs qa --template <dir> [--registry <path>] [--json]
//   node motion/cli.mjs qa --registry <path> [--json]
//   node motion/cli.mjs sfx render --template <dir> --out <file.wav> [--json]
//   node motion/cli.mjs sfx verify --template <dir> [--json]
import { writeFileSync } from "node:fs";
import { validateTemplate } from "./lib/contract.mjs";
import { lintPaths } from "./lib/lint.mjs";
import { runRegistryQa, runTemplateQa } from "./lib/qa.mjs";
import { checkRegistry, lockRegistry } from "./lib/registry.mjs";
import { verifyProceduralAudio } from "./lib/sfx.mjs";
import { createTimeline, DEFAULT_REGISTRY, loadTemplate } from "./lib/timeline.mjs";

function parseArgs(argv) {
  const positional = [];
  const flags = {};
  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i];
    if (arg === "--") {
      positional.push(...argv.slice(i + 1));
      break;
    }
    if (arg.startsWith("--")) {
      const eq = arg.indexOf("=");
      if (eq !== -1) {
        flags[arg.slice(2, eq)] = arg.slice(eq + 1);
      } else if (i + 1 < argv.length && !argv[i + 1].startsWith("--")) {
        flags[arg.slice(2)] = argv[++i];
      } else {
        flags[arg.slice(2)] = true;
      }
    } else {
      positional.push(arg);
    }
  }
  return { positional, flags };
}

function usage(message) {
  if (message) process.stderr.write(`motion: ${message}\n`);
  process.stderr.write(
    "usage: node motion/cli.mjs <registry check|lock | contract check | timeline | lint | qa | sfx render|verify> [options]\n",
  );
  process.exit(2);
}

function printResult(result, json) {
  if (json) {
    process.stdout.write(JSON.stringify(result, null, 2) + "\n");
    return;
  }
  if (result.ok !== undefined) process.stdout.write(`${result.ok ? "PASS" : "FAIL"}\n`);
  if (result.state !== undefined) process.stdout.write(JSON.stringify(result.state, null, 2) + "\n");
  const errors = [...(result.errors ?? []), ...(result.contract?.errors ?? [])];
  for (const e of errors) process.stdout.write(`  error [${e.code}] ${e.where ?? ""} ${e.message}\n`);
  for (const f of result.findings ?? result.pass1?.findings ?? []) {
    process.stdout.write(`  finding ${f.file}:${f.line}:${f.column} [${f.rule}] ${f.match}\n`);
  }
  for (const c of result.pass2?.components ?? []) {
    if (!c.ok) {
      process.stdout.write(`  component ${c.component}: FAIL\n`);
      for (const fail of c.failures ?? []) process.stdout.write(`    ${fail.kind}: ${fail.message ?? ""}\n`);
    }
  }
  if (result.checks) {
    const c = result.checks;
    process.stdout.write(`  loudness ${c.loudness.lufs.toFixed(3)} LUFS (target ${c.loudness.targetLufs})\n`);
    process.stdout.write(`  true peak ${c.truePeak.dbtp.toFixed(3)} dBTP (ceiling ${c.truePeak.ceilingDbtp})\n`);
    for (const cut of c.transientAlignment.cuts) {
      process.stdout.write(`  cut ${cut.cutFrame}: onset sample ${cut.detectedOnsetSample} (expected ${cut.expectedOnsetSample}, frame ${cut.expectedOnsetFrame})\n`);
    }
    for (const fail of result.failures ?? []) process.stdout.write(`  ${fail}\n`);
  }
}

async function main() {
  const { positional, flags } = parseArgs(process.argv.slice(2));
  const [group, action] = positional;
  const json = Boolean(flags.json);
  const registry = flags.registry ?? DEFAULT_REGISTRY;

  if (group === "registry" && action === "check") {
    const res = checkRegistry(registry);
    printResult(res, json);
    process.exit(res.ok ? 0 : 1);
  }
  if (group === "registry" && action === "lock") {
    const changed = lockRegistry(registry);
    const res = { ok: true, registry, changed };
    printResult(res, json);
    process.exit(0);
  }
  if (group === "contract" && action === "check") {
    if (!flags.template) usage("contract check needs --template <dir>");
    const loaded = await loadTemplate(flags.template, { registryPath: registry });
    const res = { ok: loaded.ok, errors: loaded.errors, template: loaded.template };
    printResult(res, json);
    process.exit(loaded.ok ? 0 : 1);
  }
  if (group === "timeline") {
    if (!flags.template) usage("timeline needs --template <dir>");
    const frame = Number.parseInt(flags.frame ?? "0", 10);
    const loaded = await loadTemplate(flags.template, { registryPath: registry });
    if (!loaded.ok) {
      printResult({ ok: false, errors: loaded.errors }, json);
      process.exit(1);
    }
    const timeline = await createTimeline(loaded.template, loaded.registry);
    if (!Number.isInteger(frame)) {
      printResult({ ok: false, error: `invalid --frame ${flags.frame}` }, json);
      process.exit(2);
    }
    let state;
    try {
      state = timeline.evaluateAtFrame(frame);
    } catch (err) {
      printResult({ ok: false, error: String(err.message) }, json);
      process.exit(2);
    }
    printResult({ ok: true, frame, state }, json);
    process.exit(0);
  }
  if (group === "lint") {
    const paths = positional.slice(1);
    if (paths.length === 0) usage("lint needs at least one path");
    const res = lintPaths(paths);
    printResult(res, json);
    process.exit(res.ok ? 0 : 1);
  }
  if (group === "qa") {
    let res;
    if (flags.template) res = await runTemplateQa({ templateDir: flags.template, registryPath: registry });
    else if (flags.registry) res = await runRegistryQa({ registryPath: flags.registry });
    else usage("qa needs --template <dir> or --registry <path>");
    printResult(res, json);
    process.exit(res.ok ? 0 : 1);
  }
  if (group === "sfx" && action === "verify") {
    if (!flags.template) usage("sfx verify needs --template <dir>");
    const loaded = await loadTemplate(flags.template, { registryPath: registry });
    if (!loaded.ok) {
      printResult({ ok: false, errors: loaded.errors }, json);
      process.exit(1);
    }
    const { wav, ...report } = verifyProceduralAudio(loaded.template);
    printResult(report, json);
    process.exit(report.ok ? 0 : 1);
  }
  if (group === "sfx" && action === "render") {
    if (!flags.template || !flags.out) usage("sfx render needs --template <dir> --out <file.wav>");
    const loaded = await loadTemplate(flags.template, { registryPath: registry });
    if (!loaded.ok) {
      printResult({ ok: false, errors: loaded.errors }, json);
      process.exit(1);
    }
    const { wav, ...report } = verifyProceduralAudio(loaded.template);
    writeFileSync(flags.out, wav);
    printResult({ ...report, out: flags.out }, json);
    process.exit(report.ok ? 0 : 1);
  }
  usage(`unknown command: ${process.argv.slice(2).join(" ") || "(none)"}`);
}

await main();
