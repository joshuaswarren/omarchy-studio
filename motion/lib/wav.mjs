// Minimal 16-bit PCM WAV writer/reader for the procedural audio fallback.
// No dependencies: the renderer is the browser's Web Audio API (or this file,
// for verification), so the encoder must be boring and exact.
import { createHash } from "node:crypto";

export function encodeWav16(channels, sampleRate) {
  const numChannels = channels.length;
  const frames = channels[0].length;
  const dataBytes = frames * numChannels * 2;
  const out = Buffer.alloc(44 + dataBytes);
  out.write("RIFF", 0, "ascii");
  out.writeUInt32LE(36 + dataBytes, 4);
  out.write("WAVE", 8, "ascii");
  out.write("fmt ", 12, "ascii");
  out.writeUInt32LE(16, 16); // PCM fmt chunk size
  out.writeUInt16LE(1, 20); // format = PCM
  out.writeUInt16LE(numChannels, 22);
  out.writeUInt32LE(sampleRate, 24);
  out.writeUInt32LE(sampleRate * numChannels * 2, 28);
  out.writeUInt16LE(numChannels * 2, 32);
  out.writeUInt16LE(16, 34);
  out.write("data", 36, "ascii");
  out.writeUInt32LE(dataBytes, 40);
  let off = 44;
  for (let i = 0; i < frames; i++) {
    for (let c = 0; c < numChannels; c++) {
      const v = Math.max(-1, Math.min(1, channels[c][i]));
      // Asymmetric 16-bit scaling keeps -1 and +1 both representable.
      out.writeInt16LE(Math.round(v < 0 ? v * 32768 : v * 32767), off);
      off += 2;
    }
  }
  return out;
}

export function decodeWav16(buf) {
  if (buf.length < 44 || buf.toString("ascii", 0, 4) !== "RIFF" || buf.toString("ascii", 8, 12) !== "WAVE") {
    throw new Error("not a RIFF/WAVE file");
  }
  let off = 12;
  let fmt = null;
  let data = null;
  while (off + 8 <= buf.length) {
    const id = buf.toString("ascii", off, off + 4);
    const size = buf.readUInt32LE(off + 4);
    const body = off + 8;
    if (id === "fmt ") {
      fmt = {
        format: buf.readUInt16LE(body),
        channels: buf.readUInt16LE(body + 2),
        sampleRate: buf.readUInt32LE(body + 4),
        bitsPerSample: buf.readUInt16LE(body + 14),
      };
    } else if (id === "data") {
      data = buf.subarray(body, body + size);
    }
    off = body + size + (size % 2);
  }
  if (!fmt || !data) throw new Error("missing fmt or data chunk");
  if (fmt.format !== 1 || fmt.bitsPerSample !== 16) throw new Error("only PCM16 is supported");
  if (fmt.channels < 1) throw new Error("fmt chunk declares 0 channels");
  if (data.length % (fmt.channels * 2) !== 0) {
    throw new Error("data chunk is not a whole number of PCM16 frames");
  }
  const frames = data.length / (fmt.channels * 2);
  const channels = Array.from({ length: fmt.channels }, () => new Float32Array(frames));
  let p = 0;
  for (let i = 0; i < frames; i++) {
    for (let c = 0; c < fmt.channels; c++) {
      const v = data.readInt16LE(p);
      channels[c][i] = v < 0 ? v / 32768 : v / 32767;
      p += 2;
    }
  }
  return { sampleRate: fmt.sampleRate, channels };
}

export function sha256Hex(buf) {
  return createHash("sha256").update(buf).digest("hex");
}
