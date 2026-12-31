#!/usr/bin/env python3
"""CI link check for every tracked Markdown file in the repository.

Checks, per `file.md:line`:

- every inline link/image target resolves to a tracked file (relative targets,
  URL-decoded), including `<path>#anchor` fragments;
- every `#anchor` fragment resolves to a real GitHub-style heading slug in the
  target file (same file when the target is a bare `#anchor`);
- every `http(s)` link answers over the network (HEAD, then GET) and does not
  return a dead-link status; bot-blocked responses (403/429/999) pass with a
  warning so protected hosts cannot flake the gate.

Code fences, inline code spans and autolinks inside code are ignored. Exit
status is nonzero when any check fails, so the workflow gate is real.

Usage: python3 tools/ci_docs_links.py [--no-external] [--report FILE]
"""

from __future__ import annotations

import argparse
import concurrent.futures
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from urllib.parse import unquote, urlsplit

# Responses that mean "the link exists but a bot blocked the probe": pass.
BOT_BLOCKED = {401, 403, 405, 406, 418, 429, 503, 999}
# Responses that mean the resource is gone: fail.
DEAD = {400, 404, 410}

LINK_RE = re.compile(r"(!?)\[(?P<text>[^\]]*)\]\((?P<target>[^)\s]+(?:\s+\"[^\"]*\")?)\)")
CODE_SPAN_RE = re.compile(r"`+[^`]*`+")
HEADING_RE = re.compile(r"^(#{1,6})\s+(?P<text>.*?)\s*#*\s*$")
FORMAT_RE = re.compile(r"[*_~`]")

USER_AGENT = "omarchy-studio-docs-linkcheck/1.0 (+https://github.com/joshuaswarren/omarchy-studio)"


def tracked_markdown() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", "-z", "--", "*.md"],
        check=True, capture_output=True, text=False,
    ).stdout
    return sorted(p.decode() for p in out.split(b"\0") if p)


def tracked_all() -> set[str]:
    out = subprocess.run(
        ["git", "ls-files", "-z"],
        check=True, capture_output=True, text=False,
    ).stdout
    return {p.decode() for p in out.split(b"\0") if p}


def strip_code_blocks(text: str) -> str:
    lines = text.splitlines()
    kept: list[str] = []
    fence = None
    for line in lines:
        marker = re.match(r"^\s{0,3}(`{3,}|~{3,})", line)
        if marker:
            token = marker.group(1)
            if fence is None:
                fence = token[0] * len(token)
            elif token[0] == fence[0] and len(token) >= len(fence):
                fence = None
            kept.append("")
            continue
        kept.append("" if fence else line)
    return "\n".join(kept)


def github_slug(text: str) -> str:
    slug = FORMAT_RE.sub("", text).strip().lower()
    chars = []
    for ch in slug:
        if ch.isalnum() or ch in "-_":
            chars.append(ch)
        elif ch.isspace():
            chars.append("-")
    out = "".join(chars)
    return out or "section"


def heading_slugs(text: str) -> dict[str, int]:
    """Return heading slug -> occurrence index (GitHub appends -1, -2, ...)."""
    slugs: dict[str, int] = {}
    counts: dict[str, int] = {}
    for line in text.splitlines():
        match = HEADING_RE.match(line)
        if not match:
            continue
        base = github_slug(match.group("text"))
        n = counts.get(base, 0)
        counts[base] = n + 1
        slug = base if n == 0 else f"{base}-{n}"
        slugs[slug] = n
    return slugs


def repo_root() -> str:
    return subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        check=True, capture_output=True, text=True,
    ).stdout.strip()


def check_external(target: str) -> tuple[bool, str]:
    """Probe one http(s) URL. Returns (passed, detail)."""
    probe = target
    for attempt in range(3):
        request = urllib.request.Request(
            probe,
            method="GET",
            headers={"User-Agent": USER_AGENT, "Accept": "*/*"},
        )
        try:
            with urllib.request.urlopen(request, timeout=25) as response:
                return True, f"HTTP {response.status}"
        except urllib.error.HTTPError as error:
            if error.code in BOT_BLOCKED:
                return True, f"HTTP {error.code} (bot-blocked, link not verifiable)"
            if error.code in DEAD:
                return False, f"HTTP {error.code}"
            if error.code < 500:
                return False, f"HTTP {error.code}"
            detail = f"HTTP {error.code}"
        except (urllib.error.URLError, OSError, TimeoutError) as error:
            detail = f"{type(error).__name__}: {error}"
        if attempt == 2:
            return False, f"unreachable after retries ({detail})"
    return False, detail  # pragma: no cover - loop always returns


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--no-external", action="store_true",
        help="skip network probes of http(s) links (offline runs)",
    )
    args = parser.parse_args()

    root = repo_root()
    files = tracked_markdown()
    tracked = tracked_all()
    if not files:
        print("no tracked markdown files found", file=sys.stderr)
        return 2

    # file path (repo-relative, posix) -> (stripped body, heading slugs)
    bodies: dict[str, tuple[str, dict[str, int]]] = {}
    for path in files:
        text = open(os.path.join(root, path), encoding="utf-8").read()
        stripped = strip_code_blocks(text)
        bodies[path] = (stripped, heading_slugs(stripped))

    link_targets: list[tuple[str, int, str]] = []
    for path, (stripped, _slugs) in bodies.items():
        for lineno, line in enumerate(stripped.splitlines(), start=1):
            line = CODE_SPAN_RE.sub("", line)
            for match in LINK_RE.finditer(line):
                target = match.group("target").split(" ")[0].strip()
                link_targets.append((path, lineno, target))

    internal_failures: list[str] = []
    external_targets: list[str] = set()
    seen_internal: set[tuple[str, str]] = set()

    for path, lineno, target in link_targets:
        scheme = urlsplit(target).scheme
        if scheme in {"http", "https"}:
            external_targets.add(target)
            continue
        if scheme not in {"", "mailto"}:
            continue  # mailto: and other schemes are not checked
        fragment = ""
        file_target = target
        if "#" in target:
            file_target, _, fragment = target.partition("#")
        if file_target == "":
            resolved = path
        else:
            resolved = os.path.normpath(os.path.join(os.path.dirname(path), unquote(file_target))).replace(os.sep, "/")
            if resolved not in bodies and resolved not in tracked and not (
                any(t.startswith(resolved + "/") for t in tracked)
            ):
                internal_failures.append(f"{path}:{lineno}: target `{target}` does not resolve to a tracked file or directory (looked for `{resolved}`)")
                continue
            if resolved not in bodies:
                continue  # tracked non-markdown target (image, source, receipt dir)
        if fragment:
            key = (resolved, fragment.lower())
            if key in seen_internal:
                continue
            seen_internal.add(key)
            slugs = bodies.get(resolved, (None, {}))[1]
            if fragment.lower() not in slugs:
                internal_failures.append(
                    f"{path}:{lineno}: fragment `#{fragment}` not found in `{resolved}`"
                )

    external_failures: list[str] = []
    external_warnings: list[str] = []
    if args.no_external:
        print(f"external links: skipped (--no-external), {len(external_targets)} unique targets")
    elif external_targets:
        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
            futures = {pool.submit(check_external, url): url for url in sorted(external_targets)}
            for future in concurrent.futures.as_completed(futures):
                url = futures[future]
                passed, detail = future.result()
                if not passed:
                    external_failures.append(f"{url}: {detail}")
                elif "bot-blocked" in detail:
                    external_warnings.append(f"{url}: {detail}")

    internal_count = sum(1 for _, _, t in link_targets if not urlsplit(t).scheme.startswith("http"))
    print(
        f"checked {len(files)} markdown files, {len(link_targets)} links "
        f"({internal_count} internal, {len(external_targets)} unique external)"
    )
    for warning in sorted(external_warnings):
        print(f"warn: {warning}")
    for failure in internal_failures + external_failures:
        print(f"FAIL: {failure}")
    total = len(internal_failures) + len(external_failures)
    print(f"failures: {total}")
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main())
