"""omarchy-akai-fire -- CLI for the Akai Fire on Linux.

Subcommands:
    info                       enumerate MIDI ports, show the Fire's card/dev
    pads                       rainbow sweep over all 64 pads, then off
    oled "LINE 1" ["LINE 2"]   draw text on the OLED (optional --scale 1..4)
    oled-clear                 blank the OLED
    listen                     echo decoded input events (pads/buttons/dials)
    demo                       pads + OLED + input mirror (Ctrl-C to stop)
    photo                      Omarchy photo preset: emblem+text on OLED,
                               Tokyo Night pads, button LEDs (--hold to
                               keepalive the OLED, Ctrl-C stops it)
"""

import sys
import time

from . import AkaiFire, photo, protocol, rawmidi


def _open(args):
    port = None
    if args.port:
        c, _, d = args.port.partition(",")
        try:
            port = (int(c), int(d))
            if min(port) < 0:
                raise ValueError(port)
        except ValueError:
            raise RuntimeError(
                "--port must be CARD,DEV such as 1,0 (got %r)" % args.port) from None
    return AkaiFire(match=args.match, port=port)


def cmd_info(args):
    ports = rawmidi.list_midi_ports()
    if not ports:
        print("no rawmidi ports found")
        return 1
    for card, dev, path, name in ports:
        print("hw:%d,%d  %-28s %s" % (card, dev, name, path))
    found = rawmidi.find_port(args.match)
    if found:
        print("Akai Fire: card %d dev %d (%s)" % (found[0], found[1], found[3]))
        return 0
    print("Akai Fire: not found (match=%r)" % args.match)
    return 1


def cmd_pads(args):
    with _open(args) as f:
        f.oled_text("PAD SWEEP")
        cells = []
        for i in range(64):
            r, g, b = protocol.hsv(i / 64.0)
            cells.append((i, r, g, b))
        f.set_pads(cells)
        time.sleep(1.2)
        f.clear_pads()
    print("pads: 64-cell rainbow sweep sent")
    return 0


def cmd_oled(args):
    with _open(args) as f:
        f.oled_lines(args.lines, scale=args.scale)
    print("oled: %d line(s) drawn" % len(args.lines))
    return 0


def cmd_oled_clear(args):
    with _open(args) as f:
        f.oled_clear()
    print("oled: cleared")
    return 0


def _echo(f):
    f.on_pad = lambda r, c, v: print("pad (%d,%d) vel=%d" % (r, c, v))
    f.on_pad_release = lambda r, c: print("pad (%d,%d) released" % (r, c))
    f.on_button = lambda n: print("button %s" % n)
    f.on_button_release = lambda n: print("button %s released" % n)
    f.on_dial = lambda k, d: print("dial %d delta=%+d" % (k, d))
    f.on_dial_touch = lambda k: print("dial %d touched" % k)
    f.on_select = lambda d: print("select delta=%+d" % d)
    f.on_select_press = lambda: print("select pressed")
    f.on_mute = lambda r: print("mute %d" % r)


def cmd_listen(args):
    with _open(args) as f:
        _echo(f)
        print("listening on %s (%s) -- Ctrl-C to stop" % (f.path, f.port_name))
        f.run()
    return 0


def cmd_demo(args):
    with _open(args) as f:
        f.oled_text("OMARCHY", "AKAI FIRE", scale=2)
        cells = [(i, *protocol.hsv(i / 64.0)) for i in range(64)]
        f.set_pads(cells)
        f.on_pad = lambda r, c, v: f.set_pad(r, c, 127, 127, 127)
        f.on_pad_release = lambda r, c: f.set_pad(
            r, c, *protocol.hsv((r * 16 + c) / 64.0))
        f.on_button = lambda n: (print("button %s" % n),
                                 f.set_button_led(n, 3)
                                 if n in protocol.BUTTON_LED_NOTE else None)
        f.on_button_release = lambda n: (f.set_button_led(n, 0)
                                         if n in protocol.BUTTON_LED_NOTE
                                         else None)
        f.on_dial = lambda k, d: f.oled_text("DIAL %d" % k, "delta %+d" % d)
        f.on_dial_touch = lambda k: f.oled_text("DIAL %d" % k, "touch")
        f.on_select = lambda d: f.oled_text("SELECT", "delta %+d" % d)
        f.on_select_press = lambda: f.oled_text("SELECT", "pressed")
        f.on_mute = lambda r: f.oled_text("MUTE", "row %d" % r)
        print("demo: pads lit, OLED live, input mirrored -- Ctrl-C to stop")
        try:
            f.run()
        finally:
            f.clear_pads()
            f.clear_button_leds()
            f.oled_clear()
    return 0


def cmd_photo(args):
    if args.hold and args.interval <= 0:
        print("omarchy-akai-fire: --interval must be > 0 seconds "
              "(a zero/negative refresh floods the MIDI port)", file=sys.stderr)
        return 2
    with _open(args) as f:
        photo.apply(f)
        if not args.hold:
            print("photo: Omarchy preset set -- held on device until unplug")
            return 0
        f.on_pad = lambda r, c, v: print("pad (%d,%d) vel=%d" % (r, c, v))
        f.on_pad_release = lambda r, c: print("pad (%d,%d) released" % (r, c))
        f.on_button = lambda n: print("button %s" % n)
        f.on_button_release = lambda n: print("button %s released" % n)
        f.on_dial = lambda k, d: print("dial %d delta=%+d" % (k, d))
        f.on_dial_touch = lambda k: print("dial %d touched" % k)
        f.on_select = lambda d: print("select delta=%+d" % d)
        f.on_select_press = lambda: print("select press")
        f.on_mute = lambda r: print("mute %d" % r)
        print("photo: preset held, OLED refreshed every %.1fs -- Ctrl-C to stop"
              % args.interval)
        try:
            photo.keepalive(f, interval=args.interval)
        except KeyboardInterrupt:
            pass
        print("photo: keepalive stopped -- display still held on device")
    return 0


def main(argv=None):
    import argparse
    p = argparse.ArgumentParser(prog="omarchy-akai-fire",
                                description=__doc__)
    p.add_argument("--match", default="fire",
                   help="card-name substring used to find the Fire")
    p.add_argument("--port", help="explicit CARD,DEV (e.g. 1,0)")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("info").set_defaults(fn=cmd_info)
    sub.add_parser("pads").set_defaults(fn=cmd_pads)
    po = sub.add_parser("oled")
    po.add_argument("lines", nargs="+")
    po.add_argument("--scale", type=int, default=1, choices=range(1, 5))
    po.set_defaults(fn=cmd_oled)
    sub.add_parser("oled-clear").set_defaults(fn=cmd_oled_clear)
    sub.add_parser("listen").set_defaults(fn=cmd_listen)
    sub.add_parser("demo").set_defaults(fn=cmd_demo)
    pp = sub.add_parser("photo")
    pp.add_argument("--hold", action="store_true",
                    help="keepalive the OLED and echo input until Ctrl-C")
    pp.add_argument("--interval", type=float, default=3.0,
                    help="OLED refresh period in --hold mode (default 3.0s)")
    pp.set_defaults(fn=cmd_photo)
    args = p.parse_args(argv)
    try:
        return args.fn(args)
    except (RuntimeError, OSError) as e:
        print("omarchy-akai-fire: %s" % e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
