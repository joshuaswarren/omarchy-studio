"""Consistency tests for packaging/omarchy-studio-base: the PKGBUILD against the files it
packages and against what the CLI, the service, the Waybar module, the first-run script and
the plugin manifest expect to find on an installed system. makepkg is not run (it needs an
Arch host); these catch the mistakes that make it fail or that ship a broken install:
a stale checksum, a payload file the CLI cannot find, a service that points at a path the
package does not create.

Run: python3 tests/test_pkgbuild.py   (PKG_DIR=<dir> tests another copy of the package dir)
"""
import hashlib
import json
import os
import re
import subprocess
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.environ.get("PKG_DIR") or os.path.join(HERE, "..", "packaging", "omarchy-studio-base")
PKG = os.path.abspath(PKG)


def read(name):
    with open(os.path.join(PKG, name), encoding="utf-8") as handle:
        return handle.read()


def bash_array(text, name):
    """Elements of a quoted bash array, skipping comments; ')' inside quotes is kept."""
    start = re.search(rf"^{name}=\(", text, re.M)
    if not start:
        return []
    items, buf, quote, i = [], "", None, start.end()
    while i < len(text):
        ch = text[i]
        if quote:
            if ch == quote:
                items.append(buf)
                buf, quote = "", None
            else:
                buf += ch
        elif ch in "'\"":
            quote = ch
        elif ch == "#":
            i = text.index("\n", i)
        elif ch == ")":
            break
        i += 1
    return items


PKGBUILD = read("PKGBUILD")
SOURCES = bash_array(PKGBUILD, "source")
SUMS = bash_array(PKGBUILD, "sha256sums")
INSTALLS = re.findall(
    r'install -D(?:m(\d+))? "\$srcdir/([^"]+)" \\?\s*"\$pkgdir(/[^"]+)"', PKGBUILD)
BUILT = {"omarchy-studio-clap-render", "omarchy-studio-clap-validate", "omarchy-studio-drum-tune"}   # compiled in build(), not a source file


def dests(prefix):
    return {d for _, _, d in INSTALLS if d.startswith(prefix)}


class Checksums(unittest.TestCase):
    def test_sources_and_checksums_pair_up(self):
        self.assertTrue(SOURCES)
        self.assertEqual(len(SOURCES), len(SUMS), "one sha256 per source, in order")
        for s in SUMS:
            self.assertRegex(s, r"^[0-9a-f]{64}$")

    def test_every_source_file_exists(self):
        for name in SOURCES:
            self.assertNotIn("/", name, f"makepkg strips subdirs from local source {name}")
            self.assertTrue(os.path.isfile(os.path.join(PKG, name)), f"missing source {name}")

    def test_every_checksum_matches_its_file(self):
        stale = []
        for name, want in zip(SOURCES, SUMS):
            with open(os.path.join(PKG, name), "rb") as handle:
                got = hashlib.sha256(handle.read()).hexdigest()
            if got != want:
                stale.append(f"{name}: file {got[:12]} vs PKGBUILD {want[:12]}")
        self.assertEqual(stale, [], "makepkg fails on a checksum mismatch")


class Installs(unittest.TestCase):
    def test_every_source_is_installed_or_compiled(self):
        installed = {src for _, src, _ in INSTALLS}
        for name in SOURCES:
            if name.endswith(".c"):
                self.assertIn(f"$srcdir/{name}", PKGBUILD, f"{name} is never compiled")
            else:
                self.assertIn(name, installed, f"{name} is listed but never installed")

    def test_every_installed_file_is_a_source_or_the_built_renderer(self):
        for _, src, _ in INSTALLS:
            self.assertTrue(src in SOURCES or src in BUILT, f"{src} is installed but not a source")

    def test_no_two_files_share_a_destination(self):
        targets = [d for _, _, d in INSTALLS]
        self.assertEqual(len(targets), len(set(targets)))

    def test_scripts_are_executable_and_data_files_are_not(self):
        for mode, src, dest in INSTALLS:
            path = os.path.join(PKG, src)
            if not os.path.isfile(path):
                continue
            with open(path, "rb") as handle:
                is_script = handle.read(2) == b"#!"
            if src in BUILT:
                self.assertEqual(mode, "755", f"{dest} is a binary")
            elif is_script:
                self.assertEqual(mode, "755", f"{dest} has a shebang but mode {mode}")
            else:
                self.assertEqual(mode, "644", f"{dest} is data but mode {mode}")

    def test_the_package_and_hook_files_are_valid_bash(self):
        for name in ("PKGBUILD", "omarchy-studio-base.install", "omarchy-studio-first-run",
                     "omarchy-studio", "omarchy-studio-status.sh"):
            result = subprocess.run(["bash", "-n", os.path.join(PKG, name)],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, f"{name}: {result.stderr}")

    def test_the_install_hook_named_in_the_pkgbuild_exists(self):
        hook = re.search(r"^install=(\S+)", PKGBUILD, re.M)
        self.assertTrue(hook and os.path.isfile(os.path.join(PKG, hook[1])))

    def test_the_renderer_source_needs_the_clap_headers_at_build_time(self):
        self.assertIn("#include <clap/clap.h>", read("clap-render.c"))
        self.assertIn("'clap'", " ".join(f"'{m}'" for m in bash_array(PKGBUILD, "makedepends")))


class CliContract(unittest.TestCase):
    def test_the_rt_payload_names_match_what_the_cli_stages(self):
        staged = set(re.findall(r"^\s*install_file (\S+) ", read("omarchy-studio"), re.M))
        shipped = {os.path.basename(d) for d in dests("/usr/lib/omarchy-studio/rt/")}
        self.assertTrue(staged)
        self.assertEqual(staged - shipped, set(), "the CLI stages a file the package does not ship")
        self.assertEqual(shipped - staged, set(), "the package ships a payload the CLI never stages")

    def test_the_cli_reads_the_payload_from_the_directory_the_package_fills(self):
        self.assertRegex(read("omarchy-studio"), r"(?m)^SRC=\$ROOT/usr/lib/omarchy-studio/rt$")

    def test_the_cli_manifest_path_is_installed(self):
        path = re.search(r"BUNDLE_MANIFEST=\$\{[^:]+:-\$ROOT(/[^}]+)\}", read("omarchy-studio"))
        self.assertTrue(path)
        self.assertIn(path[1], dests("/usr/share/omarchy-studio/"))

    def test_the_synth_renderer_command_is_installed(self):
        cmd = re.search(r"command -v (omarchy-studio-clap-render)", read("omarchy-studio"))
        self.assertTrue(cmd)
        self.assertIn("/usr/bin/" + cmd[1], dests("/usr/bin/"))

    def test_the_uninstall_hook_uses_the_clis_state_file_and_binary(self):
        hook = read("omarchy-studio-base.install")
        state = re.search(r"^STATE_DIR=\$ROOT(/\S+)$", read("omarchy-studio"), re.M)
        self.assertTrue(state)
        self.assertIn(state[1] + "/enabled", hook)
        self.assertIn("/usr/bin/omarchy-studio", dests("/usr/bin/"))
        self.assertIn("/usr/bin/omarchy-studio off", hook)


class ServiceAndHud(unittest.TestCase):
    def test_the_service_runs_the_installed_first_run_script(self):
        exec_start = re.search(r"^ExecStart=(\S+)$", read("omarchy-studio-first-run.service"), re.M)
        self.assertTrue(exec_start)
        self.assertIn(exec_start[1], dests("/usr/lib/omarchy-studio/"))

    def test_the_service_is_enabled_by_the_graphical_session_target(self):
        self.assertIn("graphical-session.target.wants/omarchy-studio-first-run.service", PKGBUILD)
        self.assertIn("WantedBy=graphical-session.target", read("omarchy-studio-first-run.service"))

    def test_the_first_run_script_reads_files_the_package_installs(self):
        used = set(re.findall(r'"\$share/(hypr/[^"]+)"', read("omarchy-studio-first-run")))
        self.assertTrue(used)
        for rel in used:
            self.assertIn("/usr/share/omarchy-studio/" + rel, dests("/usr/share/omarchy-studio/"))

    def test_the_waybar_module_runs_installed_commands(self):
        text = re.sub(r"^\s*//.*$", "", read("omarchy-studio.jsonc"), flags=re.M)
        module = json.loads(text)["custom/omarchy-studio"]
        self.assertIn("/usr/bin/" + module["exec"].split()[0], dests("/usr/bin/"))
        self.assertIn("/usr/bin/" + module["on-click"].split()[0], dests("/usr/bin/"))


class PluginBundle(unittest.TestCase):
    @staticmethod
    def rows():
        out = []
        for line in read("plugin-bundle.txt").splitlines():
            if line.strip() and not line.startswith("#"):
                name, pkg, _fmt, _lic, arches, tier = line.split("|")
                out.append((name, pkg, set(arches.split(",")), tier))
        return out

    @staticmethod
    def names(array):
        return {item.split(":")[0].strip() for item in bash_array(PKGBUILD, array)}

    def test_bundle_rows_are_hard_dependencies_split_by_arch(self):
        both, x86_only = self.names("depends"), self.names("depends_x86_64")
        for name, pkg, arches, tier in self.rows():
            if tier != "bundle":
                continue
            where = both if arches == {"x86_64", "aarch64"} else x86_only
            self.assertIn(pkg, where, f"{name} ({pkg}) should be in the matching depends array")
            other = x86_only if where is both else both
            self.assertNotIn(pkg, other, f"{name} ({pkg}) is in the wrong arch array")

    def test_opt_rows_are_optional_dependencies_and_not_hard_ones(self):
        hard = self.names("depends") | self.names("depends_x86_64")
        for name, pkg, _arches, tier in self.rows():
            if tier == "opt":
                self.assertIn(pkg, self.names("optdepends"), f"{name} is not an optdepend")
                self.assertNotIn(pkg, hard, f"{name} is both optional and required")

    def test_picks_are_never_installed_by_the_package(self):
        everything = (self.names("depends") | self.names("depends_x86_64")
                      | self.names("optdepends"))
        for name, pkg, _arches, tier in self.rows():
            if tier == "pick":
                self.assertTrue(pkg.startswith("pick-"), f"{name}: external picks use pick-*")
                self.assertNotIn(pkg, everything, f"{name} must stay informational")

    def test_every_bundle_dependency_has_a_manifest_row(self):
        listed = {pkg for _, pkg, _, tier in self.rows() if tier == "bundle"}
        plugin_deps = (self.names("depends") | self.names("depends_x86_64")) - {
            "pipewire", "pipewire-jack", "pipewire-alsa", "wireplumber", "realtime-privileges",
            "rtirq", "qpwgraph", "ardour", "reaper"}
        self.assertEqual(plugin_deps - listed, set(), "a plugin dependency has no manifest row")


if __name__ == "__main__":
    unittest.main(verbosity=1)
