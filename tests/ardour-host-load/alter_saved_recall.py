#!/usr/bin/env python3
"""Alter a saved parameter value inside an Ardour session's serialized CLAP state.

Negative control for tests/test_clap_ardour_saved_recall.sh: the positive leg
proves a reopened session reports the parameter values that were set before the
save. This tool rewrites one of those saved values in a copy of the session
file, so the same reopen check must fail on a parameter mismatch.

The value lives in the VST3 component state Ardour stores in the processor's
`<vst3><chunk>` element: a VST3 state list ("VST3" header with a chunk index,
then "Comp" = the component's getState bytes). Because Ardour hosts the CLAP
through the clap-wrapper VST3 shim, the component state is the Faust CLAP
architecture's own state: uint32 count followed by one float per parameter in
DSP order, in plain (unnormalized) units (clap-arch.cpp stateSave). The script
parses that far and refuses to touch a chunk whose values do not match the
plain values the harness derived from the generated DSP and the targets, so a
format change cannot silently turn the negative control into a no-op.

usage: alter_saved_recall.py <src.ardour> <out.ardour> <plain.tsv> [index]
  plain.tsv has index<TAB>plain_value rows, one per parameter
Prints: ALTERED index=<n> before=<v> after=<v>  /  ALTERED_CHUNK bytes=<n>
"""
import base64
import re
import struct
import sys


def parse_component_state(raw):
    """(offset, size) of the 'Comp' chunk inside a VST3 state list."""
    if len(raw) < 48 or raw[:4] != b"VST3":
        raise ValueError("not a VST3 state list (bad magic)")
    list_off = struct.unpack_from("<q", raw, 40)[0]
    if raw[list_off:list_off + 4] != b"List":
        raise ValueError(f"no chunk list at offset {list_off}")
    (count,) = struct.unpack_from("<i", raw, list_off + 4)
    pos = list_off + 8
    for _ in range(count):
        cid = raw[pos:pos + 4]
        off, size = struct.unpack_from("<qq", raw, pos + 4)
        pos += 20
        if cid == b"Comp":
            return off, size
    raise ValueError("no component state chunk in the VST3 state list")


def main(argv):
    if len(argv) < 4 or len(argv) > 5:
        print("usage: alter_saved_recall.py <src.ardour> <out.ardour> <plain.tsv> [index]",
              file=sys.stderr)
        return 2
    src, dst, tsv = argv[1], argv[2], argv[3]
    index = int(argv[4]) if len(argv) == 5 else 0

    plain = []
    with open(tsv, encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                idx, value = line.rstrip("\n").split("\t")
                plain.append((int(idx), float(value)))
    if not 0 <= index < len(plain):
        raise SystemExit(f"index {index} is out of range for {len(plain)} parameters")

    with open(src, encoding="utf-8") as fh:
        text = fh.read()
    vst3 = re.search(r"<vst3\b[^>]*>(.*?)</vst3>", text, re.DOTALL)
    if not vst3:
        raise SystemExit(f"no <vst3> processor state in {src}")
    chunk = re.search(r"<chunk>([^<]+)</chunk>", vst3.group(1))
    if not chunk:
        raise SystemExit(f"no serialized CLAP <chunk> in {src}")

    raw = bytearray(base64.b64decode(chunk.group(1)))
    off, size = parse_component_state(raw)
    payload = bytes(raw[off:off + size])
    (count,) = struct.unpack_from("<I", payload, 0)
    if count != len(plain):
        raise SystemExit(f"CLAP state has {count} parameter values, expected {len(plain)}")
    values = list(struct.unpack_from(f"<{count}f", payload, 4))

    for (idx, want), got in zip(plain, values, strict=True):
        if abs(got - want) > 1e-3 * max(1.0, abs(want)):
            raise SystemExit(
                f"CLAP state value {idx} is {got:.6g}, expected {want:.6g}; "
                "refusing to edit an unparsed state")

    before = values[index]
    after = before * 0.5
    struct.pack_into("<f", raw, off + 4 + 4 * index, after)

    edited = base64.b64encode(bytes(raw)).decode("ascii")
    new_vst3 = vst3.group(1).replace(chunk.group(1), edited)

    # Also halve the matching <Port> value in the same <vst3> block. Ardour
    # writes each parameter there too (normalized units), and the saved-state
    # check reads it. Ardour 7.3 and 9.11 restore the shimmed plugin from the
    # CLAP state chunk, so the mismatch arrives through the chunk; altering the
    # port as well keeps the control from being a no-op on a host that applied
    # the port value last.
    port = re.search(rf'<Port id="{index}" value="([^"]+)"', new_vst3)
    if not port:
        raise SystemExit(
            f"no <Port id=\"{index}\" value=\"...\"> entry in {src}; refusing to "
            "alter only the chunk: the negative control must alter the "
            "host-visible <Port> value as well, and silently skipping it would "
            "weaken the control without any signal (Ardour 7.3 and 9.11 write "
            "id before value; a different serialization must fail loudly)")
    before_port = float(port.group(1))
    after_port = before_port * 0.5
    attr = f'<Port id="{index}" value="{after_port!r}"'
    new_vst3 = new_vst3[:port.start()] + attr + new_vst3[port.end():]
    port_note = f" port={before_port:.6g}->{after_port:.6g}"

    out_text = text[:vst3.start(1)] + new_vst3 + text[vst3.end(1):]
    with open(dst, "w", encoding="utf-8") as fh:
        fh.write(out_text)

    print(f"ALTERED index={index} before={before:.6g} after={after:.6g}{port_note}")
    print(f"ALTERED_CHUNK bytes={len(payload)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
