"""omarchy-studio-live: live low-latency audio mode.

  omarchy-studio-live on [--quantum N]   apply live mode (default quantum 64)
  omarchy-studio-live off                restore the previous state
  omarchy-studio-live status             show current settings
"""

from __future__ import annotations

import argparse
import sys

from .live import DEFAULT_QUANTUM, LiveError, LiveMode


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="omarchy-studio-live",
        description="Live low-latency audio mode: PipeWire clock.force-quantum "
        "+ performance CPU governor, with previous-state restore.",
    )
    sub = parser.add_subparsers(dest="command", required=True)
    p_on = sub.add_parser("on", help="apply live mode")
    p_on.add_argument(
        "--quantum",
        type=int,
        default=DEFAULT_QUANTUM,
        metavar="N",
        help="forced PipeWire quantum in frames (default %(default)s)",
    )
    sub.add_parser("off", help="restore the previous state")
    sub.add_parser("status", help="show current settings")
    args = parser.parse_args(argv)

    mode = LiveMode()
    try:
        if args.command == "on":
            saved = mode.on(quantum=args.quantum)
            print(
                f"live mode ON: clock.force-quantum={args.quantum}, "
                f"governor=performance ({len(saved.governors)} cpus saved)"
            )
        elif args.command == "off":
            saved = mode.off()
            if saved is None:
                print("live mode is not active — nothing to restore")
            else:
                print("live mode OFF: previous settings restored")
        else:
            cur = mode.current()
            state = "ON" if cur["active"] else "off"
            print(f"live mode: {state}")
            print(f"  clock.force-quantum: {cur['force_quantum']}")
            for cpu, gov in sorted(cur["governors"].items()):
                print(f"  {cpu}: {gov}")
    except LiveError as e:
        print(f"omarchy-studio-live: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
